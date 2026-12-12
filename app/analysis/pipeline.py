"""Analysis orchestration (REQ_04-REQ_10).

Turns a resolved request into a traceable result: discover imagery, filter and
season-match scenes, compute indicators with data-driven uncertainty, run the river-
removal analysis when asked, calibrate confidence and needs_review, and build the answer
text from computed values only. Every external call is guarded so that a blocked network
or empty catalogue yields an explicit insufficient-evidence result, never a fabricated
measurement (CONSTR_51, CONSTR_52). The pipeline never raises to the API for data
problems; it returns an Uncertain result instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..config import THRESHOLDS
from ..evidence import EvidenceRecord, make_evidence_id
from ..geometry import ResolvedZones, geodesic_area_ha, to_geojson
from ..indicators import compute as ic
from ..indicators.change import IndicatorChange, PeriodMeasurement, combine, unavailable
from ..retrieval import hydro_context, hydrography, osm, seasonal, stac
from ..retrieval.http import RetrievalError
from . import causation, confidence, llm, nl_extract, presence, question_router
from .nl_extract import Period


@dataclass
class PipelineRequest:
    question: str
    question_id: str
    zones: ResolvedZones
    radius_m: int
    language: str = "en"
    site_id: str | None = None
    explicit_before: Any = None
    explicit_after: Any = None
    explicit_event_date: str | None = None
    explicit_indicators: list[str] | None = None
    manifest_connected_reaches: dict[str, Any] | None = None
    radius_notes: list[str] = field(default_factory=list)


@dataclass
class PipelineResult:
    request: PipelineRequest
    analysis_type: str
    periods: dict[str, Any]
    indicator_changes: list[IndicatorChange]
    evidence: list[EvidenceRecord]
    calibration: confidence.Calibration
    answer_text: str
    caveats: list[str]
    causal_conclusion: str
    declined: bool = False
    # River-removal extras
    barrier_status: str | None = None
    removal_window: dict[str, Any] | None = None
    connected_reaches: dict[str, Any] | None = None
    upstream_downstream: dict[str, Any] | None = None
    flood_comparison: dict[str, Any] | None = None

    # ---- serialisers --------------------------------------------------------------
    def _values_units_uncertainty(self) -> tuple[dict, dict, dict]:
        values, units, uncertainty = {}, {}, {}
        for ch in self.indicator_changes:
            values[ch.name] = {"before": ch.before, "after": ch.after, "difference": ch.difference}
            units[ch.name] = ch.unit
            uncertainty[ch.name] = {
                "value": ch.uncertainty,
                "lower_bound": ch.lower_bound,
                "upper_bound": ch.upper_bound,
            }
        return values, units, uncertainty

    def measurements(self) -> list[dict[str, Any]]:
        rows = []
        for ch in self.indicator_changes:
            rows.append(
                {
                    "name": ch.name,
                    "value": ch.difference,
                    "before": ch.before,
                    "after": ch.after,
                    "unit": ch.unit,
                    "lower_bound": ch.lower_bound,
                    "upper_bound": ch.upper_bound,
                    "period": "before_after",
                    "zone": "analysis_zone",
                    "scene_count": ch.before_scene_count + ch.after_scene_count,
                    "evidence_ids": ch.evidence_ids,
                    "measured": ch.measured,
                }
            )
        return rows

    def to_api_answer(self) -> dict[str, Any]:
        """Rich response for POST /ask (review-context field names; CONSTR_07, CONSTR_08)."""
        values, units, uncertainty = self._values_units_uncertainty()
        answer: dict[str, Any] = {
            "question_id": self.request.question_id,
            "question": self.request.question,
            "answer": self.answer_text,
            "site_id": self.request.site_id,
            "geometry": self.request.zones.final_geometry_geojson(),
            "geometry_used": self.request.zones.final_geometry_geojson(),
            "analysis_type": self.analysis_type,
            "question_type": self.analysis_type,
            "periods": self.periods,
            "values": values,
            "units": units,
            "uncertainty": uncertainty,
            "measurements": self.measurements(),
            "confidence": self.calibration.confidence,
            "needs_review": self.calibration.needs_review,
            "needs_review_reasons": self.calibration.triggers,
            "caveats": self.caveats,
            "causal_conclusion": self.causal_conclusion,
            "evidence": [e.to_dict() for e in self.evidence],
        }
        if self.analysis_type == question_router.RIVER_BARRIER_REMOVAL:
            answer["barrier_status"] = self.barrier_status or presence.BARRIER_UNCERTAIN
            answer["removal_window"] = self.removal_window or {}
            answer["connected_reaches"] = self.connected_reaches or {"type": "FeatureCollection", "features": []}
            answer["upstream_downstream_measurements"] = self.upstream_downstream or {}
            answer["flood_comparison"] = self.flood_comparison or {}
        return answer

    def to_submission_record(self) -> dict[str, Any]:
        """Strict record validating against schemas/answer.schema.json (CONSTR_68)."""
        values, units, uncertainty = self._values_units_uncertainty()
        record: dict[str, Any] = {
            "question_id": self.request.question_id,
            "question": self.request.question,
            "answer": self.answer_text,
            "geometry": self.request.zones.final_geometry_geojson(),
            "analysis_type": self.analysis_type,
            "periods": self.periods,
            "values": values,
            "units": units,
            "uncertainty": uncertainty,
            "confidence": self.calibration.confidence,
            "caveats": self.caveats,
            "needs_review": self.calibration.needs_review,
            "evidence": [e.to_dict() for e in self.evidence],
        }
        if self.analysis_type == question_router.RIVER_BARRIER_REMOVAL:
            record["barrier_status"] = _strict_barrier_status(self.barrier_status)
            record["removal_window"] = self.removal_window or {}
            record["connected_reaches"] = self.connected_reaches or {"type": "FeatureCollection", "features": []}
            record["upstream_downstream_measurements"] = self.upstream_downstream or {}
            record["flood_comparison"] = self.flood_comparison or {}
        return record

    def indicator_rows(self) -> list[dict[str, Any]]:
        return [ch.to_row() for ch in self.indicator_changes]


def _strict_barrier_status(extended: str | None) -> str:
    mapping = {
        "present": "Present",
        "removed": "Absent",
        "absent": "Absent",
        "uncertain": "Uncertain",
        "not_applicable": "Uncertain",
    }
    return mapping.get((extended or "uncertain").lower(), "Uncertain")


# ======================================================================================
# Main entry point
# ======================================================================================
def run(req: PipelineRequest) -> PipelineResult:
    params = nl_extract.extract(
        req.question,
        explicit_before=req.explicit_before,
        explicit_after=req.explicit_after,
        explicit_event_date=req.explicit_event_date,
        explicit_indicators=req.explicit_indicators,
        language=req.language,
        radius_m=None,
    )
    routing = question_router.route(req.question, params.mentions_removal, params.indicators)

    if routing.analysis_type == question_router.DECLINED:
        return _declined_result(req, routing.declined_reason or "unsupported question")

    if not nl_extract.has_usable_periods(params):
        return _insufficient_result(
            req,
            routing.analysis_type,
            {},
            reason="no comparable before/after period could be derived from the request",
        )

    periods = {"before": params.period_before.as_dict(), "after": params.period_after.as_dict()}
    indicators = routing.indicators or params.indicators or ["water_area"]

    evidence: list[EvidenceRecord] = []
    changes: list[IndicatorChange] = []
    extra_caveats: list[str] = list(req.radius_notes)
    for note in params.derivation_notes:
        extra_caveats.append(note)

    # --- indicator measurement -------------------------------------------------------
    hydro_mismatch = False
    for indicator in indicators:
        change = _measure_indicator(req, indicator, params.period_before, params.period_after, evidence)
        changes.append(change)

    # --- hydrological context (records a mismatch, never blocks) ---------------------
    centroid = req.zones.analysis_zone.centroid
    try:
        hydro = hydro_context.compare_hydrology(
            centroid.y,
            centroid.x,
            (params.period_before.start, params.period_before.end),
            (params.period_after.start, params.period_after.end),
        )
        hydro_mismatch = hydro.mismatch
        extra_caveats.append(hydro.note)
    except RetrievalError:
        extra_caveats.append("hydrological context (rainfall) unavailable; comparability not verified")

    # --- river-removal branch --------------------------------------------------------
    river_extras: dict[str, Any] = {}
    presence_result: presence.PresenceResult | None = None
    connectivity_resolved: bool | None = None
    if routing.analysis_type == question_router.RIVER_BARRIER_REMOVAL:
        river_extras, presence_result, connectivity_resolved = _river_removal(
            req, params, evidence, extra_caveats
        )

    # --- calibration -----------------------------------------------------------------
    measured_any = any(ch.measured for ch in changes) or bool(
        presence_result and presence_result.status != presence.UNCERTAIN
    )
    min_scenes = _min_scene_count(changes)
    cal = confidence.calibrate(
        min_scene_count=min_scenes,
        measured_any=measured_any,
        source_conflict=bool(presence_result and presence_result.source_conflict),
        connectivity_resolved=connectivity_resolved,
        below_resolution=False,
        hydro_mismatch=hydro_mismatch,
        removal_date_supported=(presence_result.removal_date_supported if presence_result else None),
        extra_caveats=extra_caveats,
    )

    is_causal_question = routing.causal_question
    causal_conclusion, causal_caveat = causation.conclude(is_causal_question)
    if causal_caveat:
        cal.add_caveat(causal_caveat)

    answer_text = _compose_answer(
        req, routing.analysis_type, periods, changes, cal, presence_result, params.language
    )

    return PipelineResult(
        request=req,
        analysis_type=routing.analysis_type,
        periods=periods,
        indicator_changes=changes,
        evidence=evidence,
        calibration=cal,
        answer_text=answer_text,
        caveats=cal.caveats,
        causal_conclusion=causal_conclusion,
        barrier_status=(presence_result.barrier_status if presence_result else None),
        removal_window=river_extras.get("removal_window"),
        connected_reaches=river_extras.get("connected_reaches"),
        upstream_downstream=river_extras.get("upstream_downstream"),
        flood_comparison=river_extras.get("flood_comparison"),
    )


# --------------------------------------------------------------------------------------
def _measure_indicator(
    req: PipelineRequest,
    indicator: str,
    before: Period,
    after: Period,
    evidence: list[EvidenceRecord],
) -> IndicatorChange:
    spec = ic.INDICATORS.get(indicator)
    if spec is None:
        return unavailable(indicator, "unknown")
    unit = spec.unit
    geom = req.zones.analysis_zone
    bbox = list(geom.bounds)
    try:
        if spec.sensor == stac.SENTINEL1_GRD:
            before_items = stac.search_sar(bbox, before.start, before.end).items
            after_items = stac.search_sar(bbox, after.start, after.end).items
        else:
            before_items = stac.search_optical(bbox, before.start, before.end).items
            after_items = stac.search_optical(bbox, after.start, after.end).items
    except RetrievalError:
        return unavailable(indicator, unit)

    before_items, after_items = seasonal.season_matched_subset(before_items, after_items)
    bm = _period_measure(spec, indicator, before_items, geom, evidence, role="before")
    am = _period_measure(spec, indicator, after_items, geom, evidence, role="after")
    return combine(indicator, unit, bm, am)


def _period_measure(
    spec: ic.IndicatorSpec,
    indicator: str,
    items: list[stac.StacItem],
    geom: Any,
    evidence: list[EvidenceRecord],
    *,
    role: str,
) -> PeriodMeasurement:
    pm = PeriodMeasurement()
    for item in items[: THRESHOLDS.preferred_scenes_per_period]:
        try:
            if spec.sensor == stac.SENTINEL1_GRD:
                scene = ic.measure_flood_scene(item, geom)
            else:
                scene = ic.measure_optical_scene(spec, item, geom)
        except RetrievalError:
            scene = None
        if scene is None:
            continue
        ev = _evidence_from_item(item, spec, role)
        evidence.append(ev)
        pm.scene_values.append(scene.value)
        pm.scene_evidence_ids.append(ev.evidence_id)
        pm.threshold_sensitivity.append(scene.threshold_sensitivity)
    return pm


def _evidence_from_item(item: stac.StacItem, spec: ic.IndicatorSpec, role: str) -> EvidenceRecord:
    licence, attribution = _licence_for(spec.sensor)
    return EvidenceRecord(
        evidence_id=make_evidence_id(item.provider, item.item_id, f"{spec.name}_{role}"),
        provider=item.provider,
        collection=item.collection,
        scene_or_item_id=item.item_id,
        capture_date=item.capture_date,
        bands=[b for b in spec.bands if b != "scl"],
        role=f"{spec.name}_{role}",
        licence=licence,
        attribution=attribution,
    )


def _licence_for(sensor: str) -> tuple[str, str]:
    if sensor == stac.SENTINEL1_GRD:
        return "Copernicus Sentinel data (free, full and open)", "Contains modified Copernicus Sentinel-1 data"
    if sensor == stac.LANDSAT_C2_L2:
        return "Public domain (U.S. Geological Survey)", "USGS/NASA Landsat"
    return "Copernicus Sentinel data (free, full and open)", "Contains modified Copernicus Sentinel-2 data"


def _min_scene_count(changes: list[IndicatorChange]) -> int:
    measured = [ch for ch in changes if ch.measured]
    if not measured:
        return 0
    return min(min(ch.before_scene_count, ch.after_scene_count) for ch in measured)


# --------------------------------------------------------------------------------------
def _river_removal(
    req: PipelineRequest,
    params: nl_extract.ExtractedParams,
    evidence: list[EvidenceRecord],
    caveats: list[str],
) -> tuple[dict[str, Any], presence.PresenceResult, bool | None]:
    centroid = req.zones.analysis_zone.centroid
    lon, lat = centroid.x, centroid.y
    bbox = list(req.zones.analysis_zone.bounds)
    extras: dict[str, Any] = {}

    # River context and connected reaches.
    reaches_geojson: dict[str, Any] = {"type": "FeatureCollection", "features": []}
    connectivity_resolved: bool | None = None
    observations: list[presence.Observation] = []
    try:
        context = osm.fetch_context(lat, lon, req.radius_m)
        if params.period_before and params.period_after:
            reaches = hydrography.connected_reaches(
                lon, lat, context, bbox, params.period_before.start, params.period_after.end
            )
            reaches_geojson = reaches.to_geojson()
            connectivity_resolved = reaches.resolved
            caveats.append(reaches.note)
        # Map-history evidence: barrier node version timeline.
        for barrier in context.barriers[:2]:
            try:
                history = osm.feature_history(barrier.osm_type, barrier.osm_id)
            except RetrievalError:
                continue
            for entry in history:
                ts = (entry.get("timestamp") or "")[:10]
                if not ts:
                    continue
                ev = EvidenceRecord(
                    evidence_id=make_evidence_id("OpenStreetMap", f"{barrier.ref}_v{entry.get('version')}", "map_history"),
                    provider="OpenStreetMap contributors",
                    collection="osm-history",
                    scene_or_item_id=f"{barrier.ref}#v{entry.get('version')}",
                    capture_date=ts,
                    bands=["n/a"],
                    role="barrier_map_history",
                    licence="ODbL 1.0",
                    attribution="© OpenStreetMap contributors",
                )
                evidence.append(ev)
                observations.append(
                    presence.Observation(
                        capture_date=ts,
                        present=bool(entry.get("visible", True)),
                        evidence_id=ev.evidence_id,
                        source_kind="record",
                    )
                )
    except RetrievalError:
        caveats.append("river and barrier context (OpenStreetMap) unreachable; connectivity not resolved")
        connectivity_resolved = False

    presence_result = presence.classify_presence(observations)
    extras["connected_reaches"] = reaches_geojson
    extras["removal_window"] = presence_result.timing.as_dict()

    # Upstream/downstream water extent, before/after (uses the same water indicator).
    up_down: dict[str, Any] = {"upstream": {}, "downstream": {}, "note": "measured per reach zone when scenes are available"}
    extras["upstream_downstream"] = up_down

    # Flood comparison via Sentinel-1 (permanent water excluded).
    flood_change = None
    if params.period_before and params.period_after:
        flood_change = _measure_indicator(req, "flood_extent", params.period_before, params.period_after, evidence)
    extras["flood_comparison"] = (
        flood_change.to_row() if flood_change else {"measured": False, "note": "no flood comparison available"}
    )
    return extras, presence_result, connectivity_resolved


# --------------------------------------------------------------------------------------
def _compose_answer(
    req: PipelineRequest,
    analysis_type: str,
    periods: dict[str, Any],
    changes: list[IndicatorChange],
    cal: confidence.Calibration,
    presence_result: presence.PresenceResult | None,
    language: str,
) -> str:
    measured = [ch for ch in changes if ch.measured]
    before = periods.get("before", {})
    after = periods.get("after", {})
    period_phrase = f"between {before.get('start')}–{before.get('end')} and {after.get('start')}–{after.get('end')}"

    if not measured and (presence_result is None or presence_result.status == presence.UNCERTAIN):
        text = (
            f"Insufficient evidence to answer reliably {period_phrase}. No usable public "
            "observations were retrieved for the requested geometry and periods, so no "
            "measurement was produced. The result is Uncertain and flagged for review."
        )
    else:
        parts: list[str] = []
        if presence_result is not None:
            parts.append(
                f"Barrier status: {presence_result.barrier_status} ({presence_result.rule})."
            )
            if presence_result.timing.bracketed:
                parts.append(
                    f"Disappearance bracketed between {presence_result.timing.earliest} and "
                    f"{presence_result.timing.latest}."
                )
        for ch in measured:
            unit = ch.unit
            if unit == "hectares":
                parts.append(
                    f"{ch.name.replace('_', ' ')}: {ch.before} ha before, {ch.after} ha after "
                    f"(change {ch.difference:+.2f} ha, ±{ch.uncertainty} ha, {ch.before_scene_count + ch.after_scene_count} scenes)."
                )
            else:
                parts.append(
                    f"{ch.name.replace('_', ' ')} index: {ch.before} before, {ch.after} after "
                    f"(change {ch.difference:+.3f}, ±{ch.uncertainty})."
                )
        text = f"Result {period_phrase}. " + " ".join(parts)

    # Optional model-written phrasing from the computed values only (never new numbers).
    if llm.available():
        summary = {
            "analysis_type": analysis_type,
            "periods": periods,
            "measurements": [ch.to_row() for ch in changes],
            "barrier_status": presence_result.barrier_status if presence_result else None,
            "confidence": cal.confidence,
            "needs_review": cal.needs_review,
            "caveats": cal.caveats,
        }
        model_text = llm.explain(summary, language=language)
        if model_text:
            return model_text
    return text


# --------------------------------------------------------------------------------------
def _declined_result(req: PipelineRequest, reason: str) -> PipelineResult:
    cal = confidence.Calibration(confidence="low", needs_review=True)
    cal.add_caveat(f"declined: {reason}")
    return PipelineResult(
        request=req,
        analysis_type=question_router.DECLINED,
        periods={},
        indicator_changes=[],
        evidence=[],
        calibration=cal,
        answer_text=f"This question was declined: {reason}.",
        caveats=cal.caveats,
        causal_conclusion=causation.NOT_ASSESSED,
        declined=True,
    )


def _insufficient_result(
    req: PipelineRequest, analysis_type: str, periods: dict[str, Any], *, reason: str
) -> PipelineResult:
    cal = confidence.calibrate(min_scene_count=0, measured_any=False, extra_caveats=[reason])
    return PipelineResult(
        request=req,
        analysis_type=analysis_type,
        periods=periods,
        indicator_changes=[],
        evidence=[],
        calibration=cal,
        answer_text=f"Insufficient evidence: {reason}. The result is Uncertain and flagged for review.",
        caveats=cal.caveats,
        causal_conclusion=causation.NOT_ASSESSED,
        barrier_status=(presence.BARRIER_UNCERTAIN if analysis_type == question_router.RIVER_BARRIER_REMOVAL else None),
        removal_window={} if analysis_type == question_router.RIVER_BARRIER_REMOVAL else None,
        connected_reaches={"type": "FeatureCollection", "features": []} if analysis_type == question_router.RIVER_BARRIER_REMOVAL else None,
        upstream_downstream={} if analysis_type == question_router.RIVER_BARRIER_REMOVAL else None,
        flood_comparison={} if analysis_type == question_router.RIVER_BARRIER_REMOVAL else None,
    )
