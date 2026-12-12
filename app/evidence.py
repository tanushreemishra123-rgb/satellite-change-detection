"""Evidence records and the in-memory result store (REQ_11).

Every evidence record carries the eight fields the challenge requires
(provider, collection, scene_or_item_id, capture_date, bands, role, licence,
attribution) plus a stable evidence_id. Scene IDs and capture dates are only ever
copied from catalogue responses by the retrieval layer; nothing here invents or
formats placeholder IDs (CONSTR_55).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvidenceRecord:
    """A single source observation or record a reported value was computed from."""

    evidence_id: str
    provider: str
    collection: str
    scene_or_item_id: str
    capture_date: str
    bands: list[str]
    role: str
    licence: str
    attribution: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "provider": self.provider,
            "collection": self.collection,
            "scene_or_item_id": self.scene_or_item_id,
            "capture_date": self.capture_date,
            "bands": list(self.bands),
            "role": self.role,
            "licence": self.licence,
            "attribution": self.attribution,
        }


def make_evidence_id(provider: str, item_id: str, role: str) -> str:
    """Deterministic evidence id from the real provider/item/role (no random placeholders)."""
    safe_provider = "".join(c for c in provider.lower() if c.isalnum())[:12] or "prov"
    safe_item = "".join(c for c in item_id if c.isalnum() or c in "-_")[:48] or "item"
    safe_role = "".join(c for c in role.lower() if c.isalnum())[:12] or "role"
    return f"ev_{safe_provider}_{safe_role}_{safe_item}"


@dataclass
class StoredResult:
    """A computed answer plus its evidence and indicator rows, kept per site_id."""

    site_id: str
    answer: dict[str, Any]
    evidence: list[dict[str, Any]] = field(default_factory=list)
    indicators: list[dict[str, Any]] = field(default_factory=list)


class ResultStore:
    """Thread-safe in-memory store for sites and their most recent results.

    No precomputed benchmark answers are ever loaded here; entries are only written
    by the live pipeline (CONSTR_62).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sites: dict[str, dict[str, Any]] = {}
        self._results: dict[str, StoredResult] = {}

    def put_site(self, site_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._sites[site_id] = record

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._sites.get(site_id)

    def has_site(self, site_id: str) -> bool:
        with self._lock:
            return site_id in self._sites

    def put_result(self, result: StoredResult) -> None:
        with self._lock:
            self._results[result.site_id] = result

    def get_result(self, site_id: str) -> StoredResult | None:
        with self._lock:
            return self._results.get(site_id)
