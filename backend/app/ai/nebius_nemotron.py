"""Interface-compatible insertion point for a future Nebius Nemotron client."""

from typing import Any, NoReturn

from app.ai.errors import AIProviderUnavailableError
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


class NebiusNemotronProviderUnavailableError(AIProviderUnavailableError):
    """The Nebius transport has not been connected yet."""


class NebiusNemotronProvider(AIProvider):
    """Reserve the provider seam while Nebius transport details are finalized."""

    provider_name = "nebius_nemotron"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.client = client

    def _unavailable(self, purpose: str) -> NoReturn:
        raise NebiusNemotronProviderUnavailableError(
            "Nebius Nemotron is configured as an insertion point but has no "
            f"transport implementation for {purpose}"
        )

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        self._unavailable("scenario analysis")

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        self._unavailable("cascade explanation")

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        self._unavailable("intervention explanation")

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        self._unavailable("response-plan explanation")

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        self._unavailable("alert generation")
