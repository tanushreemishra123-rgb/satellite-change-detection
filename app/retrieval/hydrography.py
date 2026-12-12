"""Connected river reaches and upstream/downstream separation (CONSTR_37, CONSTR_38).

River reaches near a barrier are taken from OpenStreetMap waterways (or the EU-Hydro river
network where reachable) and split into the reach segments that touch the barrier point.
Upstream versus downstream is decided from terrain: Copernicus DEM elevations are sampled
along each reach, and the reach that rises away from the barrier is upstream, the reach
that falls is downstream. This is terrain/topology reasoning, never a per-site rule.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..config import EU_HYDRO_WFS_URL
from .http import RetrievalError, get_json
from .osm import OsmContext, OsmFeature
from .stac import StacSearchResult, search_collection

COP_DEM_GLO30 = "cop-dem-glo-30"


@dataclass
class Reach:
    role: str                       # upstream | downstream | undetermined
    coordinates: list[list[float]]  # [[lon, lat], ...]
    source: str                     # OpenStreetMap | EU-Hydro
    osm_ref: str | None = None
    mean_elevation_m: float | None = None

    def to_geojson_feature(self) -> dict[str, Any]:
        return {
            "type": "Feature",
            "properties": {
                "role": self.role,
                "source": self.source,
                "osm_ref": self.osm_ref,
                "mean_elevation_m": self.mean_elevation_m,
            },
            "geometry": {"type": "LineString", "coordinates": self.coordinates},
        }


@dataclass
class ConnectedReaches:
    upstream: list[Reach] = field(default_factory=list)
    downstream: list[Reach] = field(default_factory=list)
    undetermined: list[Reach] = field(default_factory=list)
    resolved: bool = False
    note: str = ""

    def to_geojson(self) -> dict[str, Any]:
        feats = [r.to_geojson_feature() for r in (self.upstream + self.downstream + self.undetermined)]
        return {"type": "FeatureCollection", "features": feats}


def _nearest_vertex_index(coords: list[list[float]], lon: float, lat: float) -> int:
    best_i, best_d = 0, float("inf")
    for i, (x, y) in enumerate(coords):
        d = (x - lon) ** 2 + (y - lat) ** 2
        if d < best_d:
            best_i, best_d = i, d
    return best_i


def _river_feature_coords(feature: OsmFeature) -> list[list[float]]:
    return [[p["lon"], p["lat"]] for p in feature.geometry]


def _sample_elevation(coords: list[list[float]], bbox: list[float], before: date, after: date) -> float | None:
    """Mean terrain elevation along a reach from the Copernicus GLO-30 DEM (CONSTR_38)."""
    try:
        import numpy as np
        import rasterio
        from rasterio.warp import transform as warp_transform
    except Exception:  # noqa: BLE001
        return None

    result: StacSearchResult = search_collection(
        COP_DEM_GLO30, bbox, before, after, max_cloud=None, limit=4
    )
    if result.error or not result.items:
        return None
    item = result.items[0]
    asset = item.assets.get("data") or next(iter(item.assets.values()), None)
    if not asset or "href" not in asset:
        return None
    href = str(asset["href"])
    try:
        import planetary_computer  # type: ignore

        href = planetary_computer.sign(href)
    except Exception:  # noqa: BLE001
        pass
    try:
        with rasterio.open(href) as src:
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            if str(src.crs) not in ("EPSG:4326", "epsg:4326"):
                xs, ys = warp_transform("EPSG:4326", src.crs, xs, ys)
            samples = [v[0] for v in src.sample(list(zip(xs, ys)))]
            vals = [float(v) for v in samples if v is not None and np.isfinite(v)]
            return sum(vals) / len(vals) if vals else None
    except Exception:  # noqa: BLE001
        return None


def euhydro_reaches(bbox: list[float]) -> list[Reach]:
    """Query the EU-Hydro river network WFS for reaches in the bbox (best effort)."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": "River_Net_l",
        "bbox": ",".join(str(round(v, 5)) for v in bbox) + ",EPSG:4326",
        "outputFormat": "application/json",
        "count": 20,
    }
    try:
        doc = get_json(EU_HYDRO_WFS_URL, params=params)
    except RetrievalError:
        return []
    reaches: list[Reach] = []
    for feat in (doc or {}).get("features", []):
        geom = feat.get("geometry", {})
        if geom.get("type") == "LineString":
            reaches.append(
                Reach(role="undetermined", coordinates=geom["coordinates"], source="EU-Hydro")
            )
        elif geom.get("type") == "MultiLineString":
            for line in geom["coordinates"]:
                reaches.append(Reach(role="undetermined", coordinates=line, source="EU-Hydro"))
    return reaches


def connected_reaches(
    lon: float,
    lat: float,
    osm_context: OsmContext,
    bbox: list[float],
    before: date,
    after: date,
) -> ConnectedReaches:
    """Build connected upstream/downstream reaches near a barrier point.

    Reaches are taken from OSM rivers touching the barrier point (falling back to EU-Hydro),
    split at the point and labelled upstream/downstream by mean terrain elevation.
    """
    result = ConnectedReaches()
    candidate_reaches: list[Reach] = []

    for river in osm_context.rivers:
        coords = _river_feature_coords(river)
        if len(coords) < 2:
            continue
        split = _nearest_vertex_index(coords, lon, lat)
        before_seg = coords[: split + 1]
        after_seg = coords[split:]
        if len(before_seg) >= 2:
            candidate_reaches.append(
                Reach(role="undetermined", coordinates=before_seg, source="OpenStreetMap", osm_ref=river.ref)
            )
        if len(after_seg) >= 2:
            candidate_reaches.append(
                Reach(role="undetermined", coordinates=after_seg, source="OpenStreetMap", osm_ref=river.ref)
            )

    if not candidate_reaches:
        candidate_reaches = euhydro_reaches(bbox)

    if not candidate_reaches:
        result.note = "no connected river reaches found near the coordinates"
        return result

    # Label by terrain: the reach with the higher mean elevation is upstream.
    for reach in candidate_reaches:
        reach.mean_elevation_m = _sample_elevation(reach.coordinates, bbox, before, after)

    elevations = [r.mean_elevation_m for r in candidate_reaches if r.mean_elevation_m is not None]
    if len(elevations) >= 2:
        median_elev = sorted(elevations)[len(elevations) // 2]
        for reach in candidate_reaches:
            if reach.mean_elevation_m is None:
                result.undetermined.append(reach)
            elif reach.mean_elevation_m >= median_elev:
                reach.role = "upstream"
                result.upstream.append(reach)
            else:
                reach.role = "downstream"
                result.downstream.append(reach)
        result.resolved = bool(result.upstream and result.downstream)
        result.note = (
            "upstream/downstream separated by Copernicus DEM terrain elevation"
            if result.resolved
            else "terrain available but a single side was resolved"
        )
    else:
        result.undetermined = candidate_reaches
        result.note = "terrain elevation unavailable; reaches found but direction unresolved"

    return result
