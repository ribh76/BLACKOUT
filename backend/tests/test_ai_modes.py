"""Credential-free AI modes preserve the provider and core application contracts."""

import asyncio
from dataclasses import replace

from fastapi.testclient import TestClient

import app.main as main_module
from app.ai.compact import compact_state
from app.ai.factory import create_ai_provider
from app.ai.fake import FakeAIProvider
from app.ai.resilience import ResilientAIProvider
from app.ai.schemas import (
    AlertGenerationInput,
    CascadeExplanationInput,
    InterventionExplanationInput,
    InterventionFact,
    OutcomeFact,
    ResourceCostFact,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
)
from app.core.config import Settings, settings
from app.models.intervention import InterventionType
from app.services.city_data import load_city
from app.services.dependency_data import load_dependencies
from app.services.risk import rank_risk
from app.services.scenarios import ScenarioStore, load_scenario


def compact_facts():
    city = load_city()
    snapshot = ScenarioStore(
        load_scenario(city), city, load_dependencies(city).edges
    ).start_scenario()
    return snapshot, compact_state(snapshot, rank_risk(snapshot))


def test_fake_provider_exercises_every_operation_without_credentials(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "fake")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    configuration = Settings.from_environment()
    provider = create_ai_provider(configuration)
    assert isinstance(provider, ResilientAIProvider)
    assert isinstance(provider.primary, FakeAIProvider)
    snapshot, facts = compact_facts()
    action = InterventionFact(
        id="fake-generator",
        type=InterventionType.DEPLOY_GENERATOR,
        target_node_id="hospital-downtown",
        starts_at=snapshot.simulation_time,
        completion_minutes=30,
        resource_costs=ResourceCostFact(
            mobile_generators=1,
            fuel_gallons=0,
            electrical_crews=0,
            traffic_crews=0,
            emergency_vehicles=0,
            response_personnel=0,
        ),
    )

    async def exercise_provider():
        return [
            await provider.analyze_scenario(
                ScenarioAnalysisInput(run_id="fake-analysis", state=facts)
            ),
            await provider.explain_cascade(
                CascadeExplanationInput(
                    run_id="fake-cascade",
                    state=facts,
                    source_node_id="substation-03",
                    steps=[],
                )
            ),
            await provider.explain_intervention(
                InterventionExplanationInput(
                    run_id="fake-intervention",
                    state=facts,
                    intervention=action,
                    effects=[],
                )
            ),
            await provider.explain_response_plan(
                ResponsePlanExplanationInput(
                    run_id="fake-plan",
                    state=facts,
                    horizon_minutes=120,
                    selected_actions=[action],
                    baseline=OutcomeFact(
                        system_risk=100,
                        affected_population=1000,
                        critical_facilities_at_risk=1,
                    ),
                    projected=OutcomeFact(
                        system_risk=80,
                        affected_population=500,
                        critical_facilities_at_risk=0,
                    ),
                )
            ),
            await provider.generate_alerts(
                AlertGenerationInput(
                    run_id="fake-alerts", state=facts, maximum_alerts=2
                )
            ),
        ]

    outputs = asyncio.run(exercise_provider())
    assert all(output is not None for output in outputs)
    assert [(call.purpose, call.run_id) for call in provider.primary.calls] == [
        ("scenario_analysis", "fake-analysis"),
        ("cascade_explanation", "fake-cascade"),
        ("intervention_explanation", "fake-intervention"),
        ("response_plan_explanation", "fake-plan"),
        ("alert_generation", "fake-alerts"),
    ]


def test_disabled_ai_does_not_block_core_backend(monkeypatch):
    disabled = replace(
        settings,
        ai_provider="disabled",
        anthropic_api_key=None,
        nebius_api_key=None,
        ai_fallback_enabled=False,
    )
    monkeypatch.setattr(main_module, "settings", disabled)
    root = "/api/scenarios/extreme-heat-grid-failure"
    with TestClient(main_module.app) as client:
        assert client.app.state.ai_provider.provider_name == "disabled"
        health = client.get("/api/health")
        infrastructure = client.get("/api/infrastructure")
        started = client.post(f"{root}/start")
        risk = client.get(f"{root}/risk")
        optimization = client.post(
            f"{root}/optimization/plan", json={"method": "heuristic"}
        )
        baseline = client.post(f"{root}/counterfactual/baseline")
        simulation = client.post(f"{root}/simulate")

    assert health.status_code == 200
    assert infrastructure.status_code == 200
    assert started.status_code == 200
    assert risk.status_code == 200
    assert optimization.status_code == 200
    assert baseline.status_code == 200
    assert simulation.status_code == 200
    assert simulation.json()["tick_minutes"] == [30, 60, 90, 120]
    assert set(simulation.json()["risk_rankings"]) == {"0", "30", "60", "90", "120"}
