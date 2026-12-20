"""Small, versioned facts and bounded responses at the AI provider boundary.

No model here accepts a raw CityState, optimization record, database object,
or caller-authored prompt. Producers select the facts relevant to each request.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.dependency import DependencyType
from app.models.infrastructure import InfrastructureType, NodeStatus
from app.models.intervention import InterventionType


class AIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AIRequest(AIModel):
    """Request metadata kept outside provider prompt content."""

    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")


class NodeFact(AIModel):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=120)
    type: InfrastructureType
    status: NodeStatus
    population_served: int = Field(ge=0)


class DependencyFact(AIModel):
    provider_id: str = Field(min_length=1, max_length=100)
    dependent_id: str = Field(min_length=1, max_length=100)
    type: DependencyType


class RiskFact(AIModel):
    node_id: str = Field(min_length=1, max_length=100)
    risk_score: float = Field(ge=0, le=100, allow_inf_nan=False)
    time_to_failure_minutes: int | None = Field(default=None, ge=0)
    drivers: list[str] = Field(default_factory=list, max_length=5)


class ResourceCostFact(AIModel):
    mobile_generators: int = Field(ge=0)
    fuel_gallons: int = Field(ge=0)
    electrical_crews: int = Field(ge=0)
    traffic_crews: int = Field(ge=0)
    emergency_vehicles: int = Field(ge=0)
    response_personnel: int = Field(ge=0)


class StateFacts(AIModel):
    schema_version: Literal[1] = 1
    scenario_id: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    temperature_f: float = Field(allow_inf_nan=False)
    grid_load: float = Field(ge=0, le=1, allow_inf_nan=False)
    nodes: list[NodeFact] = Field(max_length=200)
    dependencies: list[DependencyFact] = Field(max_length=500)
    risks: list[RiskFact] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def validate_references(self) -> "StateFacts":
        if self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must include a timezone")
        ids = {node.id for node in self.nodes}
        if len(ids) != len(self.nodes):
            raise ValueError("node IDs must be unique")
        if any(
            edge.provider_id not in ids or edge.dependent_id not in ids
            for edge in self.dependencies
        ):
            raise ValueError("dependency references an unknown node")
        risk_ids = [risk.node_id for risk in self.risks]
        if len(risk_ids) != len(set(risk_ids)) or any(id not in ids for id in risk_ids):
            raise ValueError("risks must refer to unique known nodes")
        return self


class ScenarioAnalysisInput(AIRequest):
    state: StateFacts


class CascadeStep(AIModel):
    provider_id: str = Field(min_length=1, max_length=100)
    dependent_id: str = Field(min_length=1, max_length=100)
    dependency_type: DependencyType
    dependent_status: NodeStatus
    elapsed_minutes: int = Field(ge=0)


class CascadeExplanationInput(AIRequest):
    state: StateFacts
    source_node_id: str = Field(min_length=1, max_length=100)
    steps: list[CascadeStep] = Field(max_length=30)

    @model_validator(mode="after")
    def validate_source(self) -> "CascadeExplanationInput":
        ids = {node.id for node in self.state.nodes}
        if self.source_node_id not in ids or any(
            step.provider_id not in ids or step.dependent_id not in ids
            for step in self.steps
        ):
            raise ValueError("cascade references an unknown node")
        return self


class InterventionFact(AIModel):
    id: str = Field(min_length=1, max_length=100)
    type: InterventionType
    target_node_id: str = Field(min_length=1, max_length=100)
    starts_at: datetime
    completion_minutes: int = Field(ge=0)
    resource_costs: ResourceCostFact


class EffectFact(AIModel):
    node_id: str = Field(min_length=1, max_length=100)
    before: NodeStatus
    after: NodeStatus
    population_exposed_before: int = Field(ge=0)
    population_exposed_after: int = Field(ge=0)


class InterventionExplanationInput(AIRequest):
    state: StateFacts
    intervention: InterventionFact
    effects: list[EffectFact] = Field(max_length=30)

    @model_validator(mode="after")
    def validate_targets(self) -> "InterventionExplanationInput":
        ids = {node.id for node in self.state.nodes}
        if self.intervention.target_node_id not in ids or any(
            effect.node_id not in ids for effect in self.effects
        ):
            raise ValueError("intervention references an unknown node")
        return self


class OutcomeFact(AIModel):
    system_risk: float = Field(ge=0, allow_inf_nan=False)
    affected_population: int = Field(ge=0)
    critical_facilities_at_risk: int = Field(ge=0)


class ResponsePlanExplanationInput(AIRequest):
    state: StateFacts
    horizon_minutes: int = Field(gt=0)
    selected_actions: list[InterventionFact] = Field(max_length=30)
    baseline: OutcomeFact
    projected: OutcomeFact

    @model_validator(mode="after")
    def validate_actions(self) -> "ResponsePlanExplanationInput":
        ids = {node.id for node in self.state.nodes}
        if any(action.target_node_id not in ids for action in self.selected_actions):
            raise ValueError("plan references an unknown node")
        return self


class AlertGenerationInput(AIRequest):
    state: StateFacts
    maximum_alerts: int = Field(default=5, ge=1, le=20)


class EvidenceFact(AIModel):
    node_ids: list[str] = Field(default_factory=list, max_length=20)
    statement: str = Field(min_length=1, max_length=300)


class Finding(AIModel):
    headline: str = Field(min_length=1, max_length=160)
    explanation: str = Field(min_length=1, max_length=1200)
    evidence: list[EvidenceFact] = Field(min_length=1, max_length=10)


class ScenarioAnalysisOutput(AIModel):
    summary: str = Field(min_length=1, max_length=1600)
    findings: list[Finding] = Field(max_length=20)
    uncertainty: str = Field(min_length=1, max_length=600)


class ExplanationOutput(AIModel):
    explanation: str = Field(min_length=1, max_length=2400)
    evidence: list[EvidenceFact] = Field(min_length=1, max_length=20)
    uncertainty: str = Field(min_length=1, max_length=600)


class Alert(AIModel):
    severity: Literal["info", "warning", "critical"]
    headline: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=800)
    node_ids: list[str] = Field(min_length=1, max_length=20)


class AlertGenerationOutput(AIModel):
    alerts: list[Alert] = Field(max_length=20)
