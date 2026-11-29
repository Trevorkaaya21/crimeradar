"""Geometry for scenario shapes (circles, ellipses, plumes) and zone maths, with shapely.

Shapes are built on a local tangent plane around their center (meters east/north), accurate to well
under 1 % at city scale, and returned as shapely polygons in lon/lat (x=lng, y=lat). Anything measured
or buffered in meters goes through app.geo.SEATTLE_XY (to_xy / to_lonlat).
"""

from __future__ import annotations

import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, mapping

from ..geo import SEATTLE_XY, bearing as _bearing, haversine


def meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in meters."""
    return haversine((lat1, lng1), (lat2, lng2))


def bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Initial compass bearing from point 1 to point 2, degrees 0-360 (0 = north)."""
    return _bearing((lat1, lng1), (lat2, lng2))


def angle_diff(a: float, b: float) -> float:
    """Smallest absolute difference between two bearings, 0-180."""
    d = abs(a - b) % 360
    return 360 - d if d > 180 else d


def m_per_deg(lat: float) -> tuple[float, float]:
    """Meters per degree of (latitude, longitude) at a latitude (WGS 84 series)."""
    p = math.radians(lat)
    return (111_132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p),
            111_412.84 * math.cos(p) - 93.5 * math.cos(3 * p))


def offset(lat: float, lng: float, east_m: float, north_m: float) -> tuple[float, float]:
    """The point east_m / north_m meters from (lat, lng) -> (lat, lng)."""
    m_lat, m_lng = m_per_deg(lat)
    return lat + north_m / m_lat, lng + east_m / m_lng


def move(lat: float, lng: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    b = math.radians(bearing_deg)
    return offset(lat, lng, distance_m * math.sin(b), distance_m * math.cos(b))


# ---- shapes (lon/lat polygons) ----

def _polygon(lat: float, lng: float, points_en: list[tuple[float, float]]) -> Polygon:
    ring = []
    for east, north in points_en:
        plat, plng = offset(lat, lng, east, north)
        ring.append((plng, plat))
    return shapely.make_valid(Polygon(ring)) if len(ring) >= 3 else Polygon()


def circle(lat: float, lng: float, radius_m: float, segments: int = 64) -> Polygon:
    return ellipse(lat, lng, radius_m, radius_m, 0.0, segments=segments)


def ellipse(lat: float, lng: float, semi_major_m: float, semi_minor_m: float, bearing_deg: float,
            center_offset_m: float = 0.0, segments: int = 64) -> Polygon:
    """Ellipse whose major axis points along `bearing_deg`; its center sits `center_offset_m`
    from (lat, lng) along that bearing (so a fire or plume can start at the event point)."""
    b = math.radians(bearing_deg)
    ux, uy = math.sin(b), math.cos(b)          # along the major axis (east, north)
    vx, vy = math.cos(b), -math.sin(b)         # across it
    pts = []
    for i in range(segments):
        t = 2 * math.pi * i / segments
        along = center_offset_m + semi_major_m * math.cos(t)
        across = semi_minor_m * math.sin(t)
        pts.append((along * ux + across * vx, along * uy + across * vy))
    return _polygon(lat, lng, pts)


def plume(lat: float, lng: float, radius_m: float, length_m: float, half_width_m: float,
          bearing_deg: float, segments: int = 48) -> Polygon:
    """A circle of `radius_m` around the source joined to a downwind teardrop that is
    `length_m` long and `half_width_m` wide at its widest (a simple Gaussian-plume outline)."""
    b = math.radians(bearing_deg)
    ux, uy = math.sin(b), math.cos(b)
    vx, vy = math.cos(b), -math.sin(b)
    steps = segments // 2
    right, left = [], []
    for i in range(steps + 1):
        s = i / steps
        along = radius_m + (length_m - radius_m) * s
        width = max(radius_m, half_width_m * math.sqrt(s) * (1 - s ** 4) ** 0.5)
        right.append((along, -width))
        left.append((along, width))
    upwind = [(radius_m * math.cos(t), radius_m * math.sin(t))
              for t in (math.pi / 2 + math.pi * k / steps for k in range(1, steps))]
    outline = right + [(length_m, 0.0)] + list(reversed(left)) + upwind
    pts = [(along * ux + across * vx, along * uy + across * vy) for along, across in outline]
    return _polygon(lat, lng, pts)


# ---- projection and cleanup ----

def to_xy(geom):
    """lon/lat geometry -> meters east/north (SEATTLE_XY)."""
    p = SEATTLE_XY
    return shapely.transform(geom, lambda c: np.column_stack(((c[:, 0] - p.lng0) * p.kx, (c[:, 1] - p.lat0) * p.ky)))


def to_lonlat(geom):
    """Meters east/north (SEATTLE_XY) -> lon/lat geometry."""
    p = SEATTLE_XY
    return shapely.transform(geom, lambda c: np.column_stack((p.lng0 + c[:, 0] / p.kx, p.lat0 + c[:, 1] / p.ky)))


def polygons(geom):
    """Only the polygonal part of a geometry (MultiPolygon or Polygon), or None when empty."""
    if geom is None or geom.is_empty:
        return None
    geom = shapely.make_valid(geom)
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [g for g in shapely.get_parts(geom) if g.geom_type in ("Polygon", "MultiPolygon")]
    if not parts:
        return None
    out = shapely.union_all(parts)
    return None if out.is_empty else out


def union(parts: list):
    """Union of lon/lat polygons (None for nothing)."""
    parts = [p for p in (polygons(g) for g in parts) if p is not None]
    return polygons(shapely.union_all(parts)) if parts else None


def difference(a, b):
    if a is None:
        return None
    if b is None:
        return a
    return polygons(a.difference(b))


def smooth(geom_lonlat, grow_m: float, shrink_m: float, simplify_m: float, min_area_m2: float = 0.0):
    """Close small gaps (buffer out, then in), drop slivers and simplify, all in meters."""
    if geom_lonlat is None:
        return None
    g = to_xy(geom_lonlat).buffer(grow_m, quad_segs=3).buffer(-shrink_m, quad_segs=3)
    if min_area_m2:
        g = shapely.union_all([p for p in shapely.get_parts(g) if p.area > min_area_m2] or [Polygon()])
    g = shapely.simplify(g, simplify_m, preserve_topology=True)
    return polygons(to_lonlat(g))


def geojson(geom, precision: int = 6) -> dict | None:
    if geom is None or geom.is_empty:
        return None
    return mapping(shapely.set_precision(geom, 10 ** -precision, mode="pointwise"))


def contains(geom, lat: float, lng: float) -> bool:
    return geom is not None and bool(shapely.intersects(geom, Point(lng, lat)))


def line(coords_lnglat: list[list[float]]) -> LineString:
    return LineString(coords_lnglat)


def length_inside(line_lonlat, zone) -> tuple[float, int]:
    """(meters of the line inside the zone, number of separate pieces inside)."""
    if zone is None or line_lonlat.is_empty:
        return 0.0, 0
    inter = to_xy(line_lonlat).intersection(to_xy(zone))
    if inter.is_empty:
        return 0.0, 0
    lines = [g for g in shapely.get_parts(inter) if g.geom_type in ("LineString", "MultiLineString")]
    if not lines:
        return 0.0, 0
    merged = shapely.line_merge(shapely.union_all(lines))
    return float(merged.length), len(shapely.get_parts(merged))
