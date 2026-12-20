"""Credential-free provider for application tests and local development."""

from dataclasses import dataclass

from app.ai.config import AI_FALLBACKS, AIFallbackConfig
from app.ai.fallback import DeterministicFallbackProvider
from app.ai.provider import AIProvider
from app.ai.schemas import (
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    ExplanationOutput,
    InterventionExplanationInput,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
)


@dataclass(frozen=True)
class FakeProviderCall:
    purpose: str
    run_id: str


class FakeAIProvider(AIProvider):
    """Return deterministic contract-valid responses and record metadata only."""

    provider_name = "fake"

    def __init__(self, configuration: AIFallbackConfig = AI_FALLBACKS) -> None:
        self._responses = DeterministicFallbackProvider(configuration)
        self.calls: list[FakeProviderCall] = []

    def _record(self, purpose: str, run_id: str) -> None:
        self.calls.append(FakeProviderCall(purpose=purpose, run_id=run_id))

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        self._record("scenario_analysis", request.run_id)
        return await self._responses.analyze_scenario(request)

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        self._record("cascade_explanation", request.run_id)
        return await self._responses.explain_cascade(request)

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        self._record("intervention_explanation", request.run_id)
        return await self._responses.explain_intervention(request)

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        self._record("response_plan_explanation", request.run_id)
        return await self._responses.explain_response_plan(request)

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        self._record("alert_generation", request.run_id)
        return await self._responses.generate_alerts(request)
