"""Where to park: public lots near a destination ranked by car break-ins and thefts (the park lens)
during your stay, plus the walk from the lot to where you're going (the walk lens) at that hour.

Lots come from OpenStreetMap (backend/scripts/build_safe_places.py writes parking.parquet). When that
file is missing, nearby street blocks are ranked instead.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .. import geodata
from ..geo import Pt, bearing, haversine, in_seattle
from .clock import clock_label
from .riskmodel import GRID, RiskModel, day_type

WALK_SPEED_MS = 1.3
DETOUR_FACTOR = 1.3          # streets are longer than a straight line
EVIDENCE_RADIUS_M = 75
TYPE_LABEL = {"multi-storey": "garage", "underground": "underground garage", "surface": "surface lot", None: "lot"}


class ParkingError(ValueError):
    pass


def _stay_slots(arrive: datetime, stay_minutes: int) -> list[tuple[int, int]]:
    """(day type, hour) for every hour the car is parked."""
    slots, t = [], arrive.replace(minute=0)
    while t < arrive + timedelta(minutes=max(stay_minutes, 1)):
        slots.append((day_type(t), t.hour))
        t += timedelta(hours=1)
    return slots


def _park_risk(model: RiskModel, lat: float, lng: float, slots) -> float:
    cell = GRID.cell(lat, lng)
    return sum(model.intensity("park", cell, d, h) for d, h in slots) / max(len(slots), 1)


COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]


def _name(lot, at: Pt, near: Pt) -> str:
    where = f"{round(haversine(at, near) / 10) * 10} m {COMPASS[round(bearing(near, at) / 45) % 8]}"
    if lot is None:
        return f"Street parking, {where}"
    if lot.name:
        return lot.name
    return f"{TYPE_LABEL.get(lot.parking, 'lot').capitalize()}, {where}"


def find_parking(model: RiskModel, near: Pt, arrive: datetime, stay_minutes: int = 120, radius_m: int = 600,
                 limit: int = 3) -> dict:
    if not in_seattle(*near):
        raise ParkingError("CrimeRadar covers Seattle only.")
    slots = _stay_slots(arrive, stay_minutes)
    hours = {h for _, h in slots}
    lots = [lot for lot in geodata.parking_near(near[0], near[1], radius_m) if lot.access not in ("private", "no")]
    source = "osm-lots"
    candidates = [(lot.lat, lot.lng, lot) for lot in lots]
    if not candidates:
        source = "street-blocks"
        cells = {GRID.cell(near[0] + dy * 0.002, near[1] + dx * 0.003) for dy in range(-3, 4) for dx in range(-2, 3)}
        candidates = [(*GRID.center(c), None) for c in cells if c >= 0 and haversine(GRID.center(c), near) <= radius_m]
    if not candidates:
        raise ParkingError("No parking found near there. Try a larger search radius.")

    rows = []
    for lat, lng, lot in candidates:
        risk = _park_risk(model, lat, lng, slots)
        walk_m = haversine((lat, lng), near) * DETOUR_FACTOR
        walk_s = walk_m / WALK_SPEED_MS
        leave_at = arrive + timedelta(minutes=stay_minutes)
        walk = model.route_exposure([(lat, lng), near], walk_s, arrive, "walk") if walk_m > 30 else {"exposure": 0.0}
        walk_back = model.route_exposure([near, (lat, lng)], walk_s, leave_at, "walk") if walk_m > 30 else {"exposure": 0.0}
        n, offenses = model.nearby_incidents(lat, lng, "park", slots[0][0], hours, EVIDENCE_RADIUS_M, slots=set(slots))
        rows.append({"lat": lat, "lng": lng, "lot": lot, "risk": risk, "walkM": walk_m, "walkMin": walk_s / 60,
                     "walkExposure": (walk.get("exposure") or 0.0) + (walk_back.get("exposure") or 0.0),
                     "incidents": n, "offenses": offenses})

    avg = sum(r["risk"] for r in rows) / len(rows)
    max_risk = max(r["risk"] for r in rows) or 1.0
    max_walk_exp = max(r["walkExposure"] for r in rows) or 1.0
    for r in rows:
        # car risk matters most; then the walk's exposure; then walking time (a 10 min walk ~ a 25% risk bump)
        r["rank"] = r["risk"] / max_risk + 0.35 * r["walkExposure"] / max_walk_exp + 0.025 * r["walkMin"]
    rows.sort(key=lambda r: r["rank"])

    picked, used_cells = [], set()
    for r in rows:  # one spot per block, so the options are real alternatives
        cell = GRID.cell(r["lat"], r["lng"])
        if cell in used_cells:
            continue
        used_cells.add(cell)
        picked.append(r)
        if len(picked) == limit:
            break

    out = []
    for i, r in enumerate(picked):
        lot = r["lot"]
        vs_avg = round(100 * (r["risk"] - avg) / avg) if avg > 0 else 0
        top = sorted(r["offenses"].items(), key=lambda kv: -kv[1])[:2]
        reason = (f"{abs(vs_avg)}% {'fewer' if vs_avg <= 0 else 'more'} car break-in and theft reports than the "
                  f"average spot within {radius_m} m at this time, {max(1, round(r['walkMin']))} min walk")
        out.append({
            "id": f"P{i + 1}",
            "name": _name(lot, (r["lat"], r["lng"]), near),
            "type": TYPE_LABEL.get(lot.parking, "lot") if lot else "street",
            "lat": round(r["lat"], 6), "lng": round(r["lng"], 6),
            "fee": lot.fee if lot else None, "access": lot.access if lot else None,
            "capacity": lot.capacity if lot else None, "osmRef": lot.osm_ref if lot else None,
            "walkMinutes": max(1, round(r["walkMin"])), "walkMeters": round(r["walkM"]),
            "score": model.score("park", r["risk"]), "level": model.level("park", r["risk"]),
            "vsAveragePercent": vs_avg,
            "evidence": {"incidents": r["incidents"], "radiusM": EVIDENCE_RADIUS_M,
                         "window": "last 12 full months, same kind of day, during your stay hours",
                         "topOffenses": [{"offense": o, "count": c} for o, c in top]},
            "reason": reason,
        })
    return {
        "arriveAt": arrive.isoformat(timespec="minutes"), "arriveLabel": clock_label(arrive),
        "leaveLabel": clock_label(arrive + timedelta(minutes=stay_minutes)), "stayMinutes": stay_minutes,
        "radiusM": radius_m, "candidates": len(rows), "source": source, "spots": out,
        "dataNotes": model.data_notes("park") + (
            ["Lots are from OpenStreetMap and may be incomplete; check signs for hours and prices."]
            if source == "osm-lots" else ["No mapped lots nearby, so street blocks are ranked instead."]),
        "attribution": geodata.OSM_ATTRIBUTION if source == "osm-lots" else None,
    }


