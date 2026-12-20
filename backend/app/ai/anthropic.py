"""Anthropic implementation of Blackout's provider-neutral AI contract."""

import json
from typing import Any, TypeVar

from anthropic import AsyncAnthropic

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

SYSTEM_PROMPT = """You are Blackout's infrastructure response analyst.
Use only facts in the supplied JSON. Never invent assets, events, metrics, causes,
or outcomes. Distinguish observed facts from interpretation. Keep evidence tied to
the supplied node IDs and state uncertainty explicitly. Return the requested
structured output and no additional text."""

TASKS = {
    "scenario_analysis": (
        "Analyze current infrastructure conditions, highest risks, and likely "
        "operational consequences."
    ),
    "cascade_explanation": (
        "Explain the supplied dependency cascade in causal order."
    ),
    "intervention_explanation": (
        "Explain the supplied intervention, its measured effects, and limitations."
    ),
    "response_plan_explanation": (
        "Explain why the supplied response plan helps, including tradeoffs and "
        "remaining risk."
    ),
    "alert_generation": (
        "Generate concise operational alerts from the supplied current state."
    ),
}


class AnthropicProviderResponseError(RuntimeError):
    """Anthropic returned no validated structured response."""


class AnthropicProvider(AIProvider):
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        max_tokens: int,
        timeout_seconds: float,
        max_retries: int,
        client: Any | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Anthropic API key cannot be blank")
        if not model.strip():
            raise ValueError("Anthropic model cannot be blank")
        if max_tokens <= 0 or timeout_seconds <= 0 or max_retries < 0:
            raise ValueError("Anthropic runtime limits are invalid")
        self.model = model
        self.max_tokens = max_tokens
        self.client = client or AsyncAnthropic(
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=max_retries,
        )

    async def _request(
        self,
        purpose: str,
        request: AIModel,
        output_type: type[OutputT],
    ) -> OutputT:
        payload = json.dumps(
            {
                "purpose": purpose,
                "task": TASKS[purpose],
                "input": request.model_dump(mode="json"),
            },
            separators=(",", ":"),
            sort_keys=True,
        )
        response = await self.client.messages.parse(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": payload}],
            output_format=output_type,
        )
        parsed = response.parsed_output
        if parsed is None:
            raise AnthropicProviderResponseError(
                f"Anthropic returned no structured output for {purpose}"
            )
        return output_type.model_validate(parsed)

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
