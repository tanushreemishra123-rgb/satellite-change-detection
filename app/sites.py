"""Site registry: manifest loading and site_id resolution (CONSTR_03, CONSTR_61).

A site_id only loads that site's manifest inputs (geometry, default radius, zones file,
connected-reaches file). Raw coordinates and manifest sites then run through exactly the
same analysis code path (CONSTR_61); there is no per-site branching or tuning here.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any

from .evidence import ResultStore

# Repository root = parent of the app package. data/ and sites/ are bundled there.
_APP_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _APP_DIR.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(_REPO_ROOT / "data")))
SITES_DIR = Path(os.environ.get("SITES_DIR", str(_REPO_ROOT / "sites")))
REFERENCE_GEOMETRY_DIR = _REPO_ROOT / "sites"


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def load_manifest_sites() -> list[dict[str, Any]]:
    """Load the committed development site manifest, if present."""
    manifest = DATA_DIR / "development_sites.json"
    if not manifest.exists():
        return []
    data = _load_json(manifest)
    return data if isinstance(data, list) else []


def _site_geometry_dir(site_id: str) -> Path | None:
    candidate = SITES_DIR / site_id
    return candidate if candidate.is_dir() else None


def _read_feature_file(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return _load_json(path)
    except (OSError, json.JSONDecodeError):
        return None


def manifest_inputs_for(site_id: str, manifest: dict[str, Any]) -> dict[str, Any]:
    """Collect the manifest inputs for a site: geometry, radius, zones, connected reaches."""
    inputs: dict[str, Any] = {
        "site_id": site_id,
        "location": manifest.get("location"),
        "default_radius_m": manifest.get("default_radius_m"),
        "available_period": manifest.get("available_period"),
        "zones": None,
        "connected_reaches": None,
    }
    geo_dir = _site_geometry_dir(site_id)
    if geo_dir is not None:
        zones = _read_feature_file(geo_dir / "zones.geojson")
        reaches = _read_feature_file(geo_dir / "connected_reaches.geojson")
        aoi = _read_feature_file(geo_dir / "area_of_interest.geojson")
        if zones is not None:
            inputs["zones"] = zones
        if reaches is not None:
            inputs["connected_reaches"] = reaches
        if aoi is not None and inputs["location"] is None:
            inputs["location"] = aoi
    return inputs


def register_manifest(store: ResultStore) -> list[str]:
    """Register all committed manifest sites into the store at startup."""
    registered: list[str] = []
    for site in load_manifest_sites():
        site_id = site.get("site_id")
        if not site_id:
            continue
        record = dict(site)
        record["manifest_inputs"] = manifest_inputs_for(site_id, site)
        record["source"] = "manifest"
        store.put_site(site_id, record)
        registered.append(site_id)
    return registered


def new_site_id(geometry_geojson: dict[str, Any]) -> str:
    """Create a stable, neutral site id derived from the resolved geometry.

    Deterministic for the same geometry so repeated registration is idempotent; it never
    encodes a place name or is used to branch analysis (CONSTR_59).
    """
    digest = hashlib.sha256(
        json.dumps(geometry_geojson, sort_keys=True).encode("utf-8")
    ).hexdigest()[:10]
    return f"site_{digest}"


def random_site_id() -> str:
    return f"site_{uuid.uuid4().hex[:10]}"
