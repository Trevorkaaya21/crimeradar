"""Crime risk by city block, lens, day type and hour, built from the pipeline's incidents.parquet.

How a block's risk is computed (one lens at a time: walk, park or home):

1. **Where:** located incidents per year in each ~220 m x 225 m grid cell over the two years ending
   `REPORTING_LAG_DAYS` before the data was published (so it follows the daily refresh), lightly blurred with the 8 neighbouring cells
   because the city snaps locations to the block.
2. **When:** the city-wide share of that lens's incidents in each (weekday/weekend, hour) slot, from
   reports with a known time. A cell with enough reports of its own gets its own hourly pattern, pulled
   toward the city pattern (`PROFILE_PRIOR` pseudo-reports), so sparse cells don't swing wildly.
3. **Intensity** = incidents per year in the cell x how much busier that hour is than an average hour.

Route exposure is the sum over 25 m steps of (step km x intensity of the step's cell at the time the
traveller reaches it). That is the number the recommendation rules compare.

The model only knows located reports: the city hides the location of many walk-lens crimes to protect
victims, and recent weeks are still filling in. `data_notes()` says so in every answer.

When teammate A's segment model (`risk_by_segment_hour.parquet`) is ready, it can replace steps 1-3
behind the same `intensity()` interface.
"""

from __future__ import annotations

import logging

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

import duckdb
import numpy as np

from .. import config
from ..geo import Pt, densify, haversine

LENSES = ("walk", "park", "home")
LENS_LABELS = {"walk": "Crimes against people on foot", "park": "Crimes against parked cars",
               "home": "Burglary"}
DAY_TYPES = ("weekday", "weekend")
HISTORY_YEARS = 2


def _years_before(when, years: int):
    """The same day `years` earlier; Feb 29 becomes Feb 28 (replace() raised on a leap day and broke the whole model)."""
    try:
        return when.replace(year=when.year - years)
    except ValueError:
        return when.replace(year=when.year - years, day=28)
REPORTING_LAG_DAYS = 14       # the newest days are still filling in: leave them out of the live model
PROFILE_PRIOR = 30.0          # pseudo-reports pulling a cell's hourly pattern toward the city's
BLUR_SELF = 0.6               # share of a cell's own count after blurring with its 8 neighbours
EVIDENCE_RADIUS_M = 60        # an incident this close to the route counts as "along the route"
MODE_VULNERABILITY = {"walk": 1.0, "bike": 0.6}
MODEL_VERSION = "grid-lens-v1"


@dataclass(frozen=True)
class Grid:
    lat0: float = 47.48
    lng0: float = -122.46
    dlat: float = 0.002
    dlng: float = 0.003
    rows: int = 135
    cols: int = 80

    def cell(self, lat: float, lng: float) -> int:
        row = math.floor((lat - self.lat0) / self.dlat)
        col = math.floor((lng - self.lng0) / self.dlng)
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            return -1
        return row * 100 + col

    def center(self, cell: int) -> Pt:
        row, col = divmod(cell, 100)
        return self.lat0 + (row + 0.5) * self.dlat, self.lng0 + (col + 0.5) * self.dlng

    def ring(self, cell: int) -> list[list[float]]:
        """Closed [lng, lat] ring of the cell, for GeoJSON."""
        row, col = divmod(cell, 100)
        s, w = self.lat0 + row * self.dlat, self.lng0 + col * self.dlng
        n, e = s + self.dlat, w + self.dlng
        return [[round(w, 6), round(s, 6)], [round(e, 6), round(s, 6)], [round(e, 6), round(n, 6)],
                [round(w, 6), round(n, 6)], [round(w, 6), round(s, 6)]]


GRID = Grid()
N_CELLS = GRID.rows * 100


def day_type(when: datetime) -> int:
    """0 = weekday (Mon-Fri), 1 = weekend (Sat-Sun), matching the data contract's day_type."""
    return 1 if when.isoweekday() >= 6 else 0


def level_word(level: str) -> str:
    return {"low": "low", "elevated": "elevated", "high": "high"}[level]


class DataNotReady(RuntimeError):
    """incidents.parquet is missing: run `make refresh` (or `make export`) first."""


@dataclass
class LensModel:
    lens: str
    intensity: np.ndarray        # (N_CELLS, 2, 24) float32, incidents/year at that slot's pace
    rate_year: np.ndarray        # (N_CELLS,) blurred incidents per year
    elevated: float
    high: float
    q99: float                   # top of the score scale (99.9th percentile)
    city_profile: np.ndarray     # (2, 24)
    redacted_share: float
    # Recent located incidents for evidence: per cell, rows of (lat, lng, day_type, hour, offense index)
    recent: dict[int, np.ndarray]
    offenses: list[str]


class RiskModel:
    def __init__(self, exports: Path | None = None, history_end: datetime | None = None):
        """`history_end` builds the model as if it were that date: only incidents before it are used
        (for backtests). History then starts `HISTORY_YEARS` earlier or at the first incident, whichever
        is later, and the evidence window is the 12 months before it. Leave it out for the live model."""
        self.exports = Path(exports or config.app_exports())
        path = self.exports / "incidents.parquet"
        if not path.exists():
            raise DataNotReady(f"{path} not found: run `make refresh` first (see backend/README.md)")
        con = duckdb.connect()
        window = self.exports / "analysis_window.parquet"
        if history_end is not None:
            end = as_of = history_end
            start = end - timedelta(days=365)
        else:
            # Live model: everything up to REPORTING_LAG_DAYS before the data was published. Newer days
            # are still filling in (only 91% of reports arrive within 14 days), so they are left out.
            as_of = None
            if window.exists():
                as_of = con.execute(f"select data_as_of from read_parquet('{window}')").fetchone()[0]
            if as_of is None:
                as_of = con.execute(f"select max(offense_at) from read_parquet('{path}')").fetchone()[0]
            end = (as_of - timedelta(days=REPORTING_LAG_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
            start = end - timedelta(days=365)
        self.window_start, self.window_end, self.data_as_of = start, end, as_of
        self.history_start = _years_before(end, HISTORY_YEARS)
        if history_end is not None:
            first = con.execute(f"select min(offense_at) from read_parquet('{path}')").fetchone()[0]
            if first is not None and first > self.history_start:
                self.history_start = first
        self.years = (end - self.history_start).days / 365.25
        self.recent_years = max((end - start).days / 365.25, 0.25)
        self.lenses: dict[str, LensModel] = {}
        for lens in LENSES:
            self.lenses[lens] = self._build(con, path, lens)
        con.close()

    # ---- building ----
    def _build(self, con, path: Path, lens: str) -> LensModel:
        rows = con.execute(f"""
            select latitude, longitude, day_of_week, offense_hour, is_time_known, offense,
                   offense_at >= ? as is_recent
            from read_parquet('{path}')
            where lens = ? and has_location and offense_at >= ? and offense_at < ?
        """, [self.window_start, lens, self.history_start, self.window_end]).fetchnumpy()
        redacted = con.execute(f"""
            select avg(is_location_redacted::int) from read_parquet('{path}')
            where lens = ? and offense_at >= ? and offense_at < ?
        """, [lens, self.history_start, self.window_end]).fetchone()[0] or 0.0

        lat, lng = rows["latitude"].astype(float), rows["longitude"].astype(float)
        rowi = np.floor((lat - GRID.lat0) / GRID.dlat).astype(int)
        coli = np.floor((lng - GRID.lng0) / GRID.dlng).astype(int)
        inside = (rowi >= 0) & (rowi < GRID.rows) & (coli >= 0) & (coli < GRID.cols)
        cells = np.where(inside, rowi * 100 + coli, -1)
        dt = (rows["day_of_week"].astype(int) >= 6).astype(int)
        hour = rows["offense_hour"].astype(int)
        known = rows["is_time_known"].astype(bool) & inside

        # 1. where: counts per cell per year, blurred with the 8 neighbours
        counts = np.bincount(cells[inside], minlength=N_CELLS).astype(float)
        grid2d = counts.reshape(GRID.rows, 100)[:, :GRID.cols]
        padded = np.pad(grid2d, 1)
        neigh = sum(padded[1 + dy:1 + dy + GRID.rows, 1 + dx:1 + dx + GRID.cols]
                    for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)) / 8
        blurred = BLUR_SELF * grid2d + (1 - BLUR_SELF) * neigh
        rate = np.zeros((GRID.rows, 100))
        rate[:, :GRID.cols] = blurred / self.years
        rate_year = rate.reshape(N_CELLS)

        # 2. when: city and per-cell slot shares (known times only)
        slot = dt * 24 + hour
        uniform = np.array([5 / 7 / 24] * 24 + [2 / 7 / 24] * 24)
        city_counts = np.bincount(slot[known], minlength=48).astype(float)
        city_share = (city_counts + 1) / (city_counts.sum() + 48)
        cell_slot = np.zeros((N_CELLS, 48))
        np.add.at(cell_slot, (cells[known], slot[known]), 1)
        n_cell = cell_slot.sum(axis=1, keepdims=True)
        share = (cell_slot + PROFILE_PRIOR * city_share) / (n_cell + PROFILE_PRIOR)
        profile = share / uniform

        # 3. intensity
        intensity = (rate_year[:, None] * profile).reshape(N_CELLS, 2, 24).astype(np.float32)
        active = intensity[rate_year > 0].ravel()
        elevated, high, q99 = (float(np.quantile(active, q)) for q in (0.75, 0.95, 0.999)) if active.size else (1, 2, 3)

        # recent incidents for the evidence counts
        offenses = sorted(set(rows["offense"].tolist()))
        off_index = {o: i for i, o in enumerate(offenses)}
        recent: dict[int, list] = {}
        sel = inside & rows["is_recent"].astype(bool) & rows["is_time_known"].astype(bool)
        for c, la, lo, d, h, o in zip(cells[sel], lat[sel], lng[sel], dt[sel], hour[sel], rows["offense"][sel]):
            recent.setdefault(int(c), []).append((la, lo, d, h, off_index[o]))
        recent_np = {c: np.array(v, dtype=float) for c, v in recent.items()}
        return LensModel(lens, intensity, rate_year, elevated, high, q99,
                         (city_share / uniform).reshape(2, 24), float(redacted), recent_np, offenses)

    # ---- lookups ----
    def lens(self, lens: str) -> LensModel:
        if lens not in self.lenses:
            raise ValueError(f"unknown lens '{lens}'; use {', '.join(LENSES)}")
        return self.lenses[lens]

    def intensity(self, lens: str, cell: int, dtype: int, hour: int) -> float:
        if cell < 0:
            return 0.0
        return float(self.lens(lens).intensity[cell, dtype, hour % 24])

    def level(self, lens: str, value: float) -> str:
        m = self.lens(lens)
        return "high" if value >= m.high else "elevated" if value >= m.elevated else "low"

    def score(self, lens: str, value: float) -> int:
        """0-100 on a log scale; 100 = the busiest 0.1% of block-hours for this lens."""
        if not value > 0:
            return 0
        return int(round(min(100.0, 100 * math.log1p(value) / math.log1p(self.lens(lens).q99))))

    # ---- routes ----
    def route_exposure(self, coords: list[Pt], duration_s: float, depart: datetime, lens: str = "walk",
                       mode: str = "walk") -> dict:
        """Exposure along a route at the time each step is reached, plus everything needed to explain it."""
        m = self.lens(lens)
        vul = MODE_VULNERABILITY.get(mode, 1.0)
        steps = densify(coords, 25)
        total = sum(s for _, s in steps)
        if total <= 0 or duration_s <= 0:
            return {"exposure": None, "matched": 0.0}
        exposure = matched = travelled = 0.0
        levels: list[tuple[Pt, str, int]] = []
        cells_seen: dict[int, tuple[int, int, float]] = {}   # cell -> (dtype, hour, along_m)
        for pt, step in steps:
            at = depart + timedelta(seconds=duration_s * (travelled + step / 2) / total)
            travelled += step
            cell = GRID.cell(*pt)
            if cell < 0:
                levels.append((pt, "unknown", -1))
                continue
            dtype, hour = day_type(at), at.hour
            v = float(m.intensity[cell, dtype, hour]) * vul
            exposure += (step / 1000) * v
            matched += step
            levels.append((pt, self.level(lens, v), cell))
            cells_seen.setdefault(cell, (dtype, hour, travelled))
        share = min(1.0, matched / total)
        known = share >= 0.5
        per_km = exposure / (matched / 1000) if matched > 0 else 0.0
        return {
            "exposure": round(exposure, 3) if known else None,
            "matched": round(share, 3),
            "perKm": round(per_km, 3),
            "level": self.level(lens, per_km) if known else "unknown",
            "score": self.score(lens, per_km) if known else None,
            "segments": _segments(levels),
            "hotspots": (hot := self._hotspots(lens, levels, steps))[:8],
            "hotspotsTotal": len(hot),
            "evidence": self._evidence(lens, coords, cells_seen),
        }

    def _hotspots(self, lens: str, levels, steps) -> list[dict]:
        out, along, last_cell = [], 0.0, None
        for (pt, level, cell), (_, step) in zip(levels, steps):
            along += step
            if level == "high" and cell != last_cell and (not out or along - out[-1]["alongM"] > 150):
                out.append({"lat": round(pt[0], 5), "lng": round(pt[1], 5), "alongM": round(along)})
            last_cell = cell
        return out

    def _evidence(self, lens: str, coords: list[Pt], cells_seen: dict) -> dict:
        """Reports of this lens within EVIDENCE_RADIUS_M of the route in the last 12 months, at the same
        kind of day and within an hour of when the traveller passes."""
        m = self.lens(lens)
        pts = [p for p, _ in densify(coords, 20)]
        # Each cell is scanned once (`checked`), so each report is counted once. (Reports used to be de-duplicated
        # by their values, which merged distinct reports of the same offense, block and hour.)
        incidents = 0
        offense_counts: dict[int, int] = {}
        checked: set[int] = set()
        for cell, (dtype, hour, _) in cells_seen.items():
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    c = cell + dr * 100 + dc
                    if c in checked or c not in m.recent:
                        continue
                    checked.add(c)
                    for row in m.recent[c]:
                        la, lo, d, h, o = row
                        if int(d) != dtype or min((int(h) - hour) % 24, (hour - int(h)) % 24) > 1:
                            continue
                        if any(abs(la - p[0]) < 0.0007 and abs(lo - p[1]) < 0.001 and
                               haversine((la, lo), p) <= EVIDENCE_RADIUS_M for p in pts):
                            incidents += 1
                            offense_counts[int(o)] = offense_counts.get(int(o), 0) + 1
        top = sorted(offense_counts.items(), key=lambda kv: -kv[1])[:3]
        return {
            "incidents": incidents,
            "radiusM": EVIDENCE_RADIUS_M,
            "window": "last 12 full months, same kind of day, within an hour of when you pass",
            "topOffenses": [{"offense": m.offenses[i], "count": n} for i, n in top],
        }

    def nearby_incidents(self, lat: float, lng: float, lens: str, dtype: int, hours: set[int],
                         radius_m: float, slots: set[tuple[int, int]] | None = None) -> tuple[int, dict[str, int]]:
        """Recent reports of a lens within radius_m, on the same kind of day, in the given hours. `slots` (day type,
        hour) pairs, when given, match each hour on its own kind of day (a stay from Friday night into Saturday)."""
        m = self.lens(lens)
        cell = GRID.cell(lat, lng)
        n, offenses = 0, {}
        if cell < 0:
            return 0, {}
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                for la, lo, d, h, o in m.recent.get(cell + dr * 100 + dc, ()):
                    hit = (int(d), int(h)) in slots if slots is not None else (int(d) == dtype and int(h) in hours)
                    if hit and haversine((la, lo), (lat, lng)) <= radius_m:
                        n += 1
                        name = m.offenses[int(o)]
                        offenses[name] = offenses.get(name, 0) + 1
        return n, offenses

    def area_report(self, lat: float, lng: float, when: datetime, lens: str = "walk", radius_m: int = 150) -> dict:
        """How busy one spot is for a lens at a time, with the evidence behind it."""
        m = self.lens(lens)
        cell = GRID.cell(lat, lng)
        if cell < 0:
            return {"known": False}
        dtype = day_type(when)
        v = float(m.intensity[cell, dtype, when.hour])
        daily = [float(m.intensity[cell, dtype, h]) for h in range(24)]
        quiet = min(range(24), key=lambda h: (daily[h], abs(h - when.hour)))
        busy = max(range(24), key=lambda h: daily[h])
        n, offenses = 0, {}
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                for la, lo, d, h, o in m.recent.get(cell + dr * 100 + dc, ()):
                    if int(d) == dtype and min((int(h) - when.hour) % 24, (when.hour - int(h)) % 24) <= 1 \
                            and haversine((la, lo), (lat, lng)) <= radius_m:
                        n += 1
                        offenses[int(o)] = offenses.get(int(o), 0) + 1
        top = sorted(offenses.items(), key=lambda kv: -kv[1])[:3]
        return {
            "known": True, "lens": lens, "level": self.level(lens, v), "score": self.score(lens, v),
            "dayType": DAY_TYPES[dtype], "hour": when.hour, "busiestHour": busy, "quietestHour": quiet,
            "evidence": {"incidents": n, "radiusM": radius_m,
                         "window": "last 12 full months, same kind of day, within an hour",
                         "topOffenses": [{"offense": m.offenses[i], "count": c} for i, c in top]},
        }

    # ---- meta ----
    def data_notes(self, lens: str) -> list[str]:
        m = self.lens(lens)
        notes = [
            f"Based on located {lens}-lens reports from {self.history_start:%b %-d, %Y} to {self.window_end:%b %-d, %Y}.",
            "Reports from the last 14 days are still coming in, so they are not used.",
        ]
        if m.redacted_share >= 0.05:
            notes.append(f"The city hides the location of {round(m.redacted_share * 100)}% of these reports "
                         "to protect victims, so they are not on the map.")
        notes.append("A low score means fewer reports, not that a place is safe.")
        return notes

    def meta(self) -> dict:
        return {
            "model": MODEL_VERSION,
            "dataAsOf": self.data_as_of.isoformat() if self.data_as_of else None,
            "history": {"from": self.history_start.date().isoformat(), "to": self.window_end.date().isoformat(),
                        "years": round(self.years, 2)},
            "grid": {"lat0": GRID.lat0, "lng0": GRID.lng0, "dLat": GRID.dlat, "dLng": GRID.dlng,
                     "rows": GRID.rows, "cols": GRID.cols},
            "lenses": [{"key": k, "label": LENS_LABELS[k],
                        "levels": {"elevated": round(self.lenses[k].elevated, 3), "high": round(self.lenses[k].high, 3)},
                        "redactedShare": round(self.lenses[k].redacted_share, 3),
                        "peakHour": {DAY_TYPES[d]: int(np.argmax(self.lenses[k].city_profile[d])) for d in (0, 1)}}
                       for k in LENSES],
        }


def _segments(levels: list[tuple[Pt, str, int]]) -> list[dict]:
    """Consecutive points with the same level, as [lng, lat] lines for the map."""
    out: list[dict] = []
    for pt, level, _ in levels:
        p = [round(pt[1], 6), round(pt[0], 6)]
        if out and out[-1]["level"] == level:
            out[-1]["coordinates"].append(p)
        else:
            if out:
                out[-1]["coordinates"].append(p)  # join the pieces
            out.append({"level": level, "coordinates": [p]})
    return [s for s in out if len(s["coordinates"]) >= 2]


_lock = Lock()
_current: tuple[tuple, RiskModel] | None = None


def _signature(exports: Path) -> tuple:
    out = [str(exports)]
    for name in ("incidents.parquet", "analysis_window.parquet"):
        try:
            st = (exports / name).stat()
            out.append((st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            out.append(None)
    return tuple(out)


def get_model() -> RiskModel:
    """The live model, rebuilt automatically when the pipeline writes new data files (daily refresh)."""
    global _current
    exports = config.app_exports()
    sig = _signature(exports)
    with _lock:
        if _current is None or _current[0] != sig:
            try:
                _current = (sig, RiskModel(exports))
            except Exception:
                if _current is None:
                    raise
                # New files that cannot be read (being replaced right now, say): keep serving yesterday's model.
                logging.getLogger(__name__).warning("Could not rebuild the risk model; keeping the previous one", exc_info=True)
        return _current[1]


def reset() -> None:
    global _current
    with _lock:
        _current = None
