"""Apply deterministic fallback behavior to recoverable provider failures."""

from app.ai.errors import AIProviderError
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


class ResilientAIProvider(AIProvider):
    def __init__(self, primary: AIProvider, fallback: AIProvider) -> None:
        self.primary = primary
        self.fallback = fallback

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        try:
            return await self.primary.analyze_scenario(request)
        except AIProviderError:
            return await self.fallback.analyze_scenario(request)

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        try:
            return await self.primary.explain_cascade(request)
        except AIProviderError:
            return await self.fallback.explain_cascade(request)

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        try:
            return await self.primary.explain_intervention(request)
        except AIProviderError:
            return await self.fallback.explain_intervention(request)

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        try:
            return await self.primary.explain_response_plan(request)
        except AIProviderError:
            return await self.fallback.explain_response_plan(request)

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        try:
            return await self.primary.generate_alerts(request)
        except AIProviderError:
            return await self.fallback.generate_alerts(request)
