"""Slide charts and RESULTS.md for the 1,000-trip simulation (called by trip_simulation.py).

Charts are 1920x1080 PNG plus SVG, titles computed from the numbers, colors from the project palette:
Walk blue for the recommended route, Park orange for route length taken away, neutral gray for the
fastest route (the baseline).
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
WALK, PARK, BASE = "#2E6FD8", "#eb6834", "#7a7974"
SOURCE = ("Source: Seattle Police Department Crime Data (data.seattle.gov), OpenStreetMap routes (OSRM, Valhalla), "
          "CrimeRadar 1,000-trip simulation")
FIG_W, FIG_H, DPI = 12.8, 7.2, 150  # 1920 x 1080

plt.rcParams.update({
    "font.family": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 12, "text.color": INK, "axes.labelcolor": INK2, "xtick.color": MUTED, "ytick.color": MUTED,
    "xtick.labelcolor": INK2, "ytick.labelcolor": INK2, "svg.fonttype": "none",
})


def pretty(name: str) -> str:
    return name.title().replace("Slu/", "SLU/").replace("/Id", "/ID")


def _fmt(x, nd=0) -> str:
    return f"{x:,.{nd}f}"


def figure(title: str, subtitle: str, note: str | None = None):
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=DPI, facecolor=SURFACE)
    fig.text(0.05, 0.915, title, fontsize=22, fontweight="bold", color=INK)
    fig.text(0.05, 0.868, subtitle, fontsize=14, color=INK2)
    fig.text(0.05, 0.035, SOURCE, fontsize=10.5, color=MUTED)
    if note:
        fig.text(0.05, 0.065, note, fontsize=10.5, color=INK2)
    return fig


def style(ax, grid_axis="y"):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(length=0)
    ax.grid(axis=grid_axis, color=GRID, linewidth=1)
    ax.set_axisbelow(True)


def save(fig, out: Path, name: str):
    for ext in ("png", "svg"):
        fig.savefig(out / f"{name}.{ext}", dpi=DPI, facecolor=SURFACE)
    plt.close(fig)


# ---------------------------------------------------------------- charts

def chart_route_changes(df: pd.DataFrame, s: dict, out: Path):
    live = s["live"]
    ch = df[df.changed]
    fig = figure(
        f"CrimeRadar picked a different route on {live['changedPercent']:.0f}% of {s['tripsRouted']:,} trips",
        f"When it did, crime exposure fell {live['avgExposureDropPercentWhenChanged']:.0f}% on average for "
        f"{live['avgExtraMinutesWhenChanged']:.1f} extra minutes (balanced preference, walk lens)",
        "Each dot is one trip where the recommended route is not the fastest. Exposure: the risk model's "
        "expected walker crimes along the route at the hour of travel.")
    ax = fig.add_axes([0.08, 0.17, 0.86, 0.63])
    style(ax, "both")
    rng = np.random.default_rng(0)
    for mode, color, label in (("walk", WALK, "Walking trip"), ("bike", BASE, "Cycling trip")):
        g = ch[ch["mode"] == mode]
        ax.scatter(g.extra_min + rng.uniform(-0.04, 0.04, len(g)), g.exposure_drop_pct.astype(float), s=42,
                   color=color, edgecolor=SURFACE, linewidth=1.5, alpha=0.85, label=f"{label} ({len(g)})", zorder=3)
    mx, my = live["avgExtraMinutesWhenChanged"], live["avgExposureDropPercentWhenChanged"]
    ax.axvline(mx, color=AXIS, linewidth=1, zorder=1)
    ax.axhline(my, color=AXIS, linewidth=1, zorder=1)
    ax.annotate(f"average: +{mx:.1f} min, {my:.0f}% less exposure", (mx, 100), xytext=(8, -6),
                textcoords="offset points", fontsize=12, color=INK2, va="top",
                bbox={"boxstyle": "square,pad=0.3", "facecolor": SURFACE, "edgecolor": "none"}, zorder=5)
    ax.set_xlabel("Extra minutes compared with the fastest route", fontsize=13)
    ax.set_ylabel("Crime exposure drop (%)", fontsize=13)
    ax.set_xlim(left=-0.2)
    ax.set_ylim(0, 100)
    ax.legend(frameon=False, loc="upper right", fontsize=12)
    save(fig, out, "01_route_changes")


def chart_backtest(s: dict, out: Path):
    bt = s["backtest"]
    c = bt["changedTripsOnly"]
    rel = -c["relativeChangePercent"]
    lo, hi = sorted(-x for x in c["relativeChangePercentCI95"])
    fig = figure(
        f"Backtest: recommended routes passed {rel:.0f}% fewer real walker crimes",
        f"Model built only from data before {pd.Timestamp(bt['cutoff']):%b %-d, %Y}; crimes counted the next 12 months "
        f"on {bt['changedTrips']} changed trips (95% CI {lo:.0f}% to {hi:.0f}% fewer)",
        f"Counted: walk-lens reports within {s['settings']['matchRadiusM']} m of the route, same kind of day, within an hour "
        f"of passing. Whiskers: 95% bootstrap intervals. Fewer minus more: {c['netFewerMinusMorePercent']:+.0f} points "
        f"(95% CI {c['netFewerMinusMorePercentCI95'][0]:+.0f} to {c['netFewerMinusMorePercentCI95'][1]:+.0f}).")
    ax = fig.add_axes([0.08, 0.17, 0.38, 0.6])
    style(ax)
    vals = [c["fastestIncidentsPerTrip"], c["recommendedIncidentsPerTrip"]]
    cis = [c["fastestIncidentsPerTripCI95"], c["recommendedIncidentsPerTripCI95"]]
    x = np.arange(2)
    ax.bar(x, vals, width=0.42, color=[BASE, WALK], zorder=3)
    for i, (v, (a, b)) in enumerate(zip(vals, cis)):
        ax.plot([i, i], [a, b], color=INK2, linewidth=1.5, zorder=4)
        ax.text(i + 0.24, v, f"{v:.2f}", va="center", fontsize=15, fontweight="bold", color=INK)
    ax.set_xticks(x, ["Fastest route", "Recommended route"], fontsize=13)
    ax.set_ylabel("Actual walker crimes along the route, per trip", fontsize=12)
    ax.set_xlim(-0.5, 1.7)

    ax2 = fig.add_axes([0.56, 0.17, 0.38, 0.6])
    style(ax2, "x")
    parts = [("Fewer crimes", c["fewerPercent"], WALK), ("Same", c["samePercent"], "#d6d5ce"),
             ("More crimes", c["morePercent"], PARK)]
    left = 0.0
    for label, v, color in parts:
        ax2.barh(0, v - 0.3, left=left, height=0.32, color=color, zorder=3)
        if v >= 8:
            ax2.text(left + v / 2, 0.27, f"{label}\n{v:.0f}%", ha="center", va="bottom", fontsize=13, color=INK)
        left += v
    ax2.set_xlim(0, 100)
    ax2.set_ylim(-0.5, 1.0)
    ax2.set_yticks([])
    ax2.set_xlabel("Share of changed trips: recommended vs fastest route (%)", fontsize=12)
    ax2.text(0, -0.42, "\"Same\" is mostly trips with no crime on either route.", fontsize=11.5, color=INK2)
    save(fig, out, "02_backtest")


def chart_neighborhood_shift(table: pd.DataFrame, s: dict, out: Path):
    f = s["fairness"]
    t = table[table.neighborhood != "OUTSIDE"]
    avoided = t.nsmallest(8, "delta_km")
    gained = t.nlargest(5, "delta_km").iloc[::-1]
    rows = pd.concat([gained, avoided.iloc[::-1]]).iloc[::-1].reset_index(drop=True)
    fig = figure(
        f"Top 3 neighborhoods hold {f['top3ShareOfAvoidedKmPercent']:.0f}% of the route length detours avoid",
        f"Recommended minus fastest route length over {s['tripsRouted']:,} trips (km). {f['kmAvoidedTotal']:.0f} km "
        f"move in total, {100 * f['kmAvoidedTotal'] / t.fastest_km.sum():.1f}% of all route length",
        "Neighborhood: the police neighborhood most reports in each ~220 m grid cell carry. "
        "Labels show walk-lens reports in the last 12 months.")
    ax = fig.add_axes([0.30, 0.19, 0.62, 0.62])
    style(ax, "x")
    y = np.arange(len(rows))[::-1]
    colors = [PARK if v < 0 else WALK for v in rows.delta_km]
    ax.barh(y, rows.delta_km, height=0.55, color=colors, zorder=3)
    ax.axvline(0, color=INK2, linewidth=1, zorder=4)
    ax.set_yticks(y, [f"{pretty(n)}  ({r:,})" for n, r in zip(rows.neighborhood, rows.walk_reports_12m)], fontsize=12)
    span = max(abs(rows.delta_km).max(), 1)
    for yi, v in zip(y, rows.delta_km):
        ax.text(v + (0.015 * span if v >= 0 else -0.015 * span), yi, f"{v:+.1f}", va="center",
                ha="left" if v >= 0 else "right", fontsize=11.5, color=INK2)
    ax.set_xlim(-span * 1.25, span * 1.25)
    ax.set_xlabel("Change in route length, km (orange: less, blue: more)", fontsize=12)
    save(fig, out, "03_neighborhood_shift")


def chart_by_origin(s: dict, out: Path):
    tiers = s["fairness"]["byOriginCrimeLevel"]
    order = [t for t in ("high", "middle", "low") if t in tiers]
    hi, lo = tiers.get("high", {}), tiers.get("low", {})
    pays = hi.get("avgExtraMinutesAllTrips", 0) - lo.get("avgExtraMinutesAllTrips", 0)
    verdict = "pay about the same extra time" if abs(pays) < 0.15 else ("pay more extra time" if pays > 0 else
                                                                       "pay less extra time")
    fig = figure(
        f"High-crime starts {verdict}, but keep more risk",
        "Trips grouped by their start neighborhood's walker-crime level (thirds of neighborhoods by walk-lens "
        "reports, last 12 months)",
        "Left: average extra minutes over all trips, with 95% bootstrap intervals. Right: share of trips whose route "
        "is rated high risk, before and after the recommendation.")
    labels = [f"{t.title()}-crime\n({tiers[t]['trips']} trips)" for t in order]
    ax = fig.add_axes([0.08, 0.17, 0.38, 0.6])
    style(ax)
    v = [tiers[t]["avgExtraMinutesAllTrips"] for t in order]
    ci = [tiers[t]["avgExtraMinutesAllTripsCI95"] for t in order]
    x = np.arange(len(order))
    ax.bar(x, v, width=0.42, color=WALK, zorder=3)
    for i, (val, (a, b)) in enumerate(zip(v, ci)):
        ax.plot([i, i], [a, b], color=INK2, linewidth=1.5, zorder=4)
        ax.text(i + 0.24, val, f"{val:.2f}", va="center", fontsize=14, fontweight="bold")
    ax.set_xticks(x, labels, fontsize=12)
    ax.set_ylabel("Average extra minutes per trip", fontsize=12)
    ax.set_xlim(-0.5, len(order) - 0.3)

    ax2 = fig.add_axes([0.56, 0.17, 0.38, 0.6])
    style(ax2)
    w = 0.3
    before = [tiers[t]["fastestRouteHighLevelPercent"] for t in order]
    after = [tiers[t]["recommendedRouteHighLevelPercent"] for t in order]
    ax2.bar(x - w / 2 - 0.01, before, width=w, color=BASE, label="Fastest route", zorder=3)
    ax2.bar(x + w / 2 + 0.01, after, width=w, color=WALK, label="Recommended route", zorder=3)
    for i, (a, b) in enumerate(zip(before, after)):
        ax2.text(i - w / 2, a + 0.3, f"{a:.0f}%", ha="center", va="bottom", fontsize=12, color=INK2)
        ax2.text(i + w / 2, b + 0.3, f"{b:.0f}%", ha="center", va="bottom", fontsize=12, color=INK2)
    ax2.set_xticks(x, labels, fontsize=12)
    ax2.set_ylabel("Trips on a high-risk route (%)", fontsize=12)
    ax2.legend(frameon=False, loc="upper right", fontsize=12)
    save(fig, out, "04_fairness_by_origin")


def charts(df: pd.DataFrame, summary: dict, table: pd.DataFrame, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    chart_route_changes(df, summary, out)
    if summary["backtest"].get("changedTripsOnly"):
        chart_backtest(summary, out)
    chart_neighborhood_shift(table, summary, out)
    chart_by_origin(summary, out)


# ---------------------------------------------------------------- RESULTS.md

def _ci(pair, nd=0, suffix="") -> str:
    a, b = pair
    return f"{a:.{nd}f}{suffix} to {b:.{nd}f}{suffix}"


# South Seattle, West Seattle and the Chinatown/International District: areas with many lower-income and
# immigrant residents, where steering people away has the most potential for harm.
SOUTH_AND_CID = {
    "CHINATOWN/INTERNATIONAL DISTRICT", "HIGH POINT", "HIGHLAND PARK", "GEORGETOWN", "SOUTH PARK", "RAINIER BEACH",
    "RAINIER VIEW", "NORTH BEACON HILL", "MID BEACON HILL", "SOUTH BEACON HILL", "COLUMBIA CITY", "NORTH DELRIDGE",
    "SOUTH DELRIDGE", "ROXHILL/WESTWOOD/ARBOR HEIGHTS", "PIGEON POINT", "MOUNT BAKER", "NEW HOLLY",
    "BRIGHTON/DUNLAP", "CLAREMONT/RAINIER VISTA", "GENESEE", "JUDKINS PARK/NORTH BEACON HILL", "SODO",
}


def _equity_line(fair: dict) -> str:
    av = [r["neighborhood"] for r in fair["mostAvoided"] if r["neighborhood"] in SOUTH_AND_CID]
    ga = [r["neighborhood"] for r in fair["mostGained"] if r["neighborhood"] in SOUTH_AND_CID]
    names = lambda xs: ", ".join(pretty(x) for x in xs)  # noqa: E731
    text = ""
    if av:
        text = (f"- {len(av)} of the {len(fair['mostAvoided'])} most avoided neighborhoods ({names(av)}) are in South or West "
                "Seattle or the Chinatown/International District, areas with many lower-income and immigrant residents. ")
        if ga:
            text += f"Some neighborhoods like these also gain route length ({names(ga)}), so it is not one-directional. "
        text += ("Steering walkers away, even slightly, can reinforce stigma and take foot traffic from local businesses. ")
    else:
        text = "- None of the most avoided neighborhoods is in South Seattle or the Chinatown/International District. "
    return text + ("Police reports also reflect where police patrol and where people report, not only where crime happens. "
                   "The app should keep saying that a low score means fewer reports, not safety, and should never label a "
                   "neighborhood as a whole.")


def results_md(s: dict, out: Path):
    live, bt, fair, smp, rt = s["live"], s["backtest"], s["fairness"], s["sample"], s["routing"]
    c, a = bt.get("changedTripsOnly", {}), bt["allTrips"]
    mv = bt.get("modelValidity", {})
    tiers = fair["byOriginCrimeLevel"]
    routing = ("local OSRM (foot and bicycle profiles) on a BBBike Seattle OpenStreetMap extract"
               if rt["local"] else f"the public FOSSGIS servers ({rt['osrmUrl']}), throttled to 1 request per second")
    safer = ("with the Valhalla \"safer detour\" (local Valhalla, exclude_polygons around the riskiest blocks)"
             if rt["saferDetour"] else "without the Valhalla safer detour (Valhalla was not available)")
    sig = (a["differencePerTripCI95"][1] < 0)
    avoided = ", ".join(f"{pretty(r['neighborhood'])} ({r['kmLess']:.1f} km less)" for r in fair["mostAvoided"][:5])
    gained = ", ".join(f"{pretty(r['neighborhood'])} (+{r['kmMore']:.1f} km)" for r in fair["mostGained"][:5])
    hq = mv.get("actualIncidentsPerTripByPredictedQuintile", [])
    lines = [
        "# 1,000-trip simulation: does CrimeRadar's route scoring help?",
        "",
        f"Generated by `backend/eval/trip_simulation.py --trips {s['tripsRequested']} --seed {s['seed']}` on "
        f"{s['generatedAt'][:10]}. Every number below comes from `summary.json`; rerun the script to refresh it.",
        "",
        "## Headline",
        "",
        f"- **The recommendation changed on {live['changedPercent']:.0f}% of trips** "
        f"({live['changedTrips']} of {live['trips']:,}). On the rest, the fastest route was already the best choice.",
        f"- **Crime exposure fell {live['avgExposureDropPercentAllTrips']:.0f}% per trip on average** "
        f"({live['avgExposureDropPercentWhenChanged']:.0f}% on the trips where the route changed; "
        f"{live['totalExposureDropPercent']:.0f}% of all exposure across the {live['trips']:,} trips).",
        f"- **It cost {live['avgExtraMinutesAllTrips']:.1f} extra minutes per trip on average** "
        f"({live['avgExtraMinutesWhenChanged']:.1f} min when the route changed, never more than "
        f"{live['maxExtraMinutes']:.0f} min; the fastest routes averaged {live['avgFastestMinutes']:.0f} min).",
    ]
    if c:
        lines.append(
            f"- **Backtest: on the {bt['changedTrips']} trips where a model built only from data before "
            f"{bt['cutoff']} changed the route, the recommended route passed {-c['relativeChangePercent']:.0f}% fewer "
            f"real walker crimes over the next 12 months** ({c['recommendedIncidentsPerTrip']:.2f} vs "
            f"{c['fastestIncidentsPerTrip']:.2f} per trip; 95% CI {_ci(sorted(-x for x in c['relativeChangePercentCI95']))}% "
            f"fewer). Across all {bt['trips']:,} trips that is {-a['relativeChangePercent']:.0f}% fewer "
            f"(95% CI {_ci(sorted(-x for x in a['relativeChangePercentCI95']))}%)"
            + (", a difference clearly larger than chance." if sig else ", which is not clearly different from chance."))
    lines += [
        f"- **Fairness:** detours move only {fair['kmAvoidedTotal']:.0f} km of route length between neighborhoods, but "
        "the benefit is smallest where risk is highest (see below).",
        "",
        "## What we ran",
        "",
        f"- **Trips:** {smp['walkTrips']} walking (straight line 0.5 to 3 km, median {smp['medianStraightKm'].get('walk', 0)} km) "
        f"and {smp['bikeTrips']} cycling (1 to 5 km, median {smp['medianStraightKm'].get('bike', 0)} km). Start and end points "
        f"are block-level locations of police reports in the {smp['activeBlocks']:,} grid cells with at least "
        f"{s['settings']['minCellReports']} reports of any kind since 2024 (a proxy for blocks where people are); origins are "
        f"uniform over those cells, so quiet residential areas are well represented. Departures fall on random days between "
        f"{bt['futureWindow']['from']} and {bt['futureWindow']['to']} ({smp['weekdayPercent']:.0f}% weekdays) in all "
        f"{smp['hoursCovered']} hours, weighted toward daytime like travel surveys ({smp['nightPercent']:.0f}% between 8pm and 5am). "
        "The sample is saved in `sample.csv` and is the same for the same seed.",
        f"- **Pipeline:** the real `plan_trip` (preference balanced, lens walk) for each trip: OSRM routes and alternatives, "
        f"via-point detours, {'the Valhalla safer detour' if rt['saferDetour'] else 'no safer detour'}, scoring and the recommendation rules. "
        f"Routing: {routing}, {safer}. {s['tripsRouted']:,} of {s['tripsRequested']:,} trips routed; "
        f"{rt.get('requests') or 0:,} routing requests.",
        f"- **Live model:** history {s['liveModel']['history']['from']} to {s['liveModel']['history']['to']} (what the app uses today).",
        f"- **Backtest model:** the same code built only from incidents before {bt['cutoff']} "
        f"(history {bt['modelHistory']['from']} to {bt['modelHistory']['to']}). The same trips were planned with it, then we counted "
        f"the {bt['futureWindow']['walkLensReportsWithKnownTimeAndLocation']:,} located walk-lens reports with a known time from "
        f"{bt['futureWindow']['from']} to {bt['futureWindow']['to']} that fall {bt['matchRule']}. "
        "Confidence intervals: 5,000 bootstrap resamples of trips.",
        "",
        "## What the app does (live model)",
        "",
        "| | All trips | Trips where the route changed |",
        "| --- | --- | --- |",
        f"| Trips | {live['trips']:,} | {live['changedTrips']} ({live['changedPercent']:.0f}%) |",
        f"| Average exposure drop | {live['avgExposureDropPercentAllTrips']:.1f}% | {live['avgExposureDropPercentWhenChanged']:.1f}% "
        f"(median {live['medianExposureDropPercentWhenChanged']:.0f}%) |",
        f"| Average extra minutes | {live['avgExtraMinutesAllTrips']:.2f} | {live['avgExtraMinutesWhenChanged']:.2f} "
        f"(median {live['medianExtraMinutesWhenChanged']:.1f}) |",
        "",
        f"- The safer detour (Valhalla) was offered on {live['saferDetourAvailablePercent']:.0f}% of trips and recommended on "
        f"{live['saferDetourUsedPercent']:.0f}%, which is {live['saferDetourShareOfChanges']:.0f}% of all changed recommendations; "
        "the rest came from OSRM alternatives and via-point detours.",
        f"- Of the trips whose fastest route was rated high risk, {live['highToLowerPercent']:.0f}% got a recommended route "
        "rated elevated or low.",
        "- By mode: " + "; ".join(f"{m} {v['changedPercent']:.0f}% changed, {v['avgExposureDropPercentAllTrips']:.0f}% "
                                  "average exposure drop" for m, v in live["byMode"].items()) + ".",
        "",
        "## Backtest: did recommended routes actually pass fewer crimes?",
        "",
    ]
    if c:
        lines += [
            "| Trips where the backtest model changed the route | Fastest | Recommended |",
            "| --- | --- | --- |",
            f"| Actual walker crimes per trip (95% CI) | {c['fastestIncidentsPerTrip']:.2f} ({_ci(c['fastestIncidentsPerTripCI95'], 2)}) "
            f"| {c['recommendedIncidentsPerTrip']:.2f} ({_ci(c['recommendedIncidentsPerTripCI95'], 2)}) |",
            f"| Per km of route | {c['fastestIncidentsPerKm']:.2f} | {c['recommendedIncidentsPerKm']:.2f} |",
            "",
            f"- On {c['fewerPercent']:.0f}% of these trips (95% CI {_ci(c['fewerPercentCI95'])}%) the recommended route had fewer "
            f"actual incidents, on {c['morePercent']:.0f}% it had more, and on {c['samePercent']:.0f}% the same number (usually zero "
            f"on both). Net {c['netFewerMinusMorePercent']:+.0f} points (95% CI {_ci(c['netFewerMinusMorePercentCI95'])}).",
            f"- The model predicted a {c['predictedExposureDropPercent']:.0f}% exposure drop on these trips; the actual drop in "
            f"crimes passed was {-c['relativeChangePercent']:.0f}%. They cost {c['avgExtraMinutes']:.1f} extra minutes on average.",
        ]
    if mv:
        lines.append(
            f"- The model ranks routes well: across fastest routes, predicted exposure and actual future crimes have a Spearman "
            f"correlation of {mv['spearmanPredictedVsActual']:.2f}. Routes in the lowest fifth of predicted exposure passed "
            f"{hq[0]:.2f} actual crimes per trip; the highest fifth passed {hq[-1]:.2f}.")
    lines += [
        "",
        "## Fairness",
        "",
        f"- **Which neighborhoods recommended routes avoid:** {avoided}. **Which they add:** {gained}. "
        f"The shifts are small: {fair['kmAvoidedTotal']:.0f} km in total, and no neighborhood's share of route length changes by "
        f"more than {max(abs(r['shareFastestPercent'] - r['shareRecommendedPercent']) for r in fair['mostAvoided'] + fair['mostGained']):.1f} "
        "percentage points.",
        f"- **Concentration:** the top 3 avoided neighborhoods hold {fair['top3ShareOfAvoidedKmPercent']:.0f}% of the avoided "
        f"length and the top 5 hold {fair['top5ShareOfAvoidedKmPercent']:.0f}%, spread over {fair['neighborhoods']} neighborhoods, "
        "so detours are not piling onto one or two places. High-crime neighborhoods (the top third by walk-lens reports) carry "
        f"{fair['highCrimeShareOfRouteKm']['fastestPercent']:.0f}% of fastest-route length and "
        f"{fair['highCrimeShareOfRouteKm']['recommendedPercent']:.0f}% of recommended-route length.",
        "- **Extra minutes by where the trip starts:**",
        "",
        "| Origin neighborhood crime level | Trips | Route changed | Extra min per trip (95% CI) | Exposure drop | On a high-risk route: fastest → recommended |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for t in ("high", "middle", "low"):
        if t in tiers:
            g = tiers[t]
            lines.append(f"| {t.title()} | {g['trips']} | {g['changedPercent']:.0f}% | {g['avgExtraMinutesAllTrips']:.2f} "
                         f"({_ci(g['avgExtraMinutesAllTripsCI95'], 2)}) | {g['avgExposureDropPercentAllTrips']:.0f}% | "
                         f"{g['fastestRouteHighLevelPercent']:.0f}% → {g['recommendedRouteHighLevelPercent']:.0f}% |")
    if "high" in tiers and "low" in tiers:
        h, lw = tiers["high"], tiers["low"]
        lines += [
            "",
            f"- **What looks unfair, plainly:** trips that start in high-crime neighborhoods do not pay more time "
            f"({h['avgExtraMinutesAllTrips']:.2f} vs {lw['avgExtraMinutesAllTrips']:.2f} min), but they get less out of the feature. "
            f"{h['fastestRouteHighLevelPercent']:.0f}% of them start on a high-risk route and "
            f"{h['stillHighWhenFastestHighPercent'] or 0:.0f}% of those are still on one after the recommendation "
            f"(middle-crime starts: {tiers.get('middle', {}).get('stillHighWhenFastestHighPercent') or 0:.0f}%, low-crime starts: "
            f"{lw.get('stillHighWhenFastestHighPercent') or 0:.0f}%), because when a whole area is busy there is often no "
            "lower-risk street within the balanced detour limit (25% of the trip, at most 5 minutes on foot). The people "
            "most exposed get relatively less relief.",
            _equity_line(fair),
        ]
    lines += [
        "",
        "## Limitations",
        "",
        "- **Redacted locations:** the city hides the location of about 40% of walk-lens reports (for example sexual "
        "offenses) to protect victims. Neither the model nor the backtest can see them, so both undercount, and the "
        "missing crimes may not be spread like the visible ones.",
        "- **Reporting delays:** 91% of reports arrive within 14 days, so the last weeks of the backtest window are slightly "
        "incomplete, and the backtest model was built with today's copy of pre-cutoff data, which includes a few late reports "
        "it would not have had on the cutoff date.",
        "- **The grid model:** risk is per ~220 m x 225 m cell, lightly blurred, by weekday/weekend and hour. Two parallel "
        "streets in the same cell look identical, so many detours cannot help, and the 60 m counting radius can touch "
        "crimes on a neighbouring street.",
        "- **Reported crime is not risk to you:** the counts measure reports near a route at that time of day over a year, not "
        "the chance that one traveller is harmed. A trip passing one fewer report per year is a small absolute change.",
        "- **Synthetic travellers:** trips start and end at report locations in active cells, with assumed hour weights and an "
        "80/20 walk/bike split, not real travel data. Cycling trips use the walk lens with the model's lower vulnerability "
        "weight. The sampling frame used all years of report locations (only to pick places, not for scoring).",
        "- **Routing:** OpenStreetMap routes from OSRM and Valhalla; their speed assumptions set the minutes. Results depend on the "
        "extract date (BBBike, weekly).",
        "",
        "## Files",
        "",
        "- `summary.json`: every number above. `trips.csv`: one row per synthetic trip (no personal data). `sample.csv`: the "
        "sampled trips before routing. `neighborhood_shift.csv`: route length by neighborhood, fastest vs recommended.",
        "- Charts (1920x1080 PNG and SVG): `01_route_changes`, `02_backtest`, `03_neighborhood_shift`, `04_fairness_by_origin`.",
        "",
    ]
    (out / "RESULTS.md").write_text("\n".join(lines))
