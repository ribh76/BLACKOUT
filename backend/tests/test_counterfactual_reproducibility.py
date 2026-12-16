"""Public API evidence that comparison timelines remain reproducible and retained."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.optimization_history import digest

ROOT = "/api/scenarios/extreme-heat-grid-failure"
PATH = f"{ROOT}/counterfactual/comparisons"


@pytest.mark.parametrize("method", ["heuristic", "auto"])
def test_repeated_comparisons_share_inputs_and_reproduce_both_timelines(method):
    records = []
    # A new application lifecycle also exercises retrieval after process restart.
    for _ in range(3):
        with TestClient(app) as client:
            client.post(f"{ROOT}/start")
            response = client.post(PATH, json={"method": method})
            assert response.status_code == 200, response.text
            record = response.json()
            baseline = record["baseline"]
            initial = record["response_initial_state"]
            assert initial == baseline["initial_state"]
            assert initial == baseline["result"]["states"][0]["city_state"]
            assert (
                initial
                == record["plan"]["assessment"]["optimization_input"][
                    "current_city_state"
                ]
            )
            assert digest(initial) == record["initial_snapshot_sha256"]
            assert baseline["pristine_state"]["event_history"] == []

            # T+0 in the response has already reserved resources. Restore that
            # known reservation to compare every other city field exactly.
            response_t0 = record["response_result"]["states"][0]["city_state"]
            restored = dict(response_t0)
            restored["resource_inventory"] = {
                resource: remaining + record["plan"]["resource_utilization"][resource]
                for resource, remaining in response_t0["resource_inventory"].items()
            }
            assert restored == initial
            for before, after in zip(
                baseline["result"]["states"],
                record["response_result"]["states"],
                strict=True,
            ):
                assert before["elapsed_minutes"] == after["elapsed_minutes"]
                for field in (
                    "simulation_time",
                    "duration_minutes",
                    "temperature_f",
                    "grid_load",
                    "scenario_id",
                    "dependency_edges",
                ):
                    assert before["city_state"][field] == after["city_state"][field]

            records.append(record)
            client.post(f"{ROOT}/reset")
            # Reset and future runs cannot remove or overwrite any saved timeline.
            for saved in records:
                retrieved = client.get(f"{PATH}/{saved['comparison_id']}")
                assert retrieved.status_code == 200
                assert retrieved.json() == saved

    assert len({record["comparison_id"] for record in records}) == 3
    first = records[0]
    for record in records[1:]:
        assert record["baseline"]["result"] == first["baseline"]["result"]
        assert record["response_result"] == first["response_result"]
        assert record["summary"] == first["summary"]
        assert record["initial_snapshot_sha256"] == first["initial_snapshot_sha256"]
        assert (
            record["response_engine_fingerprint"]
            == first["response_engine_fingerprint"]
        )


def test_saved_timelines_are_self_contained_after_source_records_are_unavailable():
    import sqlite3

    with TestClient(app) as client:
        response = client.post(PATH, json={"method": "heuristic"})
        assert response.status_code == 200
        original = response.json()
        # Comparisons embed both results rather than depending on a join to the
        # baseline table. This deletion is confined to the test database.
        with sqlite3.connect(app.state.baseline_runs.path) as connection:
            connection.execute("DELETE FROM baseline_runs")
        client.post(f"{ROOT}/reset")
        saved = client.get(f"{PATH}/{original['comparison_id']}")
        assert saved.json() == original
        for result in (original["baseline"]["result"], original["response_result"]):
            assert [tick["elapsed_minutes"] for tick in result["states"]] == [
                0,
                30,
                60,
                90,
                120,
            ]
            assert result["events"]
            assert result["risk_rankings"]
            assert (
                result["final_node_states"]
                == result["states"][-1]["city_state"]["nodes"]
            )
            assert result["final_metrics"]
