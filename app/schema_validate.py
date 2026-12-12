"""Validate answers and evidence against the bundled authoritative schemas.

The schemas/ directory holds the challenge's answer and evidence JSON Schemas. Submission
records are validated against them so the delivered answer file is guaranteed conformant
(CONSTR_68). Validation is also exposed for the tests.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"


@lru_cache(maxsize=None)
def _load_schema(name: str) -> dict[str, Any]:
    with (_SCHEMA_DIR / name).open(encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def _answer_validator():
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    answer = _load_schema("answer.schema.json")
    evidence = _load_schema("evidence.schema.json")
    registry = Registry().with_resources(
        [
            ("answer.schema.json", Resource.from_contents(answer)),
            ("evidence.schema.json", Resource.from_contents(evidence)),
        ]
    )
    return Draft202012Validator(answer, registry=registry)


def validate_answer(record: dict[str, Any]) -> list[str]:
    """Return a list of schema error messages for an answer record ([] when valid)."""
    validator = _answer_validator()
    return [e.message for e in validator.iter_errors(record)]


def is_valid_answer(record: dict[str, Any]) -> bool:
    return not validate_answer(record)
