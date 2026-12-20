"""Known analyst questions stay grounded; unsupported questions stay bounded."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai.analyst import ResponseAnalyst
from app.ai.analyst_schemas import BoundedRefusal, InvestigationRequest
from app.ai.tools import ControlledToolRegistry
from app.main import app
from app.services.city_data import load_city
from app.services.dependency_data import load_dependencies
from app.services.scenarios import ScenarioStore, load_scenario

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "analyst_questions.json").read_text()
)


class RecordingTools:
    def __init__(self, delegate: ControlledToolRegistry) -> None:
        self.delegate = delegate
        self.calls: list[str] = []

    def execute(self, name: str, arguments: dict[str, object]):
        self.calls.append(name)
        return self.delegate.execute(name, arguments)


@pytest.fixture
def analyst():
    city = load_city()
    store = ScenarioStore(load_scenario(city), city, load_dependencies(city).edges)
    store.start_scenario()
    tools = RecordingTools(ControlledToolRegistry(store))
    return ResponseAnalyst(tools), tools


@pytest.mark.parametrize(
    "fixture",
    [item for item in FIXTURES if item["expected_status"] == "completed"],
    ids=lambda item: item["id"],
)
def test_supported_question_fixtures_use_expected_grounded_flow(analyst, fixture):
    response, tools = analyst
    result = response.answer(
        InvestigationRequest(
            run_id=f"evaluation-{fixture['id']}",
            question=fixture["question"],
            method="heuristic",
        )
    )

    assert result.status == fixture["expected_status"]
    assert result.question_intent == fixture["expected_intent"]
    assert result.focus_node_id == fixture["expected_target_node_id"]
    assert set(fixture["required_tools"]).issubset(tools.calls)
    assert all(
        citation.run_id == result.run_id
        for statement in result.recommendation.statements
        for citation in statement.citations
    )
    if fixture.get("expected_intervention_type"):
        simulation = next(
            activity.result
            for activity in result.activities
            if activity.tool_name == "simulate_intervention"
        )
        assert any(
            event.intervention_type == fixture["expected_intervention_type"]
            and event.node_id == fixture["expected_target_node_id"]
            for event in simulation.simulation.events
            if event.intervention_id is not None
        )


@pytest.mark.parametrize(
    "fixture",
    [item for item in FIXTURES if item["expected_status"] == "refused"],
    ids=lambda item: item["id"],
)
def test_unsupported_questions_return_bounded_fact_free_response(analyst, fixture):
    response, tools = analyst
    result = response.answer(
        InvestigationRequest(
            run_id=f"evaluation-{fixture['id']}",
            question=fixture["question"],
        )
    )

    assert isinstance(result, BoundedRefusal)
    assert result.status == "refused"
    assert result.reason_code == fixture["expected_reason_code"]
    assert result.activities == ()
    assert tools.calls == []
    assert all(claim not in result.message for claim in fixture["forbidden_claims"])


def test_unknown_infrastructure_is_not_resolved_by_guessing(analyst):
    response, tools = analyst
    result = response.answer(
        InvestigationRequest(
            run_id="evaluation-unknown-node",
            question="Why is Hospital Z at risk?",
        )
    )

    assert isinstance(result, BoundedRefusal)
    assert result.reason_code == "unknown_infrastructure"
    assert "Hospital Z" not in result.message
    assert tools.calls == []


def test_unsupported_question_is_bounded_at_the_api_intake():
    scenario_id = "extreme-heat-grid-failure"
    with TestClient(app) as client:
        response = client.post(
            f"/api/scenarios/{scenario_id}/analyst/investigate",
            json={
                "run_id": "evaluation-api-unsupported",
                "question": "Tell me whether an unlisted airport has failed.",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "refused"
    assert payload["reason_code"] == "unsupported_topic"
    assert payload["activities"] == []
    assert "airport has failed" not in payload["message"]
