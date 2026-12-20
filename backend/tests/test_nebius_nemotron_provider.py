"""Nebius Nemotron uses the neutral contract and keeps transport details local."""

import asyncio
import json as jsonlib
from datetime import datetime

import httpx
import pytest

from app.ai.errors import AIProviderTimeoutError
from app.ai.factory import AIProviderConfigurationError, create_ai_provider
from app.ai.nebius_nemotron import (
    NebiusNemotronContextLimitError,
    NebiusNemotronProvider,
)
from app.ai.resilience import ResilientAIProvider
from app.ai.schemas import (
    AlertGenerationInput,
    NodeFact,
    ScenarioAnalysisInput,
    ScenarioAnalysisOutput,
    StateFacts,
)
from app.core.config import Settings
from app.models.infrastructure import InfrastructureType, NodeStatus


def configuration(**updates) -> Settings:
    values = {
        "environment": "test",
        "ai_provider": "nebius",
        "anthropic_api_key": None,
        "anthropic_model": "unused",
        "ai_max_tokens": 512,
        "ai_timeout_seconds": 3.0,
        "ai_max_retries": 0,
        "ai_fallback_enabled": False,
        "nebius_api_key": "server-secret",
        "nebius_model": "test-nemotron",
        "nebius_base_url": "https://nebius.test/v1/",
        "nebius_context_window_tokens": 1048576,
        "nebius_max_input_tokens": 65536,
        "nebius_max_output_tokens": 4096,
        "nebius_timeout_seconds": 30.0,
        "nebius_max_retries": 0,
        "cors_origins": ("http://localhost:5173",),
    }
    values.update(updates)
    return Settings(**values)


@pytest.fixture
def facts() -> StateFacts:
    return StateFacts(
        scenario_id="heat-wave",
        observed_at=datetime.fromisoformat("2026-07-01T12:00:00-07:00"),
        temperature_f=108.0,
        grid_load=0.94,
        nodes=[
            NodeFact(
                id="hospital-1",
                name="Hospital 1",
                type=InfrastructureType.HOSPITAL,
                status=NodeStatus.CRITICAL,
                population_served=500,
            )
        ],
        dependencies=[],
    )


class FakeClient:
    def __init__(self, outputs: list[dict] | None = None):
        self.outputs = outputs or []
        self.calls = []

    async def post(self, path, *, json):
        self.calls.append((path, json))
        output = self.outputs.pop(0)
        return httpx.Response(
            200,
            request=httpx.Request("POST", f"https://nebius.test/v1/{path}"),
            json={
                "choices": [
                    {"message": {"content": jsonlib.dumps(output)}}
                ]
            },
        )


class SequenceClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    async def post(self, path, *, json):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_environment_selects_nebius_model_and_endpoint(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "Nebius_Nemotron")
    monkeypatch.setenv("NEBIUS_API_KEY", "key-from-server-env")
    monkeypatch.setenv("NEBIUS_MODEL", "configured-nemotron")
    monkeypatch.setenv("NEBIUS_BASE_URL", "https://regional.nebius.test/v1")
    client = FakeClient()

    provider = create_ai_provider(Settings.from_environment(), client=client)

    assert isinstance(provider, ResilientAIProvider)
    assert isinstance(provider.primary, NebiusNemotronProvider)
    assert provider.primary.model == "configured-nemotron"
    assert provider.primary.base_url == "https://regional.nebius.test/v1/"
    assert provider.primary.context_window_tokens == 1048576
    assert provider.primary.max_input_tokens == 65536
    assert provider.primary.request_config.max_tokens == 4096
    assert provider.primary.request_config.timeout_seconds == 30.0
    assert provider.primary.request_config.max_retries == 2


def test_factory_requires_server_side_key():
    with pytest.raises(AIProviderConfigurationError, match="NEBIUS_API_KEY"):
        create_ai_provider(configuration(nebius_api_key=None))

    provider = create_ai_provider(
        configuration(nebius_api_key=None, ai_fallback_enabled=True)
    )
    assert isinstance(provider, ResilientAIProvider)
    assert provider.provider_name == "nebius_nemotron"


def test_transport_holds_bearer_key_without_provider_attribute():
    provider = create_ai_provider(configuration()).primary
    assert provider.client.headers["Authorization"] == "Bearer server-secret"
    assert not hasattr(provider, "api_key")
    asyncio.run(provider.client.aclose())


def test_structured_request_uses_compact_input_and_validates_output(facts):
    client = FakeClient(
        [
            {
                "summary": "Current conditions are severe.",
                "findings": [],
                "uncertainty": "Limited to supplied state.",
            }
        ]
    )
    provider = create_ai_provider(configuration(), client=client)

    result = asyncio.run(
        provider.analyze_scenario(
            ScenarioAnalysisInput(run_id="run-nebius", state=facts)
        )
    )

    assert isinstance(result, ScenarioAnalysisOutput)
    path, payload = client.calls[0]
    assert path == "chat/completions"
    assert payload["model"] == "test-nemotron"
    assert payload["max_tokens"] == 4096
    assert payload["temperature"] == 0.0
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["strict"] is True
    compact = jsonlib.loads(payload["messages"][1]["content"])
    assert compact["purpose"] == "scenario_analysis"
    assert "run_id" not in compact["input"]
    assert "event_history" not in compact["input"]["state"]
    assert (
        compact["output_schema"]
        == payload["response_format"]["json_schema"]["schema"]
    )
    assert "server-secret" not in str(payload)


def test_alerts_are_bounded_by_request(facts):
    client = FakeClient(
        [
            {
                "alerts": [
                    {
                        "severity": "critical",
                        "headline": f"Alert {number}",
                        "message": "Hospital requires attention.",
                        "node_ids": ["hospital-1"],
                    }
                    for number in range(3)
                ]
            }
        ]
    )
    provider = create_ai_provider(configuration(), client=client)

    result = asyncio.run(
        provider.generate_alerts(
            AlertGenerationInput(
                run_id="run-alerts", state=facts, maximum_alerts=2
            )
        )
    )

    assert len(result.alerts) == 2


def test_insecure_endpoint_is_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        create_ai_provider(configuration(nebius_base_url="http://nebius.test/v1"))


def test_rate_limit_is_retried_using_existing_retry_budget(facts):
    request = httpx.Request("POST", "https://nebius.test/v1/chat/completions")
    limited = httpx.Response(
        429, request=request, headers={"Retry-After": "0"}
    )
    success = httpx.Response(
        200,
        request=request,
        json={
            "choices": [
                {
                    "message": {
                        "content": jsonlib.dumps(
                            {
                                "summary": "Conditions are severe.",
                                "findings": [],
                                "uncertainty": "Limited to supplied state.",
                            }
                        )
                    }
                }
            ]
        },
    )
    client = SequenceClient([limited, success])
    provider = create_ai_provider(
        configuration(nebius_max_retries=1), client=client
    )

    result = asyncio.run(
        provider.analyze_scenario(
            ScenarioAnalysisInput(run_id="run-retry", state=facts)
        )
    )

    assert result.summary == "Conditions are severe."
    assert client.calls == 2


def test_timeout_maps_to_provider_timeout(facts):
    timeout = httpx.ReadTimeout(
        "timed out",
        request=httpx.Request(
            "POST", "https://nebius.test/v1/chat/completions"
        ),
    )
    provider = create_ai_provider(
        configuration(), client=SequenceClient([timeout])
    )

    with pytest.raises(AIProviderTimeoutError):
        asyncio.run(
            provider.analyze_scenario(
                ScenarioAnalysisInput(run_id="run-timeout", state=facts)
            )
        )


def test_application_context_budget_is_enforced_before_transport(facts):
    client = FakeClient()
    provider = create_ai_provider(
        configuration(nebius_max_input_tokens=100), client=client
    )

    with pytest.raises(NebiusNemotronContextLimitError):
        asyncio.run(
            provider.analyze_scenario(
                ScenarioAnalysisInput(run_id="run-too-large", state=facts)
            )
        )

    assert client.calls == []
