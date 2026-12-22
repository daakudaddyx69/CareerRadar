"""Phase 3B Application CRM tests."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import httpx
import pytest
from docx import Document
from sqlalchemy.orm import sessionmaker

from careerradar.config import Settings
from careerradar.connectors.base import JobConnector
from careerradar.db.session import create_db_engine, init_db
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.crm import CRMService
from careerradar.services.discovery import DiscoveryService
from careerradar.services.resume import ResumeService


class _FakeConnector(JobConnector):
    def __init__(self, jobs: list[NormalizedJob]) -> None:
        self.slug = "remotive"
        self.name = "Fake"
        self.access_type = "public_api"
        self._jobs = jobs

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        return self._jobs


def _make_docx() -> bytes:
    doc = Document()
    doc.add_paragraph("Python SQL Power BI Resume")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _setup(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'p3b.db').as_posix()}"
    settings = Settings(db_url=db_url, resumes_dir=tmp_path / "resumes")
    engine = create_db_engine(db_url)
    init_db(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    return settings, factory


def test_crm_saved_job_manual_duplicate_prevention_and_resume_soft_delete(tmp_path: Path) -> None:
    settings, factory = _setup(tmp_path)
    disc = DiscoveryService(
        settings=settings,
        session_factory=factory,
        connectors={
            "remotive": _FakeConnector(
                [
                    NormalizedJob(
                        source_slug="remotive",
                        external_job_id="crm-1",
                        original_url="https://example.com/crm-1",
                        title="Python Intern",
                        company_name="Acme Corp",
                        location="Remote",
                        is_remote=True,
                        opportunity_type="internship",
                    )
                ]
            )
        },
    )
    job_id = asyncio.run(disc.search_and_store(JobSearchQuery(query="python")))["jobs"][0]["job_id"]

    resume_svc = ResumeService(settings=settings, session_factory=factory)
    rv = resume_svc.upload_resume(original_filename="cv.docx", file_bytes=_make_docx())
    rv_id = rv["version"]["resume_version_id"]

    crm = CRMService(factory)
    # Create from saved job + attach resume version.
    app1 = crm.create_application(job_id=job_id, resume_version_id=rv_id, status="applied")
    assert app1["company_name"] == "Acme Corp"
    assert app1["company_id"] is not None
    assert app1["applied_at"] is not None
    assert app1["resume_version_id"] == rv_id

    # Duplicate for same (user, job_id) rejected.
    with pytest.raises(ValueError, match="Duplicate prevented"):
        crm.create_application(job_id=job_id)

    # Manual application without job_id allowed & reuses existing company record!
    manual = crm.create_application(company_name="Acme Corp", job_title="Data Analyst", location="Delhi")
    assert manual["job_id"] is None
    assert manual["company_id"] == app1["company_id"]

    # Soft-deleting resume preserves linked application record!
    resume_svc.delete_resume(rv["resume_id"])
    fetched = crm.get_application_details(app1["application_id"])
    assert fetched["resume_version_id"] == rv_id


def test_lifecycle_history_interviews_followups_and_dashboard(tmp_path: Path) -> None:
    _settings, factory = _setup(tmp_path)
    crm = CRMService(factory)

    a1 = crm.create_application(company_name="Nova AI", job_title="GenAI Intern", status="applied")
    a2 = crm.create_application(company_name="Beta Labs", job_title="BI Analyst", status="applied")

    # Invalid transition blocked unless force=True.
    with pytest.raises(ValueError, match="default lifecycle rules"):
        crm.update_status(a1["application_id"], "accepted")

    # Valid progression preserves immutable history & timeline events.
    crm.update_status(a1["application_id"], "assessment", reason="SQL test link")
    crm.update_status(a1["application_id"], "technical_interview", reason="Passed assessment")
    crm.update_status(a1["application_id"], "offer", reason="Great fit")
    crm.update_status(a1["application_id"], "accepted", reason="Signed")

    # Multiple interview rounds on a1.
    r1 = crm.add_or_update_interview(
        a1["application_id"], interview_type="technical", scheduled_at="2026-12-25T10:00:00+00:00"
    )
    r2 = crm.add_or_update_interview(
        a1["application_id"], interview_type="hr", scheduled_at="2026-12-27T11:00:00+00:00", outcome="passed"
    )
    assert r1["round_number"] == 1
    assert r2["round_number"] == 2

    # Follow-up creation & completion.
    fu = crm.add_or_update_follow_up(a2["application_id"], follow_up_date="2026-12-30T09:00:00+00:00", notes="Send check-in")
    assert fu["reminders_active"] is False
    crm.update_status(a2["application_id"], "no_response", reason="14 days elapsed")

    detail = crm.get_application_details(a1["application_id"])
    assert len(detail["status_history"]) == 5
    assert len(detail["interviews"]) == 2
    assert len(detail["events"]) >= 5

    dash = crm.get_dashboard()
    assert dash["total_applications"] == 2
    assert dash["accepted_offers"] == 1
    assert dash["rejections"] == 0  # no_response MUST NOT count as rejection!
    assert dash["awaiting_response"] == 1
    assert dash["pending_follow_ups"] == 1

    # Filtering & sorting.
    filtered = crm.list_applications(company="nova", status="accepted")
    assert len(filtered) == 1
    assert filtered[0]["company_name"] == "Nova AI"
