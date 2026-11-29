"""Writing the answer: a template built only from facts (always available), or the local model
told to use only the facts, then checked by the number checker."""

from __future__ import annotations

import json

from . import llm

MODE_WORD = {"walk": "walking", "bike": "biking"}
ANSWER_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}

SYSTEM = (
    "You are CrimeRadar's trip assistant for Seattle. Answer in 2 to 4 short, plain sentences.\n"
    "Rules:\n"
    "1. Use ONLY numbers, times and route names that appear in FACTS. Never estimate, round differently or "
    "invent a number. If FACTS has no number for something, say it without a number.\n"
    "2. Lead with the recommendation and the main trade-off (minutes vs. fewer reports).\n"
    "3. Talk about police reports along the route at that time, never about a neighborhood or its people being "
    "dangerous, bad or unsafe.\n"
    "4. Say 'lower crime exposure' or 'fewer reports', never 'X% safer', 'safe' or 'dangerous'.\n"
    "5. If FACTS has bestTimeToLeave, answer that first.\n"
    "6. Mention one data limit from dataLimits in a few words.\n"
    "7. No lists, no markdown, no greetings."
)


def template_route(facts: dict) -> str:
    trip, routes = facts["trip"], facts["routes"]
    best = next(r for r in routes if r["id"] == facts["recommendedRoute"])
    parts = [f"Take {best['id']}: about {best['minutes']} min of {MODE_WORD.get(trip['mode'], 'walking')}, "
             f"arriving around {best['arriveAt']}."]
    parts.append(facts["whyRecommended"])
    n = best.get("reportsAlongRoute")
    if n is not None:
        what = facts["reportTypeCounted"]
        common = best.get("commonReports") or []
        tail = f", mostly {common[0].lower()}" if common and n > 0 else ""
        reports = "report" if n == 1 else "reports"
        verb = "was" if n == 1 else "were"
        parts.append(f"In the last 12 months, {n} {reports} of {what} {verb} made along it at this kind of time{tail}.")
    later = facts.get("leaveLaterOption")
    if later:
        parts.append(f"Leaving at {later['leaveAt']} would cut exposure on this route by {later['exposureDropPercent']}%.")
    limits = [n for n in facts["dataLimits"] if "hides the location" in n] or facts["dataLimits"][-1:]
    parts.append(limits[0])
    return " ".join(parts)


def template_area(facts: dict) -> str:
    level = {"low": "lower than most of the city", "elevated": "above average", "high": "among the busiest in the city"}
    common = facts["commonReports"]
    tail = f", mostly {common[0].lower()}" if common and facts["reportsNearby"] else ""
    return (f"Around {facts['place']} at {facts['time']} on a {facts['dayType']}, reports of {facts['reportTypeCounted']} "
            f"are {level[facts['level']]} (score {facts['score']} out of 100). "
            f"{facts['reportsNearby']} {'was' if facts['reportsNearby'] == 1 else 'were'} made within {facts['radiusM']} m in the last 12 months at this kind of time{tail}. "
            f"The busiest hour there is {facts['busiestHour']} and the quietest is {facts['quietestHour']}. "
            f"{facts['dataLimits'][-1]}")


def template_parking(facts: dict) -> str:
    best = facts["spots"][0]
    parts = [f"Park at {best['id']}, {best['name']}: {best['reason']}."]
    if len(facts["spots"]) > 1:
        alt = facts["spots"][1]
        parts.append(f"Next best is {alt['id']}, {alt['name']} ({alt['walkMinutes']} min walk).")
    parts.append(f"I compared {facts['lotsCompared']} spots for {facts['arrive']} to {facts['leave']}.")
    parts.append(facts["dataLimits"][-1])
    return " ".join(parts)


PARKING_RULE = ("\nThis is a parking question: recommend the first spot (P1) with its reason, mention one alternative, "
                "and use spot names exactly as given.")
AREA_RULE = ("\nThis is a question about one place, not a trip: describe how busy it is for reports at that time, "
             "using level, reportsNearby, busiestHour and quietestHour. Give no departure advice.")


def write_llm(question: str, facts: dict, feedback: str | None = None, previous: str | None = None) -> str:
    system = SYSTEM + (AREA_RULE if "place" in facts and "routes" not in facts else "") + \
        (PARKING_RULE if "spots" in facts else "")
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": f"QUESTION: {question}\nFACTS: {json.dumps(facts, ensure_ascii=False)}"}]
    if feedback and previous:
        messages += [{"role": "assistant", "content": previous},
                     {"role": "user", "content": f"Rewrite it. {feedback}. Use only FACTS."}]
    out = llm.chat_json(messages, ANSWER_SCHEMA, temperature=0.3, timeout=45, max_tokens=300)
    text = str(out.get("answer", "")).strip()
    if not text:
        raise llm.LLMUnavailable("the model returned an empty answer")
    return text
