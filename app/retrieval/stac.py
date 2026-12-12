"""STAC imagery discovery for Sentinel-2 L2A, Sentinel-1 GRD and Landsat (CONSTR_16).

Each sensor is searched through a public STAC API (Microsoft Planetary Computer by
default, Copernicus Data Space as an alternate) with the real request geometry and date
range. The search is a genuine catalogue request, not a name in a comment: a blocked
network surfaces as RetrievalError, which the pipeline turns into insufficient evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..config import PLANETARY_COMPUTER_STAC_URL
from .http import RetrievalError, post_json

# Collection ids as published on the Planetary Computer STAC.
SENTINEL2_L2A = "sentinel-2-l2a"
SENTINEL1_GRD = "sentinel-1-grd"
SENTINEL1_RTC = "sentinel-1-rtc"
LANDSAT_C2_L2 = "landsat-c2-l2"  # Landsat 5-9 Collection 2 Level-2

# Per-collection STAC property used to pre-filter cloud cover where available.
_CLOUD_PROPERTY = {
    SENTINEL2_L2A: "eo:cloud_cover",
    LANDSAT_C2_L2: "eo:cloud_cover",
}


@dataclass
class StacItem:
    """A minimal view of a STAC item. Scene id and date are copied verbatim (CONSTR_55)."""

    item_id: str
    collection: str
    datetime: str
    bbox: list[float]
    properties: dict[str, Any]
    assets: dict[str, Any]
    stac_href: str
    provider: str = "Microsoft Planetary Computer"

    @property
    def capture_date(self) -> str:
        return (self.datetime or "")[:10]

    @property
    def cloud_cover(self) -> float | None:
        for key in ("eo:cloud_cover", "s2:cloud_cover"):
            if key in self.properties:
                try:
                    return float(self.properties[key])
                except (TypeError, ValueError):
                    return None
        return None


@dataclass
class StacSearchResult:
    collection: str
    items: list[StacItem] = field(default_factory=list)
    endpoint: str = ""
    error: str | None = None


def _search_once(
    endpoint: str,
    collection: str,
    bbox: list[float],
    start: date,
    end: date,
    *,
    limit: int,
    max_cloud: float | None,
) -> StacSearchResult:
    search_url = endpoint.rstrip("/") + "/search"
    payload: dict[str, Any] = {
        "collections": [collection],
        "bbox": bbox,
        "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
        "limit": limit,
    }
    cloud_prop = _CLOUD_PROPERTY.get(collection)
    if max_cloud is not None and cloud_prop is not None:
        payload["query"] = {cloud_prop: {"lt": max_cloud}}
    try:
        doc = post_json(search_url, payload)
    except RetrievalError as exc:
        return StacSearchResult(collection=collection, endpoint=search_url, error=str(exc))

    items: list[StacItem] = []
    for feature in doc.get("features", []):
        props = feature.get("properties", {}) or {}
        items.append(
            StacItem(
                item_id=str(feature.get("id", "")),
                collection=collection,
                datetime=str(props.get("datetime", "")),
                bbox=feature.get("bbox", bbox),
                properties=props,
                assets=feature.get("assets", {}) or {},
                stac_href=search_url,
            )
        )
    return StacSearchResult(collection=collection, items=items, endpoint=search_url)


def search_collection(
    collection: str,
    bbox: list[float],
    start: date,
    end: date,
    *,
    limit: int = 50,
    max_cloud: float | None = 80.0,
    endpoint: str | None = None,
) -> StacSearchResult:
    """Search one STAC collection over a bbox and date range with a real request."""
    return _search_once(
        endpoint or PLANETARY_COMPUTER_STAC_URL,
        collection,
        bbox,
        start,
        end,
        limit=limit,
        max_cloud=max_cloud,
    )


def search_optical(bbox: list[float], start: date, end: date, **kw: Any) -> StacSearchResult:
    """Sentinel-2 L2A optical search (water, vegetation, bare ground, water quality)."""
    return search_collection(SENTINEL2_L2A, bbox, start, end, **kw)


def search_landsat(bbox: list[float], start: date, end: date, **kw: Any) -> StacSearchResult:
    """Landsat Collection 2 Level-2 search (long-term optical archive, Landsat 5-9)."""
    return search_collection(LANDSAT_C2_L2, bbox, start, end, **kw)


def search_sar(bbox: list[float], start: date, end: date, **kw: Any) -> StacSearchResult:
    """Sentinel-1 GRD SAR search (cloud-independent water and flood analysis)."""
    kw.setdefault("max_cloud", None)  # SAR has no cloud cover
    return search_collection(SENTINEL1_GRD, bbox, start, end, **kw)
