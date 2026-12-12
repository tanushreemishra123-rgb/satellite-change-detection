"""Location and geometry resolution (REQ_01, CONSTR_01-05).

One resolver turns a point, polygon, coordinate string, GeoJSON geometry/Feature,
WKT string or manifest site_id into a single normalised shapely geometry in EPSG:4326
(longitude, latitude order). Metre buffers, the comparison ring and named zones are all
built in a local metric projection so distances are real metres, never degrees.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from pyproj import Geod, Transformer
from shapely import wkt as shapely_wkt
from shapely.geometry import (
    MultiPolygon,
    Point,
    Polygon,
    mapping,
    shape,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform

from .config import COMPARISON_RING_FACTOR, MAX_RADIUS_M, MIN_RADIUS_M

_GEOD = Geod(ellps="WGS84")


class GeometryError(ValueError):
    """Raised when a location input cannot be resolved. Mapped to HTTP 4xx by the API."""


# --------------------------------------------------------------------------------------
# Coordinate-string parsing: supports several notations, not one fixed pattern (CONSTR_02)
# --------------------------------------------------------------------------------------
_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _dms_token_to_degrees(token: str) -> tuple[float, str | None]:
    """Parse one coordinate token into signed-magnitude degrees and an optional hemisphere.

    Accepts decimal degrees ('45.01', '-45.01'), symbol DMS ('45°0\\'36"'),
    and whitespace DMS ('45 0 36'), each with an optional leading or trailing
    hemisphere letter (N/S/E/W).
    """
    raw = token.strip()
    if not raw:
        raise GeometryError("Empty coordinate token")

    hemi: str | None = None
    lead = re.match(r"^([NnSsEeWw])\s*([-+]?\d.*)$", raw)
    if lead:
        hemi, raw = lead.group(1).upper(), lead.group(2).strip()
    trail = re.match(r"^([-+]?\d.*?)\s*([NnSsEeWw])$", raw)
    if trail:
        hemi = hemi or trail.group(2).upper()
        raw = trail.group(1).strip()

    numbers = _NUM_RE.findall(raw)
    if not numbers:
        raise GeometryError(f"Unrecognised coordinate token: {token!r}")
    deg = abs(float(numbers[0]))
    minutes = abs(float(numbers[1])) if len(numbers) > 1 else 0.0
    seconds = abs(float(numbers[2])) if len(numbers) > 2 else 0.0
    value = deg + minutes / 60.0 + seconds / 3600.0

    sign = 1.0
    if hemi in ("S", "W"):
        sign = -1.0
    elif numbers[0].startswith("-"):
        sign = -1.0
    return sign * value, hemi


def parse_coordinate_string(text: str) -> Point:
    """Parse a coordinate string into a GeoJSON-order Point (lon, lat).

    A plain decimal pair is read as latitude, longitude (CONSTR_02):
    '45.0100, 10.0100' -> Point(10.01, 45.01).
    Hemisphere letters, when present, decide which token is latitude vs longitude.
    """
    cleaned = text.strip()
    if not cleaned:
        raise GeometryError("Empty coordinate string")
    parts = [p for p in re.split(r"[;,]", cleaned) if p.strip()]
    if len(parts) == 1:
        parts = cleaned.split()
    if len(parts) != 2:
        raise GeometryError(f"Expected two coordinate components, got {len(parts)}")

    first_val, first_hemi = _dms_token_to_degrees(parts[0])
    second_val, second_hemi = _dms_token_to_degrees(parts[1])

    # Hemisphere letters are authoritative about which token is latitude.
    hemis = {h for h in (first_hemi, second_hemi) if h}
    if hemis & {"N", "S"} or hemis & {"E", "W"}:
        lat = lon = None
        for val, hemi in ((first_val, first_hemi), (second_val, second_hemi)):
            if hemi in ("N", "S"):
                lat = val
            elif hemi in ("E", "W"):
                lon = val
        if lat is None or lon is None:
            # Only one hemisphere letter given; assign it, treat the other as the complement.
            if lat is None:
                lat = first_val if second_hemi in ("E", "W") else second_val
            if lon is None:
                lon = second_val if first_hemi in ("N", "S") else first_val
    else:
        # No hemisphere letters: first token is latitude, second is longitude.
        lat, lon = first_val, second_val

    return _validated_point(lon, lat)


def _validated_point(lon: float, lat: float) -> Point:
    if not (-90.0 <= lat <= 90.0):
        raise GeometryError(f"Latitude out of range: {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise GeometryError(f"Longitude out of range: {lon}")
    return Point(float(lon), float(lat))


# --------------------------------------------------------------------------------------
# Unified resolver (CONSTR_01)
# --------------------------------------------------------------------------------------
def resolve_location(location: Any) -> BaseGeometry:
    """Resolve any supported location representation into one shapely geometry (EPSG:4326)."""
    if location is None:
        raise GeometryError("No location provided")

    # list/tuple: [lon, lat] or [[lon,lat], ...]
    if isinstance(location, (list, tuple)):
        if len(location) == 2 and all(isinstance(v, (int, float)) for v in location):
            # Ambiguous bare pair in a list is treated as GeoJSON order [lon, lat].
            return _validated_point(float(location[0]), float(location[1]))
        try:
            return shape({"type": "Polygon", "coordinates": [list(map(list, location))]})
        except Exception as exc:  # noqa: BLE001 - normalise to a 4xx error
            raise GeometryError(f"Unrecognised coordinate array: {exc}") from exc

    # dict: GeoJSON geometry or Feature or FeatureCollection
    if isinstance(location, dict):
        return _geometry_from_geojson(location)

    # string: try WKT, then JSON (GeoJSON), then a coordinate string
    if isinstance(location, str):
        text = location.strip()
        if not text:
            raise GeometryError("Empty location string")
        upper = text.upper()
        if upper.startswith(
            ("POINT", "POLYGON", "MULTIPOLYGON", "LINESTRING", "MULTILINESTRING", "GEOMETRYCOLLECTION")
        ):
            try:
                return shapely_wkt.loads(text)
            except Exception as exc:  # noqa: BLE001
                raise GeometryError(f"Invalid WKT: {exc}") from exc
        if text.startswith("{"):
            try:
                return _geometry_from_geojson(json.loads(text))
            except GeometryError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise GeometryError(f"Invalid GeoJSON string: {exc}") from exc
        return parse_coordinate_string(text)

    raise GeometryError(f"Unsupported location type: {type(location).__name__}")


def _geometry_from_geojson(obj: dict[str, Any]) -> BaseGeometry:
    kind = obj.get("type")
    if kind == "Feature":
        geom = obj.get("geometry")
        if not geom:
            raise GeometryError("Feature has no geometry")
        return shape(geom)
    if kind == "FeatureCollection":
        feats = obj.get("features") or []
        geoms = [shape(f["geometry"]) for f in feats if f.get("geometry")]
        if not geoms:
            raise GeometryError("FeatureCollection has no geometries")
        if len(geoms) == 1:
            return geoms[0]
        polys = [g for g in geoms if g.geom_type in ("Polygon", "MultiPolygon")]
        if polys:
            return MultiPolygon([p for g in polys for p in _as_polygons(g)])
        return geoms[0]
    if kind in (
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    ):
        try:
            return shape(obj)
        except Exception as exc:  # noqa: BLE001
            raise GeometryError(f"Invalid GeoJSON geometry: {exc}") from exc
    raise GeometryError(f"Unsupported GeoJSON type: {kind!r}")


def _as_polygons(geom: BaseGeometry) -> list[Polygon]:
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type == "MultiPolygon":
        return list(geom.geoms)
    return []


# --------------------------------------------------------------------------------------
# Metric operations: buffers and rings in real metres (CONSTR_04, CONSTR_05)
# --------------------------------------------------------------------------------------
def _local_metric_transformers(geom: BaseGeometry) -> tuple[Transformer, Transformer]:
    """Azimuthal-equidistant projection centred on the geometry: distances are metres."""
    c = geom.centroid
    proj = (
        f"+proj=aeqd +lat_0={c.y} +lon_0={c.x} +x_0=0 +y_0=0 "
        "+ellps=WGS84 +datum=WGS84 +units=m +no_defs"
    )
    fwd = Transformer.from_crs("EPSG:4326", proj, always_xy=True)
    inv = Transformer.from_crs(proj, "EPSG:4326", always_xy=True)
    return fwd, inv


def buffer_metres(geom: BaseGeometry, radius_m: float) -> Polygon:
    """Buffer a geometry by radius_m real metres (projected), returned in EPSG:4326."""
    fwd, inv = _local_metric_transformers(geom)
    local = shapely_transform(fwd.transform, geom)
    buffered = local.buffer(float(radius_m), quad_segs=32)
    return shapely_transform(inv.transform, buffered)


def comparison_ring(analysis_zone: BaseGeometry, radius_m: float) -> Polygon:
    """Annulus around the analysis zone used as a local reference (CONSTR_05)."""
    fwd, inv = _local_metric_transformers(analysis_zone)
    local = shapely_transform(fwd.transform, analysis_zone)
    outer = local.buffer(float(radius_m) * COMPARISON_RING_FACTOR, quad_segs=32)
    ring = outer.difference(local)
    return shapely_transform(inv.transform, ring)


def geodesic_area_ha(geom: BaseGeometry) -> float:
    """Geodesic area of a (multi)polygon in hectares."""
    if getattr(geom, "is_empty"):
        return 0.0
    total = 0.0
    for poly in _as_polygons(geom):
        lons, lats = poly.exterior.coords.xy
        area_m2, _ = _GEOD.polygon_area_perimeter(list(lons), list(lats))
        total += abs(area_m2)
        for interior in poly.interiors:
            ilons, ilats = interior.coords.xy
            hole_m2, _ = _GEOD.polygon_area_perimeter(list(ilons), list(ilats))
            total -= abs(hole_m2)
    return max(total, 0.0) / 10_000.0


def clamp_radius(radius_m: int | None, default_radius_m: int) -> tuple[int, str | None]:
    """Return a usable radius and, when clamping was applied, a human-readable note.

    A value outside [50, 5000] is rejected by the request model; this is a defensive
    secondary guard so clamping is always explicit and never silent (CONSTR_04).
    """
    if radius_m is None:
        return default_radius_m, None
    if radius_m < MIN_RADIUS_M:
        return MIN_RADIUS_M, f"radius_m {radius_m} below minimum; clamped to {MIN_RADIUS_M} m"
    if radius_m > MAX_RADIUS_M:
        return MAX_RADIUS_M, f"radius_m {radius_m} above maximum; clamped to {MAX_RADIUS_M} m"
    return radius_m, None


def to_geojson(geom: BaseGeometry) -> dict[str, Any]:
    """Serialise a shapely geometry to a GeoJSON geometry mapping."""
    return mapping(geom)


def bbox_of(geom: BaseGeometry) -> list[float]:
    """Return [min_lon, min_lat, max_lon, max_lat] for catalogue queries."""
    minx, miny, maxx, maxy = geom.bounds
    return [minx, miny, maxx, maxy]


@dataclass
class ResolvedZones:
    """The full set of geometries used by an analysis, all in EPSG:4326 (CONSTR_05)."""

    analysis_zone: BaseGeometry
    comparison_ring: BaseGeometry
    named_zones: dict[str, BaseGeometry] = field(default_factory=dict)
    source_geometry: BaseGeometry | None = None

    def final_geometry_geojson(self) -> dict[str, Any]:
        return to_geojson(self.analysis_zone)


def build_zones(
    source_geom: BaseGeometry,
    radius_m: int,
    named_zone_features: list[dict[str, Any]] | None = None,
) -> ResolvedZones:
    """Create the analysis zone (buffer for points, polygon as-is), ring and named zones."""
    if source_geom.geom_type in ("Point", "MultiPoint", "LineString", "MultiLineString"):
        analysis_zone = buffer_metres(source_geom, radius_m)
    else:
        analysis_zone = source_geom
    ring = comparison_ring(analysis_zone, radius_m)

    named: dict[str, BaseGeometry] = {}
    for idx, feat in enumerate(named_zone_features or []):
        try:
            geom = _geometry_from_geojson(feat)
        except GeometryError:
            continue
        props = feat.get("properties") or {}
        name = str(props.get("name") or props.get("zone") or f"zone_{idx + 1}")
        named[name] = geom

    return ResolvedZones(
        analysis_zone=analysis_zone,
        comparison_ring=ring,
        named_zones=named,
        source_geometry=source_geom,
    )
