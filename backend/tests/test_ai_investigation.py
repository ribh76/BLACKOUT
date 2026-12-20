"""The analyst follows the controlled investigation sequence end to end."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.ai.analyst import ResponseAnalyst
from app.ai.analyst_schemas import (
    AnalystModelInput,
    InvestigationRequest,
    ResponseRecommendation,
    validate_model_output,
)
from app.ai.tools import ControlledToolRegistry
from app.main import app
from app.services.city_data import load_city
from app.services.dependency_data import load_dependencies
from app.services.scenarios import ScenarioStore, load_scenario


def analyst_fixture():
    city = load_city()
    store = ScenarioStore(load_scenario(city), city, load_dependencies(city).edges)
    store.start_scenario()
    return ResponseAnalyst(ControlledToolRegistry(store)), store


def test_investigation_runs_ordered_tools_and_preserves_snapshot():
    analyst, store = analyst_fixture()
    before = store.get_scenario_state()

    result = analyst.investigate(
        InvestigationRequest(run_id="investigation-1", method="heuristic")
    )

    assert result.status == "completed"
    assert [activity.tool_name for activity in result.activities] == [
        "get_city_status",
        "get_risk_ranking",
        "inspect_node",
        "trace_dependencies",
        "optimize_resources",
        "simulate_intervention",
        "compare_scenarios",
    ]
    assert result.focus_node_id == result.activities[1].result.ranking.nodes[0].node_id
    assert result.recommendation.intervention_ids
    assert {statement.category for statement in result.recommendation.statements} == {
        "observed_fact",
        "calculated_metric",
        "assumption",
        "recommendation",
    }
    assert store.get_scenario_state() == before


def test_recommendation_cites_only_results_from_same_run_and_snapshot():
    analyst, _ = analyst_fixture()
    result = analyst.investigate(
        InvestigationRequest(run_id="investigation-citations", method="heuristic")
    )
    activity_tools = {activity.tool_name for activity in result.activities}

    for statement in result.recommendation.statements:
        assert statement.citations
        for citation in statement.citations:
            assert citation.run_id == result.run_id
            assert citation.source_timestamp == result.source_timestamp
            assert citation.tool_name in activity_tools
            assert citation.fact_path


def test_model_intake_contains_only_compact_read_only_evidence():
    analyst, _ = analyst_fixture()
    result = analyst.investigate(
        InvestigationRequest(run_id="investigation-intake", method="heuristic")
    )
    payload = result.model_input.model_dump(mode="json")

    assert set(payload) == {
        "run_id",
        "source_timestamp",
        "allowed_intervention_ids",
        "evidence",
    }
    serialized = result.model_input.model_dump_json()
    for prohibited in (
        "city_state",
        "resource_inventory",
        "simulation_result",
        "final_node_states",
    ):
        assert prohibited not in serialized
    with pytest.raises(ValidationError, match="frozen"):
        result.model_input.run_id = "mutated"


def test_model_output_requires_all_categories_and_only_intake_evidence():
    analyst, _ = analyst_fixture()
    result = analyst.investigate(
        InvestigationRequest(run_id="investigation-output", method="heuristic")
    )
    payload = result.recommendation.model_dump(mode="json")

    payload["statements"] = [
        statement
        for statement in payload["statements"]
        if statement["category"] != "assumption"
    ]
    with pytest.raises(ValidationError, match="must distinguish"):
        ResponseRecommendation.model_validate(payload)

    payload = result.recommendation.model_dump(mode="json")
    payload["statements"][0]["evidence_ids"] = ["invented-fact"]
    with pytest.raises(ValueError, match="evidence outside"):
        validate_model_output(result.model_input, payload)

    payload = result.recommendation.model_dump(mode="json")
    payload["intervention_ids"] = ["invented-action"]
    with pytest.raises(ValueError, match="intervention outside"):
        validate_model_output(result.model_input, payload)

    payload = result.recommendation.model_dump(mode="json")
    observed = next(
        statement
        for statement in payload["statements"]
        if statement["category"] == "observed_fact"
    )
    calculated_fact = next(
        fact
        for fact in result.model_input.evidence
        if fact.category == "calculated_metric"
    )
    observed["evidence_ids"] = [calculated_fact.fact_id]
    observed["citations"] = [calculated_fact.citation.model_dump(mode="json")]
    with pytest.raises(ValueError, match="category does not match"):
        validate_model_output(result.model_input, payload)


@pytest.mark.parametrize(
    "prohibited_field",
    ["city_state", "resource_inventory", "simulation_result"],
)
def test_model_contracts_reject_mutable_simulator_objects(prohibited_field):
    analyst, _ = analyst_fixture()
    result = analyst.investigate(
        InvestigationRequest(run_id=f"reject-{prohibited_field}", method="heuristic")
    )
    intake = result.model_input.model_dump(mode="json")
    intake[prohibited_field] = {}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AnalystModelInput.model_validate(intake)

    output = result.recommendation.model_dump(mode="json")
    output[prohibited_field] = {}
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ResponseRecommendation.model_validate(output)


def test_investigation_stops_honestly_when_no_viable_plan_exists():
    analyst, _ = analyst_fixture()
    result = analyst.investigate(
        InvestigationRequest(
            run_id="investigation-no-plan",
            method="heuristic",
            planning_horizon_minutes=30,
        )
    )

    assert result.status == "no_viable_plan"
    assert result.recommendation.decision == "no_viable_plan"
    assert result.recommendation.intervention_ids == []
    assert [activity.tool_name for activity in result.activities] == [
        "get_city_status",
        "get_risk_ranking",
        "inspect_node",
        "trace_dependencies",
        "optimize_resources",
    ]


def test_investigation_endpoint_returns_activity_and_recommendation():
    scenario_id = "extreme-heat-grid-failure"
    with TestClient(app) as client:
        assert client.post(f"/api/scenarios/{scenario_id}/start").status_code == 200
        response = client.post(
            f"/api/scenarios/{scenario_id}/analyst/investigate",
            json={"run_id": "api-investigation", "method": "heuristic"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_id"] == "api-investigation"
    assert payload["status"] == "completed"
    assert len(payload["activities"]) == 7
    assert payload["recommendation"]["intervention_ids"]


def test_investigation_endpoint_rejects_caller_supplied_mutable_state():
    scenario_id = "extreme-heat-grid-failure"
    with TestClient(app) as client:
        response = client.post(
            f"/api/scenarios/{scenario_id}/analyst/investigate",
            json={"run_id": "mutation-attempt", "city_state": {}},
        )

    assert response.status_code == 422
