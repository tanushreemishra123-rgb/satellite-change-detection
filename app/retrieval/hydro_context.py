"""Hydrological-condition comparison between the before and after periods (CONSTR_19).

Rainfall is read from the ERA5 reanalysis through the free, public Open-Meteo archive API
(no key required). The mean daily precipitation of each period is compared; a large
imbalance is reported as a hydrological-condition mismatch so that a flood/water change is
not misread when the two periods were not hydrologically comparable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..config import _env
from .http import RetrievalError, get_json

ERA5_ARCHIVE_URL = _env(
    "ERA5_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive"
)


@dataclass
class HydroComparison:
    before_mean_mm_day: float | None
    after_mean_mm_day: float | None
    ratio: float | None
    mismatch: bool
    note: str
    provider: str = "ECMWF ERA5 via Open-Meteo archive"


def _period_precip_mean(lat: float, lon: float, start: date, end: date) -> float | None:
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": "precipitation_sum",
        "timezone": "UTC",
    }
    doc = get_json(ERA5_ARCHIVE_URL, params=params)
    daily = (doc or {}).get("daily", {})
    values = [v for v in daily.get("precipitation_sum", []) if isinstance(v, (int, float))]
    if not values:
        return None
    return sum(values) / len(values)


def compare_hydrology(
    lat: float,
    lon: float,
    before: tuple[date, date],
    after: tuple[date, date],
    *,
    mismatch_ratio: float = 2.0,
) -> HydroComparison:
    """Compare mean daily rainfall between the two periods and flag a mismatch.

    Raises RetrievalError on network failure; the caller records that the hydrological
    comparison was not available rather than inventing a value.
    """
    before_mean = _period_precip_mean(lat, lon, before[0], before[1])
    after_mean = _period_precip_mean(lat, lon, after[0], after[1])
    if before_mean is None or after_mean is None:
        return HydroComparison(
            before_mean_mm_day=before_mean,
            after_mean_mm_day=after_mean,
            ratio=None,
            mismatch=False,
            note="hydrological context incomplete; rainfall data missing for a period",
        )
    denom = min(before_mean, after_mean)
    ratio = (max(before_mean, after_mean) / denom) if denom > 1e-6 else None
    mismatch = ratio is not None and ratio >= mismatch_ratio
    note = (
        f"rainfall before={before_mean:.2f} mm/day, after={after_mean:.2f} mm/day"
        + (
            f"; periods not hydrologically comparable (ratio {ratio:.1f}x)"
            if mismatch
            else "; periods hydrologically comparable"
        )
    )
    return HydroComparison(
        before_mean_mm_day=before_mean,
        after_mean_mm_day=after_mean,
        ratio=ratio,
        mismatch=mismatch,
        note=note,
    )
