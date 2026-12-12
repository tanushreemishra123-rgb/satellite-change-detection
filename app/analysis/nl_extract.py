"""Derive analysis parameters from the natural-language question (CONSTR_20, CONSTR_41).

The starter pack's /ask schema omits extended parameters, so event_date, target
indicators, radius overrides, language and the before/after periods are inferred from the
question text when they are not supplied as explicit fields. No fixed calendar frames are
hard-coded: every derived date comes from the request text or event_date.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

# Sentinel-2 began routine acquisition in 2015; used only as a floor for an open "before".
_EARLIEST_OPTICAL = date(2015, 1, 1)

_INDICATOR_KEYWORDS = {
    "water_area": ("water extent", "water area", "water level", "reservoir", "lake", "inundation area"),
    "flood_extent": ("flood", "flooding", "inundation"),
    "vegetation": ("vegetation", "greenness", "forest", "crop", "deforestation", "ndvi"),
    "builtup": ("built-up", "built up", "construction", "urban", "building", "settlement"),
    "burned_area": ("burn", "burned", "fire", "wildfire", "scar"),
    "turbidity": ("turbidity", "sediment", "murky"),
    "chlorophyll": ("chlorophyll", "algae", "bloom", "water quality"),
}

_RIVER_REMOVAL_KEYWORDS = (
    "barrier", "dam", "weir", "removed", "removal", "demolish", "breach", "fish passage",
)


@dataclass
class Period:
    start: date
    end: date

    def as_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass
class ExtractedParams:
    indicators: list[str] = field(default_factory=list)
    event_year: int | None = None
    event_date: date | None = None
    period_before: Period | None = None
    period_after: Period | None = None
    language: str = "en"
    radius_override_m: int | None = None
    mentions_removal: bool = False
    derivation_notes: list[str] = field(default_factory=list)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _parse_iso(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except (ValueError, TypeError):
        return None


def _parse_period(value: Any) -> Period | None:
    if value is None:
        return None
    if isinstance(value, dict):
        start = _parse_iso(str(value.get("start", "")))
        end = _parse_iso(str(value.get("end", "")))
        if start and end:
            return Period(start, end)
        return None
    if isinstance(value, str):
        years = re.findall(r"\b(?:19|20)\d{2}\b", value)
        if len(years) >= 2:
            return Period(date(int(years[0]), 1, 1), date(int(years[1]), 12, 31))
        if len(years) == 1:
            return Period(date(int(years[0]), 1, 1), date(int(years[0]), 12, 31))
    return None


def extract(
    question: str,
    *,
    explicit_before: Any = None,
    explicit_after: Any = None,
    explicit_event_date: str | None = None,
    explicit_indicators: list[str] | None = None,
    language: str | None = None,
    radius_m: int | None = None,
) -> ExtractedParams:
    """Infer indicators, event date and comparable periods from the question text."""
    text = (question or "").lower()
    params = ExtractedParams(language=(language or "en"))

    # Indicators: explicit list wins; otherwise keyword inference.
    if explicit_indicators:
        params.indicators = [i.strip().lower() for i in explicit_indicators if i.strip()]
    else:
        found: list[str] = []
        for name, keywords in _INDICATOR_KEYWORDS.items():
            if any(k in text for k in keywords):
                found.append(name)
        params.indicators = found

    params.mentions_removal = any(k in text for k in _RIVER_REMOVAL_KEYWORDS)

    # Event date / year.
    if explicit_event_date:
        params.event_date = _parse_iso(explicit_event_date)
        if params.event_date:
            params.event_year = params.event_date.year
    if params.event_year is None:
        since = re.search(r"\b(?:since|after|from)\s+(19|20)(\d{2})\b", text)
        if since:
            params.event_year = int(since.group(1) + since.group(2))
            params.derivation_notes.append(
                f"event year {params.event_year} inferred from the phrase in the question"
            )

    # Periods: explicit fields win; otherwise derive from event year/date.
    params.period_before = _parse_period(explicit_before)
    params.period_after = _parse_period(explicit_after)
    if params.period_before is None or params.period_after is None:
        pivot_year = params.event_year
        pivot = params.event_date
        if pivot is None and pivot_year is not None:
            pivot = date(pivot_year, 1, 1)
        if pivot is not None:
            before_start = max(_EARLIEST_OPTICAL, date(pivot.year - 2, pivot.month, 1))
            before_end = date(pivot.year - 1, 12, 31) if params.event_date is None else pivot
            after_start = date(pivot.year, 1, 1) if params.event_date is None else pivot
            after_end = _today()
            params.period_before = params.period_before or Period(before_start, before_end)
            params.period_after = params.period_after or Period(after_start, after_end)
            params.derivation_notes.append(
                "before/after periods derived from the event year in the question"
            )

    # Explicit radius override, when the question itself states one.
    if radius_m is not None:
        params.radius_override_m = radius_m
    else:
        rad = re.search(r"\b(\d{2,4})\s*(?:m|metre|meter)\b", text)
        if rad:
            params.radius_override_m = int(rad.group(1))

    return params


def has_usable_periods(params: ExtractedParams) -> bool:
    return params.period_before is not None and params.period_after is not None
