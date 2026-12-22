"""Phase 1 unit & integration tests (offline, deterministic)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from sqlalchemy.orm import sessionmaker

from careerradar.config import Settings
from careerradar.connectors.base import JobConnector
from careerradar.db.session import create_db_engine, init_db
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.contact_parser import extract_public_contacts, html_to_plain_text
from careerradar.services.dedup import (
    canonicalize_url,
    classify_opportunity_type,
    compute_fingerprint,
)
from careerradar.services.discovery import DiscoveryService


class _FakeConnector(JobConnector):
    def __init__(self, slug: str, jobs: list[NormalizedJob]) -> None:
        self.slug = slug
        self.name = f"Fake {slug}"
        self.access_type = "public_api"
        self._jobs = jobs

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        return self._jobs


def test_canonicalize_url_strips_tracking() -> None:
    raw = "https://Example.COM/jobs/123/?utm_source=linkedin&ref=abc&id=9#apply"
    assert canonicalize_url(raw) == "https://example.com/jobs/123?id=9"


def test_classify_opportunity_type() -> None:
    assert classify_opportunity_type("Python Developer Intern") == "internship"
    assert classify_opportunity_type("Python Developer - Remote Interns") == "internship"
    assert classify_opportunity_type("Senior Data Engineer", "Full-time") == "full_time"
    assert classify_opportunity_type("Software Engineer", "full_time") == "full_time"
    assert classify_opportunity_type("Support Specialist", "part_time") == "part_time"
    assert classify_opportunity_type("Backend Consultant", "Contractor") == "contract"


def test_contact_parser_and_html_strip() -> None:
    raw_html = "<p>Apply via <b>hr@acme.in</b> or +91 98765-43210. Visit https://acme.in/careers.</p>"
    plain = html_to_plain_text(raw_html)
    contacts = extract_public_contacts(plain)
    assert contacts.emails == ["hr@acme.in"]
    assert "+91 98765-43210" in contacts.phones
    assert "https://acme.in/careers" in contacts.urls
    assert contacts.verification_status == "unverified"


def test_cross_platform_deduplication_and_delta_tracking(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    job_a = NormalizedJob(
        source_slug="remotive",
        external_job_id="rem-1",
        original_url="https://remotive.com/jobs/1?utm_source=test",
        publisher_name="Remotive",
        title="Data Analyst Intern",
        company_name="Acme Technologies",
        location="Remote",
        is_remote=True,
        opportunity_type="internship",
        description_text="Send resume to careers@acme.in",
    )
    job_b_dup = NormalizedJob(
        source_slug="arbeitnow",
        external_job_id="arb-99",
        original_url="https://arbeitnow.com/jobs/acme-data-analyst-intern",
        publisher_name="Arbeitnow",
        title="Data Analyst Intern",
        company_name="Acme",
        location="Worldwide",
        is_remote=True,
        opportunity_type="internship",
        description_text="Send resume to careers@acme.in",
    )
    assert compute_fingerprint(job_a) == compute_fingerprint(job_b_dup)

    service = DiscoveryService(
        settings=Settings(db_url=db_url),
        session_factory=factory,
        connectors={
            "remotive": _FakeConnector("remotive", [job_a]),
            "arbeitnow": _FakeConnector("arbeitnow", [job_b_dup]),
        },
    )

    first = asyncio.run(service.search_and_store(JobSearchQuery(query="data analyst")))
    assert first["total_unique_jobs"] == 1
    assert first["new_jobs"] == 1
    assert len(first["jobs"][0]["sources"]) == 2

    # Second identical run should report zero new and zero updated jobs.
    second = asyncio.run(service.search_and_store(JobSearchQuery(query="data analyst")))
    assert second["new_jobs"] == 0
    assert second["updated_jobs"] == 0

    # Updating description triggers delta ('updated_jobs' == 1).
    job_a_updated = job_a.model_copy(update={"description_text": "Updated stipend & role details. Email careers@acme.in"})
    service_updated = DiscoveryService(
        settings=Settings(db_url=db_url),
        session_factory=factory,
        connectors={"remotive": _FakeConnector("remotive", [job_a_updated])},
    )
    third = asyncio.run(service_updated.search_and_store(JobSearchQuery(query="data analyst")))
    assert third["new_jobs"] == 0
    assert third["updated_jobs"] == 1

    saved = service.filter_saved_jobs(opportunity_type="internship", remote_only=True)
    assert len(saved) == 1
    assert saved[0]["public_contacts"]["emails"] == ["careers@acme.in"]


def test_jsearch_v5_uses_work_from_home_param() -> None:
    from careerradar.connectors.jsearch import JSearchConnector

    captured: dict = {}

    class _DummyResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"data": {"jobs": [], "cursor": None}}

    class _DummyClient:
        async def get(self, url: str, params: dict, headers: dict, timeout: float) -> _DummyResp:
            captured["url"] = url
            captured["params"] = params
            captured["headers"] = headers
            return _DummyResp()

    conn = JSearchConnector(api_key="test-key")
    asyncio.run(
        conn.search(
            JobSearchQuery(query="data analyst", location="Bengaluru", remote_only=True, opportunity_type="internship"),
            _DummyClient(),  # type: ignore[arg-type]
        )
    )
    assert captured["url"] == "https://jsearch.p.rapidapi.com/search-v2"
    assert captured["params"]["work_from_home"] == "true"
    assert "remote_jobs_only" not in captured["params"]
    assert "page" not in captured["params"]
    assert captured["params"]["employment_types"] == "INTERN"
    assert captured["headers"]["X-RapidAPI-Host"] == "jsearch.p.rapidapi.com"
