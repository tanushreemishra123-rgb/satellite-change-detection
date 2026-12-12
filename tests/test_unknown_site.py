"""Unknown-site and generalisation tests (CONSTR_65, REQ_12).

Confirm that a request with raw coordinates (never seen in any manifest) runs through the
same analysis code path, that an unknown site_id is a clean 4xx, and that no hard-coded
benchmark answer is returned.
"""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_unknown_site_id_returns_4xx_json_not_500():
    r = client.get("/sites/this_site_does_not_exist/evidence")
    assert r.status_code == 404
    assert r.json()["error"] == "unknown_site"


def test_unknown_site_ask_is_4xx_json():
    r = client.post("/ask", json={"site_id": "nope_not_real", "question": "Has water changed since 2020?"})
    assert r.status_code == 422
    assert "detail" in r.json() or "error" in r.json()


def test_raw_coordinates_run_the_same_path_as_a_site():
    # An unseen coordinate + 'since 2020' must produce a structured answer, not an error.
    r = client.post(
        "/ask",
        json={"location": "48.2082, 16.3738", "question": "How did water extent change since 2020?"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["analysis_type"] in ("water_change",)
    assert "confidence" in body and "needs_review" in body and "evidence" in body


def test_no_fabricated_values_for_unseen_location():
    r = client.post(
        "/ask",
        json={"location": "48.2082, 16.3738", "question": "How did water extent change since 2020?"},
    )
    body = r.json()
    # With no reachable catalogue, every measurement must be marked not-measured.
    assert all(m["measured"] is False for m in body["measurements"])
    assert body["needs_review"] is True


def test_missing_location_and_site_is_rejected():
    r = client.post("/ask", json={"question": "Has anything changed?"})
    assert r.status_code == 422


def test_radius_below_minimum_is_rejected():
    r = client.post("/ask", json={"location": "45.01, 10.01", "question": "water since 2020?", "radius_m": 10})
    assert r.status_code == 422
