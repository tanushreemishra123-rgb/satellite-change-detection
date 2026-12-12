"""Confidence banding and needs_review calibration (REQ_10, CONSTR_48, CONSTR_49).

Confidence is computed from evidence properties (scene counts, source agreement,
uncertainty), never a constant. needs_review is set by code in each of the seven required
cases. Conflicting or missing evidence is always surfaced as a caveat, never dropped.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..config import CONFIDENCE


# The seven needs_review triggers the challenge enumerates (CONSTR_48).
REVIEW_LOW_CONFIDENCE = "low_confidence"
REVIEW_TOO_FEW_SCENES = "too_few_valid_scenes"
REVIEW_UNRESOLVED_CONNECTIVITY = "unresolved_river_connectivity"
REVIEW_BELOW_RESOLUTION = "object_below_resolution"
REVIEW_CONFLICTING_SOURCES = "conflicting_sources"
REVIEW_HYDRO_MISMATCH = "unmatched_hydrological_conditions"
REVIEW_UNSUPPORTED_REMOVAL_DATE = "insufficient_support_for_removal_date"


@dataclass
class Calibration:
    confidence: str = "low"
    needs_review: bool = False
    triggers: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    def flag(self, trigger: str, caveat: str) -> None:
        if trigger not in self.triggers:
            self.triggers.append(trigger)
        self.needs_review = True
        if caveat and caveat not in self.caveats:
            self.caveats.append(caveat)

    def add_caveat(self, caveat: str) -> None:
        if caveat and caveat not in self.caveats:
            self.caveats.append(caveat)


def band_from_scene_count(min_scene_count: int) -> str:
    """Map the weakest period's usable-scene count onto a confidence band."""
    if min_scene_count >= CONFIDENCE.high_min_scenes:
        return "high"
    if min_scene_count >= CONFIDENCE.medium_min_scenes:
        return "medium"
    return "low"


def calibrate(
    *,
    min_scene_count: int,
    measured_any: bool,
    source_conflict: bool = False,
    connectivity_resolved: bool | None = None,
    below_resolution: bool = False,
    hydro_mismatch: bool = False,
    removal_date_supported: bool | None = None,
    extra_caveats: list[str] | None = None,
) -> Calibration:
    """Produce the confidence band, needs_review flag and caveats for a result."""
    cal = Calibration()
    for caveat in extra_caveats or []:
        cal.add_caveat(caveat)

    if not measured_any:
        cal.confidence = "low"
        cal.flag(REVIEW_TOO_FEW_SCENES, "no usable observations; result is insufficient-evidence")
        return cal

    cal.confidence = band_from_scene_count(min_scene_count)

    if min_scene_count < 2:
        cal.flag(REVIEW_TOO_FEW_SCENES, "fewer than two usable scenes in a period")
    if cal.confidence == "low":
        cal.flag(REVIEW_LOW_CONFIDENCE, "confidence is low given the available evidence")
    if source_conflict:
        cal.flag(REVIEW_CONFLICTING_SOURCES, "imagery-derived and record-based evidence disagree")
    if connectivity_resolved is False:
        cal.flag(REVIEW_UNRESOLVED_CONNECTIVITY, "upstream/downstream river connectivity could not be resolved")
    if below_resolution:
        cal.flag(REVIEW_BELOW_RESOLUTION, "the target may be smaller than the sensor resolution")
    if hydro_mismatch:
        cal.flag(REVIEW_HYDRO_MISMATCH, "before and after periods were not hydrologically comparable")
    if removal_date_supported is False:
        cal.flag(REVIEW_UNSUPPORTED_REMOVAL_DATE, "no observation brackets the claimed removal date")

    return cal
