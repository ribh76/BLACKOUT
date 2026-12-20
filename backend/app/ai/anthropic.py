"""Anthropic implementation of Blackout's provider-neutral AI contract."""

import json
from typing import Any, TypeVar

from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
)
from pydantic import ValidationError

from app.ai.config import AIPromptConfig, AIRequestConfig
from app.ai.errors import (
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

OutputT = TypeVar("OutputT", bound=AIModel)


class AnthropicProviderResponseError(AIProviderMalformedOutputError):
    """Anthropic returned no validated structured response."""


class AnthropicProvider(AIProvider):
    provider_name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        request_config: AIRequestConfig,
        prompts: AIPromptConfig,
        client: Any | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Anthropic API key cannot be blank")
        self.request_config = request_config
        self.prompts = prompts
        self.client = client or AsyncAnthropic(
            api_key=api_key,
            timeout=request_config.timeout_seconds,
            max_retries=request_config.max_retries,
        )

    @property
    def model(self) -> str:
        return self.request_config.model

    async def _request(
        self,
        purpose: str,
        request: AIModel,
        output_type: type[OutputT],
    ) -> OutputT:
        payload = json.dumps(
            {
                "purpose": purpose,
                "task": self.prompts.task_for(purpose),
                "input": request.model_dump(mode="json", exclude={"run_id"}),
            },
            separators=(",", ":"),
            sort_keys=True,
        )
        try:
            response = await self.client.messages.parse(
                model=self.request_config.model,
                max_tokens=self.request_config.max_tokens,
                system=self.prompts.system,
                messages=[{"role": "user", "content": payload}],
                output_format=output_type,
            )
        except APITimeoutError as exc:
            raise AIProviderTimeoutError("Anthropic request timed out") from exc
        except (APIConnectionError, APIStatusError) as exc:
            raise AIProviderUnavailableError("Anthropic is unavailable") from exc
        except (json.JSONDecodeError, ValidationError) as exc:
            raise AIProviderMalformedOutputError(
                "Anthropic returned malformed structured output"
            ) from exc
        parsed = response.parsed_output
        if parsed is None:
            raise AnthropicProviderResponseError(
                f"Anthropic returned no structured output for {purpose}"
            )
        try:
            return output_type.model_validate(parsed)
        except ValidationError as exc:
            raise AIProviderMalformedOutputError(
                "Anthropic returned malformed structured output"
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
