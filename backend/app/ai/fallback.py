"""Deterministic, provider-neutral responses for recoverable AI failures."""

from typing import NoReturn

from app.ai.config import AIFallbackConfig
from app.ai.errors import AIProviderUnavailableError
from app.ai.provider import AIProvider
from app.ai.schemas import (
    Alert,
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    EvidenceFact,
    ExplanationOutput,
    InterventionExplanationInput,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
)
from app.models.infrastructure import NodeStatus


class DeterministicFallbackProvider(AIProvider):
    provider_name = "deterministic_fallback"

    def __init__(self, configuration: AIFallbackConfig) -> None:
        self.configuration = configuration

    def _explanation(self, text: str, node_ids: list[str]) -> ExplanationOutput:
        return ExplanationOutput(
            explanation=text,
            evidence=[
                EvidenceFact(
                    node_ids=node_ids,
                    statement=self.configuration.evidence_statement,
                )
            ],
            uncertainty=self.configuration.uncertainty,
        )

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        impaired = sum(
            node.status is not NodeStatus.OPERATIONAL for node in request.state.nodes
        )
        return ScenarioAnalysisOutput(
            summary=self.configuration.analysis_summary.format(
                node_count=len(request.state.nodes),
                impaired_count=impaired,
                risk_count=len(request.state.risks),
            ),
            findings=[],
            uncertainty=self.configuration.uncertainty,
        )

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        node_ids = [request.source_node_id]
        node_ids.extend(step.dependent_id for step in request.steps)
        return self._explanation(
            self.configuration.cascade_explanation.format(
                source_node_id=request.source_node_id,
                step_count=len(request.steps),
            ),
            list(dict.fromkeys(node_ids)),
        )

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        node_ids = [request.intervention.target_node_id]
        node_ids.extend(effect.node_id for effect in request.effects)
        return self._explanation(
            self.configuration.intervention_explanation.format(
                intervention_id=request.intervention.id,
                target_node_id=request.intervention.target_node_id,
                effect_count=len(request.effects),
            ),
            list(dict.fromkeys(node_ids)),
        )

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        return self._explanation(
            self.configuration.response_plan_explanation.format(
                action_count=len(request.selected_actions),
                horizon_minutes=request.horizon_minutes,
            ),
            list(
                dict.fromkeys(
                    action.target_node_id for action in request.selected_actions
                )
            ),
        )

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        severity = {
            NodeStatus.FAILED: "critical",
            NodeStatus.CRITICAL: "critical",
            NodeStatus.DEGRADED: "warning",
        }
        ranked = sorted(
            (
                node
                for node in request.state.nodes
                if node.status is not NodeStatus.OPERATIONAL
            ),
            key=lambda node: (
                0 if node.status is NodeStatus.FAILED else 1,
                node.id,
            ),
        )
        return AlertGenerationOutput(
            alerts=[
                Alert(
                    severity=severity[node.status],
                    headline=self.configuration.alert_headline.format(
                        node_name=node.name,
                        status=node.status.value.lower(),
                    ),
                    message=self.configuration.alert_message.format(
                        node_name=node.name,
                        node_id=node.id,
                        status=node.status.value.lower(),
                    ),
                    node_ids=[node.id],
                )
                for node in ranked[: request.maximum_alerts]
            ]
        )


class UnavailableAIProvider(AIProvider):
    """Represent a selected provider that cannot be constructed or reached."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def _unavailable(self) -> NoReturn:
        raise AIProviderUnavailableError("Configured AI provider is unavailable")

    async def analyze_scenario(
        self, request: ScenarioAnalysisInput
    ) -> ScenarioAnalysisOutput:
        self._unavailable()

    async def explain_cascade(
        self, request: CascadeExplanationInput
    ) -> ExplanationOutput:
        self._unavailable()

    async def explain_intervention(
        self, request: InterventionExplanationInput
    ) -> ExplanationOutput:
        self._unavailable()

    async def explain_response_plan(
        self, request: ResponsePlanExplanationInput
    ) -> ExplanationOutput:
        self._unavailable()

    async def generate_alerts(
        self, request: AlertGenerationInput
    ) -> AlertGenerationOutput:
        self._unavailable()
