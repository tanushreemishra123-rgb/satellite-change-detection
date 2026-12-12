"""Comparable-period scene selection by season (CONSTR_18).

Before and after scenes are paired by day-of-year so that seasonal differences do not
masquerade as change. Scenes are selected inside a day-of-year window, not from arbitrary
dates within each period.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Sequence

from ..config import THRESHOLDS


def _doy(iso_date: str) -> int:
    dt = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    return dt.timetuple().tm_yday


def _circular_doy_distance(a: int, b: int) -> int:
    diff = abs(a - b)
    return min(diff, 365 - diff)


def season_matched_subset(
    before_items: Sequence[Any],
    after_items: Sequence[Any],
    *,
    halfwidth: int | None = None,
) -> tuple[list[Any], list[Any]]:
    """Return before/after items whose day-of-year falls in a shared seasonal window.

    The reference day-of-year is the median of the 'after' items (the target season);
    both lists are filtered to a +/- halfwidth window around it. Items carry a
    `capture_date` attribute (YYYY-MM-DD).
    """
    hw = THRESHOLDS.season_doy_halfwidth if halfwidth is None else halfwidth
    after_doys = sorted(_doy(it.capture_date) for it in after_items if it.capture_date)
    if not after_doys:
        return list(before_items), list(after_items)
    ref = after_doys[len(after_doys) // 2]

    def keep(item: Any) -> bool:
        if not item.capture_date:
            return False
        return _circular_doy_distance(_doy(item.capture_date), ref) <= hw

    before = [it for it in before_items if keep(it)]
    after = [it for it in after_items if keep(it)]
    # If the window is too strict and empties a period, fall back to all items of that
    # period so an analysis can still run (the mismatch is recorded as a caveat upstream).
    return (before or list(before_items)), (after or list(after_items))
