"""Hardened HTTP helpers for public-catalogue access.

Every request uses a fixed host from configuration, explicit connect/read timeouts,
disabled redirects and a response-size cap, mirroring the organiser's retrieval
examples. TLS verification is always on. No credentials are placed in URLs.
"""
from __future__ import annotations

from typing import Any

import requests

from ..config import (
    HTTP_CONNECT_TIMEOUT_S,
    HTTP_MAX_BYTES,
    HTTP_READ_TIMEOUT_S,
)

_SESSION = requests.Session()
_USER_AGENT = "satellite-change-detection-assistant/1.0 (+public-data)"


class RetrievalError(RuntimeError):
    """Raised when a catalogue or service cannot be reached or returns an error.

    Callers convert this into an insufficient-evidence result; it never becomes a
    fabricated measurement (CONSTR_52).
    """


def post_json(url: str, payload: dict[str, Any], *, headers: dict[str, str] | None = None) -> Any:
    """POST JSON to a fixed URL and return parsed JSON, with strict safety limits."""
    req_headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    try:
        response = _SESSION.post(
            url,
            json=payload,
            headers=req_headers,
            timeout=(HTTP_CONNECT_TIMEOUT_S, HTTP_READ_TIMEOUT_S),
            allow_redirects=False,
            verify=True,
        )
    except requests.RequestException as exc:
        raise RetrievalError(f"request to {url} failed: {exc}") from exc
    return _parse(url, response)


def post_form(url: str, data: dict[str, str]) -> Any:
    """POST form-encoded data (used for the OSM Overpass API)."""
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    try:
        response = _SESSION.post(
            url,
            data=data,
            headers=headers,
            timeout=(HTTP_CONNECT_TIMEOUT_S, HTTP_READ_TIMEOUT_S),
            allow_redirects=False,
            verify=True,
        )
    except requests.RequestException as exc:
        raise RetrievalError(f"request to {url} failed: {exc}") from exc
    return _parse(url, response)


def get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    try:
        response = _SESSION.get(
            url,
            params=params or {},
            headers=headers,
            timeout=(HTTP_CONNECT_TIMEOUT_S, HTTP_READ_TIMEOUT_S),
            allow_redirects=False,
            verify=True,
        )
    except requests.RequestException as exc:
        raise RetrievalError(f"request to {url} failed: {exc}") from exc
    return _parse(url, response)


def _parse(url: str, response: requests.Response) -> Any:
    if response.status_code >= 400:
        raise RetrievalError(f"{url} returned HTTP {response.status_code}")
    content = response.content
    if len(content) > HTTP_MAX_BYTES:
        raise RetrievalError(f"{url} response exceeds {HTTP_MAX_BYTES} bytes")
    try:
        return response.json()
    except ValueError as exc:
        raise RetrievalError(f"{url} returned non-JSON body: {exc}") from exc
