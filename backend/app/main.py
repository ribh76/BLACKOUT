import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.factory import create_ai_provider
from app.ai.tools import ControlledToolRegistry
from app.api.analyst import router as analyst_router
from app.api.counterfactual import router as counterfactual_router
from app.api.health import router as health_router
from app.api.infrastructure import router as infrastructure_router
from app.api.optimization import router as optimization_router
from app.api.risk import router as risk_router
from app.api.scenarios import router as scenarios_router
from app.core.config import settings
from app.services.city_data import load_city
from app.services.counterfactual import DEFAULT_BASELINE_PATH, BaselineRunStore
from app.services.dependency_data import load_dependencies
from app.services.dependency_graph import build_dependency_graph
from app.services.optimization_history import DEFAULT_HISTORY_PATH, OptimizationRunStore
from app.services.scenarios import ScenarioStore, load_scenario


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.ai_provider = create_ai_provider(settings)
    city = load_city()
    dependencies = load_dependencies(city)
    application.state.city_data = city
    application.state.dependency_graph = build_dependency_graph(
        city, dependencies.edges
    )
    application.state.scenario_store = ScenarioStore(
        load_scenario(city), city, dependencies.edges
    )
    application.state.ai_tools = ControlledToolRegistry(
        application.state.scenario_store
    )
    application.state.optimization_runs = OptimizationRunStore(
        Path(os.getenv("BLACKOUT_OPTIMIZATION_DB", str(DEFAULT_HISTORY_PATH)))
    )
    application.state.baseline_runs = BaselineRunStore(
        Path(os.getenv("BLACKOUT_COUNTERFACTUAL_DB", str(DEFAULT_BASELINE_PATH)))
    )
    yield


app = FastAPI(title="Blackout API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api")
app.include_router(infrastructure_router, prefix="/api")
app.include_router(scenarios_router, prefix="/api")
app.include_router(risk_router, prefix="/api")
app.include_router(analyst_router, prefix="/api")

app.include_router(optimization_router, prefix="/api")
app.include_router(counterfactual_router, prefix="/api")
