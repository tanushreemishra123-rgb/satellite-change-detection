"""Presence classification, removal status and timing (REQ_07, CONSTR_32-36).

Status is decided by an explicit rule over observations. With no supporting observation
the result is Uncertain; Present (or 'removed') is never the default. Appearance or
disappearance timing is a window bounded by the last observation in the old state and the
first observation in the new state, and both are capture dates of retrieved observations.
Imagery-derived evidence and record-based (map-history) evidence are kept separate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

# Presence classes (CONSTR_32).
PRESENT = "Present"
ABSENT = "Absent"
UNCERTAIN = "Uncertain"

# barrier_status values accepted by the starter pack answer schema's extended set.
BARRIER_PRESENT = "present"
BARRIER_REMOVED = "removed"
BARRIER_ABSENT = "absent"
BARRIER_UNCERTAIN = "uncertain"
BARRIER_NOT_APPLICABLE = "not_applicable"


@dataclass
class Observation:
    """One dated observation of the structure's state. state is True when present."""

    capture_date: str          # YYYY-MM-DD, copied from a retrieved scene/record
    present: bool
    evidence_id: str
    source_kind: str           # "imagery" or "record"


@dataclass
class TimingWindow:
    earliest: str | None = None   # last capture date in the old state
    latest: str | None = None     # first capture date in the new state
    bracketed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"earliest": self.earliest, "latest": self.latest, "bracketed": self.bracketed}


@dataclass
class PresenceResult:
    status: str                   # Present / Absent / Uncertain
    barrier_status: str           # present / removed / absent / uncertain / not_applicable
    timing: TimingWindow
    rule: str
    removal_date_supported: bool
    source_conflict: bool = False
    imagery_evidence_ids: list[str] = field(default_factory=list)
    record_evidence_ids: list[str] = field(default_factory=list)


def _sorted(observations: Sequence[Observation]) -> list[Observation]:
    return sorted((o for o in observations if o.capture_date), key=lambda o: o.capture_date)


def classify_presence(observations: Sequence[Observation]) -> PresenceResult:
    """Classify a generic structure as Present / Absent / Uncertain with a timing window."""
    obs = _sorted(observations)
    imagery_ids = [o.evidence_id for o in obs if o.source_kind == "imagery"]
    record_ids = [o.evidence_id for o in obs if o.source_kind == "record"]

    if not obs:
        return PresenceResult(
            status=UNCERTAIN,
            barrier_status=BARRIER_UNCERTAIN,
            timing=TimingWindow(),
            rule="no observations retrieved; Uncertain (Present is never the default)",
            removal_date_supported=False,
            imagery_evidence_ids=imagery_ids,
            record_evidence_ids=record_ids,
        )

    first, last = obs[0], obs[-1]
    # Transition detection: find the latest present->absent boundary.
    window = TimingWindow()
    transition = False
    for prev, nxt in zip(obs, obs[1:]):
        if prev.present and not nxt.present:
            window = TimingWindow(earliest=prev.capture_date, latest=nxt.capture_date, bracketed=True)
            transition = True

    # Source conflict: imagery and record observations on overlapping dates disagree.
    conflict = _detect_conflict(obs)

    if first.present and not last.present and transition:
        return PresenceResult(
            status=ABSENT,
            barrier_status=BARRIER_REMOVED,
            timing=window,
            rule="structure present then absent across observations; disappearance bracketed",
            removal_date_supported=True,
            source_conflict=conflict,
            imagery_evidence_ids=imagery_ids,
            record_evidence_ids=record_ids,
        )
    if all(o.present for o in obs):
        return PresenceResult(
            status=PRESENT,
            barrier_status=BARRIER_PRESENT,
            timing=TimingWindow(),
            rule="structure present in every observation",
            removal_date_supported=False,
            source_conflict=conflict,
            imagery_evidence_ids=imagery_ids,
            record_evidence_ids=record_ids,
        )
    if not any(o.present for o in obs):
        return PresenceResult(
            status=ABSENT,
            barrier_status=BARRIER_ABSENT,
            timing=TimingWindow(),
            rule="structure absent in every observation; no appearance to bracket",
            removal_date_supported=False,
            source_conflict=conflict,
            imagery_evidence_ids=imagery_ids,
            record_evidence_ids=record_ids,
        )
    return PresenceResult(
        status=UNCERTAIN,
        barrier_status=BARRIER_UNCERTAIN,
        timing=window,
        rule="observations are mixed and the transition cannot be bracketed cleanly",
        removal_date_supported=False,
        source_conflict=conflict,
        imagery_evidence_ids=imagery_ids,
        record_evidence_ids=record_ids,
    )


def _detect_conflict(obs: list[Observation]) -> bool:
    by_date: dict[str, set[bool]] = {}
    for o in obs:
        by_date.setdefault(o.capture_date, set()).add(o.present)
    return any(len(states) > 1 for states in by_date.values())
