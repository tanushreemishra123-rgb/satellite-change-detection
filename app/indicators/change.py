"""Change measurement and data-driven uncertainty (REQ_06, CONSTR_27, CONSTR_28).

Given per-scene measurements for the before and after periods, compute the before value,
the after value, their difference, an uncertainty derived from the data (spread across
scenes combined with threshold sensitivity) and the scene count. Nothing here is a
constant or placeholder; with no scenes the measurement is marked unavailable, not zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean, pstdev
from typing import Any


@dataclass
class PeriodMeasurement:
    """Per-scene values for one period, each tied to the evidence id of its scene."""

    scene_values: list[float] = field(default_factory=list)
    scene_evidence_ids: list[str] = field(default_factory=list)
    threshold_sensitivity: list[float] = field(default_factory=list)

    @property
    def scene_count(self) -> int:
        return len(self.scene_values)

    @property
    def value(self) -> float | None:
        return mean(self.scene_values) if self.scene_values else None

    @property
    def spread(self) -> float:
        return pstdev(self.scene_values) if len(self.scene_values) > 1 else 0.0


@dataclass
class IndicatorChange:
    name: str
    unit: str
    before: float | None
    after: float | None
    difference: float | None
    percent_change: float | None
    uncertainty: float | None
    lower_bound: float | None
    upper_bound: float | None
    before_scene_count: int
    after_scene_count: int
    evidence_ids: list[str] = field(default_factory=list)
    measured: bool = True

    def to_row(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "unit": self.unit,
            "before": self.before,
            "after": self.after,
            "difference": self.difference,
            "percent_change": self.percent_change,
            "uncertainty": self.uncertainty,
            "lower_bound": self.lower_bound,
            "upper_bound": self.upper_bound,
            "before_scene_count": self.before_scene_count,
            "after_scene_count": self.after_scene_count,
            "scene_count": self.before_scene_count + self.after_scene_count,
            "evidence_ids": list(self.evidence_ids),
            "measured": self.measured,
        }


def unavailable(name: str, unit: str) -> IndicatorChange:
    """An explicit 'not measured' result used when no usable scenes exist (CONSTR_51)."""
    return IndicatorChange(
        name=name,
        unit=unit,
        before=None,
        after=None,
        difference=None,
        percent_change=None,
        uncertainty=None,
        lower_bound=None,
        upper_bound=None,
        before_scene_count=0,
        after_scene_count=0,
        evidence_ids=[],
        measured=False,
    )


def combine(
    name: str,
    unit: str,
    before: PeriodMeasurement,
    after: PeriodMeasurement,
) -> IndicatorChange:
    """Combine before/after period measurements into a change result with uncertainty."""
    if before.scene_count == 0 or after.scene_count == 0:
        result = unavailable(name, unit)
        result.before_scene_count = before.scene_count
        result.after_scene_count = after.scene_count
        result.evidence_ids = before.scene_evidence_ids + after.scene_evidence_ids
        return result

    b_val = before.value
    a_val = after.value
    diff = a_val - b_val
    percent = (diff / b_val * 100.0) if b_val not in (None, 0) else None

    # Uncertainty from the data: scene-to-scene spread combined (in quadrature) with the
    # mean threshold sensitivity of the two periods. Never a constant (CONSTR_28).
    spread = (before.spread**2 + after.spread**2) ** 0.5
    sens_values = before.threshold_sensitivity + after.threshold_sensitivity
    threshold_sens = mean(sens_values) if sens_values else 0.0
    uncertainty = (spread**2 + threshold_sens**2) ** 0.5

    return IndicatorChange(
        name=name,
        unit=unit,
        before=round(b_val, 4),
        after=round(a_val, 4),
        difference=round(diff, 4),
        percent_change=round(percent, 2) if percent is not None else None,
        uncertainty=round(uncertainty, 4),
        lower_bound=round(diff - uncertainty, 4),
        upper_bound=round(diff + uncertainty, 4),
        before_scene_count=before.scene_count,
        after_scene_count=after.scene_count,
        evidence_ids=before.scene_evidence_ids + after.scene_evidence_ids,
        measured=True,
    )
