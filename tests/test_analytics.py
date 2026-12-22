"""Phase 3C Career Analytics tests."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import httpx
from docx import Document
from sqlalchemy.orm import sessionmaker

from careerradar.config import Settings
from careerradar.connectors.base import JobConnector
from careerradar.db.session import create_db_engine, init_db
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.analytics import CareerAnalyticsService
from careerradar.services.crm import CRMService
from careerradar.services.discovery import DiscoveryService
from careerradar.services.market import MarketIntelligenceService
from careerradar.services.profile import ProfileService
from careerradar.services.resume import ResumeService


class _FakeConnector(JobConnector):
    def __init__(self, jobs: list[NormalizedJob]) -> None:
        self.slug = "remotive"
        self.name = "Fake"
        self.access_type = "public_api"
        self._jobs = jobs

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        return self._jobs


def _make_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_analytics_denominators_resume_skills_readiness_and_recommendations(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'p3c.db').as_posix()}"
    settings = Settings(db_url=db_url, resumes_dir=tmp_path / "resumes")
    engine = create_db_engine(db_url)
    init_db(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    # Seed jobs spanning India/global, remote/onsite, internship/full_time.
    jobs = [
        NormalizedJob(
            source_slug="remotive",
            external_job_id="a1",
            original_url="https://example.com/a1",
            title="Data Analyst Intern",
            company_name="IndiaData",
            location="Bengaluru, IN",
            country="in",
            is_remote=False,
            opportunity_type="internship",
            description_text="SQL, Power BI, Microsoft Excel, Docker",
        ),
        NormalizedJob(
            source_slug="remotive",
            external_job_id="a2",
            original_url="https://example.com/a2",
            title="GenAI Developer",
            company_name="GlobalAI",
            location="Remote",
            country="us",
            is_remote=True,
            opportunity_type="full_time",
            description_text="Python, Generative AI, MCP",
        ),
    ]
    disc = DiscoveryService(settings=settings, session_factory=factory, connectors={"remotive": _FakeConnector(jobs)})
    asyncio.run(disc.search_and_store(JobSearchQuery(query="all")))
    MarketIntelligenceService(factory).analyze_skill_demand(mode="independent")

    # Upload resume mentioning SQL & Python (MUST NOT auto-confirm profile skills!).
    rv = ResumeService(settings=settings, session_factory=factory).upload_resume(
        original_filename="cv.docx", file_bytes=_make_docx("Skills\nPython, SQL")
    )
    rv_id = rv["version"]["resume_version_id"]

    # Confirm ONLY SQL in profile.
    ProfileService(factory).upsert_skill(name="SQL", proficiency_level="intermediate", experience_type="practical")

    # Create 4 applications: 1 accepted, 1 rejected, 1 no_response, 1 withdrawn.
    crm = CRMService(factory)
    app_acc = crm.create_application(
        company_name="IndiaData", job_title="Data Analyst Intern", resume_version_id=rv_id, status="applied",
        applied_at="2026-12-01T00:00:00+00:00",
    )
    crm.update_status(app_acc["application_id"], "interview")
    crm.update_status(app_acc["application_id"], "offer")
    crm.update_status(app_acc["application_id"], "accepted")

    app_rej = crm.create_application(
        company_name="OtherCo", job_title="BI Analyst", resume_version_id=rv_id, status="applied",
        applied_at="2026-12-02T00:00:00+00:00",
    )
    crm.update_status(app_rej["application_id"], "rejected")

    app_nr = crm.create_application(
        company_name="GhostCo", job_title="SQL Dev", status="applied", applied_at="2026-12-03T00:00:00+00:00"
    )
    crm.update_status(app_nr["application_id"], "no_response")

    app_wd = crm.create_application(
        company_name="SkipCo", job_title="Python Dev", status="applied", applied_at="2026-12-04T00:00:00+00:00"
    )
    crm.update_status(app_wd["application_id"], "withdrawn")

    analytics = CareerAnalyticsService(factory)

    # Application stats: eligible=3 (excludes withdrawn), mature=2 (accepted + rejected), pending/no_response=1.
    app_stats = analytics.get_application_analytics()
    assert app_stats["total_applications"] == 4
    assert app_stats["eligible_denominator"] == 3
    assert app_stats["mature_outcomes_count"] == 2
    assert app_stats["outcomes_breakdown"]["confirmed_rejections"] == 1
    assert app_stats["outcomes_breakdown"]["pending_or_no_response"] == 1
    assert app_stats["rates_pct"]["interview_conversion_of_mature"] == 50.0
    assert app_stats["rates_pct"]["rejection_rate_of_mature"] == 50.0
    assert app_stats["rates_pct"]["acceptance_rate_of_offers"] == 100.0
    assert app_stats["sample_confidence"] == "low"

    # Resume stats include correlation disclaimer & accurate counts.
    res_stats = analytics.get_resume_analytics()
    assert res_stats["versions"][0]["applications_count"] == 2
    assert res_stats["versions"][0]["interview_rate_of_mature_pct"] == 50.0
    assert "NOT causation" in res_stats["causation_note"]

    # Skill gaps keep Python (on resume) separate from SQL (confirmed in profile)!
    gaps = analytics.get_skill_gap_analysis()
    assert "SQL" in gaps["confirmed_profile_skills"]
    assert "Python" in gaps["unconfirmed_profile_skills"]
    assert "Python" in gaps["mentioned_on_resume_but_unconfirmed_in_profile"]
    assert any(d["skill"] == "Docker" for d in gaps["frequently_demanded_outside_profile"])

    # Role readiness
    readiness = analytics.get_role_readiness(target_role="Data Analyst Intern")
    assert readiness["roles"][0]["matching_saved_jobs"] == 1
    assert readiness["roles"][0]["data_status"] == "measured"
    assert "NOT an objective probability" in readiness["disclaimer"]

    # Market progress honors insufficient historical snapshot dates (<2)
    market = analytics.get_market_career_progress()
    assert market["geography_breakdown"]["india"] == 1
    assert market["geography_breakdown"]["international_or_other"] == 1
    assert market["trend_deltas_available"] is False

    # Recommendations cite evidence & point to unconfirmed skills
    recs = analytics.get_recommendations()
    assert recs["count"] >= 2
    assert any("unconfirmed" in r["what"].lower() or "unset" in r["what"].lower() for r in recs["recommendations"])
