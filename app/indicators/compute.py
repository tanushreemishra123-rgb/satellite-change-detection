"""Per-scene indicator computation over the analysis geometry (REQ_05, REQ_06).

Reads the bands each indicator needs from a STAC scene, applies the cloud/shadow/snow
mask, computes the index, thresholds it to a class mask and converts the mask to hectares
using the real pixel area. Threshold sensitivity (area recomputed at threshold +/- delta)
is returned so the change engine can build a data-driven uncertainty.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..config import THRESHOLDS
from ..retrieval.quality import s2_valid_mask, scene_is_usable, valid_fraction
from ..retrieval.raster import read_band, resample_to_grid
from ..retrieval.stac import SENTINEL1_GRD, SENTINEL2_L2A, StacItem
from . import spectral

# Sentinel-2 L2A band -> Planetary Computer asset key.
S2_ASSETS = {
    "blue": "B02",
    "green": "B03",
    "red": "B04",
    "red_edge": "B05",
    "nir": "B08",
    "swir1": "B11",
    "swir2": "B12",
    "scl": "SCL",
}


@dataclass
class SceneMeasurement:
    value: float            # hectares (area indicators) or mean index (index indicators)
    threshold_sensitivity: float
    valid_fraction: float


@dataclass
class SceneRaster:
    """Traceable source grid for a measured optical area indicator.

    This is used only when exporting deliverable artifacts.  The grid, transform and
    CRS come directly from the selected public scene; no synthetic substitute is used.
    """

    mask: Any
    valid: Any
    preview: Any
    transform: Any
    crs: str
    pixel_area_m2: float


@dataclass
class IndicatorSpec:
    name: str
    unit: str               # "hectares" or "index"
    bands: tuple[str, ...]
    sensor: str             # SENTINEL2_L2A or SENTINEL1_GRD
    kind: str               # "area" or "index"


INDICATORS: dict[str, IndicatorSpec] = {
    "water_area": IndicatorSpec("water_area", "hectares", ("green", "swir1", "scl"), SENTINEL2_L2A, "area"),
    "vegetation": IndicatorSpec("vegetation", "hectares", ("nir", "red", "scl"), SENTINEL2_L2A, "area"),
    "builtup": IndicatorSpec("builtup", "hectares", ("swir1", "nir", "scl"), SENTINEL2_L2A, "area"),
    "burned_area": IndicatorSpec("burned_area", "hectares", ("nir", "swir2", "scl"), SENTINEL2_L2A, "area"),
    "turbidity": IndicatorSpec("turbidity", "index", ("red", "green", "scl"), SENTINEL2_L2A, "index"),
    "chlorophyll": IndicatorSpec("chlorophyll", "index", ("red_edge", "red", "scl"), SENTINEL2_L2A, "index"),
    "vegetation_index": IndicatorSpec("vegetation_index", "index", ("nir", "red", "scl"), SENTINEL2_L2A, "index"),
    "flood_extent": IndicatorSpec("flood_extent", "hectares", ("vv",), SENTINEL1_GRD, "area"),
}


def _read_s2_grid(
    item: StacItem, geom: Any, bands: tuple[str, ...]
) -> tuple[dict[str, Any], float, Any, Any, str]:
    arrays: dict[str, Any] = {}
    reference = None
    for band in bands:
        if band == "scl":
            continue
        ba = read_band(item, S2_ASSETS[band], geom)
        if reference is None:
            reference = ba
        arrays[band] = ba

    if reference is None:
        raise ValueError("an optical indicator requires at least one reflectance band")

    target_shape = reference.data.shape
    arrays = {
        band: resample_to_grid(
            ba,
            shape=target_shape,
            transform=reference.transform,
            crs=reference.crs,
        )
        for band, ba in arrays.items()
    }
    scl = read_band(item, S2_ASSETS["scl"], geom)
    scl_grid = resample_to_grid(
        scl,
        shape=target_shape,
        transform=reference.transform,
        crs=reference.crs,
        nearest=True,
    )
    mask = s2_valid_mask(scl_grid)
    return arrays, reference.pixel_area_m2, mask, reference.transform, reference.crs


def _read_s2_bands(item: StacItem, geom: Any, bands: tuple[str, ...]) -> tuple[dict[str, Any], float, Any]:
    """Read aligned Sentinel-2 arrays for indicator measurement."""
    arrays, pixel_area, mask, _transform, _crs = _read_s2_grid(item, geom, bands)
    return arrays, pixel_area, mask


def _area_mask_for(name: str, arrays: dict[str, Any], threshold: float) -> Any:
    g = arrays
    if name == "water_area":
        return spectral.mndwi(g["green"], g["swir1"]) > threshold
    if name == "vegetation":
        return spectral.ndvi(g["nir"], g["red"]) > threshold
    if name == "builtup":
        return spectral.ndbi(g["swir1"], g["nir"]) > threshold
    raise KeyError(name)


def _threshold_for(name: str) -> float:
    return {
        "water_area": THRESHOLDS.mndwi_water_threshold,
        "vegetation": THRESHOLDS.ndvi_vegetation_threshold,
        "builtup": THRESHOLDS.ndbi_builtup_threshold,
    }[name]


def measure_optical_area_raster(spec: IndicatorSpec, item: StacItem, geom: Any) -> SceneRaster | None:
    """Return the actual classified scene grid used for an area-indicator export.

    The same quality mask and threshold as ``measure_optical_scene`` are used.  A raster
    is not returned for unusable scenes, preventing artifact generation without evidence.
    """
    if spec.sensor != SENTINEL2_L2A or spec.kind != "area":
        raise ValueError("only Sentinel-2 area indicators have exportable optical masks")
    arrays, pixel_area, valid, transform, crs = _read_s2_grid(item, geom, spec.bands)
    if not scene_is_usable(valid):
        return None
    mask = _area_mask_for(spec.name, arrays, _threshold_for(spec.name)) & valid
    preview_band = arrays["green"] if "green" in arrays else next(iter(arrays.values()))
    return SceneRaster(
        mask=mask,
        valid=valid,
        preview=preview_band,
        transform=transform,
        crs=crs,
        pixel_area_m2=pixel_area,
    )


def measure_optical_scene(spec: IndicatorSpec, item: StacItem, geom: Any) -> SceneMeasurement | None:
    """Compute one optical indicator for one scene, or None when the scene is unusable."""
    import numpy as np

    arrays, pixel_area, valid = _read_s2_bands(item, geom, spec.bands)
    if not scene_is_usable(valid):
        return None
    vfrac = valid_fraction(valid)

    if spec.kind == "index":
        if spec.name in ("turbidity",):
            idx = spectral.ndti(arrays["red"], arrays["green"])
        elif spec.name in ("chlorophyll",):
            idx = spectral.ndci(arrays["red_edge"], arrays["red"])
        else:
            idx = spectral.ndvi(arrays["nir"], arrays["red"])
        value = spectral.mean_index(idx, valid)
        # Index sensitivity: variability of the index itself over valid pixels.
        finite = idx[np.isfinite(idx) & valid]
        sens = float(np.nanstd(finite)) / max(finite.size**0.5, 1.0) if finite.size else 0.0
        return SceneMeasurement(value=value, threshold_sensitivity=sens, valid_fraction=vfrac)

    base_threshold = _threshold_for(spec.name)
    mask = _area_mask_for(spec.name, arrays, base_threshold) & valid
    area = spectral.mask_area_ha(mask, pixel_area)
    # Threshold sensitivity: half the area range when the threshold moves by +/- 0.05.
    up = spectral.mask_area_ha(_area_mask_for(spec.name, arrays, base_threshold + 0.05) & valid, pixel_area)
    down = spectral.mask_area_ha(_area_mask_for(spec.name, arrays, base_threshold - 0.05) & valid, pixel_area)
    sens = abs(up - down) / 2.0
    return SceneMeasurement(value=area, threshold_sensitivity=sens, valid_fraction=vfrac)


def measure_flood_scene(
    item: StacItem, geom: Any, permanent_water_mask: Any | None = None
) -> SceneMeasurement | None:
    """Sentinel-1 flood water area with permanent water removed (CONSTR_22)."""
    import numpy as np

    ba = read_band(item, "vv", geom)
    vv = ba.data
    # Convert linear backscatter to dB when values look linear (0..~2); GRD assets vary.
    arr = np.asarray(vv, dtype="float64")
    finite = arr[np.isfinite(arr)]
    if finite.size and float(np.nanmedian(finite)) > 0 and float(np.nanmax(finite)) < 5.0:
        with np.errstate(divide="ignore", invalid="ignore"):
            arr = 10.0 * np.log10(np.where(arr > 0, arr, np.nan))
    water = arr < THRESHOLDS.s1_water_db_threshold
    if permanent_water_mask is not None and permanent_water_mask.shape == water.shape:
        water = water & (~permanent_water_mask)
    valid = np.isfinite(arr)
    if valid_fraction(valid) < THRESHOLDS.min_valid_pixel_fraction:
        return None
    area = spectral.mask_area_ha(water & valid, ba.pixel_area_m2)
    up = spectral.mask_area_ha((arr < THRESHOLDS.s1_water_db_threshold + 1.0) & valid, ba.pixel_area_m2)
    down = spectral.mask_area_ha((arr < THRESHOLDS.s1_water_db_threshold - 1.0) & valid, ba.pixel_area_m2)
    sens = abs(up - down) / 2.0
    return SceneMeasurement(value=area, threshold_sensitivity=sens, valid_fraction=valid_fraction(valid))
