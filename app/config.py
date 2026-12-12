"""Central configuration: environment-driven settings and named analysis constants.

All credentials and endpoints are read from environment variables (never hard-coded;
see CONSTR_64). All indicator thresholds are named constants here and documented in
METHOD_NOTE.md (CONSTR_26). Nothing in this module performs network I/O.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value if value else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


# --- Public catalogue / service endpoints (fixed hosts; overridable by env) -----------
PLANETARY_COMPUTER_STAC_URL = _env(
    "PLANETARY_COMPUTER_STAC_URL",
    "https://planetarycomputer.microsoft.com/api/stac/v1",
)
CDSE_STAC_URL = _env(
    "CDSE_STAC_URL",
    "https://catalogue.dataspace.copernicus.eu/stac",
)
OSM_OVERPASS_URL = _env("OSM_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
# Copernicus DEM and EU-Hydro are reached through the Planetary Computer STAC and
# public WFS respectively; see app/retrieval/hydrography.py.
EU_HYDRO_WFS_URL = _env(
    "EU_HYDRO_WFS_URL",
    "https://land.discomap.eea.europa.eu/arcgis/services/EUHydro/EUHydro/MapServer/WFSServer",
)

# --- Optional language-model boundary (intent/explanation only; never values) ---------
LLM_PROVIDER = _env("LLM_PROVIDER", "")          # e.g. "openai", "anthropic"; empty = disabled
LLM_MODEL = _env("LLM_MODEL", "")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()  # never logged, never committed
LLM_BASE_URL = _env("LLM_BASE_URL", "")


def llm_enabled() -> bool:
    """True only when a provider and key are configured. Absent -> rule-based fallback."""
    return bool(LLM_PROVIDER and LLM_API_KEY)


# --- Request / zone handling ----------------------------------------------------------
DEFAULT_RADIUS_M = _env_int("DEFAULT_RADIUS_M", 500)
MIN_RADIUS_M = 50
MAX_RADIUS_M = 5000
COMPARISON_RING_FACTOR = _env_float("COMPARISON_RING_FACTOR", 2.0)  # ring outer = factor * radius
MAX_AREA_KM2 = _env_float("MAX_AREA_KM2", 400.0)

# --- Networking safety (mirrors the organiser retrieval examples) ---------------------
HTTP_CONNECT_TIMEOUT_S = 10
HTTP_READ_TIMEOUT_S = 90
HTTP_MAX_BYTES = 25_000_000
CACHE_DIR = _env("CACHE_DIR", "/tmp/satcd-cache")


@dataclass(frozen=True)
class IndicatorThresholds:
    """Named indicator thresholds and parameters (CONSTR_26). Documented in METHOD_NOTE.md.

    All thresholds are global and request-independent: there is no per-site tuning
    (CONSTR_59). Values follow widely published remote-sensing literature.
    """

    # Water (MNDWI): McFeeters/Xu convention, water where index > threshold.
    mndwi_water_threshold: float = 0.0
    ndwi_water_threshold: float = 0.0
    # Vegetation (NDVI): vegetated where index > threshold.
    ndvi_vegetation_threshold: float = 0.3
    # Built-up / bare (NDBI): built-up where index > threshold.
    ndbi_builtup_threshold: float = 0.0
    # Burned area (dNBR): USGS severity convention; burned where dNBR >= threshold.
    dnbr_burned_threshold: float = 0.27
    # Sentinel-1 flood water: VV backscatter (dB) below threshold is smooth open water.
    s1_water_db_threshold: float = -17.0
    # Minimum share of valid (unmasked) pixels for a scene to be usable.
    min_valid_pixel_fraction: float = 0.4
    # Minimum usable scenes per period before a measurement is trusted.
    min_scenes_per_period: int = 1
    preferred_scenes_per_period: int = 3
    # Sentinel-2 SCL classes treated as invalid (cloud/shadow/snow/saturated/no-data).
    s2_scl_invalid_classes: tuple[int, ...] = (0, 1, 3, 8, 9, 10, 11)
    # Season matching: half-width of the day-of-year window used to pair before/after.
    season_doy_halfwidth: int = 45


THRESHOLDS = IndicatorThresholds()


@dataclass(frozen=True)
class ConfidenceBands:
    """Scene-count cut-offs used to map evidence quality onto low/medium/high."""

    high_min_scenes: int = 3
    medium_min_scenes: int = 2


CONFIDENCE = ConfidenceBands()
