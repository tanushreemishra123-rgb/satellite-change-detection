"""OpenStreetMap context and map history for barriers and rivers (CONSTR_35, CONSTR_37).

Two real public services are used with no credentials:
  * the Overpass API, for nearby dam/weir/river features by a geometry query, and
  * the OSM editing API history endpoint, for the version timeline of a feature
    (used as map-history evidence of when a barrier appeared or disappeared).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config import OSM_OVERPASS_URL, _env
from .http import RetrievalError, get_json, post_form

OSM_API_URL = _env("OSM_API_URL", "https://api.openstreetmap.org/api/0.6")

_BARRIER_TAGS = ("dam", "weir", "check_dam", "dyke")
_RIVER_TAGS = ("river", "stream", "canal", "drain", "ditch")


@dataclass
class OsmFeature:
    osm_type: str          # node | way | relation
    osm_id: int
    tags: dict[str, str]
    geometry: list[dict[str, float]] = field(default_factory=list)  # [{lat,lon}, ...]
    role: str = "context"  # barrier | river

    @property
    def ref(self) -> str:
        return f"{self.osm_type}/{self.osm_id}"


@dataclass
class OsmContext:
    barriers: list[OsmFeature] = field(default_factory=list)
    rivers: list[OsmFeature] = field(default_factory=list)
    provider: str = "OpenStreetMap contributors"
    licence: str = "ODbL 1.0"


def fetch_context(lat: float, lon: float, radius_m: int) -> OsmContext:
    """Query Overpass for dam/weir/river features around a point (CONSTR_37).

    Runs for raw coordinates as well as manifest sites; this is a real geometry query,
    not a manifest lookup. Raises RetrievalError when Overpass cannot be reached.
    """
    radius = max(50, min(int(radius_m), 5000))
    query = (
        "[out:json][timeout:60];"
        "("
        f'way(around:{radius},{lat},{lon})["waterway"~"dam|weir|river|stream|canal"];'
        f'node(around:{radius},{lat},{lon})["waterway"~"dam|weir"];'
        f'way(around:{radius},{lat},{lon})["barrier"~"dam|weir"];'
        ");out geom;"
    )
    doc = post_form(OSM_OVERPASS_URL, {"data": query})
    context = OsmContext()
    for element in (doc or {}).get("elements", []):
        tags = element.get("tags", {}) or {}
        waterway = tags.get("waterway", "")
        barrier = tags.get("barrier", "")
        geom = [
            {"lat": float(p["lat"]), "lon": float(p["lon"])}
            for p in element.get("geometry", [])
            if "lat" in p and "lon" in p
        ]
        if "lat" in element and "lon" in element:
            geom = geom or [{"lat": float(element["lat"]), "lon": float(element["lon"])}]
        feature = OsmFeature(
            osm_type=str(element.get("type", "")),
            osm_id=int(element.get("id", 0)),
            tags=tags,
            geometry=geom,
        )
        if waterway in _BARRIER_TAGS or barrier in _BARRIER_TAGS:
            feature.role = "barrier"
            context.barriers.append(feature)
        elif waterway in _RIVER_TAGS:
            feature.role = "river"
            context.rivers.append(feature)
    return context


def feature_history(osm_type: str, osm_id: int) -> list[dict[str, Any]]:
    """Return the version timeline of an OSM element (map-history evidence, CONSTR_35).

    Each entry has version, timestamp and visibility. A barrier node becoming invisible,
    or appearing, brackets a map-history window. Raises RetrievalError on failure.
    """
    url = f"{OSM_API_URL}/{osm_type}/{osm_id}/history.json"
    doc = get_json(url)
    history: list[dict[str, Any]] = []
    for element in (doc or {}).get("elements", []):
        history.append(
            {
                "version": element.get("version"),
                "timestamp": element.get("timestamp"),
                "visible": element.get("visible", True),
            }
        )
    history.sort(key=lambda h: h.get("timestamp") or "")
    return history
