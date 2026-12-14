"""FastAPI application: REST API and static web viewer (REQ_02, REQ_03).

Endpoints: GET /health, POST /sites, GET /sites/{id}/indicators, POST /ask,
GET /sites/{id}/evidence. The single Docker Compose service serves both the REST API and
the static map viewer (same origin), so `docker compose up` starts the API and the viewer
together. All error paths return JSON with a 4xx status, never a 500 or a stack trace.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .analysis import pipeline, question_router
from .config import DEFAULT_RADIUS_M
from .evidence import ResultStore, StoredResult
from .geometry import GeometryError, build_zones, clamp_radius, resolve_location
from .models import ArtifactPreviewRequest, AskRequest, SiteCreateRequest
from .schema_validate import validate_answer
from .sites import (
    REFERENCE_GEOMETRY_DIR,
    manifest_inputs_for,
    new_site_id,
    register_manifest,
)

app = FastAPI(title="Satellite Change Detection Assistant", version="1.0.0")
STORE = ResultStore()
_OUTPUTS_DIR = Path(__file__).resolve().parent.parent / "outputs"
_SAFE_ARTIFACT_PART = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

# Register committed manifest sites at import time so site_id resolution works regardless
# of how the app is launched (uvicorn, docker, or an in-process test client).
register_manifest(STORE)


@app.on_event("startup")
def _load_manifest() -> None:
    register_manifest(STORE)


# --------------------------------------------------------------------------------------
# Error handling: always JSON, always 4xx for client/data problems (CONSTR_10)
# --------------------------------------------------------------------------------------
@app.exception_handler(GeometryError)
async def _geometry_error(_: Request, exc: GeometryError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"error": "invalid_location", "detail": str(exc)})


@app.exception_handler(ValueError)
async def _value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"error": "invalid_request", "detail": str(exc)})


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
def _zone_features(zones: list[dict[str, Any]] | None, manifest_zones: Any) -> list[dict[str, Any]]:
    features: list[dict[str, Any]] = []
    if zones:
        features.extend(zones)
    if isinstance(manifest_zones, dict) and manifest_zones.get("type") == "FeatureCollection":
        features.extend(manifest_zones.get("features", []))
    return features


def _resolve_request_geometry(
    *,
    location: Any,
    site_id: str | None,
    radius_m: int | None,
    zones: list[dict[str, Any]] | None,
):
    """Resolve geometry + zones for a request; shared by /sites and /ask (CONSTR_61)."""
    manifest_inputs: dict[str, Any] = {}
    default_radius = DEFAULT_RADIUS_M
    manifest_zone_data: Any = None
    manifest_reaches: Any = None
    resolved_site_id = site_id

    if site_id is not None:
        site = STORE.get_site(site_id)
        if site is None:
            raise GeometryError(f"unknown site_id: {site_id}")
        manifest_inputs = site.get("manifest_inputs") or manifest_inputs_for(site_id, site)
        location = manifest_inputs.get("location")
        if manifest_inputs.get("default_radius_m"):
            default_radius = int(manifest_inputs["default_radius_m"])
        manifest_zone_data = manifest_inputs.get("zones")
        manifest_reaches = manifest_inputs.get("connected_reaches")

    geom = resolve_location(location)
    radius, note = clamp_radius(radius_m, default_radius)
    zone_features = _zone_features(zones, manifest_zone_data)
    resolved = build_zones(geom, radius, zone_features)
    notes = [note] if note else []
    return resolved, radius, resolved_site_id, manifest_reaches, notes


def _normalise_question(question: str) -> str:
    """Compare generated-development artifact questions without changing user text."""
    return " ".join(question.casefold().split())


def _artifact_preview(site_id: str, question: str) -> dict[str, Any] | None:
    """Find a generated local preview for the matching development result.

    This is intentionally a display-only fallback. It never supplies an answer or a
    measurement to the analysis pipeline; unseen locations continue through live
    retrieval and retain the normal insufficient-evidence behaviour when data is
    unavailable.
    """
    if not _SAFE_ARTIFACT_PART.fullmatch(site_id):
        return None
    site_dir = _OUTPUTS_DIR / site_id
    if not site_dir.is_dir():
        return None

    expected_question = _normalise_question(question)
    for candidate in site_dir.iterdir():
        if not candidate.is_dir() or not _SAFE_ARTIFACT_PART.fullmatch(candidate.name):
            continue
        answer_path = candidate / "answer.json"
        status_path = candidate / "artifact-status.json"
        before_path = candidate / "before_chip.png"
        after_path = candidate / "after_chip.png"
        if not (answer_path.is_file() and status_path.is_file() and before_path.is_file() and after_path.is_file()):
            continue
        try:
            answer = json.loads(answer_path.read_text(encoding="utf-8"))
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if _normalise_question(str(answer.get("question", ""))) != expected_question:
            continue
        if status.get("status") != "generated_from_retrieved_evidence":
            continue
        prefix = f"/artifacts/{site_id}/{candidate.name}"
        return {
            "available": True,
            "question_id": candidate.name,
            "before_url": f"{prefix}/before_chip.png",
            "after_url": f"{prefix}/after_chip.png",
            "source": "generated_development_artifact",
        }
    return None


# --------------------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------------------
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sites")
def create_site(req: SiteCreateRequest) -> JSONResponse:
    """Register a site and return the resolved geometry used (CONSTR_11)."""
    resolved, radius, ref_site_id, _reaches, notes = _resolve_request_geometry(
        location=req.location, site_id=req.site_id, radius_m=req.radius_m, zones=req.zones
    )
    from .geometry import to_geojson

    geometry = resolved.final_geometry_geojson()
    site_id = ref_site_id or req.site_id or new_site_id(geometry)
    record = {
        "site_id": site_id,
        "location": geometry,
        "default_radius_m": radius,
        "source": "api",
        "manifest_inputs": {
            "site_id": site_id,
            "location": geometry,
            "default_radius_m": radius,
            "zones": {"type": "FeatureCollection", "features": req.zones or []},
            "connected_reaches": None,
        },
        "named_zones": list(resolved.named_zones.keys()),
    }
    STORE.put_site(site_id, record)
    return JSONResponse(
        status_code=201,
        content={
            "site_id": site_id,
            "geometry": geometry,
            "geometry_used": geometry,
            "source_geometry": to_geojson(resolved.source_geometry) if resolved.source_geometry else geometry,
            "radius_m": radius,
            "comparison_ring": to_geojson(resolved.comparison_ring),
            "named_zones": list(resolved.named_zones.keys()),
            "notes": notes,
        },
    )


@app.post("/ask")
def ask(req: AskRequest) -> JSONResponse:
    """Run the analysis pipeline and return a structured JSON answer (CONSTR_06-08)."""
    resolved, radius, ref_site_id, manifest_reaches, notes = _resolve_request_geometry(
        location=req.location, site_id=req.site_id, radius_m=req.radius_m, zones=req.zones
    )
    geometry = resolved.final_geometry_geojson()
    site_id = ref_site_id or new_site_id(geometry)
    if not STORE.has_site(site_id):
        STORE.put_site(site_id, {"site_id": site_id, "location": geometry, "default_radius_m": radius, "source": "ask"})

    preq = pipeline.PipelineRequest(
        question=req.question,
        question_id=req.question_id or f"q_{site_id}",
        zones=resolved,
        radius_m=radius,
        language=req.language,
        site_id=site_id,
        explicit_before=req.period_before,
        explicit_after=req.period_after,
        explicit_event_date=req.event_date,
        explicit_indicators=req.indicators,
        manifest_connected_reaches=manifest_reaches,
        radius_notes=notes,
    )
    result = pipeline.run(preq)
    answer = result.to_api_answer()

    STORE.put_result(
        StoredResult(
            site_id=site_id,
            answer=answer,
            evidence=answer.get("evidence", []),
            indicators=result.indicator_rows(),
        )
    )
    return JSONResponse(status_code=200, content=answer)


@app.get("/sites/{site_id}/indicators")
def site_indicators(site_id: str) -> JSONResponse:
    """Per-indicator before/after/difference/unit/uncertainty/scene_count (CONSTR_09, CONSTR_13)."""
    if not STORE.has_site(site_id):
        return JSONResponse(status_code=404, content={"error": "unknown_site", "site_id": site_id})
    stored = STORE.get_result(site_id)
    rows = stored.indicators if stored else []
    return JSONResponse(
        status_code=200,
        content={
            "site_id": site_id,
            "indicators": rows,
            "note": (
                "run POST /ask for this site to populate measured indicators"
                if not rows
                else "measured from the most recent analysis"
            ),
        },
    )


@app.get("/sites/{site_id}/evidence")
def site_evidence(site_id: str) -> JSONResponse:
    """Evidence records of the site's most recent result (CONSTR_14, CONSTR_56)."""
    if not STORE.has_site(site_id):
        return JSONResponse(status_code=404, content={"error": "unknown_site", "site_id": site_id})
    stored = STORE.get_result(site_id)
    evidence = stored.evidence if stored else []
    return JSONResponse(status_code=200, content={"site_id": site_id, "evidence": evidence})


@app.post("/artifact-preview")
def artifact_preview(req: ArtifactPreviewRequest) -> JSONResponse:
    """Return local PNG preview URLs when a matching generated artifact exists."""
    if not STORE.has_site(req.site_id):
        return JSONResponse(status_code=404, content={"error": "unknown_site", "site_id": req.site_id})
    preview = _artifact_preview(req.site_id, req.question)
    if preview is None:
        return JSONResponse(
            status_code=200,
            content={
                "available": False,
                "reason": "No generated local preview matches this site and question.",
            },
        )
    return JSONResponse(status_code=200, content=preview)


# --------------------------------------------------------------------------------------
# Static web viewer (served by the same stack; mounted last so API routes win)
# --------------------------------------------------------------------------------------
_VIEWER_DIR = Path(__file__).resolve().parent.parent / "viewer"
if _OUTPUTS_DIR.is_dir():
    app.mount("/artifacts", StaticFiles(directory=str(_OUTPUTS_DIR)), name="artifacts")
if _VIEWER_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_VIEWER_DIR), html=True), name="viewer")
