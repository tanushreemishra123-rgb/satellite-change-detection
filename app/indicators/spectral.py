"""Spectral indices and area conversion (REQ_05, CONSTR_21-25).

Pure array functions with no I/O so they are directly unit-testable. Band arguments are
numpy arrays of surface reflectance (optical) or backscatter (SAR). Formulas and the
bands they use are documented in METHOD_NOTE.md.
"""
from __future__ import annotations

from typing import Any


def _normalized_difference(a: Any, b: Any) -> Any:
    """(a - b) / (a + b), guarding division by zero."""
    import numpy as np

    a = np.asarray(a, dtype="float64")
    b = np.asarray(b, dtype="float64")
    denom = a + b
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(np.abs(denom) > 1e-12, (a - b) / denom, np.nan)
    return out


def mndwi(green: Any, swir1: Any) -> Any:
    """Modified Normalized Difference Water Index (CONSTR_21): (Green - SWIR1)/(Green + SWIR1)."""
    return _normalized_difference(green, swir1)


def ndwi(green: Any, nir: Any) -> Any:
    """Normalized Difference Water Index: (Green - NIR)/(Green + NIR)."""
    return _normalized_difference(green, nir)


def ndvi(nir: Any, red: Any) -> Any:
    """Normalized Difference Vegetation Index (CONSTR_23): (NIR - Red)/(NIR + Red)."""
    return _normalized_difference(nir, red)


def ndbi(swir1: Any, nir: Any) -> Any:
    """Normalized Difference Built-up Index (CONSTR_24): (SWIR1 - NIR)/(SWIR1 + NIR)."""
    return _normalized_difference(swir1, nir)


def nbr(nir: Any, swir2: Any) -> Any:
    """Normalized Burn Ratio: (NIR - SWIR2)/(NIR + SWIR2)."""
    return _normalized_difference(nir, swir2)


def dnbr(nbr_pre: Any, nbr_post: Any) -> Any:
    """Differenced NBR (CONSTR_24): pre-event NBR minus post-event NBR."""
    import numpy as np

    return np.asarray(nbr_pre, dtype="float64") - np.asarray(nbr_post, dtype="float64")


def ndti(red: Any, green: Any) -> Any:
    """Normalized Difference Turbidity Index (CONSTR_25): (Red - Green)/(Red + Green)."""
    return _normalized_difference(red, green)


def ndci(red_edge: Any, red: Any) -> Any:
    """Normalized Difference Chlorophyll Index (CONSTR_25): (RedEdge - Red)/(RedEdge + Red)."""
    return _normalized_difference(red_edge, red)


def mask_area_ha(mask: Any, pixel_area_m2: float) -> float:
    """Convert a boolean pixel mask to an area in hectares using the real pixel area."""
    import numpy as np

    count = int(np.count_nonzero(np.asarray(mask, dtype=bool)))
    return count * float(pixel_area_m2) / 10_000.0


def mean_index(index: Any, valid_mask: Any | None = None) -> float:
    """Mean of an index over valid pixels (used for index-valued indicators)."""
    import numpy as np

    arr = np.asarray(index, dtype="float64")
    if valid_mask is not None:
        arr = arr[np.asarray(valid_mask, dtype=bool)]
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float("nan")
    return float(np.nanmean(arr))
