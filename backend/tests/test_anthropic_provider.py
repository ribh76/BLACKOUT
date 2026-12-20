"""Anthropic is selected by configuration and preserves the neutral contract."""

import asyncio
import json
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from anthropic import APITimeoutError
from httpx2 import Request

from app.ai.anthropic import (
    AnthropicProvider,
    AnthropicProviderResponseError,
)
from app.ai.factory import AIProviderConfigurationError, create_ai_provider
from app.ai.fallback import DeterministicFallbackProvider
from app.ai.resilience import ResilientAIProvider
from app.ai.schemas import (
    AlertGenerationInput,
    AlertGenerationOutput,
    CascadeExplanationInput,
    CascadeStep,
    DependencyFact,
    EffectFact,
    ExplanationOutput,
    InterventionExplanationInput,
    InterventionFact,
    NodeFact,
    OutcomeFact,
    ResourceCostFact,
    ResponsePlanExplanationInput,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
    StateFacts,
)
from app.core.config import Settings
from app.models.dependency import DependencyType
from app.models.infrastructure import InfrastructureType, NodeStatus
from app.models.intervention import InterventionType


def configuration(**updates) -> Settings:
    values = {
        "environment": "test",
        "ai_provider": "anthropic",
        "anthropic_api_key": "test-key",
        "anthropic_model": "test-model",
        "ai_max_tokens": 512,
        "ai_timeout_seconds": 3.0,
        "ai_max_retries": 0,
        "ai_fallback_enabled": True,
        "nebius_api_key": None,
        "nebius_model": "nvidia/Nemotron-3_5-Lightning",
        "nebius_base_url": "https://api.tokenfactory.nebius.com/v1/",
        "nebius_context_window_tokens": 1048576,
        "nebius_max_input_tokens": 65536,
        "nebius_max_output_tokens": 4096,
        "nebius_timeout_seconds": 30.0,
        "nebius_max_retries": 2,
        "cors_origins": ("http://localhost:5173",),
    }
    values.update(updates)
    return Settings(**values)


@pytest.fixture
def facts():
    return StateFacts(
        scenario_id="heat-wave",
        observed_at=datetime.fromisoformat("2026-07-01T12:00:00-07:00"),
        temperature_f=108.0,
        grid_load=0.94,
        nodes=[
            NodeFact(
                id="substation-1",
                name="Substation 1",
                type=InfrastructureType.SUBSTATION,
                status=NodeStatus.FAILED,
                population_served=1000,
            ),
            NodeFact(
                id="hospital-1",
                name="Hospital 1",
                type=InfrastructureType.HOSPITAL,
                status=NodeStatus.CRITICAL,
                population_served=500,
            ),
        ],
        dependencies=[
            DependencyFact(
                provider_id="substation-1",
                dependent_id="hospital-1",
                type=DependencyType.POWER,
            )
        ],
    )


class FakeMessages:
    def __init__(self, *, empty: bool = False, error: Exception | None = None):
        self.calls = []
        self.empty = empty
        self.error = error

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        if self.empty:
            return SimpleNamespace(parsed_output=None)
        output_type = kwargs["output_format"]
        if output_type is ScenarioAnalysisOutput:
            parsed = {
                "summary": "Current conditions are severe.",
                "findings": [],
                "uncertainty": "Limited to supplied state.",
            }
        elif output_type is AlertGenerationOutput:
            parsed = {
                "alerts": [
                    {
                        "severity": "critical",
                        "headline": f"Alert {number}",
                        "message": "Supplied infrastructure requires attention.",
                        "node_ids": ["hospital-1"],
                    }
                    for number in range(3)
                ]
            }
        else:
            parsed = {
                "explanation": "The supplied facts support this explanation.",
                "evidence": [
                    {
                        "node_ids": ["hospital-1"],
                        "statement": "Hospital 1 is critical.",
                    }
                ],
                "uncertainty": "Limited to supplied state.",
            }
        return SimpleNamespace(parsed_output=parsed)


class FakeClient:
    def __init__(self, *, empty: bool = False, error: Exception | None = None):
        self.messages = FakeMessages(empty=empty, error=error)


def intervention() -> InterventionFact:
    return InterventionFact(
        id="generator-1",
        type=InterventionType.DEPLOY_GENERATOR,
        target_node_id="hospital-1",
        starts_at=datetime.fromisoformat("2026-07-01T12:00:00-07:00"),
        completion_minutes=30,
        resource_costs=ResourceCostFact(
            mobile_generators=1,
            fuel_gallons=100,
            electrical_crews=0,
            traffic_crews=0,
            emergency_vehicles=1,
            response_personnel=2,
        ),
    )


def test_environment_selects_anthropic(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "AnThRoPiC")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-from-env")
    monkeypatch.setenv("ANTHROPIC_MODEL", "configured-model")
    settings = Settings.from_environment()
    provider = create_ai_provider(settings, client=FakeClient())
    assert isinstance(provider, ResilientAIProvider)
    assert isinstance(provider.primary, AnthropicProvider)
    assert provider.primary.model == "configured-model"


def test_factory_rejects_missing_key_and_unknown_provider():
    with pytest.raises(AIProviderConfigurationError, match="ANTHROPIC_API_KEY"):
        create_ai_provider(
            configuration(anthropic_api_key=None, ai_fallback_enabled=False)
        )
    with pytest.raises(AIProviderConfigurationError, match="Unsupported"):
        create_ai_provider(configuration(ai_provider="unknown"))


def test_all_provider_operations_use_compact_structured_input(facts):
    client = FakeClient()
    provider = create_ai_provider(configuration(), client=client)
    action = intervention()
    explanation_requests = [
        provider.explain_cascade(
            CascadeExplanationInput(
                run_id="run-cascade",
                state=facts,
                source_node_id="substation-1",
                steps=[
                    CascadeStep(
                        provider_id="substation-1",
                        dependent_id="hospital-1",
                        dependency_type=DependencyType.POWER,
                        dependent_status=NodeStatus.CRITICAL,
                        elapsed_minutes=30,
                    )
                ],
            )
        ),
        provider.explain_intervention(
            InterventionExplanationInput(
                run_id="run-intervention",
                state=facts,
                intervention=action,
                effects=[
                    EffectFact(
                        node_id="hospital-1",
                        before=NodeStatus.CRITICAL,
                        after=NodeStatus.DEGRADED,
                        population_exposed_before=500,
                        population_exposed_after=100,
                    )
                ],
            )
        ),
        provider.explain_response_plan(
            ResponsePlanExplanationInput(
                run_id="run-response-plan",
                state=facts,
                horizon_minutes=120,
                selected_actions=[action],
                baseline=OutcomeFact(
                    system_risk=120,
                    affected_population=1000,
                    critical_facilities_at_risk=1,
                ),
                projected=OutcomeFact(
                    system_risk=70,
                    affected_population=100,
                    critical_facilities_at_risk=0,
                ),
            )
        ),
    ]
    results = asyncio.run(
        _run_operations(
            provider,
            ScenarioAnalysisInput(run_id="run-analysis", state=facts),
            explanation_requests,
            AlertGenerationInput(
                run_id="run-alerts", state=facts, maximum_alerts=2
            ),
        )
    )
    assert isinstance(results[0], ScenarioAnalysisOutput)
    assert all(isinstance(result, ExplanationOutput) for result in results[1:4])
    assert len(results[4].alerts) == 2
    assert len(client.messages.calls) == 5
    for call in client.messages.calls:
        payload = json.loads(call["messages"][0]["content"])
        assert call["model"] == "test-model"
        assert call["max_tokens"] == 512
        assert "prompt" not in payload
        assert "run_id" not in payload["input"]
        assert "event_history" not in payload["input"]["state"]


async def _run_operations(provider, analysis, explanations, alerts):
    results = [await provider.analyze_scenario(analysis)]
    for operation in explanations:
        results.append(await operation)
    results.append(await provider.generate_alerts(alerts))
    return results


def test_missing_parsed_output_is_rejected(facts):
    provider = create_ai_provider(
        configuration(ai_fallback_enabled=False), client=FakeClient(empty=True)
    )
    with pytest.raises(AnthropicProviderResponseError, match="scenario_analysis"):
        asyncio.run(
            provider.analyze_scenario(
                ScenarioAnalysisInput(run_id="run-malformed", state=facts)
            )
        )


def test_timeout_and_malformed_output_use_same_deterministic_fallback(
    facts, caplog
):
    timeout = APITimeoutError(Request("POST", "https://api.anthropic.test"))
    timeout_provider = create_ai_provider(
        configuration(), client=FakeClient(error=timeout)
    )
    malformed_provider = create_ai_provider(
        configuration(), client=FakeClient(empty=True)
    )
    request = ScenarioAnalysisInput(run_id="run-fallback", state=facts)
    with caplog.at_level(logging.INFO, logger="app.ai.requests"):
        timed_out = asyncio.run(timeout_provider.analyze_scenario(request))
        malformed = asyncio.run(malformed_provider.analyze_scenario(request))
        repeated = asyncio.run(timeout_provider.analyze_scenario(request))
    assert timed_out == malformed == repeated
    assert "2 nodes" in timed_out.summary
    assert "2 impaired nodes" in timed_out.summary
    statuses = [record.status for record in caplog.records]
    assert statuses == [
        "fallback_timeout",
        "fallback_malformed_output",
        "fallback_timeout",
    ]


def test_unavailable_provider_and_missing_credentials_use_fallback(facts, caplog):
    unavailable = create_ai_provider(configuration(ai_provider="nebius"))
    missing_credentials = create_ai_provider(
        configuration(anthropic_api_key=None)
    )
    assert isinstance(unavailable, ResilientAIProvider)
    assert isinstance(missing_credentials, ResilientAIProvider)
    assert isinstance(missing_credentials.fallback, DeterministicFallbackProvider)
    request = AlertGenerationInput(
        run_id="run-unavailable", state=facts, maximum_alerts=1
    )
    with caplog.at_level(logging.INFO, logger="app.ai.requests"):
        first = asyncio.run(unavailable.generate_alerts(request))
        second = asyncio.run(unavailable.generate_alerts(request))
        missing = asyncio.run(missing_credentials.generate_alerts(request))
    assert first == second
    assert missing == first
    assert len(first.alerts) == 1
    assert first.alerts[0].node_ids == ["substation-1"]
    records = [
        record for record in caplog.records if record.name == "app.ai.requests"
    ]
    assert [record.status for record in records] == [
        "fallback_provider_unavailable",
        "fallback_provider_unavailable",
        "fallback_provider_unavailable",
    ]
    assert [record.provider_name for record in records] == [
        "nebius_nemotron",
        "nebius_nemotron",
        "anthropic",
    ]


def test_request_log_contains_metadata_only(facts, caplog):
    provider = create_ai_provider(configuration(), client=FakeClient())
    request = ScenarioAnalysisInput(run_id="run-log-metadata", state=facts)
    with caplog.at_level(logging.INFO, logger="app.ai.requests"):
        asyncio.run(provider.analyze_scenario(request))
    records = [
        record for record in caplog.records if record.name == "app.ai.requests"
    ]
    assert len(records) == 1
    record = records[0]
    assert record.getMessage() == "ai_provider_request"
    assert record.provider_name == "anthropic"
    assert record.request_purpose == "scenario_analysis"
    assert record.status == "success"
    assert record.run_id == "run-log-metadata"
    logged = str(record.__dict__)
    assert "test-key" not in logged
    assert "Substation 1" not in logged
    assert "Current conditions are severe" not in logged
