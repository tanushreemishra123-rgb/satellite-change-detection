#!/usr/bin/env python3
"""Generate development answers and evidence-backed output artifacts.

- answers/development_answers.jsonl: one record per question in
  data/development_questions.jsonl, produced by the real pipeline and validated against
  schemas/answer.schema.json (CONSTR_68). Where public catalogues are unreachable (for
  example offline), records are honest insufficient-evidence results, never fabricated.
- outputs/<site_id>/<question_id>/: COG, GeoJSON, before/after PNG chips and JSONL
  generated only from the selected evidence scenes. When a scene cannot be re-retrieved,
  an artifact-status.json records that honest limitation instead.
- outputs/example/: a separate format-only demonstration retained for offline inspection.

Run from the repository root:  python scripts/generate_dev_outputs.py
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import artifacts  # noqa: E402
from app.analysis import pipeline  # noqa: E402
from app.geometry import build_zones, resolve_location  # noqa: E402
from app.indicators import compute as indicator_compute  # noqa: E402
from app.retrieval import stac  # noqa: E402
from app.retrieval.http import RetrievalError  # noqa: E402
from app.retrieval.raster import BandArray, resample_to_grid  # noqa: E402
from app.schema_validate import validate_answer  # noqa: E402
from app.sites import load_manifest_sites, manifest_inputs_for  # noqa: E402


def _manifest_index() -> dict:
    index = {}
    for site in load_manifest_sites():
        index[site["site_id"]] = site
    return index


def _output_site_id(question: dict[str, Any], manifest: dict[str, dict[str, Any]]) -> str:
    """Use a manifest id even when a development question supplies coordinates."""
    if question.get("site_id"):
        return str(question["site_id"])
    location = question.get("location")
    if location is not None:
        supplied = resolve_location(location)
        for site_id, site in manifest.items():
            known = resolve_location(manifest_inputs_for(site_id, site)["location"])
            if supplied.equals_exact(known, tolerance=1e-9):
                return site_id
    return f"question_{question['question_id']}"


def generate_answers() -> list[tuple[dict[str, Any], pipeline.PipelineResult, dict[str, Any], str]]:
    questions_path = ROOT / "data" / "development_questions.jsonl"
    out_path = ROOT / "answers" / "development_answers.jsonl"
    manifest = _manifest_index()
    records = []
    generated = []
    if not questions_path.exists():
        print("no development_questions.jsonl; skipping answer file")
        return generated

    for line in questions_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        q = json.loads(line)
        site_id = q.get("site_id")
        if site_id and site_id in manifest:
            inputs = manifest_inputs_for(site_id, manifest[site_id])
            location = inputs["location"]
            radius = int(q.get("radius_m") or inputs.get("default_radius_m") or 500)
        else:
            location = q.get("location")
            radius = int(q.get("radius_m") or 500)
        geom = resolve_location(location)
        zones = build_zones(geom, radius)
        req = pipeline.PipelineRequest(
            question=q["question"],
            question_id=q["question_id"],
            zones=zones,
            radius_m=radius,
            language=q.get("language", "en"),
            site_id=site_id,
        )
        result = pipeline.run(req)
        record = result.to_submission_record()
        errors = validate_answer(record)
        status = "VALID" if not errors else f"SCHEMA ERRORS: {errors}"
        print(f"{q['question_id']}: {record['analysis_type']} / {record['confidence']} "
              f"/ needs_review={record['needs_review']} -> {status}")
        records.append(record)
        generated.append((q, result, record, _output_site_id(q, manifest)))

    artifacts.write_jsonl(records, out_path)
    print(f"wrote {len(records)} answers -> {out_path.relative_to(ROOT)}")
    return generated


def _scene_for_evidence(
    result: pipeline.PipelineResult, role: str, period: dict[str, str]
) -> tuple[Any, Any] | None:
    """Re-find one recorded Sentinel-2 item and read its classified source grid."""
    evidence = next((item for item in result.evidence if item.role == role), None)
    if evidence is None:
        return None
    capture = date.fromisoformat(evidence.capture_date)
    # Search a small date window around the exact evidence date, then require the recorded
    # item id. This prevents a similarly dated but different scene from being substituted.
    found = stac.search_optical(
        list(result.request.zones.analysis_zone.bounds),
        capture - timedelta(days=1),
        capture + timedelta(days=1),
        limit=100,
    )
    item = next((candidate for candidate in found.items if candidate.item_id == evidence.scene_or_item_id), None)
    if item is None:
        return None
    spec = indicator_compute.INDICATORS["water_area"]
    raster = indicator_compute.measure_optical_area_raster(spec, item, result.request.zones.analysis_zone)
    return (item, raster) if raster is not None else None


def _preview_chip(scene: Any) -> Any:
    """Convert the real reflectance preview band to an 8-bit PNG chip."""
    import numpy as np

    values = np.asarray(scene.preview, dtype="float64")
    usable = np.isfinite(values) & np.asarray(scene.valid, dtype=bool)
    chip = np.zeros(values.shape, dtype="uint8")
    if not usable.any():
        return chip
    low, high = np.percentile(values[usable], (2, 98))
    if high <= low:
        high = low + 1.0
    chip[usable] = np.clip((values[usable] - low) * 255.0 / (high - low), 0, 255).astype("uint8")
    return chip


def _status_path(site_id: str, question_id: str) -> Path:
    path = ROOT / "outputs" / site_id / question_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_status(
    out_dir: Path, result: pipeline.PipelineResult, record: dict[str, Any], reason: str
) -> None:
    """Document an unavailable artifact without creating a fabricated raster or chip."""
    artifacts.write_jsonl(result.measurements(), out_dir / "measurements.jsonl")
    (out_dir / "answer.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    (out_dir / "artifact-status.json").write_text(
        json.dumps(
            {
                "status": "not_generated",
                "reason": reason,
                "needs_review": result.calibration.needs_review,
                "caveats": result.caveats,
                "evidence": [item.to_dict() for item in result.evidence],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def generate_site_artifacts(
    generated: list[tuple[dict[str, Any], pipeline.PipelineResult, dict[str, Any], str]]
) -> None:
    """Write real per-question artifacts for development observations when available."""
    import numpy as np

    for question, result, record, site_id in generated:
        out_dir = _status_path(site_id, question["question_id"])
        before = after = None
        try:
            before = _scene_for_evidence(result, "water_area_before", result.periods.get("before", {}))
            after = _scene_for_evidence(result, "water_area_after", result.periods.get("after", {}))
        except (RetrievalError, ValueError):
            before = after = None

        if before is None or after is None:
            _write_status(
                out_dir,
                result,
                record,
                "No matching usable before/after Sentinel-2 evidence scene could be re-retrieved.",
            )
            print(f"{question['question_id']}: no evidence-backed rasters -> {out_dir.relative_to(ROOT)}")
            continue

        before_item, before_scene = before
        after_item, after_scene = after
        aligned_after = resample_to_grid(
            BandArray(
                data=np.asarray(after_scene.mask, dtype="uint8"),
                pixel_area_m2=after_scene.pixel_area_m2,
                nodata=0,
                crs=after_scene.crs,
                transform=after_scene.transform,
            ),
            shape=np.asarray(before_scene.mask).shape,
            transform=before_scene.transform,
            crs=before_scene.crs,
            nearest=True,
        )
        before_mask = np.asarray(before_scene.mask, dtype=bool)
        after_mask = np.nan_to_num(aligned_after, nan=0.0).astype(bool)
        change_mask = (after_mask & ~before_mask).astype("uint8")

        artifacts.write_cog(change_mask, before_scene.transform, before_scene.crs, out_dir / "change_water_gain.tif")
        artifacts.write_change_polygons(change_mask, before_scene.transform, before_scene.crs, out_dir / "change_water_gain.geojson")
        artifacts.write_png_chip(_preview_chip(before_scene), out_dir / "before_chip.png")
        artifacts.write_png_chip(_preview_chip(after_scene), out_dir / "after_chip.png")
        artifacts.write_jsonl(result.measurements(), out_dir / "measurements.jsonl")
        (out_dir / "answer.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        (out_dir / "artifact-status.json").write_text(
            json.dumps(
                {
                    "status": "generated_from_retrieved_evidence",
                    "indicator": "water_area",
                    "before_scene": before_item.item_id,
                    "after_scene": after_item.item_id,
                    "before_capture_date": before_item.capture_date,
                    "after_capture_date": after_item.capture_date,
                    "change_definition": "pixels classified as water after and not before",
                    "crs": before_scene.crs,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"{question['question_id']}: evidence-backed artifacts -> {out_dir.relative_to(ROOT)}")


def generate_example_artifacts() -> None:
    """Emit one file of each output type using the writer code over a synthetic array."""
    import numpy as np
    from affine import Affine

    out_dir = ROOT / "outputs" / "example"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Synthetic 64x64 "before/after" demonstration grids (NOT a measurement).
    rng = np.random.default_rng(42)
    before = (rng.random((64, 64)) > 0.6).astype("uint8")
    after = (rng.random((64, 64)) > 0.4).astype("uint8")
    change = ((after.astype(int) - before.astype(int)) > 0).astype("uint8")

    # A plausible 10 m pixel grid near the synthetic dev coordinates (CRS EPSG:3857).
    transform = Affine(10.0, 0.0, 556000.0, 0.0, -10.0, 6450000.0)
    crs = "EPSG:3857"

    artifacts.write_cog(change, transform, crs, out_dir / "change_water_mask.tif")
    artifacts.write_change_polygons(change, transform, crs, out_dir / "change_polygons.geojson")
    artifacts.write_png_chip((before * 255), out_dir / "before_chip.png")
    artifacts.write_png_chip((after * 255), out_dir / "after_chip.png")
    artifacts.write_jsonl(
        [
            {
                "note": "format demonstration only; synthetic array, not a measurement",
                "indicator": "water_area",
                "unit": "hectares",
            }
        ],
        out_dir / "example_measurements.jsonl",
    )
    (out_dir / "README.md").write_text(
        "# Example outputs\n\n"
        "These files demonstrate the submission's output writers (Cloud-Optimized GeoTIFF, "
        "change GeoJSON, PNG chips, JSONL). They are generated by `app/artifacts.py` from a "
        "small **synthetic** array and are **not** benchmark measurements. The pipeline "
        "never reads them back. Real runs (with network access) write equivalent files into "
        "`outputs/<site_id>/` with traceable evidence.\n",
        encoding="utf-8",
    )
    print(f"wrote example artifacts -> {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    development_runs = generate_answers()
    generate_site_artifacts(development_runs)
    generate_example_artifacts()
