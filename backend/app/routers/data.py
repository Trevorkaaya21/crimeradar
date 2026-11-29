"""How fresh the crime data is, and when it refreshes next."""

from __future__ import annotations

from fastapi import APIRouter

from .. import data_refresh

router = APIRouter(tags=["meta"])


@router.get("/data/status")
def data_status() -> dict:
    return data_refresh.status()
