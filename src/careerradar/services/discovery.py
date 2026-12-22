"""Unified job discovery, deduplication, persistence, and delta tracking service."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.config import Settings, get_settings
from careerradar.connectors.base import JobConnector
from careerradar.connectors.registry import build_connectors
from careerradar.db.base import utc_now
from careerradar.db.models import Company, Job, JobListing, JobSource, SearchHistory, User
from careerradar.db.session import get_session_factory, session_scope
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.contact_parser import extract_public_contacts
from careerradar.services.dedup import (
    canonicalize_url,
    compute_change_hash,
    compute_fingerprint,
    normalize_company_name,
    normalize_text,
)

logger = logging.getLogger("careerradar.discovery")


def _upsert_company(session: Session, job: NormalizedJob) -> Company:
    norm = normalize_company_name(job.company_name)
    company = session.scalar(select(Company).where(Company.normalized_name == norm))
    if company is None:
        company = Company(
            name=job.company_name.strip(),
            normalized_name=norm,
            website=job.company_website,
        )
        session.add(company)
        session.flush()
    elif not company.website and job.company_website:
        company.website = job.company_website
    return company


def _persist_normalized_job(
    session: Session, source: JobSource, item: NormalizedJob
) -> tuple[Job, str]:
    """Insert or update canonical Job and per-source JobListing.

    Returns (job, state) where state is 'new' | 'updated' | 'unchanged'.
    """
    now = utc_now()
    canonical_url = canonicalize_url(item.original_url)
    fingerprint = compute_fingerprint(item)
    change_hash = compute_change_hash(item)
    contacts = extract_public_contacts(item.description_text).model_dump()

    company = _upsert_company(session, item)

    # Check if this exact listing URL or (source, external_id) already exists.
    listing = session.scalar(
        select(JobListing).where(
            or_(
                JobListing.original_url == canonical_url,
                (JobListing.source_id == source.id) & (JobListing.external_job_id == item.external_job_id),
            )
        )
    )

    state = "unchanged"
    if listing is not None:
        job = listing.job
        job.last_seen_at = now
        if listing.change_hash != change_hash:
            job.description_raw = item.description_text or job.description_raw
            job.location = item.location or job.location
            job.salary_min = item.salary_min if item.salary_min is not None else job.salary_min
            job.salary_max = item.salary_max if item.salary_max is not None else job.salary_max
            job.application_deadline = item.application_deadline or job.application_deadline
            job.public_contacts_json = contacts
            job.change_hash = change_hash
            listing.change_hash = change_hash
            listing.raw_payload_json = item.raw_payload
            state = "updated"
        listing.retrieved_at = now
        listing.status = "active"
        return job, state

    # Otherwise check canonical Job by cross-platform fingerprint.
    job = session.scalar(select(Job).where(Job.fingerprint_hash == fingerprint))
    if job is None:
        job = Job(
            company_id=company.id,
            title=item.title.strip(),
            normalized_title=normalize_text(item.title),
            opportunity_type=item.opportunity_type,
            location=item.location,
            country=item.country,
            is_remote=item.is_remote,
            employment_type=item.employment_type,
            experience_level=item.experience_level,
            salary_min=item.salary_min,
            salary_max=item.salary_max,
            salary_currency=item.salary_currency,
            salary_period=item.salary_period,
            description_raw=item.description_text,
            required_skills_json=item.skills,
            public_contacts_json=contacts,
            fingerprint_hash=fingerprint,
            change_hash=change_hash,
            is_active=True,
            first_seen_at=now,
            last_seen_at=now,
            posted_at=item.posted_at,
            application_deadline=item.application_deadline,
        )
        session.add(job)
        session.flush()
        state = "new"
    else:
        # Existing job discovered on a NEW platform — keep canonical record & attach listing.
        job.last_seen_at = now
        if not job.description_raw and item.description_text:
            job.description_raw = item.description_text
            job.public_contacts_json = contacts
            state = "updated"
        if job.application_deadline is None and item.application_deadline is not None:
            job.application_deadline = item.application_deadline
            state = "updated"

    listing = JobListing(
        job_id=job.id,
        source_id=source.id,
        external_job_id=item.external_job_id,
        original_url=canonical_url,
        publisher_name=item.publisher_name,
        raw_payload_json=item.raw_payload,
        change_hash=change_hash,
        status="active",
        retrieved_at=now,
    )
    session.add(listing)
    session.flush()
    return job, state


def _serialize_job(job: Job, include_description: bool = False) -> dict[str, Any]:
    listings = [
        {
            "source": l.source.slug if l.source else None,
            "publisher": l.publisher_name,
            "original_url": l.original_url,
            "status": l.status,
            "retrieved_at": l.retrieved_at.isoformat() if l.retrieved_at else None,
        }
        for l in job.listings
    ]
    payload: dict[str, Any] = {
        "job_id": job.id,
        "title": job.title,
        "company": job.company.name if job.company else None,
        "company_website": job.company.website if job.company else None,
        "opportunity_type": job.opportunity_type,
        "location": job.location,
        "country": job.country,
        "is_remote": job.is_remote,
        "employment_type": job.employment_type,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_period": job.salary_period,
        "skills": job.required_skills_json or [],
        "public_contacts": job.public_contacts_json or {},
        "is_active": job.is_active,
        "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        "application_deadline": job.application_deadline.isoformat() if job.application_deadline else None,
        "first_seen_at": job.first_seen_at.isoformat() if job.first_seen_at else None,
        "last_seen_at": job.last_seen_at.isoformat() if job.last_seen_at else None,
        "sources": listings,
    }
    if include_description:
        payload["description"] = job.description_raw
    else:
        desc_text = job.description_raw or ""
        payload["description_preview"] = desc_text[:400] + ("..." if len(desc_text) > 400 else "")
    return payload


class DiscoveryService:
    """Orchestrates unified multi-connector search, dedup, and persistence."""

    def __init__(
        self,
        settings: Settings | None = None,
        session_factory: sessionmaker[Session] | None = None,
        connectors: dict[str, JobConnector] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._session_factory = session_factory or get_session_factory()
        self._connectors = connectors if connectors is not None else build_connectors(self._settings)

    def list_sources(self) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            db_sources = {s.slug: s for s in session.scalars(select(JobSource)).all()}
            rows: list[dict[str, Any]] = []
            for slug, connector in self._connectors.items():
                ok, reason = connector.is_configured()
                db_src = db_sources.get(slug)
                rows.append(
                    {
                        "slug": slug,
                        "name": connector.name,
                        "access_type": connector.access_type,
                        "configured": ok,
                        "status_message": reason,
                        "last_fetched_at": (
                            db_src.last_fetched_at.isoformat() if db_src and db_src.last_fetched_at else None
                        ),
                    }
                )
            return rows

    async def search_and_store(self, query: JobSearchQuery) -> dict[str, Any]:
        selected_slugs = query.sources or list(self._connectors.keys())
        source_errors: dict[str, str] = {}
        skipped_sources: dict[str, str] = {}
        fetched_items: list[tuple[str, NormalizedJob]] = []

        async with httpx.AsyncClient(headers={"User-Agent": "CareerRadar/0.1 (legitimate job discovery)"}) as client:
            for slug in selected_slugs:
                connector = self._connectors.get(slug)
                if not connector:
                    skipped_sources[slug] = "Unknown connector slug"
                    continue
                ok, reason = connector.is_configured()
                if not ok:
                    skipped_sources[slug] = reason
                    continue
                try:
                    items = await connector.search(query, client)
                    fetched_items.extend((slug, item) for item in items)
                except Exception as exc:
                    logger.warning("Connector %s failed: %s", slug, exc)
                    source_errors[slug] = str(exc)

        new_count = 0
        updated_count = 0
        job_ids: list[int] = []
        seen_ids: set[int] = set()
        now = utc_now()

        with session_scope(self._session_factory) as session:
            user = session.scalar(select(User).limit(1))
            sources_map = {s.slug: s for s in session.scalars(select(JobSource)).all()}

            queried_slugs: list[str] = []
            for slug in selected_slugs:
                if slug in sources_map and slug not in skipped_sources and slug not in source_errors:
                    sources_map[slug].last_fetched_at = now
                    queried_slugs.append(slug)

            for slug, item in fetched_items:
                source = sources_map.get(slug)
                if source is None:
                    continue
                job, state = _persist_normalized_job(session, source, item)
                if state == "new":
                    new_count += 1
                elif state == "updated":
                    updated_count += 1
                if job.id not in seen_ids:
                    seen_ids.add(job.id)
                    job_ids.append(job.id)

            if user is not None:
                session.add(
                    SearchHistory(
                        user_id=user.id,
                        query=query.query,
                        mode=query.mode,
                        filters_json=query.model_dump(exclude={"query", "mode"}),
                        sources_queried_json=queried_slugs,
                        results_count=len(job_ids),
                        new_jobs_count=new_count,
                        updated_jobs_count=updated_count,
                    )
                )

            jobs = (
                session.scalars(
                    select(Job)
                    .options(joinedload(Job.company), joinedload(Job.listings).joinedload(JobListing.source))
                    .where(Job.id.in_(job_ids))
                )
                .unique()
                .all()
                if job_ids
                else []
            )
            serialized = [_serialize_job(j) for j in jobs]

        return {
            "query": query.query,
            "mode": query.mode,
            "total_unique_jobs": len(serialized),
            "new_jobs": new_count,
            "updated_jobs": updated_count,
            "sources_queried": [s for s in selected_slugs if s not in skipped_sources and s not in source_errors],
            "skipped_sources": skipped_sources,
            "source_errors": source_errors,
            "jobs": serialized,
        }

    def get_job_details(self, job_id: int) -> dict[str, Any] | None:
        with session_scope(self._session_factory) as session:
            job = session.scalar(
                select(Job)
                .options(joinedload(Job.company), joinedload(Job.listings).joinedload(JobListing.source))
                .where(Job.id == job_id)
            )
            return _serialize_job(job, include_description=True) if job else None

    def filter_saved_jobs(
        self,
        keyword: str | None = None,
        location: str | None = None,
        opportunity_type: str | None = None,
        remote_only: bool = False,
        only_active: bool = True,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            stmt = select(Job).options(
                joinedload(Job.company), joinedload(Job.listings).joinedload(JobListing.source)
            )
            if only_active:
                stmt = stmt.where(Job.is_active.is_(True))
            if remote_only:
                stmt = stmt.where(Job.is_remote.is_(True))
            if opportunity_type:
                stmt = stmt.where(Job.opportunity_type == opportunity_type)
            if location:
                stmt = stmt.where(Job.location.ilike(f"%{location}%"))
            if keyword:
                like = f"%{keyword}%"
                stmt = stmt.where(or_(Job.title.ilike(like), Job.description_raw.ilike(like)))
            stmt = stmt.order_by(desc(Job.last_seen_at)).limit(min(max(limit, 1), 100))

            jobs = session.scalars(stmt).unique().all()
            return [_serialize_job(j) for j in jobs]
