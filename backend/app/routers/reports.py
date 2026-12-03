"""Crime reports from users, and the live feed (user reports + live 911 dispatches).

POST   /api/reports                  report a crime that just happened (type, place, photo, story)
GET    /api/reports                  the reports of the last 24 hours
GET    /api/reports/{id}/photo       a report's photo (JPEG, metadata removed)
POST   /api/reports/{id}/flag        mark a report as not accurate (three marks hide it)
POST   /api/reports/{id}/remove      remove your own report (with the token you got when you posted it)
GET    /api/live                     reports + Seattle Fire live 911 dispatches + recent SPD 911 crime calls
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import live, reports_store
from ..geo import in_seattle
from ..reports_store import REPORT_TYPES, ReportError, client_key

router = APIRouter(tags=["reports"])
FRESH = {"Cache-Control": "no-store"}


class NewReport(BaseModel):
    type: str = Field(..., description="One of " + ", ".join(REPORT_TYPES))
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    place: str | None = Field(None, max_length=120, description="A street, corner or landmark")
    story: str = Field("", max_length=2000, description="What happened, in the reporter's words")
    avoid: bool = Field(False, description="The reporter thinks others should avoid the spot for now")
    reporter: str | None = Field(None, max_length=40)
    photo: str | None = Field(None, max_length=4_200_000, description="data:image/...;base64,... (3 MB at most)")


class RemoveBody(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


def _client(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() or (request.client.host if request.client else None)
    return client_key(ip)


@router.get("/reports/types")
def report_types() -> dict:
    return {"types": [{"key": k, "label": v} for k, v in REPORT_TYPES.items()]}


@router.post("/reports", status_code=201)
def create_report(body: NewReport, request: Request, response: Response) -> dict:
    """Report a crime that just happened. It is shown to every user for 24 hours, marked unverified."""
    response.headers.update(FRESH)
    if not in_seattle(body.lat, body.lng):
        raise HTTPException(422, "CrimeRadar covers Seattle only: the place must be inside the city.")
    try:
        report, token = reports_store.STORE.add(
            kind=body.type, lat=body.lat, lng=body.lng, place=body.place, story=body.story, avoid=body.avoid,
            reporter=body.reporter, photo=body.photo, client=_client(request))
    except ReportError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return {"report": report, "deleteToken": token}


@router.get("/reports")
def list_reports(response: Response) -> dict:
    response.headers.update(FRESH)
    return {"reports": reports_store.STORE.active(), "keepHours": int(reports_store.KEEP.total_seconds() // 3600)}


@router.get("/reports/{report_id}/photo")
def report_photo(report_id: str) -> Response:
    data = reports_store.STORE.photo(report_id)
    if data is None:
        raise HTTPException(404, "No photo for this report.")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.post("/reports/{report_id}/flag")
def flag_report(report_id: str, request: Request) -> dict:
    result = reports_store.STORE.flag(report_id, _client(request))
    if result is None:
        raise HTTPException(404, "That report has expired or was removed.")
    return result


@router.post("/reports/{report_id}/remove")
def remove_report(report_id: str, body: RemoveBody) -> dict:
    if not reports_store.STORE.remove(report_id, body.token):
        raise HTTPException(404, "That report was not found, or this is not your report.")
    return {"removed": True}


@router.get("/live")
def live_feed(response: Response) -> dict:
    """User reports, live Seattle Fire 911 dispatches and recent SPD 911 crime calls, for the whole city."""
    response.headers.update(FRESH)
    return live.feed()
