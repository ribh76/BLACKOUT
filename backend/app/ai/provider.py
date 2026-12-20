"""The only contract an explanation provider needs to implement."""

from abc import ABC, abstractmethod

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


class AIProvider(ABC):
    """Async provider boundary for validated facts."""

    provider_name = "unknown"

    @abstractmethod
    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput: ...

    @abstractmethod
    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput: ...

    @abstractmethod
    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput: ...

    @abstractmethod
    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput: ...

    @abstractmethod
    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput: ...
