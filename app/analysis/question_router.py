"""Map a natural-language question to a supported analysis type (CONSTR_43).

Rule-based routing by code (optionally refined by the language model's intent read, which
never supplies values). A question that matches no supported analysis is declined rather
than answered with a best guess.
"""
from __future__ import annotations

from dataclasses import dataclass

# Supported analysis types.
RIVER_BARRIER_REMOVAL = "river_barrier_removal"
WATER_CHANGE = "water_change"
FLOOD_CHANGE = "flood_change"
VEGETATION_CHANGE = "vegetation_change"
BUILTUP_CHANGE = "builtup_change"
BURNED_AREA = "burned_area_change"
WATER_QUALITY = "water_quality_change"
PRESENCE_TIMING = "presence_and_timing"
DECLINED = "declined"

_ANALYSIS_INDICATORS = {
    RIVER_BARRIER_REMOVAL: ["water_area", "flood_extent"],
    WATER_CHANGE: ["water_area"],
    FLOOD_CHANGE: ["flood_extent"],
    VEGETATION_CHANGE: ["vegetation"],
    BUILTUP_CHANGE: ["builtup"],
    BURNED_AREA: ["burned_area"],
    WATER_QUALITY: ["turbidity", "chlorophyll"],
    PRESENCE_TIMING: ["water_area"],
}


@dataclass
class Routing:
    analysis_type: str
    indicators: list[str]
    causal_question: bool
    declined_reason: str | None = None


def _is_causal(text: str) -> bool:
    return any(
        phrase in text
        for phrase in ("cause", "caused", "because of", "due to", "lead to", "led to", "result in")
    )


def route(question: str, mentions_removal: bool, inferred_indicators: list[str]) -> Routing:
    """Choose an analysis type from the question and the inferred indicators."""
    text = (question or "").lower().strip()
    causal = _is_causal(text)

    if not text or len(text) < 5:
        return Routing(DECLINED, [], causal, "question is empty or too short")

    removal_signal = mentions_removal or any(
        w in text for w in ("barrier", "dam", "weir", "removed", "removal", "demolished")
    )
    presence_signal = any(
        w in text for w in ("still present", "still there", "disappear", "when did", "is there still", "exist")
    )

    if removal_signal and any(w in text for w in ("remov", "demolish", "breach", "gone", "disappear")):
        return Routing(RIVER_BARRIER_REMOVAL, _ANALYSIS_INDICATORS[RIVER_BARRIER_REMOVAL], causal)
    if "flood" in text:
        return Routing(FLOOD_CHANGE, _ANALYSIS_INDICATORS[FLOOD_CHANGE], causal)
    if any(w in text for w in ("water extent", "water area", "water level", "reservoir", "lake")):
        return Routing(WATER_CHANGE, _ANALYSIS_INDICATORS[WATER_CHANGE], causal)
    if any(w in text for w in ("vegetation", "forest", "deforest", "crop", "green")):
        return Routing(VEGETATION_CHANGE, _ANALYSIS_INDICATORS[VEGETATION_CHANGE], causal)
    if any(w in text for w in ("built", "urban", "construction", "building", "settlement")):
        return Routing(BUILTUP_CHANGE, _ANALYSIS_INDICATORS[BUILTUP_CHANGE], causal)
    if any(w in text for w in ("burn", "fire", "wildfire")):
        return Routing(BURNED_AREA, _ANALYSIS_INDICATORS[BURNED_AREA], causal)
    if any(w in text for w in ("turbidity", "chlorophyll", "algae", "water quality", "sediment")):
        return Routing(WATER_QUALITY, _ANALYSIS_INDICATORS[WATER_QUALITY], causal)
    if presence_signal:
        return Routing(PRESENCE_TIMING, _ANALYSIS_INDICATORS[PRESENCE_TIMING], causal)

    if inferred_indicators:
        # Fall back to the first inferred indicator's natural analysis type.
        mapping = {
            "water_area": WATER_CHANGE,
            "flood_extent": FLOOD_CHANGE,
            "vegetation": VEGETATION_CHANGE,
            "builtup": BUILTUP_CHANGE,
            "burned_area": BURNED_AREA,
            "turbidity": WATER_QUALITY,
            "chlorophyll": WATER_QUALITY,
        }
        first = inferred_indicators[0]
        atype = mapping.get(first)
        if atype:
            return Routing(atype, _ANALYSIS_INDICATORS[atype], causal)

    return Routing(
        DECLINED,
        [],
        causal,
        "the question does not map to a supported change-detection analysis",
    )
