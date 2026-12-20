"""Nebius Token Factory implementation of the provider-neutral AI contract."""

import asyncio
import json
import random
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx
from pydantic import ValidationError

from app.ai.config import AIPromptConfig, AIRequestConfig
from app.ai.errors import (
    AIProviderError,
    AIProviderMalformedOutputError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)
from app.ai.provider import AIProvider
from app.ai.schemas import (
    AIModel,
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    ExplanationOutput,
    InterventionExplanationInput,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
)

DEFAULT_NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
OutputT = TypeVar("OutputT", bound=AIModel)


class NebiusNemotronProviderResponseError(AIProviderMalformedOutputError):
    """Nebius returned no validated structured response."""


class NebiusNemotronContextLimitError(AIProviderError):
    """The configured application context budget would be exceeded."""


class NebiusNemotronProvider(AIProvider):
    """Call Nemotron through Nebius's OpenAI-compatible Chat Completions API."""

    provider_name = "nebius_nemotron"
    _retryable_statuses = {408, 409, 429, 529}

    def __init__(
        self,
        *,
        api_key: str,
        request_config: AIRequestConfig,
        prompts: AIPromptConfig,
        context_window_tokens: int,
        max_input_tokens: int,
        base_url: str = DEFAULT_NEBIUS_BASE_URL,
        client: Any | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Nebius API key cannot be blank")
        normalized_base_url = f"{base_url.rstrip('/')}/"
        if not normalized_base_url.startswith("https://"):
            raise ValueError("Nebius base URL must use HTTPS")
        if context_window_tokens <= 0 or max_input_tokens <= 0:
            raise ValueError("Nebius context limits must be positive")
        if max_input_tokens + request_config.max_tokens > context_window_tokens:
            raise ValueError(
                "Nebius input and output limits exceed the model context window"
            )
        self.request_config = request_config
        self.prompts = prompts
        self.context_window_tokens = context_window_tokens
        self.max_input_tokens = max_input_tokens
        self.base_url = normalized_base_url
        self.client = client or httpx.AsyncClient(
            base_url=normalized_base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=request_config.timeout_seconds,
        )

    @property
    def model(self) -> str:
        return self.request_config.model

    @staticmethod
    def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
        if response is not None:
            value = response.headers.get("Retry-After")
            if value:
                try:
                    return max(0.0, min(float(value), 30.0))
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(value)
                        seconds = (
                            retry_at - datetime.now(tz=retry_at.tzinfo)
                        ).total_seconds()
                        return max(0.0, min(seconds, 30.0))
                    except (TypeError, ValueError, OverflowError):
                        pass
        return random.uniform(0.0, min(0.5 * (2**attempt), 8.0))

    def _enforce_input_limit(self, payload: dict[str, Any]) -> None:
        # A tokenizer would couple this provider to one model revision. UTF-8 bytes
        # plus chat-template headroom provide a deliberately conservative estimate:
        # this rejects well before the selected model's advertised context window.
        token_upper_bound = len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        ) + 256
        if token_upper_bound > self.max_input_tokens:
            raise NebiusNemotronContextLimitError(
                "Nebius request exceeds the configured input context budget"
            )

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        last_timeout: httpx.TimeoutException | None = None
        last_request_error: httpx.RequestError | None = None
        for attempt in range(self.request_config.max_retries + 1):
            response: httpx.Response | None = None
            try:
                response = await self.client.post("chat/completions", json=payload)
                response.raise_for_status()
                return response
            except httpx.TimeoutException as exc:
                last_timeout = exc
                last_request_error = None
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status not in self._retryable_statuses and status < 500:
                    raise AIProviderUnavailableError(
                        f"Nebius rejected the request with HTTP {status}"
                    ) from exc
                if attempt == self.request_config.max_retries:
                    raise AIProviderUnavailableError(
                        f"Nebius is unavailable (HTTP {status})"
                    ) from exc
                response = exc.response
            except httpx.RequestError as exc:
                last_request_error = exc
                last_timeout = None
            if attempt < self.request_config.max_retries:
                await asyncio.sleep(self._retry_delay(response, attempt))
        if last_timeout is not None:
            raise AIProviderTimeoutError("Nebius request timed out") from last_timeout
        raise AIProviderUnavailableError(
            "Nebius is unavailable"
        ) from last_request_error

    async def _request(
        self,
        purpose: str,
        request: AIModel,
        output_type: type[OutputT],
    ) -> OutputT:
        output_schema = output_type.model_json_schema()
        compact_input = {
            "purpose": purpose,
            "task": self.prompts.task_for(purpose),
            "input": request.model_dump(mode="json", exclude={"run_id"}),
            "output_schema": output_schema,
        }
        payload = {
            "model": self.request_config.model,
            "max_tokens": self.request_config.max_tokens,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": self.prompts.system},
                {
                    "role": "user",
                    "content": json.dumps(
                        compact_input, separators=(",", ":"), sort_keys=True
                    ),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": output_type.__name__,
                    "schema": output_schema,
                    "strict": True,
                },
            },
        }
        self._enforce_input_limit(payload)
        response = await self._post(payload)
        try:
            body = response.json()
            message = body["choices"][0]["message"]
            content = message.get("content")
            if message.get("refusal") or not isinstance(content, str) or not content:
                raise NebiusNemotronProviderResponseError(
                    f"Nebius returned no structured output for {purpose}"
                )
            return output_type.model_validate_json(content)
        except NebiusNemotronProviderResponseError:
            raise
        except (
            json.JSONDecodeError,
            KeyError,
            IndexError,
            TypeError,
            ValidationError,
        ) as exc:
            raise AIProviderMalformedOutputError(
                "Nebius returned malformed structured output"
            ) from exc

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        return await self._request(
            "scenario_analysis", request, ScenarioAnalysisOutput
        )

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        return await self._request(
            "cascade_explanation", request, ExplanationOutput
        )

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        return await self._request(
            "intervention_explanation", request, ExplanationOutput
        )

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        return await self._request(
            "response_plan_explanation", request, ExplanationOutput
        )

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        result = await self._request(
            "alert_generation", request, AlertGenerationOutput
        )
        return result.model_copy(
            update={"alerts": result.alerts[: request.maximum_alerts]}
        )
