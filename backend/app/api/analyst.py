"""Run the controlled AI response investigation for one scenario snapshot."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.ai.analyst import InvestigationError, ResponseAnalyst
from app.ai.analyst_schemas import InvestigationRequest, InvestigationResult
from app.ai.tools import ControlledToolError, ControlledToolRegistry
from app.api.scenarios import require_scenario, scenario_store
from app.services.scenarios import ScenarioStore

router = APIRouter(prefix="/scenarios", tags=["analyst"])


def analyst_tools(request: Request) -> ControlledToolRegistry:
    return request.app.state.ai_tools


@router.post("/{scenario_id}/analyst/investigate", response_model=InvestigationResult)
def investigate_scenario(
    scenario_id: str,
    options: InvestigationRequest,
    store: Annotated[ScenarioStore, Depends(scenario_store)],
    tools: Annotated[ControlledToolRegistry, Depends(analyst_tools)],
) -> InvestigationResult:
    require_scenario(store, scenario_id)
    try:
        return ResponseAnalyst(tools).investigate(options)
    except (ControlledToolError, InvestigationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
