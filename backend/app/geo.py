"""Small geometry helpers for Seattle-sized areas (no projection library needed)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

EARTH_M = 6_371_008.8
Pt = tuple[float, float]  # (lat, lng)

# Seattle bounding box (a little wider than the city limits).
SEATTLE = {"south": 47.48, "west": -122.46, "north": 47.75, "east": -122.22}


def in_seattle(lat: float, lng: float) -> bool:
    return SEATTLE["south"] <= lat <= SEATTLE["north"] and SEATTLE["west"] <= lng <= SEATTLE["east"]


def haversine(a: Pt, b: Pt) -> float:
    """Distance in meters."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_M * math.asin(math.sqrt(h))


def line_length(coords: Sequence[Pt]) -> float:
    return sum(haversine(coords[i - 1], coords[i]) for i in range(1, len(coords)))


def densify(coords: Sequence[Pt], step_m: float = 25.0) -> list[tuple[Pt, float]]:
    """Points every ~step_m along a line, each with the step length it stands for (meters)."""
    out: list[tuple[Pt, float]] = []
    for a, b in zip(coords, coords[1:]):
        seg = haversine(a, b)
        if seg <= 0:
            continue
        n = max(1, math.ceil(seg / step_m))
        for s in range(n):
            f = (s + 0.5) / n
            out.append(((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), seg / n))
    return out


def bearing(a: Pt, b: Pt) -> float:
    """Compass bearing from a to b in degrees (0 = north)."""
    la1, la2 = math.radians(a[0]), math.radians(b[0])
    d = math.radians(b[1] - a[1])
    y = math.sin(d) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(d)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class LocalProjection:
    """Meters east/north of a reference point: accurate to well under 1% across Seattle.

    Use it to buffer and measure shapely geometries in meters.
    """

    def __init__(self, lat0: float = 47.61, lng0: float = -122.33):
        self.lat0, self.lng0 = lat0, lng0
        self.kx = math.cos(math.radians(lat0)) * math.pi * EARTH_M / 180
        self.ky = math.pi * EARTH_M / 180

    def to_xy(self, lat: float, lng: float) -> tuple[float, float]:
        return (lng - self.lng0) * self.kx, (lat - self.lat0) * self.ky

    def to_latlng(self, x: float, y: float) -> Pt:
        return self.lat0 + y / self.ky, self.lng0 + x / self.kx

    def xy_coords(self, coords: Iterable[Pt]) -> list[tuple[float, float]]:
        return [self.to_xy(lat, lng) for lat, lng in coords]


SEATTLE_XY = LocalProjection()
