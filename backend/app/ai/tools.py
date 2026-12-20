"""Controlled, non-mutating tools available to an AI response analyst."""

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

import networkx as nx
from pydantic import ValidationError

from app.ai.tool_schemas import (
    CityStatus,
    CompareScenariosRequest,
    CompareScenariosResult,
    GetCityStatusRequest,
    GetCityStatusResult,
    GetRiskRankingRequest,
    GetRiskRankingResult,
    InspectNodeRequest,
    InspectNodeResult,
    OptimizeResourcesRequest,
    OptimizeResourcesResult,
    SimulateInterventionRequest,
    SimulateInterventionResult,
    ToolDefinition,
    ToolName,
    ToolRequest,
    ToolResult,
    TraceDependenciesRequest,
    TraceDependenciesResult,
)
from app.models.infrastructure import InfrastructureType, NodeStatus
from app.models.intervention import Intervention, ManualInterventionRequest
from app.models.scenario import CityState, ResourceInventory
from app.models.simulation import SimulationResult
from app.schemas.infrastructure import InfrastructureDependenciesResponse
from app.services.counterfactual_metrics import compare_results
from app.services.dependency_graph import add_dependency
from app.services.dependency_queries import (
    get_dependencies,
    get_dependency_edge,
    get_dependents,
    get_downstream_impact,
    get_downstream_nodes,
    get_upstream_nodes,
    trace_dependency_path,
)
from app.services.interventions import (
    propose_intervention,
    validate_intervention_plan,
)
from app.services.optimization import build_optimization_input
from app.services.optimization_planner import plan_response
from app.services.risk import rank_risk
from app.services.scenarios import ScenarioStore
from app.services.simulation import run_simulation

RequestT = TypeVar("RequestT", bound=ToolRequest)
ResultT = TypeVar("ResultT", bound=ToolResult)


class ControlledToolError(ValueError):
    """A tool name, input, or simulator-backed operation is invalid."""


@dataclass(frozen=True)
class ControlledTool(Generic[RequestT, ResultT]):
    name: ToolName
    description: str
    request_model: type[RequestT]
    result_model: type[ResultT]

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.request_model.model_json_schema(),
            output_schema=self.result_model.model_json_schema(),
        )


CONTROLLED_TOOLS: tuple[ControlledTool[Any, Any], ...] = (
    ControlledTool(
        "get_city_status",
        "Return current scenario conditions, node status totals, exposure, and "
        "resources.",
        GetCityStatusRequest,
        GetCityStatusResult,
    ),
    ControlledTool(
        "inspect_node",
        "Inspect one known infrastructure node with its dependencies, exposure, "
        "and calculated risk.",
        InspectNodeRequest,
        InspectNodeResult,
    ),
    ControlledTool(
        "trace_dependencies",
        "Trace verified upstream and downstream dependencies and optionally a "
        "shortest directed path.",
        TraceDependenciesRequest,
        TraceDependenciesResult,
    ),
    ControlledTool(
        "get_risk_ranking",
        "Return the simulator-derived infrastructure risk ranking.",
        GetRiskRankingRequest,
        GetRiskRankingResult,
    ),
    ControlledTool(
        "optimize_resources",
        "Calculate a bounded response plan from the current snapshot without "
        "applying it.",
        OptimizeResourcesRequest,
        OptimizeResourcesResult,
    ),
    ControlledTool(
        "simulate_intervention",
        "Simulate validated interventions on a copy of the current snapshot "
        "without mutating it.",
        SimulateInterventionRequest,
        SimulateInterventionResult,
    ),
    ControlledTool(
        "compare_scenarios",
        "Compare a no-intervention replay with validated interventions under "
        "identical conditions.",
        CompareScenariosRequest,
        CompareScenariosResult,
    ),
)


class ControlledToolRegistry:
    """Validate both sides of every tool call and delegate only to known tools."""

    def __init__(self, scenario_store: ScenarioStore) -> None:
        self._scenario_store = scenario_store
        self._tools = {tool.name: tool for tool in CONTROLLED_TOOLS}

    def definitions(self) -> list[ToolDefinition]:
        return [tool.definition() for tool in CONTROLLED_TOOLS]

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            raise ControlledToolError(f"Unknown controlled tool: {name!r}")
        try:
            request = tool.request_model.model_validate(arguments)
            handler = getattr(self, f"_{name}")
            raw_result = handler(request)
            # Re-validate serialized output so custom or future handlers cannot
            # accidentally bypass the public result schema.
            return tool.result_model.model_validate(raw_result.model_dump())
        except ValidationError as exc:
            raise ControlledToolError(f"Invalid {name} contract: {exc}") from exc
        except ControlledToolError:
            raise
        except ValueError as exc:
            raise ControlledToolError(f"{name} failed: {exc}") from exc

    def _state(self) -> CityState:
        return self._scenario_store.get_scenario_state()

    @staticmethod
    def _graph(state: CityState) -> nx.DiGraph:
        graph = nx.DiGraph()
        graph.graph["edge_semantics"] = "provider -> dependent"
        graph.add_nodes_from(node.id for node in state.nodes)
        for edge in state.dependency_edges:
            add_dependency(graph, edge)
        return graph

    @staticmethod
    def _dependencies(
        graph: nx.DiGraph, node_id: str
    ) -> InfrastructureDependenciesResponse:
        providers = get_dependencies(graph, node_id)
        dependents = get_dependents(graph, node_id)
        return InfrastructureDependenciesResponse(
            node_id=node_id,
            dependencies=providers,
            dependents=dependents,
            upstream_nodes=get_upstream_nodes(graph, node_id),
            downstream_nodes=get_downstream_nodes(graph, node_id),
            dependency_edges=[
                get_dependency_edge(graph, provider_id, node_id)
                for provider_id in providers
            ],
            dependent_edges=[
                get_dependency_edge(graph, node_id, dependent_id)
                for dependent_id in dependents
            ],
        )

    @staticmethod
    def _require_node(state: CityState, node_id: str):
        node = next((node for node in state.nodes if node.id == node_id), None)
        if node is None:
            raise ControlledToolError(f"Unknown infrastructure node ID: {node_id!r}")
        return node

    @staticmethod
    def _with_risk(result: SimulationResult) -> SimulationResult:
        result.risk_rankings = {
            tick.elapsed_minutes: rank_risk(tick.city_state) for tick in result.states
        }
        return result

    @staticmethod
    def _plan_interventions(
        state: CityState, requests: list[ManualInterventionRequest]
    ) -> list[Intervention]:
        actions = [
            propose_intervention(
                state,
                request.id,
                request.type,
                request.target_node_id,
                request.start_time,
            )
            for request in requests
        ]
        return validate_intervention_plan(state, actions)

    def _get_city_status(self, request: GetCityStatusRequest) -> GetCityStatusResult:
        state = self._state()
        counts = {status.value: 0 for status in NodeStatus}
        for node in state.nodes:
            counts[node.status.value] += 1
        affected_population = sum(
            node.population_served
            for node in state.nodes
            if node.type is InfrastructureType.NEIGHBORHOOD
            and node.status is not NodeStatus.OPERATIONAL
        )
        return GetCityStatusResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            status=CityStatus(
                scenario_id=state.scenario_id,
                city=state.city,
                temperature_f=state.temperature_f,
                grid_load=state.grid_load,
                node_count=len(state.nodes),
                status_counts=counts,
                affected_population=affected_population,
                resource_inventory=state.resource_inventory.model_copy(deep=True),
            ),
        )

    def _inspect_node(self, request: InspectNodeRequest) -> InspectNodeResult:
        state = self._state()
        node = self._require_node(state, request.node_id)
        graph = self._graph(state)
        risk = next(
            item for item in rank_risk(state).nodes if item.node_id == request.node_id
        )
        return InspectNodeResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            node=node.model_copy(deep=True),
            dependencies=self._dependencies(graph, request.node_id),
            downstream_impact=get_downstream_impact(graph, state, request.node_id),
            risk=risk,
        )

    def _trace_dependencies(
        self, request: TraceDependenciesRequest
    ) -> TraceDependenciesResult:
        state = self._state()
        self._require_node(state, request.source_node_id)
        if request.target_node_id is not None:
            self._require_node(state, request.target_node_id)
        graph = self._graph(state)
        return TraceDependenciesResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            source_node_id=request.source_node_id,
            target_node_id=request.target_node_id,
            dependencies=self._dependencies(graph, request.source_node_id),
            downstream_impact=get_downstream_impact(
                graph, state, request.source_node_id
            ),
            path=(
                trace_dependency_path(
                    graph, request.source_node_id, request.target_node_id
                )
                if request.target_node_id is not None
                else None
            ),
        )

    def _get_risk_ranking(self, request: GetRiskRankingRequest) -> GetRiskRankingResult:
        state = self._state()
        ranking = rank_risk(state)
        ranking = ranking.model_copy(
            update={
                "count": min(request.limit, ranking.count),
                "nodes": ranking.nodes[: request.limit],
            }
        )
        return GetRiskRankingResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            ranking=ranking,
        )

    def _optimize_resources(
        self, request: OptimizeResourcesRequest
    ) -> OptimizeResourcesResult:
        state = self._state()
        inputs = build_optimization_input(
            state,
            planning_horizon_minutes=request.planning_horizon_minutes,
            objective_weights=request.objective_weights,
            high_risk_threshold=request.high_risk_threshold,
        )
        plan = plan_response(inputs, method=request.method)
        return OptimizeResourcesResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            plan=plan,
        )

    def _simulate_intervention(
        self, request: SimulateInterventionRequest
    ) -> SimulateInterventionResult:
        state = self._state()
        actions = self._plan_interventions(state, request.interventions)
        result = self._with_risk(run_simulation(state.model_copy(deep=True), actions))
        return SimulateInterventionResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            simulation=result,
        )

    def _compare_scenarios(
        self, request: CompareScenariosRequest
    ) -> CompareScenariosResult:
        state = self._state()
        actions = self._plan_interventions(state, request.interventions)
        baseline = self._with_risk(
            run_simulation(state.model_copy(deep=True), interventions=[])
        )
        response = self._with_risk(
            run_simulation(state.model_copy(deep=True), interventions=actions)
        )
        resources_used = ResourceInventory(
            **{
                resource: sum(
                    getattr(action.resource_costs, resource) for action in actions
                )
                for resource in state.resource_inventory.model_dump()
            }
        )
        return CompareScenariosResult(
            run_id=request.run_id,
            source_timestamp=state.simulation_time,
            comparison=compare_results(baseline, response, resources_used),
        )
