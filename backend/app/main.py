"""CrimeRadar API (FastAPI). Run from the repo root:

    .venv/bin/uvicorn --app-dir backend app.main:app --reload
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config, privacy
from .routers import hazard_zones, safe_places

privacy.install()

app = FastAPI(
    title="CrimeRadar API",
    version="0.1.0",
    description="Route scoring, parking search, the trip assistant, alerts and survival guidance for Seattle.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(safe_places.router, prefix="/api")
app.include_router(hazard_zones.router, prefix="/api")


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    exports = config.app_exports()
    return {
        "status": "ok",
        "crimeData": (exports / "incidents.parquet").exists(),
        "backendData": config.backend_data().exists(),
    }
