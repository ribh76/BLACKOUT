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
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class InvestigationRequest(AnalystModel):
    question: str | None = Field(default=None, min_length=1, max_length=500)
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
    evidence_ids: tuple[str, ...] = Field(min_length=1, max_length=10, strict=False)
    citations: list[ToolCitation] = Field(min_length=1, max_length=10)


class ModelEvidenceFact(AnalystModel):
    """One immutable, compact fact allowed across the model intake boundary."""

    fact_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    category: Literal["observed_fact", "calculated_metric", "assumption"]
    statement: str = Field(min_length=1, max_length=1200)
    citation: ToolCitation


class AnalystModelInput(AnalystModel):
    """Read-only evidence projection; never accepts mutable simulator objects."""

    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")
    source_timestamp: datetime = Field(strict=False)
    allowed_intervention_ids: tuple[str, ...] = Field(strict=False)
    evidence: tuple[ModelEvidenceFact, ...] = Field(
        min_length=1, max_length=30, strict=False
    )

    @model_validator(mode="after")
    def validate_evidence(self) -> "AnalystModelInput":
        if (
            self.source_timestamp.tzinfo is None
            or self.source_timestamp.utcoffset() is None
        ):
            raise ValueError("source_timestamp must include a timezone")
        fact_ids = [fact.fact_id for fact in self.evidence]
        if len(fact_ids) != len(set(fact_ids)):
            raise ValueError("model evidence fact IDs must be unique")
        if len(self.allowed_intervention_ids) != len(
            set(self.allowed_intervention_ids)
        ):
            raise ValueError("allowed intervention IDs must be unique")
        for fact in self.evidence:
            if (
                fact.citation.run_id != self.run_id
                or fact.citation.source_timestamp != self.source_timestamp
            ):
                raise ValueError("model evidence must come from the intake run")
        return self


class ResponseRecommendation(AnalystModel):
    decision: Literal["recommend_plan", "do_not_recommend_plan", "no_viable_plan"]
    headline: str = Field(min_length=1, max_length=240)
    intervention_ids: list[str]
    statements: list[RecommendationStatement] = Field(min_length=1, max_length=20)
    uncertainty: str = Field(min_length=1, max_length=1200)

    @model_validator(mode="after")
    def require_distinct_sections(self) -> "ResponseRecommendation":
        required = {
            "observed_fact",
            "calculated_metric",
            "assumption",
            "recommendation",
        }
        if {statement.category for statement in self.statements} != required:
            raise ValueError(
                "recommendation must distinguish observed facts, calculated "
                "metrics, assumptions, and recommendations"
            )
        if len(self.intervention_ids) != len(set(self.intervention_ids)):
            raise ValueError("recommended intervention IDs must be unique")
        return self


def validate_model_output(
    model_input: AnalystModelInput,
    payload: ResponseRecommendation | dict[str, object],
) -> ResponseRecommendation:
    """Validate model output only against evidence and actions it was given."""

    output = (
        payload
        if isinstance(payload, ResponseRecommendation)
        else ResponseRecommendation.model_validate(payload)
    )
    allowed_actions = set(model_input.allowed_intervention_ids)
    if any(action_id not in allowed_actions for action_id in output.intervention_ids):
        raise ValueError("model recommended an intervention outside its intake")
    if set(output.intervention_ids) != allowed_actions:
        raise ValueError("model output must preserve the tested intervention set")
    evidence = {fact.fact_id: fact for fact in model_input.evidence}
    for statement in output.statements:
        if any(fact_id not in evidence for fact_id in statement.evidence_ids):
            raise ValueError("model cited evidence outside its intake")
        if statement.category != "recommendation" and any(
            evidence[fact_id].category != statement.category
            for fact_id in statement.evidence_ids
        ):
            raise ValueError("model statement category does not match its evidence")
        expected_citations = {
            evidence[fact_id].citation.model_dump_json()
            for fact_id in statement.evidence_ids
        }
        supplied_citations = {
            citation.model_dump_json() for citation in statement.citations
        }
        if supplied_citations != expected_citations:
            raise ValueError("model citations do not match cited intake evidence")
    return output


class InvestigationResult(AnalystModel):
    schema_version: Literal[1] = 1
    run_id: str = Field(min_length=1, max_length=200, pattern=r"\S")
    source_timestamp: datetime = Field(strict=False)
    status: Literal["completed", "no_viable_plan"]
    question: str | None = Field(default=None, min_length=1, max_length=500)
    question_intent: Literal[
        "response_recommendation", "risk_explanation", "alternative_intervention"
    ] = "response_recommendation"
    focus_node_id: str
    activities: list[ToolActivity] = Field(min_length=5, max_length=7)
    model_input: AnalystModelInput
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
        if (
            self.model_input.run_id != self.run_id
            or self.model_input.source_timestamp != self.source_timestamp
        ):
            raise ValueError("model intake must use the investigation snapshot")
        activity_tools = {activity.tool_name for activity in self.activities}
        if any(
            fact.citation.tool_name not in activity_tools
            for fact in self.model_input.evidence
        ):
            raise ValueError("model intake cites a tool outside this run")
        validate_model_output(self.model_input, self.recommendation)
        for statement in self.recommendation.statements:
            for citation in statement.citations:
                if (
                    citation.run_id != self.run_id
                    or citation.source_timestamp != self.source_timestamp
                    or citation.tool_name not in activity_tools
                ):
                    raise ValueError("recommendation citation is outside this run")
        return self


class BoundedRefusal(AnalystModel):
    """A fact-free response for questions outside the controlled analyst scope."""

    schema_version: Literal[1] = 1
    status: Literal["refused"] = "refused"
    question: str = Field(min_length=1, max_length=500)
    reason_code: Literal[
        "unsupported_topic", "unknown_infrastructure", "mutation_request"
    ]
    message: str = Field(min_length=1, max_length=800)
    supported_topics: tuple[str, ...] = Field(min_length=1, strict=False)
    activities: tuple[()] = ()


AnalystResponse = InvestigationResult | BoundedRefusal
