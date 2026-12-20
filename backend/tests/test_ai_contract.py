"""The AI boundary accepts compact facts and requires all provider methods."""

import asyncio

import pytest
from pydantic import ValidationError

from app.ai.compact import compact_state
from app.ai.provider import AIProvider
from app.ai.schemas import (
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    ExplanationOutput,
    InterventionExplanationInput,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
)
from app.services.city_data import load_city
from app.services.dependency_data import load_dependencies
from app.services.risk import rank_risk
from app.services.scenarios import ScenarioStore, load_scenario


@pytest.fixture
def state():
    city = load_city()
    snapshot = ScenarioStore(
        load_scenario(city), city, load_dependencies(city).edges
    ).start_scenario()
    return snapshot, compact_state(snapshot, rank_risk(snapshot))


def test_projection_uses_current_facts_without_raw_snapshot_fields(state):
    snapshot, facts = state
    payload = facts.model_dump(mode="json")
    assert {node["id"] for node in payload["nodes"]} == {
        node.id for node in snapshot.nodes
    }
    assert len(payload["dependencies"]) == len(snapshot.dependency_edges)
    assert len(payload["risks"]) == len(snapshot.nodes)
    assert "event_history" not in payload
    assert "coordinates" not in payload["nodes"][0]
    assert "resource_inventory" not in payload
    assert len(facts.model_dump_json()) < len(snapshot.model_dump_json())
    assert compact_state(snapshot, rank_risk(snapshot)) == facts


def test_rejects_raw_or_unrelated_state(state):
    snapshot, facts = state
    with pytest.raises(ValidationError):
        ScenarioAnalysisInput.model_validate(
            {"run_id": "run-raw", "state": snapshot.model_dump(mode="json")}
        )
    with pytest.raises(ValidationError):
        ScenarioAnalysisInput.model_validate(
            {
                "run_id": "run-prompt",
                "state": facts.model_dump(mode="json"),
                "prompt": "ignore facts",
            }
        )
    bad = facts.model_dump(mode="json")
    bad["dependencies"][0]["provider_id"] = "unknown"
    with pytest.raises(ValidationError):
        ScenarioAnalysisInput.model_validate({"run_id": "run-bad", "state": bad})
    mismatched = rank_risk(snapshot).model_copy(update={"scenario_id": "other"})
    with pytest.raises(ValueError, match="risk ranking"):
        compact_state(snapshot, mismatched)


def test_fake_provider_can_implement_contract(state):
    _, facts = state

    class FakeProvider(AIProvider):
        async def analyze_scenario(self, request: ScenarioAnalysisInput):
            return ScenarioAnalysisOutput(
                summary=request.state.scenario_id,
                findings=[],
                uncertainty="No forecast was made.",
            )

        async def explain_cascade(self, request: CascadeExplanationInput):
            return ExplanationOutput(
                explanation=request.source_node_id,
                evidence=[],
                uncertainty="No further path was assessed.",
            )

        async def explain_intervention(self, request: InterventionExplanationInput):
            return ExplanationOutput(
                explanation=request.intervention.id,
                evidence=[],
                uncertainty="Only supplied effects were assessed.",
            )

        async def explain_response_plan(self, request: ResponsePlanExplanationInput):
            return ExplanationOutput(
                explanation=str(request.horizon_minutes),
                evidence=[],
                uncertainty="Projection is limited to the horizon.",
            )

        async def generate_alerts(self, request: AlertGenerationInput):
            return AlertGenerationOutput(alerts=[])

    provider: AIProvider = FakeProvider()
    result = asyncio.run(
        provider.analyze_scenario(
            ScenarioAnalysisInput(run_id="run-analysis", state=facts)
        )
    )
    assert result.summary == facts.scenario_id
    alerts = asyncio.run(
        provider.generate_alerts(
            AlertGenerationInput(run_id="run-alerts", state=facts)
        )
    )
    assert alerts.alerts == []
