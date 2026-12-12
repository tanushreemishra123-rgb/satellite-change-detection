"""Optional language-model boundary (CONSTR_44, CONSTR_45, CONSTR_47).

The language model is used only to (a) help read question intent and (b) phrase an
explanation of values the pipeline already computed. It is never the source of a number,
date, class or scene id. When no provider or key is configured, or the call fails, the
system falls back to the deterministic rule-based wording; it never fabricates values.

The model is called through a plain HTTPS request (OpenAI-compatible or Anthropic
messages API) so no provider SDK is required. The request carries only the computed result
summary and asks for prose; the prompt forbids inventing or altering any value.
"""
from __future__ import annotations

import json
from typing import Any

from ..config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL,
    LLM_PROVIDER,
    llm_enabled,
)
from ..retrieval.http import RetrievalError, post_json

_SYSTEM_GUARDRAIL = (
    "You are a cautious remote-sensing assistant. You will receive a JSON summary of an "
    "analysis that has ALREADY been computed by a deterministic pipeline. Write a short, "
    "plain-language answer using ONLY the numbers, dates, classes and scene identifiers in "
    "that JSON. Never invent, round away, or change any value. Never assert causation from "
    "timing alone. State the periods, the values with units and the caveats. If a value is "
    "null or missing, say the evidence is insufficient."
)


def available() -> bool:
    return llm_enabled()


def explain(result_summary: dict[str, Any], language: str = "en") -> str | None:
    """Return model-written prose for an already-computed result, or None to fall back.

    The model receives the computed summary and must not add values. Any failure (no key,
    network blocked, bad response) returns None so the caller uses rule-based wording.
    """
    if not llm_enabled():
        return None
    try:
        payload_user = (
            f"Language: {language}. Write the answer from this computed result only:\n"
            + json.dumps(result_summary, ensure_ascii=False)
        )
        if LLM_PROVIDER.lower() == "anthropic":
            url = (LLM_BASE_URL or "https://api.anthropic.com") + "/v1/messages"
            headers = {
                "x-api-key": LLM_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            body = {
                "model": LLM_MODEL or "claude-3-5-haiku-latest",
                "max_tokens": 400,
                "system": _SYSTEM_GUARDRAIL,
                "messages": [{"role": "user", "content": payload_user}],
            }
            doc = post_json(url, body, headers=headers)
            parts = doc.get("content", [])
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            return text.strip() or None

        # OpenAI-compatible chat completions.
        url = (LLM_BASE_URL or "https://api.openai.com") + "/v1/chat/completions"
        headers = {"Authorization": f"Bearer {LLM_API_KEY}", "content-type": "application/json"}
        body = {
            "model": LLM_MODEL or "gpt-4o-mini",
            "max_tokens": 400,
            "messages": [
                {"role": "system", "content": _SYSTEM_GUARDRAIL},
                {"role": "user", "content": payload_user},
            ],
        }
        doc = post_json(url, body, headers=headers)
        choices = doc.get("choices", [])
        if choices:
            return (choices[0].get("message", {}).get("content") or "").strip() or None
        return None
    except (RetrievalError, KeyError, ValueError, TypeError):
        return None
