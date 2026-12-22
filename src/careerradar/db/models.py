"""SQLAlchemy ORM models for CareerRadar Phase 1 (Foundation & Core Discovery).

Schema is SQLite-first and PostgreSQL-compatible (no SQLite-only column types).
Columns `opportunity_type`, `application_deadline`, and `change_hash` prepare for
Phase 2 Opportunity Prioritization and Phase 4 delta-only Daily Career Briefings
without duplicating job tables later.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from careerradar.db.base import Base, TimestampMixin, utc_now


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)


class JobSource(TimestampMixin, Base):
    __tablename__ = "job_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    access_type: Mapped[str] = mapped_column(String(32), nullable=False)  # public_api | authorized_api
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    listings: Mapped[list[JobListing]] = relationship(back_populates="source")


class Company(TimestampMixin, Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    website: Mapped[str | None] = mapped_column(String(512), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_range: Mapped[str | None] = mapped_column(String(64), nullable=True)
    headquarters: Mapped[str | None] = mapped_column(String(255), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    careers_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    jobs: Mapped[list[Job]] = relationship(back_populates="company")


class Job(TimestampMixin, Base):
    """Canonical deduplicated job/internship opportunity across all sources."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    opportunity_type: Mapped[str] = mapped_column(
        String(32), default="unknown", nullable=False, index=True
    )  # full_time | internship | contract | part_time | unknown
    location: Mapped[str | None] = mapped_column(String(512), nullable=True)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_remote: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    employment_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    experience_level: Mapped[str | None] = mapped_column(String(64), nullable=True)
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    salary_period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description_raw: Mapped[str] = mapped_column(Text, default="", nullable=False)
    required_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    public_contacts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    fingerprint_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    change_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    application_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    company: Mapped[Company] = relationship(back_populates="jobs")
    listings: Mapped[list[JobListing]] = relationship(back_populates="job", cascade="all, delete-orphan")


class JobListing(Base):
    """Per-source occurrence of a canonical Job (preserves every original URL)."""

    __tablename__ = "job_listings"
    __table_args__ = (UniqueConstraint("source_id", "external_job_id", name="uq_source_external_job"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("job_sources.id"), nullable=False, index=True)
    external_job_id: Mapped[str] = mapped_column(String(255), nullable=False)
    original_url: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    publisher_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    change_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)  # active | expired | unavailable
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    job: Mapped[Job] = relationship(back_populates="listings")
    source: Mapped[JobSource] = relationship(back_populates="listings")


class SearchHistory(Base):
    __tablename__ = "search_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    query: Mapped[str] = mapped_column(String(512), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), default="personalized", nullable=False)  # personalized | independent
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    sources_queried_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    results_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_jobs_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_jobs_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


# ---------------------------------------------------------------------------
# Phase 2 Foundation: User Profile, Skills Evidence, Job Matching & Market
# ---------------------------------------------------------------------------


class UserProfile(TimestampMixin, Base):
    """Structured user background & preferences (single-user now, multi-user ready)."""

    __tablename__ = "user_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False, index=True)
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    education: Mapped[str | None] = mapped_column(String(512), nullable=True)
    experience_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    projects_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    certifications_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferred_roles_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferred_locations_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    remote_preference: Mapped[str | None] = mapped_column(String(32), nullable=True)  # remote | hybrid | onsite | any
    min_salary: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(16), nullable=True)


class Skill(TimestampMixin, Base):
    """Canonical skill catalog spanning traditional data/dev and AI domains."""

    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    domain_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    aliases_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_ai_skill: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)


class UserSkill(TimestampMixin, Base):
    """Links a user to a Skill with explicit evidence & unset-by-default proficiency."""

    __tablename__ = "user_skills"
    __table_args__ = (UniqueConstraint("user_id", "skill_id", name="uq_user_skill"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id"), nullable=False, index=True)
    # Must stay None until explicitly confirmed by the user.
    proficiency_level: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )  # beginner | intermediate | advanced | None
    experience_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )  # practical | theoretical | None
    evidence_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    skill: Mapped[Skill] = relationship()


class JobMatch(TimestampMixin, Base):
    """Stores honest skill matching & Opportunity Prioritization for a (user, job) pair."""

    __tablename__ = "job_matches"
    __table_args__ = (UniqueConstraint("user_id", "job_id", name="uq_user_job_match"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    role_family: Mapped[str] = mapped_column(String(128), default="Other", nullable=False)
    verified_match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    potential_match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_status: Mapped[str] = mapped_column(
        String(48), default="needs_review", nullable=False
    )  # reliable | provisional_unconfirmed_skills | insufficient_data
    priority_level: Mapped[str] = mapped_column(
        String(32), default="needs_review", nullable=False, index=True
    )  # high_priority | medium_priority | low_priority | needs_review
    priority_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    matched_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    unconfirmed_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class SkillDemandRecord(Base):
    """Historical snapshot of measured skill demand (profile-based or independent)."""

    __tablename__ = "skill_demand_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    skill_id: Mapped[int | None] = mapped_column(ForeignKey("skills.id"), nullable=True, index=True)
    skill_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    research_mode: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # independent | profile_based
    job_postings_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    demand_share_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sources_covered_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    associated_roles_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    complementary_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    confidence_level: Mapped[str] = mapped_column(String(16), default="low", nullable=False)  # low | medium | high
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)

