"""Explicit projection from deterministic domain state to provider facts."""

from app.ai.schemas import DependencyFact, NodeFact, RiskFact, StateFacts
from app.models.risk import RiskRanking
from app.models.scenario import CityState


def compact_state(
    snapshot: CityState, ranking: RiskRanking | None = None
) -> StateFacts:
    """Select current status, topology, and calculated risk."""

    if ranking is not None and (
        ranking.scenario_id != snapshot.scenario_id
        or ranking.simulation_time != snapshot.simulation_time.isoformat()
    ):
        raise ValueError("risk ranking must belong to the supplied snapshot")
    return StateFacts(
        scenario_id=snapshot.scenario_id,
        observed_at=snapshot.simulation_time,
        temperature_f=snapshot.temperature_f,
        grid_load=snapshot.grid_load,
        nodes=[
            NodeFact(
                id=node.id,
                name=node.name,
                type=node.type,
                status=node.status,
                population_served=node.population_served,
            )
            for node in snapshot.nodes
        ],
        dependencies=[
            DependencyFact(
                provider_id=edge.provider_id,
                dependent_id=edge.dependent_id,
                type=edge.dependency_type,
            )
            for edge in snapshot.dependency_edges
        ],
        risks=[
            RiskFact(
                node_id=row.node_id,
                risk_score=row.risk_score,
                time_to_failure_minutes=row.time_to_failure_minutes,
                drivers=row.primary_drivers[:5],
            )
            for row in ranking.nodes
        ]
        if ranking is not None
        else [],
    )
