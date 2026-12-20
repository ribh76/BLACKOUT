"""Contracts for one complete controlled analyst investigation."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ai.tool_schemas import (
    CompareScenariosResult,
    GetCityStatusResult,
    GetRiskRankingResult,
    InspectNodeResult,
    OptimizeResourcesResult,
    SimulateInterventionResult,
    ToolName,
    TraceDependenciesResult,
)
from app.models.optimization import ObjectiveWeights

AnalystToolResult = Annotated[
    GetCityStatusResult
    | GetRiskRankingResult
    | InspectNodeResult
    | TraceDependenciesResult
    | OptimizeResourcesResult
    | SimulateInterventionResult
    | CompareScenariosResult,
    Field(discriminator="tool_name"),
]

InvestigationStep = Literal[
    "inspect_city",
    "identify_risk",
    "inspect_priority_node",
    "trace_dependencies",
    "optimize_resources",
    "test_intervention",
    "compare_outcomes",
]


class AnalystModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class InvestigationRequest(AnalystModel):
    run_id: str | None = Field(
        default=None, min_length=1, max_length=200, pattern=r"\S"
    )
    risk_limit: int = Field(default=200, ge=1, le=200)
    planning_horizon_minutes: int = Field(default=120, ge=30, le=120, multiple_of=30)
    objective_weights: ObjectiveWeights = Field(default_factory=ObjectiveWeights)
    high_risk_threshold: float = Field(default=50.0, ge=0, le=100, allow_inf_nan=False)
    method: Literal["auto", "heuristic", "ortools"] = "auto"


class ToolActivity(AnalystModel):
    sequence: int = Field(ge=1)
    step: InvestigationStep
    tool_name: ToolName
    result: AnalystToolResult

    @model_validator(mode="after")
    def tool_matches_result(self) -> "ToolActivity":
        if self.tool_name != self.result.tool_name:
            raise ValueError("activity tool_name must match its result")
        return self


class ToolCitation(AnalystModel):
    tool_name: ToolName
    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")
    source_timestamp: datetime = Field(strict=False)
    fact_path: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def require_timezone(self) -> "ToolCitation":
        if (
            self.source_timestamp.tzinfo is None
            or self.source_timestamp.utcoffset() is None
        ):
            raise ValueError("citation source_timestamp must include a timezone")
        return self


class RecommendationStatement(AnalystModel):
    category: Literal[
        "observed_fact", "calculated_metric", "assumption", "recommendation"
    ]
    text: str = Field(min_length=1, max_length=1200)
    citations: list[ToolCitation] = Field(min_length=1, max_length=10)


class ResponseRecommendation(AnalystModel):
    decision: Literal["recommend_plan", "do_not_recommend_plan", "no_viable_plan"]
    headline: str = Field(min_length=1, max_length=240)
    intervention_ids: list[str]
    statements: list[RecommendationStatement] = Field(min_length=1, max_length=20)
    uncertainty: str = Field(min_length=1, max_length=1200)


class InvestigationResult(AnalystModel):
    schema_version: Literal[1] = 1
    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")
    source_timestamp: datetime = Field(strict=False)
    status: Literal["completed", "no_viable_plan"]
    focus_node_id: str
    activities: list[ToolActivity] = Field(min_length=5, max_length=7)
    recommendation: ResponseRecommendation

    @model_validator(mode="after")
    def validate_investigation(self) -> "InvestigationResult":
        if (
            self.source_timestamp.tzinfo is None
            or self.source_timestamp.utcoffset() is None
        ):
            raise ValueError("source_timestamp must include a timezone")
        if [activity.sequence for activity in self.activities] != list(
            range(1, len(self.activities) + 1)
        ):
            raise ValueError("activity sequence must be contiguous")
        expected_steps: list[InvestigationStep] = [
            "inspect_city",
            "identify_risk",
            "inspect_priority_node",
            "trace_dependencies",
            "optimize_resources",
        ]
        if self.status == "completed":
            expected_steps.extend(["test_intervention", "compare_outcomes"])
        if [activity.step for activity in self.activities] != expected_steps:
            raise ValueError("activities do not match the investigation flow")
        for activity in self.activities:
            if (
                activity.result.run_id != self.run_id
                or activity.result.source_timestamp != self.source_timestamp
            ):
                raise ValueError("all tool results must use the investigation snapshot")
        for statement in self.recommendation.statements:
            for citation in statement.citations:
                if (
                    citation.run_id != self.run_id
                    or citation.source_timestamp != self.source_timestamp
                    or citation.tool_name
                    not in {activity.tool_name for activity in self.activities}
                ):
                    raise ValueError("recommendation citation is outside this run")
        return self
