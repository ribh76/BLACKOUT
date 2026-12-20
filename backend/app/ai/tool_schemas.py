"""Validated contracts for the simulator-backed AI analyst tools."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.counterfactual import ComparisonSummary
from app.models.dependency import DependencyPath, DownstreamImpact
from app.models.infrastructure import InfrastructureNode
from app.models.intervention import ManualInterventionRequest
from app.models.optimization import ObjectiveWeights, OptimizationPlan
from app.models.risk import NodeRisk, RiskRanking
from app.models.scenario import ResourceInventory
from app.models.simulation import SimulationResult
from app.schemas.infrastructure import InfrastructureDependenciesResponse

ToolName = Literal[
    "get_city_status",
    "inspect_node",
    "trace_dependencies",
    "get_risk_ranking",
    "optimize_resources",
    "simulate_intervention",
    "compare_scenarios",
]


class ToolModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ToolRequest(ToolModel):
    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")


class ToolResult(ToolModel):
    """Metadata shared by every controlled tool result."""

    schema_version: Literal[1] = 1
    tool_name: ToolName
    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")
    source_timestamp: datetime = Field(strict=False)

    @model_validator(mode="after")
    def require_source_timezone(self) -> "ToolResult":
        if (
            self.source_timestamp.tzinfo is None
            or self.source_timestamp.utcoffset() is None
        ):
            raise ValueError("source_timestamp must include a timezone")
        return self


class ToolDefinition(ToolModel):
    name: ToolName
    description: str = Field(min_length=1)
    input_schema: dict[str, object]
    output_schema: dict[str, object]


class GetCityStatusRequest(ToolRequest):
    pass


class CityStatus(ToolModel):
    scenario_id: str
    city: str
    temperature_f: float = Field(allow_inf_nan=False)
    grid_load: float = Field(ge=0, le=1, allow_inf_nan=False)
    node_count: int = Field(ge=0)
    status_counts: dict[str, int]
    affected_population: int = Field(ge=0)
    resource_inventory: ResourceInventory


class GetCityStatusResult(ToolResult):
    tool_name: Literal["get_city_status"] = "get_city_status"
    status: CityStatus


class InspectNodeRequest(ToolRequest):
    node_id: str = Field(min_length=1, max_length=100, pattern=r"\S")


class InspectNodeResult(ToolResult):
    tool_name: Literal["inspect_node"] = "inspect_node"
    node: InfrastructureNode
    dependencies: InfrastructureDependenciesResponse
    downstream_impact: DownstreamImpact
    risk: NodeRisk


class TraceDependenciesRequest(ToolRequest):
    source_node_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    target_node_id: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=r"\S"
    )


class TraceDependenciesResult(ToolResult):
    tool_name: Literal["trace_dependencies"] = "trace_dependencies"
    source_node_id: str
    target_node_id: str | None
    dependencies: InfrastructureDependenciesResponse
    downstream_impact: DownstreamImpact
    path: DependencyPath | None


class GetRiskRankingRequest(ToolRequest):
    limit: int = Field(default=20, ge=1, le=200)


class GetRiskRankingResult(ToolResult):
    tool_name: Literal["get_risk_ranking"] = "get_risk_ranking"
    ranking: RiskRanking


class OptimizeResourcesRequest(ToolRequest):
    planning_horizon_minutes: int = Field(default=120, ge=30, le=120, multiple_of=30)
    objective_weights: ObjectiveWeights = Field(default_factory=ObjectiveWeights)
    high_risk_threshold: float = Field(default=50.0, ge=0, le=100, allow_inf_nan=False)
    method: Literal["auto", "heuristic", "ortools"] = "auto"


class OptimizeResourcesResult(ToolResult):
    tool_name: Literal["optimize_resources"] = "optimize_resources"
    plan: OptimizationPlan


class SimulateInterventionRequest(ToolRequest):
    interventions: list[ManualInterventionRequest] = Field(min_length=1, max_length=30)


class SimulateInterventionResult(ToolResult):
    tool_name: Literal["simulate_intervention"] = "simulate_intervention"
    simulation: SimulationResult


class CompareScenariosRequest(ToolRequest):
    interventions: list[ManualInterventionRequest] = Field(max_length=30)


class CompareScenariosResult(ToolResult):
    tool_name: Literal["compare_scenarios"] = "compare_scenarios"
    comparison: ComparisonSummary
