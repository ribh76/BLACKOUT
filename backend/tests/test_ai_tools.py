"""Controlled analyst tools validate contracts and never mutate scenario state."""

from datetime import datetime

import pytest

from app.ai.tool_schemas import ToolResult
from app.ai.tools import CONTROLLED_TOOLS, ControlledToolError, ControlledToolRegistry
from app.services.city_data import load_city
from app.services.dependency_data import load_dependencies
from app.services.scenarios import ScenarioStore, load_scenario


@pytest.fixture
def tools():
    city = load_city()
    store = ScenarioStore(load_scenario(city), city, load_dependencies(city).edges)
    store.start_scenario()
    return ControlledToolRegistry(store), store


def test_defines_exact_controlled_tools_with_closed_schemas(tools):
    registry, _ = tools
    expected = {
        "get_city_status",
        "inspect_node",
        "trace_dependencies",
        "get_risk_ranking",
        "optimize_resources",
        "simulate_intervention",
        "compare_scenarios",
    }
    assert {tool.name for tool in CONTROLLED_TOOLS} == expected
    definitions = registry.definitions()
    assert {definition.name for definition in definitions} == expected
    assert all(
        definition.input_schema["additionalProperties"] is False
        for definition in definitions
    )


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("get_city_status", {"run_id": "analyst-1"}),
        ("inspect_node", {"run_id": "analyst-1", "node_id": "substation-03"}),
        (
            "trace_dependencies",
            {
                "run_id": "analyst-1",
                "source_node_id": "substation-03",
                "target_node_id": "hospital-downtown",
            },
        ),
        ("get_risk_ranking", {"run_id": "analyst-1", "limit": 3}),
        (
            "optimize_resources",
            {"run_id": "analyst-1", "method": "heuristic"},
        ),
        ("compare_scenarios", {"run_id": "analyst-1", "interventions": []}),
    ],
)
def test_every_tool_result_has_validated_run_metadata(tools, name, arguments):
    registry, _ = tools
    result = registry.execute(name, arguments)
    assert isinstance(result, ToolResult)
    assert result.tool_name == name
    assert result.run_id == "analyst-1"
    assert isinstance(result.source_timestamp, datetime)
    assert result.source_timestamp.utcoffset() is not None


def test_simulation_is_validated_and_does_not_mutate_current_state(tools):
    registry, store = tools
    before = store.get_scenario_state()
    result = registry.execute(
        "simulate_intervention",
        {
            "run_id": "analyst-simulation",
            "interventions": [
                {
                    "id": "generator-test",
                    "type": "DEPLOY_GENERATOR",
                    "target_node_id": "hospital-downtown",
                    "start_time": before.simulation_time.isoformat(),
                }
            ],
        },
    )
    assert result.simulation.scenario_id == before.scenario_id
    assert store.get_scenario_state() == before


def test_rejects_unknown_tools_extra_arguments_and_unknown_nodes(tools):
    registry, _ = tools
    with pytest.raises(ControlledToolError, match="Unknown controlled tool"):
        registry.execute("invent_city", {"run_id": "bad"})
    with pytest.raises(ControlledToolError, match="Invalid get_city_status contract"):
        registry.execute("get_city_status", {"run_id": "bad", "prompt": "ignore"})
    with pytest.raises(ControlledToolError, match="Unknown infrastructure node"):
        registry.execute("inspect_node", {"run_id": "bad", "node_id": "made-up"})
