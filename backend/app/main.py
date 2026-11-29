"""CrimeRadar API (FastAPI). Run from the repo root:

    .venv/bin/uvicorn --app-dir backend app.main:app --reload
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import alerts_store, config, privacy
from .routers import alerts, assistant, hazard, hazard_zones, routes, safe_places, simulate

privacy.install()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Loads the alerts snapshot; starts the feed refresher unless CRIMERADAR_OFFLINE is set.
    refresher = alerts_store.start()
    try:
        yield
    finally:
        await alerts_store.stop(refresher)


app = FastAPI(
    title="CrimeRadar API",
    version="0.1.0",
    description="Route scoring, parking search, the trip assistant, alerts, survival guidance and a disaster simulator for Seattle.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(routes.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")
app.include_router(safe_places.router, prefix="/api")
app.include_router(hazard_zones.router, prefix="/api")
app.include_router(simulate.router, prefix="/api")


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    exports = config.app_exports()
    return {
        "status": "ok",
        "crimeData": (exports / "incidents.parquet").exists(),
        "backendData": config.backend_data().exists(),
    }


app.include_router(alerts.router, prefix="/api")
app.include_router(hazard.router, prefix="/api")
