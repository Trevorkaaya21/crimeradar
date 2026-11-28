"""Presentation charts for the showcase, drawn from the gold tables in the DuckDB warehouse.

Each chart is saved as a 1920x1080 PNG (for slides) and an SVG (for the poster) in
presentation/charts/. Titles state the finding and are computed from the data, so a rerun after
`make refresh` updates the numbers.
"""

from __future__ import annotations

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import patheffects  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, ListedColormap  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

from . import config  # noqa: E402

# Chart chrome and colors (validated for color-blind readers; see docs/data-pipeline.md).
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
FOOTPRINT = "#ecebe6"  # map background: where any report happened
LENS_COLOR = {"walk": "#2a78d6", "park": "#eb6834", "home": "#1baf7a", "other": "#c3c2b7"}
LENS_NAME = {"walk": "Walk", "park": "Park", "home": "Home", "other": "Other"}
LENS_HELP = {
    "walk": "crimes that can happen to a person on foot",
    "park": "crimes against parked cars",
    "home": "burglary",
    "other": "everything else",
}
BLUES = LinearSegmentedColormap.from_list(
    "crimeradar_blues", ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
)
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SOURCE = "Source: Seattle Police Department Crime Data (data.seattle.gov), CrimeRadar analysis"
FIG_W, FIG_H, DPI = 12.8, 7.2, 150  # 1920 x 1080 pixels

plt.rcParams.update({
    "font.family": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 12,
    "text.color": INK,
    "axes.labelcolor": INK2,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelcolor": INK2,
    "ytick.labelcolor": INK2,
    "svg.fonttype": "none",
})


# ---------- helpers ----------

def hour_label(hour: int) -> str:
    suffix = "am" if hour < 12 else "pm"
    return f"{hour % 12 or 12}{suffix}"


def pretty(name: str) -> str:
    return name.title().replace("Slu/", "SLU/").replace("/Id", "/ID")


def month_span(start, end_exclusive) -> str:
    last = end_exclusive - np.timedelta64(1, "D") if isinstance(end_exclusive, np.datetime64) else end_exclusive
    return f"{start:%b %Y} to {last:%b %Y}"


def figure(title: str, subtitle: str, note: str | None = None):
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=DPI, facecolor=SURFACE)
    fig.text(0.05, 0.915, title, fontsize=24, fontweight="bold", color=INK)
    fig.text(0.05, 0.868, subtitle, fontsize=14, color=INK2)
    fig.text(0.05, 0.035, SOURCE, fontsize=10.5, color=MUTED)
    if note:
        fig.text(0.05, 0.065, note, fontsize=10.5, color=INK2)
    return fig


def pixel_axes(fig, rect):
    """Axes whose data units are output pixels, so corner radii and bar heights are exact."""
    ax = fig.add_axes(rect)
    ax.set_xlim(0, rect[2] * FIG_W * DPI)
    ax.set_ylim(0, rect[3] * FIG_H * DPI)
    ax.axis("off")
    return ax


def rounded_bar(ax, x, y, width, height, color, radius=8, square_left=False):
    if width <= 0:
        return
    r = min(radius, width / 2, height / 2)
    ax.add_patch(FancyBboxPatch((x, y), width, height, boxstyle=f"round,pad=0,rounding_size={r}",
                                linewidth=0, facecolor=color))
    if square_left:
        ax.add_patch(Rectangle((x, y), min(r, width), height, linewidth=0, facecolor=color))


def quiet_axes(ax, grid: str = "y"):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(length=0, labelsize=12, pad=8)
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=1, linestyle="-")
    ax.set_axisbelow(True)


def save(fig, name: str, log) -> None:
    out = config.charts_dir()
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / f"{name}.png", dpi=DPI, facecolor=SURFACE)
    fig.savefig(out / f"{name}.svg", facecolor=SURFACE)
    plt.close(fig)
    log(f"  {name}.png / .svg")


# ---------- charts ----------

def lens_mix(con, span, log):
    rows = con.execute("select lens, incidents, share from agg_lens_mix").fetchall()
    data = {lens: (n, share) for lens, n, share in rows}
    order = [lens for lens in ("walk", "park", "home", "other") if lens in data]
    total = sum(n for n, _ in data.values())
    walk_share = data["walk"][1]

    fig = figure(f"{1 - walk_share:.0%} of Seattle crime reports can't happen to someone walking",
                 f"{total:,} reports from {span}, split by what they put at risk")

    # One whole split into parts: a tall segmented bar, its share printed inside each block.
    bar = pixel_axes(fig, [0.05, 0.66, 0.90, 0.09])
    width_px, height_px, gap = bar.get_xlim()[1], 56, 4
    x = 0.0
    for lens in order:
        w = data[lens][1] * width_px
        rounded_bar(bar, x, 20, w - gap, height_px, LENS_COLOR[lens], radius=8)
        if w > 90:
            text_color = INK if lens == "other" else "#ffffff"
            bar.text(x + 16, 20 + height_px / 2, f"{data[lens][1]:.0%}", color=text_color,
                     fontsize=17, fontweight="bold", va="center")
        x += w

    # Legend in block order, names only (the blocks carry the numbers).
    legend_y = 0.60
    x_fig = 0.05
    for lens in order:
        fig.patches.append(FancyBboxPatch((x_fig, legend_y - 0.008), 0.011, 0.02, boxstyle="round,pad=0,rounding_size=0.002",
                                          transform=fig.transFigure, facecolor=LENS_COLOR[lens], linewidth=0))
        label = fig.text(x_fig + 0.017, legend_y, f"{LENS_NAME[lens]}: {LENS_HELP[lens]}", fontsize=12.5,
                         color=INK2, va="center")
        fig.canvas.draw()
        x_fig = fig.transFigure.inverted().transform(label.get_window_extent().get_points())[1][0] + 0.03

    # What the walk share is made of: ranked bars, one series in the walk color.
    breakdown = con.execute("""
        select offense, count(*) as n
        from fct_incidents, analysis_window w
        where lens = 'walk' and offense_at >= w.window_start and offense_at < w.window_end
        group by offense order by n desc
    """).fetchall()
    top, rest = breakdown[:5], breakdown[5:]
    items = top + ([("Other walk crimes (rape, kidnapping, homicide and more)", sum(n for _, n in rest))] if rest else [])
    fig.text(0.05, 0.50, f"Inside the {walk_share:.0%}: crimes that can happen to a person on foot",
             fontsize=15, fontweight="bold", color=INK)
    ranked = pixel_axes(fig, [0.05, 0.12, 0.90, 0.35])
    label_w, row_h, thick = 560, ranked.get_ylim()[1] / len(items), 30
    longest = max(n for _, n in items)
    for i, (name, n) in enumerate(items):
        y = ranked.get_ylim()[1] - (i + 0.5) * row_h
        ranked.text(label_w - 20, y, name if len(name) < 40 else name.split(" (")[0], ha="right", va="center",
                    fontsize=12.5, color=INK2)
        length = (width_px - label_w - 140) * n / longest
        rounded_bar(ranked, label_w, y - thick / 2, length, thick, LENS_COLOR["walk"], radius=8, square_left=True)
        ranked.text(label_w + length + 12, y, f"{n:,}", va="center", fontsize=12.5, color=INK)
    save(fig, "01_lens_mix", log)


def hourly_by_lens(con, span, log):
    rows = con.execute("""
        select lens, offense_hour, sum(incidents) as n
        from agg_hourly_by_lens where lens in ('walk', 'park', 'home')
        group by lens, offense_hour order by lens, offense_hour
    """).fetchall()
    lenses = ["walk", "park", "home"]
    shares = {}
    for lens in lenses:
        counts = np.array([n for l, h, n in rows if l == lens], dtype=float)
        shares[lens] = counts / counts.sum() * 100
    peaks = {lens: int(np.argmax(shares[lens])) for lens in lenses}
    top_y = max(s.max() for s in shares.values()) * 1.25

    fig = figure("Each kind of crime peaks at a different hour",
                 f"Share of each lens's reports by hour of day, {span} (reports with a known time)")
    hours = np.arange(24)
    for i, lens in enumerate(lenses):
        ax = fig.add_axes([0.05 + i * 0.31, 0.16, 0.27, 0.58])
        quiet_axes(ax)
        ax.fill_between(hours, shares[lens], color=LENS_COLOR[lens], alpha=0.10, linewidth=0)
        ax.plot(hours, shares[lens], color=LENS_COLOR[lens], linewidth=2, solid_capstyle="round", solid_joinstyle="round")
        p = peaks[lens]
        ax.scatter([p], [shares[lens][p]], s=90, color=LENS_COLOR[lens], edgecolor=SURFACE, linewidth=2, zorder=3)
        ax.annotate(f"Peak {hour_label(p)}\n{shares[lens][p]:.1f}% of reports", (p, shares[lens][p]),
                    xytext=(0, 14), textcoords="offset points", ha="center", va="bottom", fontsize=12, color=INK)
        ax.set_xlim(-0.5, 23.5)
        ax.set_ylim(0, top_y)
        ax.set_xticks([0, 6, 12, 18, 23], [hour_label(h) for h in (0, 6, 12, 18, 23)])
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        if i:
            ax.set_yticklabels([])
        ax.text(0, 1.06, LENS_NAME[lens], transform=ax.transAxes, fontsize=15, fontweight="bold", color=INK)
        ax.text(0, 1.0, LENS_HELP[lens], transform=ax.transAxes, fontsize=12, color=INK2)
        ax.plot([0.0, 0.08], [1.135, 1.135], transform=ax.transAxes, color=LENS_COLOR[lens], linewidth=4,
                solid_capstyle="round", clip_on=False)
    save(fig, "02_hourly_by_lens", log)


def neighborhood_ranks(con, span, log):
    rows = con.execute("""
        select neighborhood, all_incidents, walk_night_incidents, all_rank, walk_night_rank, places_moved_up
        from agg_neighborhood_ranks
    """).fetchall()
    by_all = sorted(rows, key=lambda r: (-r[1], r[0]))
    by_night = sorted(rows, key=lambda r: (-r[2], r[0]))
    pos_all = {r[0]: i + 1 for i, r in enumerate(by_all)}
    pos_night = {r[0]: i + 1 for i, r in enumerate(by_night)}
    chosen = [r for r in rows if pos_all[r[0]] <= 10 or pos_night[r[0]] <= 10]
    movers = sorted(chosen, key=lambda r: -abs(r[5]))[:3]
    highlight = {r[0] for r in movers}
    bottom = max(max(pos_all[r[0]], pos_night[r[0]]) for r in chosen)

    up = max(chosen, key=lambda r: r[5])
    down = min(chosen, key=lambda r: r[5])
    fig = figure("The riskiest areas change when you count only crimes against walkers",
                 f"Neighborhood rank on all reports versus walker crimes from 8pm to 5am, {span}",
                 note=f"{pretty(up[0])} climbs {up[5]} places; {pretty(down[0])} drops {-down[5]}.")
    ax = fig.add_axes([0.30, 0.13, 0.40, 0.66])
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(bottom + 0.6, 0.2)
    ax.text(0, -0.15 + 0.2, "All reports", ha="center", fontsize=13, fontweight="bold", color=INK, transform=ax.transData)
    ax.text(1, -0.15 + 0.2, "Walker crimes at night", ha="center", fontsize=13, fontweight="bold", color=INK,
            transform=ax.transData)
    for name, _, _, all_rank, night_rank, moved in sorted(chosen, key=lambda r: r[0] in highlight):
        y0, y1 = pos_all[name], pos_night[name]
        strong = name in highlight
        color = INK if strong else AXIS
        ax.plot([0, 1], [y0, y1], color=color, linewidth=2.5 if strong else 2, solid_capstyle="round", zorder=3 if strong else 2)
        ax.scatter([0, 1], [y0, y1], s=64, color=color, edgecolor=SURFACE, linewidth=2, zorder=4, clip_on=False)
        weight = "bold" if strong else "normal"
        text_color = INK if strong else INK2
        ax.text(-0.04, y0, f"{pretty(name)}  #{all_rank}", ha="right", va="center", fontsize=12, color=text_color,
                fontweight=weight)
        ax.text(1.04, y1, f"#{night_rank}  {pretty(name)}", ha="left", va="center", fontsize=12, color=text_color,
                fontweight=weight)
    save(fig, "03_neighborhood_rank_shift", log)


def walk_week_heatmap(con, span, log):
    rows = con.execute("""
        select day_of_week, offense_hour, incidents from agg_hourly_by_lens where lens = 'walk'
    """).fetchall()
    grid = np.zeros((7, 24))
    for day, hour, n in rows:
        grid[day - 1, hour] = n
    peak = grid.max()
    peak_cells = [(d, h) for d in range(7) for h in range(24) if grid[d, h] == peak]
    peak_words = " and ".join(f"{DAYS[d]} {hour_label(h)}" for d, h in peak_cells)
    weekend_night = grid[5:7][:, list(range(20, 24))].sum() + grid[5:7][:, list(range(0, 5))].sum()
    weekday_night = grid[0:5][:, list(range(20, 24))].sum() + grid[0:5][:, list(range(0, 5))].sum()
    lift = (weekend_night / 2) / (weekday_night / 5) - 1

    fig = figure(f"Crimes against walkers run {lift:.0%} higher on weekend nights",
                 f"Walk-lens reports by day and hour, {span}",
                 note=f"Busiest hours: {peak_words}. Weekend nights = Saturday and Sunday, 8pm to 5am, "
                      "compared with an average weeknight.")
    ax = fig.add_axes([0.13, 0.17, 0.74, 0.60])
    mesh = ax.pcolormesh(np.arange(25), np.arange(8), grid, cmap=BLUES, edgecolors=SURFACE, linewidth=2,
                         vmin=0, vmax=peak)
    ax.set_ylim(7, 0)
    ax.set_yticks(np.arange(7) + 0.5, DAYS)
    ax.set_xticks(np.arange(0, 24, 3) + 0.5, [hour_label(h) for h in range(0, 24, 3)])
    ax.tick_params(length=0, labelsize=12, pad=6)
    for side in ax.spines.values():
        side.set_visible(False)
    for d, h in peak_cells:
        ax.text(h + 0.5, d + 0.5, f"{int(peak)}", ha="center", va="center", fontsize=11, color="#ffffff",
                fontweight="bold")
    cax = fig.add_axes([0.89, 0.17, 0.012, 0.60])
    bar = fig.colorbar(mesh, cax=cax)
    bar.outline.set_visible(False)
    bar.ax.tick_params(length=0, labelsize=11, colors=INK2)
    bar.set_label("Reports in 12 months", color=INK2, fontsize=11)
    save(fig, "04_walk_week_heatmap", log)


def report_completeness(con, log):
    rows = con.execute("select days_after_offense, share_reported from agg_report_completeness").fetchall()
    days = np.array([d for d, _ in rows])
    share = np.array([s for _, s in rows]) * 100
    window_end = con.execute("select window_end from analysis_window").fetchone()[0]
    settled_start = (np.datetime64(window_end, "M") - np.timedelta64(12, "M")).astype("datetime64[D]").item()
    settled_end = (np.datetime64(window_end, "M") - np.timedelta64(6, "M")).astype("datetime64[D]").item()
    at = {d: s for d, s in zip(days, share)}

    fig = figure(f"Only {at[1]:.0f}% of reports are filed within a day of the crime",
                 f"Share of reports filed within N days of the offense, for offenses from "
                 f"{settled_start:%b %Y} to {(np.datetime64(settled_end) - np.timedelta64(1, 'D')).item():%b %Y}",
                 note="That is why CrimeRadar labels the last 14 days as incomplete instead of treating them as safe.")
    ax = fig.add_axes([0.08, 0.17, 0.86, 0.60])
    quiet_axes(ax)
    ax.fill_between(days, share, color=INK2, alpha=0.08, linewidth=0)
    ax.plot(days, share, color=INK2, linewidth=2, solid_capstyle="round")
    ax.axvline(14, color=AXIS, linewidth=1)
    ax.text(14.6, 8, "14 days", color=INK2, fontsize=11.5)
    for d in (1, 7, 14, 30):
        ax.scatter([d], [at[d]], s=80, color=INK2, edgecolor=SURFACE, linewidth=2, zorder=3)
        ax.annotate(f"{d} day{'s' if d > 1 else ''}: {at[d]:.0f}%", (d, at[d]), xytext=(8, -18 if d == 1 else -20),
                    textcoords="offset points", fontsize=12.5, color=INK)
    ax.set_xlim(0, days.max())
    ax.set_ylim(0, 100)
    ax.set_xticks([1, 7, 14, 30, 60, 90])
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f} days" if v > 1 else "1 day")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    save(fig, "05_report_completeness", log)


def walk_night_map(con, span, log):
    points = con.execute("""
        select longitude, latitude from fct_incidents, analysis_window w
        where lens = 'walk' and is_night and has_location
          and offense_at >= w.window_start and offense_at < w.window_end
    """).fetchnumpy()
    total = con.execute("""
        select count(*) from fct_incidents, analysis_window w
        where lens = 'walk' and is_night and offense_at >= w.window_start and offense_at < w.window_end
    """).fetchone()[0]
    labels = con.execute("""
        select neighborhood, median(longitude), median(latitude), count(*) as n
        from fct_incidents, analysis_window w
        where lens = 'walk' and is_night and has_location
          and offense_at >= w.window_start and offense_at < w.window_end
        group by neighborhood order by n desc limit 5
    """).fetchall()
    footprint = con.execute("""
        select longitude, latitude from fct_incidents, analysis_window w
        where has_location and offense_at >= w.window_start and offense_at < w.window_end
    """).fetchnumpy()

    # Project to kilometres around downtown so the hexagons stay regular.
    lat0, lon0 = 47.62, -122.33

    def km(lon, lat):
        return (lon - lon0) * 111.32 * np.cos(np.radians(lat0)), (lat - lat0) * 110.57

    fx, fy = km(footprint["longitude"], footprint["latitude"])
    x, y = km(points["longitude"], points["latitude"])
    extent = (fx.min(), fx.max(), fy.min(), fy.max())

    fig = figure("After 8pm, crimes against walkers cluster downtown and on Capitol Hill",
                 f"Walk-lens reports from 8pm to 5am, {span}",
                 note=f"Shows the {len(x) / total:.0%} of these reports with a published location; the city hides "
                      "the location of most sex offenses and some assaults to protect victims.")
    ax = fig.add_axes([0.05, 0.10, 0.50, 0.76])
    # Grey background: every located report of any kind, which draws the city's outline.
    ax.hexbin(fx, fy, C=np.ones(len(fx)), reduce_C_function=np.max, gridsize=44, extent=extent,
              cmap=ListedColormap([FOOTPRINT]), linewidths=0.6, edgecolors=SURFACE)
    hexes = ax.hexbin(x, y, gridsize=44, extent=extent, mincnt=1, cmap=BLUES, linewidths=0.6, edgecolors=SURFACE)
    ax.set_aspect("equal")
    ax.axis("off")

    # Labels in a column to the right, each tied to its neighborhood's center by a leader line.
    placed = sorted(((name, *km(lon, lat), n) for name, lon, lat, n in labels), key=lambda r: -r[2])
    x_label = extent[1] + 2.0
    for (name, px, py, n), ly in zip(placed, np.linspace(8.0, -6.0, len(placed))):
        ax.plot([px, x_label - 0.3], [py, ly], color=INK2, linewidth=1, clip_on=False)
        ax.scatter([px], [py], s=36, color=INK, edgecolor=SURFACE, linewidth=2, zorder=4, clip_on=False)
        ax.text(x_label, ly, f"{pretty(name)}  {n:,}", va="center", fontsize=12.5, color=INK, clip_on=False)
    sx, sy = extent[0] + 0.5, extent[2] + 0.5
    ax.plot([sx, sx + 2], [sy, sy], color=INK2, linewidth=2, solid_capstyle="butt")
    ax.text(sx + 1, sy + 0.5, "2 km", ha="center", fontsize=11, color=INK2)

    cax = fig.add_axes([0.74, 0.34, 0.012, 0.40])
    bar = fig.colorbar(hexes, cax=cax)
    bar.outline.set_visible(False)
    bar.ax.tick_params(length=0, labelsize=11, colors=INK2)
    bar.set_label("Walker crimes at night, per hexagon", color=INK2, fontsize=11)
    fig.patches.append(Rectangle((0.74, 0.27), 0.012, 0.022, transform=fig.transFigure, facecolor=FOOTPRINT, linewidth=0))
    fig.text(0.758, 0.281, "Any report", fontsize=11, color=INK2, va="center")
    save(fig, "06_walk_night_map", log)


def run(log=print) -> None:
    warehouse = config.warehouse_path()
    if not warehouse.exists():
        raise SystemExit("No warehouse yet: run `make transform` first.")
    with duckdb.connect(str(warehouse), read_only=True) as con:
        start, end = con.execute("select window_start, window_end from analysis_window").fetchone()
        span = f"{start:%b %Y} to {(np.datetime64(end) - np.timedelta64(1, 'D')).item():%b %Y}"
        lens_mix(con, span, log)
        hourly_by_lens(con, span, log)
        neighborhood_ranks(con, span, log)
        walk_week_heatmap(con, span, log)
        report_completeness(con, log)
        walk_night_map(con, span, log)
    log(f"Charts saved to {config.charts_dir()}")
