"""Unified Pydantic schemas for job discovery across all connectors."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

OpportunityType = Literal["full_time", "internship", "contract", "part_time", "unknown"]
SearchMode = Literal["personalized", "independent"]


class JobSearchQuery(BaseModel):
    query: str = Field(..., min_length=1, description="Role/keyword query (e.g. 'python intern', 'data engineer').")
    location: str | None = Field(default=None, description="Optional city/region filter.")
    country: str = Field(default="in", description="ISO country code (default: 'in').")
    remote_only: bool = False
    opportunity_type: OpportunityType | None = None
    sources: list[str] | None = Field(
        default=None, description="Restrict search to specific connector slugs; None = all enabled."
    )
    mode: SearchMode = "personalized"
    limit_per_source: int = Field(default=25, ge=1, le=100)
    force_refresh: bool = False


class PublicContacts(BaseModel):
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)
    verification_status: Literal["unverified", "verified", "inferred"] = "unverified"
    source_note: str = "Extracted from publicly posted job description; verify before outreach."


class NormalizedJob(BaseModel):
    """Consistent intermediate representation emitted by every connector."""

    source_slug: str
    external_job_id: str
    original_url: str
    publisher_name: str | None = None

    title: str
    company_name: str
    company_website: str | None = None

    location: str | None = None
    country: str | None = None
    is_remote: bool = False
    employment_type: str | None = None
    opportunity_type: OpportunityType = "unknown"
    experience_level: str | None = None

    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None

    description_text: str = ""
    skills: list[str] = Field(default_factory=list)
    posted_at: datetime | None = None
    application_deadline: datetime | None = None
    retrieved_at: datetime | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)
