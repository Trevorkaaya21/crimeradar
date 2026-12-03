"""What is happening right now: crimes reported by CrimeRadar users and Seattle's live 911 dispatches.

The risk model describes two years of police reports. This module adds the last few hours on top:
- `feed()` is what GET /api/live returns: user reports, live Seattle Fire 911 dispatches (fires, crashes,
  rescues, gas leaks, "scenes of violence") and recent SPD 911 crime calls (published a few days late).
- `apply_to_plan()` puts the live crimes near each route on the route, and changes the recommendation when
  the recommended route passes a crime from the last hours and another route within the time limit does not.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from . import alerts_store, reports_store
from .alerts_rules import DISPATCH_KIND_LABEL, dispatch_kind

DISPATCH_HOURS = 3          # live Seattle Fire dispatches shown
ROUTE_CRIME_HOURS = 3       # a crime this recent changes the route advice
ROUTE_NEAR_M = 80           # "on the route"
END_M = 150                 # a crime this close to the start or the destination cannot be avoided by another route
POLICE_LIMIT = 150


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _title(text: str | None) -> str:
    """"THREATS (INCLS IN-PERSON/BY PHONE)" -> "Threats"; "SHOTS HEARD - IN PROGRESS" -> "Shots Heard · In Progress"."""
    text = re.sub(r"\s*\([^)]*\)", "", text or "")
    words = text.replace(" - ", " · ").split()
    return " ".join(w if any(c.isdigit() for c in w) else w.capitalize() for w in words)[:80] or "Emergency"


def dispatches(now: datetime | None = None, hours: float = DISPATCH_HOURS) -> list[dict]:
    """Live Seattle Fire 911 dispatches with a location (medical and alarm calls left out), newest first."""
    out = []
    for c in alerts_store.STORE.recent_calls(hours, now):
        kind = dispatch_kind(c.get("call_type"))
        if kind is None:
            continue
        out.append({"id": f"fire-{c['source_call_id']}", "source": "fire", "kind": kind,
                    "label": DISPATCH_KIND_LABEL[kind], "detail": _title(c.get("call_type")),
                    "lat": c["lat"], "lng": c["lng"], "time": _iso(c["call_time"])})
    return out


def police_calls(limit: int = POLICE_LIMIT) -> list[dict]:
    return [{"id": f"spd-{c['source_call_id']}", "source": "police", "kind": "crime", "label": _title(c["call_type"]),
             "detail": c.get("neighborhood"), "priority": c.get("priority"),
             "lat": c["lat"], "lng": c["lng"], "time": _iso(c["call_time"])}
            for c in alerts_store.STORE.police_calls(limit)]


def feed(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    status = alerts_store.STORE.feed_status()

    def fresh(name: str) -> str | None:
        at = status.get(name, {}).get("last_success_at")
        return _iso(at) if at else None

    return {
        "reports": reports_store.STORE.active(now),
        "dispatches": dispatches(now),
        "police": police_calls(),
        "sources": {
            "reports": {"name": "CrimeRadar users", "note": "Unverified. Each report is kept for 24 hours."},
            "fire": {"name": "Seattle Fire real-time 911 dispatches", "checkedAt": fresh("seattle_fire"),
                     "note": "Updated every 5 minutes. Medical calls are not shown."},
            "police": {"name": "Seattle Police 911 calls", "checkedAt": fresh("spd_calls"),
                       "note": "The city publishes these a few days late. Calls about homes and people in crisis are not shown."},
        },
        "updatedAt": _iso(now),
    }


# ---- live crimes and routes --------------------------------------------------------------------

def _distance_to_line(lat: float, lng: float, coords: list[list[float]]) -> float:
    """Meters from a point to a GeoJSON line ([lng, lat] pairs), on a local flat projection."""
    kx = 111_320 * math.cos(math.radians(lat))
    ky = 110_540
    best = math.inf
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        ax, ay = (x1 - lng) * kx, (y1 - lat) * ky
        bx, by = (x2 - lng) * kx, (y2 - lat) * ky
        dx, dy = bx - ax, by - ay
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def route_crimes(now: datetime | None = None) -> list[dict]:
    """Crimes of the last ROUTE_CRIME_HOURS: user reports and Seattle Fire "scenes of violence"."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(hours=ROUTE_CRIME_HOURS)
    items = [{"id": r["id"], "source": "report", "label": r["typeLabel"], "lat": r["lat"], "lng": r["lng"],
              "time": r["createdAt"], "avoid": r["avoid"]}
             for r in reports_store.STORE.active(now) if datetime.fromisoformat(r["createdAt"]) >= since]
    items += [{"id": d["id"], "source": "fire", "label": d["label"], "lat": d["lat"], "lng": d["lng"],
               "time": d["time"], "avoid": True}
              for d in dispatches(now, ROUTE_CRIME_HOURS) if d["kind"] == "crime"]
    return items


def apply_to_plan(plan: dict, now: datetime | None = None, crimes: list[dict] | None = None) -> dict:
    """Add `live` (crimes of the last hours within 80 m) to each route of a /routes answer, and switch the
    recommendation away from a route with a live crime when another route within the time limit has none."""
    now = now or datetime.now(timezone.utc)
    crimes = route_crimes(now) if crimes is None else crimes
    for r in plan.get("routes", []):
        coords = r["geometry"]["coordinates"]
        ends = [coords[0], coords[-1]] if coords else []
        near = []
        for c in crimes:
            d = _distance_to_line(c["lat"], c["lng"], coords)
            if d <= ROUTE_NEAR_M:
                minutes = max(0, round((now - datetime.fromisoformat(c["time"])).total_seconds() / 60))
                at_end = any(_distance_to_line(c["lat"], c["lng"], [e, e]) <= END_M for e in ends)
                near.append({**c, "distanceM": round(d), "minutesAgo": minutes, "atEnd": at_end})
        r["live"] = sorted(near, key=lambda c: c["minutesAgo"])
    plan["liveNote"] = None
    best = next((r for r in plan.get("routes", []) if r["id"] == plan.get("recommendedId")), None)
    on_way = (lambda r: [c for c in r["live"] if not c["atEnd"]])
    if best is None or not best["live"]:
        return plan
    if not on_way(best):
        first = best["live"][0]
        plan["liveNote"] = (f"{first['label']} was reported {_ago(first['minutesAgo'])} near "
                            f"{'where you start or arrive' if first['atEnd'] else best['id']}. Take care there.")
        return plan
    first = on_way(best)[0]
    # Any route that keeps clear of it wins: within the time limit if one does, otherwise the quickest one that does.
    clean = [r for r in plan["routes"] if r is not best and not on_way(r)]
    if not clean:
        plan["liveNote"] = (f"{first['label']} was reported {_ago(first['minutesAgo'])} on or near {best['id']}, and no "
                            "route around it was found. Take care on that stretch.")
        return plan
    within = [r for r in clean if r.get("withinLimit")]
    pick = (min(within, key=lambda r: (r["exposure"] if r["exposure"] is not None else math.inf, r["durationS"]))
            if within else min(clean, key=lambda r: r["durationS"]))
    extra = round((pick["durationS"] - best["durationS"]) / 60)
    plan["liveNote"] = (f"Switched to {pick['id']}: {first['label'].lower()} was reported {_ago(first['minutesAgo'])} on "
                        f"{best['id']}. {pick['id']} avoids it" + (f" and adds {extra} min" if extra > 0 else "")
                        + ("." if within else ", more than your usual limit, because the faster way passes the report."))
    best["role"], pick["role"] = "mid", "best"
    from .scoring.service import ROLE_LABEL
    for r in (best, pick):
        if r["tags"]:
            r["tags"][0] = ROLE_LABEL[r["role"]]
    best["tags"] = [t for t in best["tags"] if t != "Avoids a live report"] + ["Live report on the way"]
    pick["tags"].append("Avoids a live report")
    plan["recommendedId"] = pick["id"]
    plan["explanation"] = plan["liveNote"]
    order = {"best": 0, "mid": 1, "worst": 2}
    plan["routes"].sort(key=lambda x: (order[x["role"]], x["durationS"]))
    return plan


def _ago(minutes: int) -> str:
    if minutes < 2:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    return f"{minutes // 60} h {minutes % 60} min ago" if minutes % 60 else f"{minutes // 60} h ago"
