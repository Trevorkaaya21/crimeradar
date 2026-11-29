"""Which route to recommend and why.

Rules: never recommend a slower route unless it fits the detour limit for the travel mode and
preference AND cuts crime exposure by a meaningful amount (`gain`). Every answer is explained in
one sentence. The shared cases in backend/tests/fixtures/route-rules-cases.json pin the behaviour.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Detour limits: (max fraction of the fastest time, max extra seconds); gain = minimum exposure drop.
PRESETS: dict[str, dict] = {
    "fastest": {"walk": (0.0, 0), "bike": (0.0, 0), "car": (0.0, 0), "gain": 0.15},
    "balanced": {"walk": (0.25, 300), "bike": (0.20, 360), "car": (0.20, 480), "gain": 0.15},
    "safer": {"walk": (0.50, 600), "bike": (0.40, 720), "car": (0.40, 900), "gain": 0.10},
}
PREFERENCES = tuple(PRESETS)
MODE_LABEL = {"walk": "walking", "bike": "cycling", "car": "driving"}


@dataclass
class RouteInput:
    id: str
    duration: float
    distance: float
    exposure: float | None


def _valid(v) -> bool:
    return isinstance(v, (int, float)) and v == v and v >= 0 and v != float("inf")


def pct(fraction: float) -> int:
    """Percent rounded half up (12.5% -> 13%), like the app's JavaScript Math.round."""
    return math.floor(fraction * 100 + 0.5)


def minutes(seconds: float) -> str:
    m = math.floor(seconds / 60 + 0.5)
    return "under 1 min" if m < 1 else f"{m} min"


def recommend(routes: list[RouteInput], mode: str = "walk", preference: str = "balanced") -> dict:
    preset = PRESETS.get(preference, PRESETS["balanced"])
    fraction, max_extra = preset.get(mode, preset["walk"])
    valid = sorted(
        (RouteInput(r.id, r.duration, r.distance, r.exposure if _valid(r.exposure) else None)
         for r in routes if r.id and r.duration > 0 and r.distance > 0),
        key=lambda r: (r.duration, r.distance, r.id))
    if not valid:
        return {"recommendedId": None, "fastestId": None, "lowestExposureId": None, "preference": preference,
                "maximumAllowedSeconds": None, "explanation": "No valid routes available for the selected travel mode.",
                "routes": []}
    fastest = valid[0]
    max_seconds = fastest.duration + min(fastest.duration * fraction, max_extra)
    eligible = [r for r in valid if r.duration <= max_seconds]

    def lowest_of(items):
        low = None
        for r in items:
            if r.exposure is not None and (low is None or low.exposure is None or r.exposure < low.exposure):
                low = r
        return low

    def improvement(route) -> float:
        fe = fastest.exposure
        return 0.0 if not fe or route.exposure is None else (fe - route.exposure) / fe

    fe = fastest.exposure
    lowest = lowest_of(eligible)

    def meaningful(r) -> bool:
        return (r is not None and r.exposure is not None and fe is not None
                and r.exposure < fe and r.exposure <= fe * (1 - preset["gain"]))

    label = MODE_LABEL.get(mode, "walking")
    recommended = fastest
    if fe is None:
        explanation = "Recommended the fastest route because its crime exposure could not be evaluated."
    elif meaningful(lowest):
        recommended = lowest
        if math.floor((lowest.duration - fastest.duration) / 60 + 0.5) < 1:
            explanation = (f"This {label} route takes about the same time as the fastest option "
                           f"({minutes(lowest.duration)}) and has {pct(improvement(lowest))}% lower crime exposure.")
        else:
            explanation = (f"This {label} route adds {minutes(lowest.duration - fastest.duration)} to the fastest "
                           f"option ({minutes(lowest.duration)} instead of {minutes(fastest.duration)}) and has "
                           f"{pct(improvement(lowest))}% lower crime exposure.")
    elif len(valid) == 1:
        explanation = f"Only one {label} route was found for this trip, so it is recommended."
    elif all(r.exposure == 0 for r in valid):
        explanation = "No crime is predicted along any of these routes, so the fastest route is recommended."
    else:
        overall = lowest_of(valid)
        if overall is not None and overall not in eligible and meaningful(overall):
            explanation = (f"The fastest route is recommended. A route with {pct(improvement(overall))}% "
                           f"lower crime exposure exists, but it takes {minutes(overall.duration)}, over your limit "
                           f"of {minutes(max_seconds)}.")
        elif lowest is not None and lowest is not fastest and lowest.exposure is not None and lowest.exposure < fe:
            explanation = ("The fastest route is recommended. Other routes within your time limit are only "
                           f"{pct(improvement(lowest))}% lower in crime exposure, below the "
                           f"{pct(preset['gain'])}% needed to be worth a detour.")
        elif (overall is not None and overall.exposure is not None and overall.exposure < fe
              and overall not in eligible):
            explanation = (f"The fastest route is recommended. A route with {pct(improvement(overall))}% lower crime "
                           f"exposure exists, but it takes {minutes(overall.duration)}, over your limit of "
                           f"{minutes(max_seconds)}, and {pct(improvement(overall))}% is below the "
                           f"{pct(preset['gain'])}% needed to be worth a detour.")
        elif any(r.exposure is None for r in eligible):
            explanation = ("The fastest route is recommended. Some other routes within your time limit could not be "
                           "scored, and none of the scored ones has lower crime exposure.")
        else:
            explanation = "The fastest route also has the lowest crime exposure, so there is no reason to detour."

    out_routes = []
    for r in routes:
        exp = r.exposure if _valid(r.exposure) else None
        out_routes.append({
            "id": r.id, "exposure": exp, "withinLimit": r.duration <= max_seconds,
            "vsFastestPercent": (100 * (exp - fe) / fe) if exp is not None and fe else None,
        })
    return {"recommendedId": recommended.id, "fastestId": fastest.id, "lowestExposureId": lowest.id if lowest else None,
            "preference": preference, "maximumAllowedSeconds": max_seconds, "explanation": explanation,
            "routes": out_routes}
