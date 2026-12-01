"""The trip assistant: question -> slots -> places -> scoring API -> answer -> number check.

Stateless: the app sends back `context` from the previous answer for follow-ups; nothing is stored.
"""

from __future__ import annotations

from datetime import datetime

from ..geo import Pt
from ..scoring import clock
from ..scoring.riskmodel import RiskModel
from ..scoring.routing import Router, RoutingError
from ..scoring.parking import ParkingError, find_parking
from ..scoring.service import TripError, plan_trip, timeline
from . import llm
from .checker import Facts, check
from .facts import area_facts, parking_facts, route_facts
from .parse import Slots, parse
from . import places as places_mod
from .places import Place
from .writer import template_area, template_parking, template_route, write_llm

HERE = "__here__"
HELP = ("Ask me things like: \"Walk from Pike Place to Capitol Hill at 10pm\", \"What if I leave at 11?\", "
        "\"By bike?\", \"When should I leave for the Space Needle?\", \"How is Pioneer Square at night?\" or "
        "\"Where should I park near Lumen Field?\". "
        "I compare up to 3 routes for the time you travel and say why I pick one.")


def _reply(text: str, slots: Slots, intent: str, **extra) -> dict:
    out = {"answer": text, "intent": intent, "context": slots.to_dict(), "method": "template",
           "check": {"passed": True, "checkedNumbers": 0, "unsupported": [], "flaggedWording": []}, "attempts": 0}
    out.update(extra)
    return out


def _resolve(name: str | None, here: Pt | None) -> Place | None:
    if name == HERE or (name and name.lower() in ("here", "my location", "where i am", "me")):
        return Place("your location", here[0], here[1], "device") if here else None
    return places_mod.lookup(name) if name else None


def _write(question: str, compact: dict, facts: Facts, template: str, use_llm: bool) -> dict:
    """Model draft -> check -> one rewrite -> template fallback. The template is checked too."""
    attempts, draft, result = 0, None, None
    if use_llm and llm.available():
        feedback = None
        for _ in range(2):
            attempts += 1
            try:
                draft = write_llm(question, compact, feedback, draft)
            except llm.LLMUnavailable:
                break
            result = check(draft, facts, question)
            if result.passed:
                return {"answer": draft, "method": "model", "check": result.to_dict(), "attempts": attempts}
            feedback = result.feedback()
    tcheck = check(template, facts, question)
    method = "template-fallback" if attempts else "template"
    out = {"answer": template, "method": method, "check": tcheck.to_dict(), "attempts": attempts}
    if result is not None and not result.passed:
        out["rejectedDraft"] = {"text": draft, "check": result.to_dict()}
    return out


_CHOICES = {
    "intent": {"route", "best_time", "area", "parking", "help"},
    "mode": {"walk", "bike"},
    "preference": {"fastest", "balanced", "safer"},
    "lens": {"walk", "park", "home"},
}


def clean_context(context: dict | None) -> Slots | None:
    """The `context` the app sends back (the previous answer's): keep only fields with valid values, so a stale or
    edited context cannot crash the answer (it used to return 500 for "9pm", a number, or an unknown mode or lens)."""
    if not isinstance(context, dict):
        return None
    kept: dict = {}
    for key, value in context.items():
        if key in _CHOICES:
            if isinstance(value, str) and value in _CHOICES[key]:
                kept[key] = value
        elif key in ("origin", "destination", "parsed_by"):
            if isinstance(value, str) and 0 < len(value) <= 200:
                kept[key] = value
        elif key == "leave_at":
            if isinstance(value, str):
                try:
                    datetime.fromisoformat(value)
                    kept[key] = value
                except ValueError:
                    pass
        elif key == "changed":
            if isinstance(value, list) and all(isinstance(v, str) for v in value):
                kept[key] = value[:10]
    return Slots(**kept) if kept else None


def answer(message: str, model: RiskModel, router: Router, context: dict | None = None, here: Pt | None = None,
           now: datetime | None = None, use_llm: bool = True) -> dict:
    now = now or clock.now().replace(tzinfo=None)
    previous = clean_context(context)
    slots = parse(message, now, previous)
    if slots.intent == "help":
        return _reply(HELP, slots, "help")
    if not slots.destination:
        return _reply("Where are you going? For example: \"from Pike Place to Capitol Hill at 9pm\".", slots,
                      slots.intent)
    dest = _resolve(slots.destination, here)
    if dest is None:
        return _reply(f"I couldn't find \"{slots.destination}\" in Seattle. Try a landmark, a station or a "
                      "neighborhood name.", slots, slots.intent)
    depart = datetime.fromisoformat(slots.leave_at) if slots.leave_at else now
    places = {"to": {"name": dest.name, "lat": dest.lat, "lng": dest.lng, "source": dest.source}}

    if slots.intent == "parking":
        try:
            result = find_parking(model, (dest.lat, dest.lng), depart)
        except ParkingError as exc:
            return _reply(str(exc), slots, "parking", places=places)
        compact, facts = parking_facts(result, dest.name)
        written = _write(message, compact, facts, template_parking(compact), use_llm)
        return {"intent": "parking", "context": slots.to_dict(), "places": places, "parking": result,
                "facts": compact, **written}

    if slots.intent == "area":
        report = model.area_report(dest.lat, dest.lng, depart, slots.lens)
        if not report.get("known"):
            return _reply(f"{dest.name} is outside the area CrimeRadar covers.", slots, "area")
        compact, facts = area_facts(report, dest.name, depart, model.data_notes(slots.lens))
        written = _write(message, compact, facts, template_area(compact), use_llm)
        return {"intent": "area", "context": slots.to_dict(), "places": places, "area": report, "facts": compact,
                **written}

    if slots.origin is None and here is not None:
        slots.origin = HERE
    origin = _resolve(slots.origin, here)
    if origin is None:
        ask = (f"I couldn't find \"{slots.origin}\" in Seattle. Where are you starting from?" if slots.origin
               else f"Where are you starting from? (Going to {dest.name}.)")
        return _reply(ask, slots, slots.intent, places=places)
    places["from"] = {"name": origin.name, "lat": origin.lat, "lng": origin.lng, "source": origin.source}
    try:
        plan = plan_trip(router, model, (origin.lat, origin.lng), (dest.lat, dest.lng), slots.mode, "walk",
                         depart, slots.preference)
    except (TripError, RoutingError) as exc:
        return _reply(str(exc), slots, slots.intent, places=places)

    if slots.intent == "best_time":
        best_route = next(r for r in plan["routes"] if r["id"] == plan["recommendedId"])
        from ..scoring.routing import Route
        route = Route([(lat, lng) for lng, lat in best_route["geometry"]["coordinates"]], best_route["durationS"],
                      best_route["distanceKm"] * 1000)
        every = timeline(model, route, depart, "walk", slots.mode, hours=6, step_min=30)
        points = [p for p in every if p["exposure"] is not None]
        # The drop is measured against the departure the person asked about (it used to be the first scored time).
        asked = every[0]["exposure"] if every else None
        if points and asked:
            quiet = min(points, key=lambda p: p["exposure"])
            drop = round(100 * (asked - quiet["exposure"]) / asked)
            plan["betterTime"] = {"leaveAt": quiet["leaveAt"], "label": quiet["label"],
                                  "exposureDropPercent": drop} if drop > 0 else None
            plan["timeline"] = points

    compact, facts = route_facts(plan, origin.name, dest.name)
    if slots.intent == "best_time":
        better = plan.get("betterTime")
        compact["bestTimeToLeave"] = (
            {"leaveAt": better["label"], "exposureDropPercent": better["exposureDropPercent"]} if better
            else {"leaveAt": plan["departure"]["label"], "note": "already the quietest time in the next 6 hours"})
        facts.add("number", 6)
    template = template_route(compact)
    if slots.intent == "best_time" and not plan.get("betterTime"):
        template = (f"Leaving at {plan['departure']['label']} is already the quietest time in the next 6 hours for this "
                    "trip. " + template)
    written = _write(message, compact, facts, template, use_llm)
    return {"intent": slots.intent, "context": slots.to_dict(), "places": places, "plan": plan, "facts": compact,
            **written}
