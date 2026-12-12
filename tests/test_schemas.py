"""Schema-conformance tests (CONSTR_65, CONSTR_68).

Build answers through the real pipeline and assert they validate against the authoritative
answer/evidence schemas, including the river-removal required fields.
"""
from app.analysis import pipeline, question_router
from app.geometry import build_zones, resolve_location
from app.schema_validate import validate_answer


def _run(question, location, radius, qid, site_id=None):
    geom = resolve_location(location)
    zones = build_zones(geom, radius)
    req = pipeline.PipelineRequest(
        question=question, question_id=qid, zones=zones, radius_m=radius, site_id=site_id
    )
    return pipeline.run(req)


def test_water_answer_is_schema_valid():
    result = _run("Has water extent changed here since 2020?", "45.01, 10.01", 1000, "q1")
    errors = validate_answer(result.to_submission_record())
    assert errors == [], errors


def test_river_removal_answer_has_required_fields_and_is_valid():
    result = _run(
        "Was a river barrier removed near this location after 2019?",
        "50.01, 5.01", 1500, "q2",
    )
    assert result.analysis_type == question_router.RIVER_BARRIER_REMOVAL
    record = result.to_submission_record()
    for field in ("barrier_status", "removal_window", "connected_reaches",
                  "upstream_downstream_measurements", "flood_comparison"):
        assert field in record, f"missing {field}"
    assert record["barrier_status"] in ("Present", "Absent", "Uncertain")
    assert validate_answer(record) == []


def test_insufficient_evidence_has_needs_review_and_no_fabricated_values():
    # No network in the test environment -> genuine insufficient-evidence case.
    result = _run("Has water extent changed here since 2020?", "12.34, 56.78", 800, "q3")
    record = result.to_submission_record()
    assert record["needs_review"] is True
    assert record["confidence"] == "low"
    # No measured indicator should carry a numeric before/after when no scenes were read.
    for name, value in record["values"].items():
        if not any(ch.name == name and ch.measured for ch in result.indicator_changes):
            assert value["before"] is None and value["after"] is None


def test_required_submission_fields_present():
    result = _run("How much has vegetation changed since 2021?", "45.01, 10.01", 500, "q4")
    record = result.to_submission_record()
    for field in ("question_id", "answer", "confidence", "needs_review", "evidence"):
        assert field in record
