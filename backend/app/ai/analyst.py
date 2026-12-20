"""Deterministic orchestration for the controlled response investigation flow."""

from typing import TypeVar
from uuid import uuid4

from app.ai.analyst_schemas import (
    InvestigationRequest,
    InvestigationResult,
    RecommendationStatement,
    ResponseRecommendation,
    ToolActivity,
    ToolCitation,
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

    def investigate(self, options: InvestigationRequest) -> InvestigationResult:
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
        focus = risk.ranking.nodes[0]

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

        interventions = self._manual_interventions(optimized)
        if not interventions:
            recommendation = self._no_plan_recommendation(risk, optimized)
            return InvestigationResult(
                run_id=run_id,
                source_timestamp=city.source_timestamp,
                status="no_viable_plan",
                focus_node_id=focus.node_id,
                activities=activities,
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

        recommendation = self._recommend(risk, traced, optimized, simulated, compared)
        return InvestigationResult(
            run_id=run_id,
            source_timestamp=city.source_timestamp,
            status="completed",
            focus_node_id=focus.node_id,
            activities=activities,
            recommendation=recommendation,
        )

    def _no_plan_recommendation(
        self, risk: GetRiskRankingResult, optimized: OptimizeResourcesResult
    ) -> ResponseRecommendation:
        focus = risk.ranking.nodes[0]
        return ResponseRecommendation(
            decision="no_viable_plan",
            headline="No validated resource plan is available for this snapshot.",
            intervention_ids=[],
            statements=[
                RecommendationStatement(
                    category="calculated_metric",
                    text=(
                        f"{focus.node_id} is the highest-ranked risk at "
                        f"{focus.risk_score:.2f}."
                    ),
                    citations=[
                        self._citation(
                            risk,
                            f"ranking.nodes[node_id={focus.node_id}].risk_score",
                        )
                    ],
                ),
                RecommendationStatement(
                    category="recommendation",
                    text=(
                        "Do not claim or apply an optimized response; the allocator "
                        "selected no validated interventions."
                    ),
                    citations=[self._citation(optimized, "plan.selected_candidates")],
                ),
                RecommendationStatement(
                    category="assumption",
                    text=(
                        "The no-plan conclusion is limited to the configured "
                        "planning horizon, resource inventory, and optimizer "
                        "assumptions."
                    ),
                    citations=[self._citation(optimized, "plan.assumptions")],
                ),
            ],
            uncertainty=(
                "No intervention simulation or outcome comparison was run because "
                "the optimizer selected no viable action."
            ),
        )

    def _recommend(
        self,
        risk: GetRiskRankingResult,
        traced: TraceDependenciesResult,
        optimized: OptimizeResourcesResult,
        simulated: SimulateInterventionResult,
        compared: CompareScenariosResult,
    ) -> ResponseRecommendation:
        focus = risk.ranking.nodes[0]
        improvement = compared.comparison.improvement
        selected = [item.intervention for item in optimized.plan.selected_candidates]
        action_ids = [action.id for action in selected]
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
        return ResponseRecommendation(
            decision=decision,
            headline=headline,
            intervention_ids=action_ids,
            statements=[
                RecommendationStatement(
                    category="calculated_metric",
                    text=(
                        f"{focus.node_id} is the highest-ranked risk at "
                        f"{focus.risk_score:.2f}."
                    ),
                    citations=[
                        self._citation(
                            risk,
                            f"ranking.nodes[node_id={focus.node_id}].risk_score",
                        )
                    ],
                ),
                RecommendationStatement(
                    category="observed_fact",
                    text=f"The investigated dependency path is {path_text}",
                    citations=[self._citation(traced, "path.node_ids")],
                ),
                RecommendationStatement(
                    category="calculated_metric",
                    text=(
                        f"The optimizer selected {len(selected)} action(s): "
                        f"{', '.join(action_ids)}."
                    ),
                    citations=[self._citation(optimized, "plan.selected_candidates")],
                ),
                RecommendationStatement(
                    category="calculated_metric",
                    text=(
                        "The intervention replay completed actions: "
                        f"{', '.join(completed_ids) if completed_ids else 'none'}."
                    ),
                    citations=[self._citation(simulated, "simulation.events")],
                ),
                RecommendationStatement(
                    category="calculated_metric",
                    text=(
                        "Compared with no intervention, the tested response changes "
                        f"system risk by {improvement.system_risk:.2f}, affected "
                        f"population by {improvement.people_affected}, and critical "
                        f"failures by {improvement.critical_failures}; positive values "
                        "mean less harm."
                    ),
                    citations=[self._citation(compared, "comparison.improvement")],
                ),
                RecommendationStatement(
                    category="recommendation",
                    text=headline,
                    citations=[
                        self._citation(compared, "comparison.improvement"),
                        self._citation(optimized, "plan.selected_candidates"),
                    ],
                ),
                RecommendationStatement(
                    category="assumption",
                    text=(
                        "The comparison holds external conditions and the source "
                        "snapshot constant and uses the simulator's documented "
                        "outcome assumptions."
                    ),
                    citations=[self._citation(compared, "comparison.assumptions")],
                ),
            ],
            uncertainty=(
                "This recommendation is limited to the synthetic city snapshot, "
                "the configured simulation horizon, deterministic intervention "
                "rules, and the optimizer's stated assumptions. It is not evidence "
                "that an intervention was applied in the real world."
            ),
        )
