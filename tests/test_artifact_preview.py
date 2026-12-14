"""Tests for the generic offline generated-artifact viewer fallback."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app import main


def test_matching_generated_preview_is_exposed_without_affecting_analysis(tmp_path, monkeypatch):
    artifact = tmp_path / "dev_site_001" / "q_example"
    artifact.mkdir(parents=True)
    (artifact / "answer.json").write_text(
        json.dumps({"question": "Has water changed here since 2020?"}), encoding="utf-8"
    )
    (artifact / "artifact-status.json").write_text(
        json.dumps({"status": "generated_from_retrieved_evidence"}), encoding="utf-8"
    )
    (artifact / "before_chip.png").write_bytes(b"png")
    (artifact / "after_chip.png").write_bytes(b"png")
    monkeypatch.setattr(main, "_OUTPUTS_DIR", tmp_path)

    client = TestClient(main.app)
    response = client.post(
        "/artifact-preview",
        json={"site_id": "dev_site_001", "question": "Has water changed here since 2020?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["before_url"] == "/artifacts/dev_site_001/q_example/before_chip.png"


def test_preview_is_not_returned_when_no_matching_artifact_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_OUTPUTS_DIR", tmp_path)
    client = TestClient(main.app)
    response = client.post(
        "/artifact-preview",
        json={"site_id": "dev_site_001", "question": "A different unseen-location question since 2020"},
    )

    assert response.status_code == 200
    assert response.json()["available"] is False
