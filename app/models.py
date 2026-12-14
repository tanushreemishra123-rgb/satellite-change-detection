"""Pydantic request models for the REST API (REQ_01, REQ_02).

The /ask model accepts the extended parameters (radius_m, period_before, period_after,
event_date, zones, indicators, language) and does not reject them as unknown fields
(CONSTR_05). Unknown extra keys are ignored rather than causing a 4xx so that clients
sending additional metadata still succeed.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    question: str = Field(min_length=5, max_length=2000)
    question_id: str | None = Field(default=None, min_length=1)
    location: str | dict[str, Any] | list[Any] | None = None
    site_id: str | None = Field(default=None, min_length=1)
    radius_m: int | None = Field(default=None, ge=50, le=5000)
    period_before: str | dict[str, Any] | None = None
    period_after: str | dict[str, Any] | None = None
    event_date: str | None = None
    zones: list[dict[str, Any]] | None = None
    indicators: list[str] | None = None
    language: str = Field(default="en", min_length=2)

    @model_validator(mode="after")
    def require_one_location(self) -> "AskRequest":
        if (self.location is None) == (self.site_id is None):
            raise ValueError("Exactly one of 'location' or 'site_id' is required")
        return self


class SiteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    location: str | dict[str, Any] | list[Any] | None = None
    site_id: str | None = Field(default=None, min_length=1)
    radius_m: int | None = Field(default=None, ge=50, le=5000)
    zones: list[dict[str, Any]] | None = None
    name: str | None = None

    @model_validator(mode="after")
    def require_location_or_site(self) -> "SiteCreateRequest":
        if self.location is None and self.site_id is None:
            raise ValueError("A 'location' or a manifest 'site_id' is required")
        return self


class ArtifactPreviewRequest(BaseModel):
    """Static-route request for an optional bundled development-artifact preview."""

    site_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    question: str = Field(min_length=1, max_length=2000)
