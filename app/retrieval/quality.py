"""Per-scene cloud / shadow / snow masking (CONSTR_17).

Sentinel-2 uses the Scene Classification Layer (SCL); Landsat Collection 2 uses the
QA_PIXEL bitmask. A scene whose usable-pixel fraction over the analysis geometry is below
the configured minimum is dropped before any indicator is computed.
"""
from __future__ import annotations

from typing import Any

from ..config import THRESHOLDS


def s2_valid_mask(scl: Any) -> Any:
    """Boolean mask of usable Sentinel-2 pixels from the SCL band.

    Invalid classes (no-data, saturated, cloud shadow, cloud medium/high, thin cirrus,
    snow) come from configuration, not magic numbers scattered in code.
    """
    import numpy as np

    invalid = np.isin(scl, np.array(THRESHOLDS.s2_scl_invalid_classes))
    return ~invalid


def landsat_valid_mask(qa_pixel: Any) -> Any:
    """Boolean mask of usable Landsat C2 pixels from the QA_PIXEL bitmask.

    Bits (Collection 2): 1 dilated cloud, 3 cloud, 4 cloud shadow, 5 snow. A pixel is
    invalid when any of those bits is set.
    """
    import numpy as np

    qa = qa_pixel.astype("uint16")
    bad_bits = [1, 3, 4, 5]
    invalid = np.zeros(qa.shape, dtype=bool)
    for bit in bad_bits:
        invalid |= ((qa >> bit) & 1).astype(bool)
    return ~invalid


def valid_fraction(mask: Any) -> float:
    """Fraction of pixels that are usable (True in the mask)."""
    import numpy as np

    total = mask.size
    if total == 0:
        return 0.0
    return float(np.count_nonzero(mask)) / float(total)


def scene_is_usable(mask: Any) -> bool:
    """A scene is usable when its valid-pixel fraction meets the configured minimum."""
    return valid_fraction(mask) >= THRESHOLDS.min_valid_pixel_fraction
