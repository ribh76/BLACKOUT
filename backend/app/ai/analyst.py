"""Deterministic orchestration for the controlled response investigation flow."""

from typing import TypeVar
from uuid import uuid4

from app.ai.analyst_schemas import (
    AnalystModelInput,
    AnalystResponse,
    InvestigationRequest,
    InvestigationResult,
    ModelEvidenceFact,
    RecommendationStatement,
    ResponseRecommendation,
    ToolActivity,
    ToolCitation,
    validate_model_output,
)
from app.ai.question_policy import (
    QuestionAssessment,
    assess_question,
    bounded_refusal,
)
from app.ai.tool_schemas import (
    CompareScenariosResult,
    GetCityStatusResult,
    GetRiskRankingResult,
    InspectNodeResult,
    OptimizeResourcesResult,
    SimulateInterventionResult,
    ToolResult,
    TraceDependenciesResult,
)
from app.ai.tools import ControlledToolRegistry

ResultT = TypeVar("ResultT", bound=ToolResult)


class InvestigationError(ValueError):
    """The controlled investigation cannot produce a valid recommendation."""


class ResponseAnalyst:
    """Run a fixed, auditable investigation without allowing model-led mutation."""

    def __init__(self, tools: ControlledToolRegistry) -> None:
        self._tools = tools

    def _execute(
        self,
        name: str,
        arguments: dict[str, object],
        expected: type[ResultT],
    ) -> ResultT:
        result = self._tools.execute(name, arguments)
        if not isinstance(result, expected):
            raise InvestigationError(
                f"Tool {name!r} returned {type(result).__name__}; "
                f"expected {expected.__name__}"
            )
        return result

    @staticmethod
    def _citation(result: ToolResult, fact_path: str) -> ToolCitation:
        return ToolCitation(
            tool_name=result.tool_name,
            run_id=result.run_id,
            source_timestamp=result.source_timestamp,
            fact_path=fact_path,
        )

    @classmethod
    def _fact(
        cls,
        fact_id: str,
        category: str,
        statement: str,
        result: ToolResult,
        fact_path: str,
    ) -> ModelEvidenceFact:
        return ModelEvidenceFact(
            fact_id=fact_id,
            category=category,
            statement=statement,
            citation=cls._citation(result, fact_path),
        )

    @staticmethod
    def _statement(
        category: str, text: str, *facts: ModelEvidenceFact
    ) -> RecommendationStatement:
        return RecommendationStatement(
            category=category,
            text=text,
            evidence_ids=tuple(fact.fact_id for fact in facts),
            citations=[fact.citation for fact in facts],
        )

    @staticmethod
    def _activity(
        activities: list[ToolActivity], step: str, result: ToolResult
    ) -> None:
        activities.append(
            ToolActivity(
                sequence=len(activities) + 1,
                step=step,
                tool_name=result.tool_name,
                result=result,
            )
        )

    @staticmethod
    def _manual_interventions(plan: OptimizeResourcesResult) -> list[dict[str, str]]:
        return [
            {
                "id": item.intervention.id,
                "type": item.intervention.type.value,
                "target_node_id": item.intervention.target_node_id,
                "start_time": item.intervention.start_time.isoformat(),
            }
            for item in plan.plan.selected_candidates
        ]

    def answer(self, options: InvestigationRequest) -> AnalystResponse:
        assessment = assess_question(options.question)
        if not assessment.supported:
            return bounded_refusal(
                options.question or "Unsupported question", assessment
            )
        return self.investigate(options, assessment)

    def investigate(
        self,
        options: InvestigationRequest,
        assessment: QuestionAssessment | None = None,
    ) -> InvestigationResult:
        assessment = assessment or QuestionAssessment(
            supported=True, intent="response_recommendation"
        )
        run_id = options.run_id or f"analyst-{uuid4()}"
        activities: list[ToolActivity] = []

        city = self._execute("get_city_status", {"run_id": run_id}, GetCityStatusResult)
        self._activity(activities, "inspect_city", city)

        risk = self._execute(
            "get_risk_ranking",
            {"run_id": run_id, "limit": options.risk_limit},
            GetRiskRankingResult,
        )
        self._activity(activities, "identify_risk", risk)
        if not risk.ranking.nodes:
            raise InvestigationError("Risk ranking did not return any infrastructure")
        focus = (
            next(
                (
                    item
                    for item in risk.ranking.nodes
                    if item.node_id == assessment.target_node_id
                ),
                None,
            )
            if assessment.target_node_id
            else risk.ranking.nodes[0]
        )
        if focus is None:
            raise InvestigationError(
                "The question target was not present in the validated risk ranking"
            )

        inspected = self._execute(
            "inspect_node",
            {"run_id": run_id, "node_id": focus.node_id},
            InspectNodeResult,
        )
        self._activity(activities, "inspect_priority_node", inspected)

        risk_by_node = {item.node_id: item.risk_score for item in risk.ranking.nodes}
        providers = inspected.dependencies.dependencies
        trace_source = (
            sorted(
                providers,
                key=lambda node_id: (-risk_by_node.get(node_id, -1), node_id),
            )[0]
            if providers
            else focus.node_id
        )
        trace_arguments = {"run_id": run_id, "source_node_id": trace_source}
        if trace_source != focus.node_id:
            trace_arguments["target_node_id"] = focus.node_id
        traced = self._execute(
            "trace_dependencies", trace_arguments, TraceDependenciesResult
        )
        self._activity(activities, "trace_dependencies", traced)

        optimized = self._execute(
            "optimize_resources",
            {
                "run_id": run_id,
                "planning_horizon_minutes": options.planning_horizon_minutes,
                "objective_weights": options.objective_weights.model_dump(),
                "high_risk_threshold": options.high_risk_threshold,
                "method": options.method,
            },
            OptimizeResourcesResult,
        )
        self._activity(activities, "optimize_resources", optimized)

        interventions = (
            [
                {
                    "id": f"question:generator:{assessment.target_node_id}",
                    "type": assessment.intervention_type,
                    "target_node_id": assessment.target_node_id,
                    "start_time": city.source_timestamp.isoformat(),
                }
            ]
            if assessment.intent == "alternative_intervention"
            and assessment.target_node_id
            and assessment.intervention_type
            else self._manual_interventions(optimized)
        )
        if not interventions:
            model_input, recommendation = self._no_plan_recommendation(
                risk, optimized, focus.node_id
            )
            return InvestigationResult(
                run_id=run_id,
                source_timestamp=city.source_timestamp,
                status="no_viable_plan",
                question=options.question,
                question_intent=assessment.intent or "response_recommendation",
                focus_node_id=focus.node_id,
                activities=activities,
                model_input=model_input,
                recommendation=recommendation,
            )

        simulated = self._execute(
            "simulate_intervention",
            {"run_id": run_id, "interventions": interventions},
            SimulateInterventionResult,
        )
        self._activity(activities, "test_intervention", simulated)

        compared = self._execute(
            "compare_scenarios",
            {"run_id": run_id, "interventions": interventions},
            CompareScenariosResult,
        )
        self._activity(activities, "compare_outcomes", compared)

        model_input, recommendation = self._recommend(
            risk,
            traced,
            optimized,
            simulated,
            compared,
            focus_node_id=focus.node_id,
            action_ids=[str(action["id"]) for action in interventions],
        )
        return InvestigationResult(
            run_id=run_id,
            source_timestamp=city.source_timestamp,
            status="completed",
            question=options.question,
            question_intent=assessment.intent or "response_recommendation",
            focus_node_id=focus.node_id,
            activities=activities,
            model_input=model_input,
            recommendation=recommendation,
        )

    def _no_plan_recommendation(
        self,
        risk: GetRiskRankingResult,
        optimized: OptimizeResourcesResult,
        focus_node_id: str,
    ) -> tuple[AnalystModelInput, ResponseRecommendation]:
        focus = next(
            item for item in risk.ranking.nodes if item.node_id == focus_node_id
        )
        status_fact = self._fact(
            "priority_node_status",
            "observed_fact",
            f"{focus.node_id} has status {focus.status.value}.",
            risk,
            f"ranking.nodes[node_id={focus.node_id}].status",
        )
        risk_fact = self._fact(
            "priority_risk_score",
            "calculated_metric",
            f"{focus.node_id} has risk score {focus.risk_score:.2f}.",
            risk,
            f"ranking.nodes[node_id={focus.node_id}].risk_score",
        )
        plan_fact = self._fact(
            "selected_interventions",
            "calculated_metric",
            "The optimizer selected no validated interventions.",
            optimized,
            "plan.selected_candidates",
        )
        assumption_fact = self._fact(
            "optimizer_assumptions",
            "assumption",
            "The optimizer result is bounded by its configured assumptions.",
            optimized,
            "plan.assumptions",
        )
        model_input = AnalystModelInput(
            run_id=risk.run_id,
            source_timestamp=risk.source_timestamp,
            allowed_intervention_ids=(),
            evidence=(status_fact, risk_fact, plan_fact, assumption_fact),
        )
        output = ResponseRecommendation(
            decision="no_viable_plan",
            headline="No validated resource plan is available for this snapshot.",
            intervention_ids=[],
            statements=[
                self._statement(
                    "observed_fact",
                    status_fact.statement,
                    status_fact,
                ),
                self._statement(
                    "calculated_metric",
                    f"{focus.node_id} is the highest-ranked risk at "
                    f"{focus.risk_score:.2f}.",
                    risk_fact,
                ),
                self._statement(
                    "recommendation",
                    "Do not claim or apply an optimized response; the allocator "
                    "selected no validated interventions.",
                    plan_fact,
                ),
                self._statement(
                    "assumption",
                    "The no-plan conclusion is limited to the configured planning "
                    "horizon, resource inventory, and optimizer assumptions.",
                    assumption_fact,
                ),
            ],
            uncertainty=(
                "No intervention simulation or outcome comparison was run because "
                "the optimizer selected no viable action."
            ),
        )
        return model_input, validate_model_output(model_input, output)

    def _recommend(
        self,
        risk: GetRiskRankingResult,
        traced: TraceDependenciesResult,
        optimized: OptimizeResourcesResult,
        simulated: SimulateInterventionResult,
        compared: CompareScenariosResult,
        focus_node_id: str,
        action_ids: list[str],
    ) -> tuple[AnalystModelInput, ResponseRecommendation]:
        focus = next(
            item for item in risk.ranking.nodes if item.node_id == focus_node_id
        )
        improvement = compared.comparison.improvement
        harm_reductions = (
            improvement.critical_failures,
            improvement.people_affected,
            improvement.hospital_downtime_minutes,
            improvement.system_risk,
            improvement.remaining_impaired_nodes,
        )
        beneficial = any(value > 0 for value in harm_reductions) and all(
            value >= 0 for value in harm_reductions
        )
        path_text = (
            " -> ".join(traced.path.node_ids)
            if traced.path is not None
            else f"No upstream path was requested for {traced.source_node_id}."
        )
        completed_ids = sorted(
            {
                event.intervention_id
                for event in simulated.simulation.events
                if event.intervention_id is not None
                and event.kind.value == "INTERVENTION_COMPLETED"
            }
        )
        decision = "recommend_plan" if beneficial else "do_not_recommend_plan"
        headline = (
            "Recommend the validated response plan for human approval."
            if beneficial
            else "Do not recommend the tested plan based on current outcomes."
        )
        status_fact = self._fact(
            "priority_node_status",
            "observed_fact",
            f"{focus.node_id} has status {focus.status.value}.",
            risk,
            f"ranking.nodes[node_id={focus.node_id}].status",
        )
        risk_fact = self._fact(
            "priority_risk_score",
            "calculated_metric",
            f"{focus.node_id} has risk score {focus.risk_score:.2f}.",
            risk,
            f"ranking.nodes[node_id={focus.node_id}].risk_score",
        )
        path_fact = self._fact(
            "dependency_path",
            "observed_fact",
            f"The investigated dependency path is {path_text}",
            traced,
            "path.node_ids",
        )
        plan_fact = self._fact(
            "selected_interventions",
            "calculated_metric",
            f"The optimizer selected: {', '.join(action_ids)}.",
            optimized,
            "plan.selected_candidates",
        )
        simulation_fact = self._fact(
            "completed_interventions",
            "calculated_metric",
            "The intervention replay completed: "
            f"{', '.join(completed_ids) if completed_ids else 'none'}.",
            simulated,
            "simulation.events",
        )
        comparison_fact = self._fact(
            "outcome_improvement",
            "calculated_metric",
            "The comparison contains baseline-minus-response outcome changes.",
            compared,
            "comparison.improvement",
        )
        assumption_fact = self._fact(
            "comparison_assumptions",
            "assumption",
            "The comparison holds its documented conditions constant.",
            compared,
            "comparison.assumptions",
        )
        model_input = AnalystModelInput(
            run_id=risk.run_id,
            source_timestamp=risk.source_timestamp,
            allowed_intervention_ids=tuple(action_ids),
            evidence=(
                status_fact,
                risk_fact,
                path_fact,
                plan_fact,
                simulation_fact,
                comparison_fact,
                assumption_fact,
            ),
        )
        output = ResponseRecommendation(
            decision=decision,
            headline=headline,
            intervention_ids=action_ids,
            statements=[
                self._statement(
                    "observed_fact",
                    path_fact.statement,
                    path_fact,
                ),
                self._statement(
                    "calculated_metric",
                    f"{focus.node_id} is the highest-ranked risk at "
                    f"{focus.risk_score:.2f}.",
                    risk_fact,
                ),
                self._statement(
                    "calculated_metric",
                    f"The investigation tested {len(action_ids)} action(s): "
                    f"{', '.join(action_ids)}.",
                    simulation_fact,
                ),
                self._statement(
                    "calculated_metric",
                    "The intervention replay completed actions: "
                    f"{', '.join(completed_ids) if completed_ids else 'none'}.",
                    simulation_fact,
                ),
                self._statement(
                    "calculated_metric",
                    "Compared with no intervention, the tested response changes "
                    f"system risk by {improvement.system_risk:.2f}, affected "
                    f"population by {improvement.people_affected}, and critical "
                    f"failures by {improvement.critical_failures}; positive values "
                    "mean less harm.",
                    comparison_fact,
                ),
                self._statement(
                    "recommendation",
                    headline,
                    comparison_fact,
                    simulation_fact,
                ),
                self._statement(
                    "assumption",
                    "The comparison holds external conditions and the source "
                    "snapshot constant and uses the simulator's documented "
                    "outcome assumptions.",
                    assumption_fact,
                ),
            ],
            uncertainty=(
                "This recommendation is limited to the synthetic city snapshot, "
                "the configured simulation horizon, deterministic intervention "
                "rules, and the optimizer's stated assumptions. It is not evidence "
                "that an intervention was applied in the real world."
            ),
        )
        return model_input, validate_model_output(model_input, output)
