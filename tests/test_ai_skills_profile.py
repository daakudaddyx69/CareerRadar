"""Validation tests for AI Skills Profile, Job Matching, and Market Intelligence."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from careerradar.config import Settings
from careerradar.connectors.base import JobConnector
from careerradar.db.session import create_db_engine, init_db
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.discovery import DiscoveryService
from careerradar.services.market import MarketIntelligenceService
from careerradar.services.matching import MatchingService
from careerradar.services.profile import ProfileService


class _DummyConnector(JobConnector):
    def __init__(self, jobs: list[NormalizedJob]) -> None:
        self.slug = "remotive"
        self.name = "Dummy"
        self.access_type = "public_api"
        self._jobs = jobs

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        return self._jobs


def _build_env(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'radar.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    return db_url, engine, factory


def test_schema_and_seeded_ai_skills_are_unset(tmp_path: Path) -> None:
    _db_url, engine, factory = _build_env(tmp_path)
    tables = set(inspect(engine).get_table_names())
    expected_tables = {
        "users", "job_sources", "companies", "jobs", "job_listings", "search_history",
        "user_profiles", "skills", "user_skills", "job_matches", "skill_demand_records",
    }
    assert expected_tables.issubset(tables)

    profile = ProfileService(factory).get_profile()
    assert profile["skills_summary"]["total_skills"] == 9
    assert profile["skills_summary"]["confirmed_proficiency"] == 0
    assert profile["skills_summary"]["unconfirmed_proficiency"] == 9

    names = {s["name"] for s in profile["skills"]}
    assert {
        "Generative AI",
        "Agentic AI and AI Agents",
        "MCP Development and Integrations",
        "AI Orchestration and Automation",
        "AI Development and Configuration",
        "Python",
        "SQL",
        "Microsoft Excel",
        "Power BI",
    } == names
    for s in profile["skills"]:
        assert s["proficiency_level"] is None
        assert s["experience_type"] is None
        assert s["is_confirmed"] is False

    # Re-running init_db is idempotent and does not duplicate skills.
    init_db(engine)
    profile_again = ProfileService(factory).get_profile()
    assert profile_again["skills_summary"]["total_skills"] == 9


def test_profile_update_preserves_data_and_prevents_duplicates(tmp_path: Path) -> None:
    _db_url, _engine, factory = _build_env(tmp_path)
    svc = ProfileService(factory)

    svc.update_profile(
        headline="Aspiring AI & Data Engineer",
        education="B.Tech",
        add_projects=[{"title": "CareerRadar MCP", "tech": ["Python", "FastMCP"]}],
        add_preferred_roles=["Custom AI Solutions Architect"],
    )
    # Updating another field preserves previous headline/projects/roles.
    updated = svc.update_profile(remote_preference="remote", add_certifications=["SQL Basics"])
    assert updated["headline"] == "Aspiring AI & Data Engineer"
    assert updated["education"] == "B.Tech"
    assert len(updated["projects"]) == 1
    assert "Custom AI Solutions Architect" in updated["preferred_roles"]
    assert "Data Analyst" in updated["preferred_roles"]
    assert updated["remote_preference"] == "remote"

    # Alias duplicate prevention: 'powerbi', 'mcp', 'genai' map to existing canonical skills!
    r1 = svc.upsert_skill(name="powerbi", proficiency_level="intermediate", experience_type="practical", evidence_notes="Sales Dashboard")
    r2 = svc.upsert_skill(name="MCP", evidence_notes="Built CareerRadar MCP server")
    r3 = svc.upsert_skill(name="GenAI")
    assert r1["action"] == "updated" and r1["created_canonical_skill"] is False
    assert r2["action"] == "updated" and r2["skill"]["proficiency_level"] is None and r2["skill"]["is_confirmed"] is False
    assert r3["action"] == "updated"

    # Total user skills must STILL be 9 (zero duplicates).
    final_profile = svc.get_profile()
    assert final_profile["skills_summary"]["total_skills"] == 9
    assert final_profile["skills_summary"]["confirmed_proficiency"] == 1

    # Invalid proficiency rejected.
    with pytest.raises(ValueError):
        svc.upsert_skill(name="Python", proficiency_level="expert_guru")


def test_matching_unconfirmed_skills_do_not_mislead_and_mixed_roles_work(tmp_path: Path) -> None:
    db_url, _engine, factory = _build_env(tmp_path)
    jobs = [
        NormalizedJob(
            source_slug="remotive",
            external_job_id="j1",
            original_url="https://example.com/jobs/1",
            title="MCP & AI Agent Developer",
            company_name="Agentic Corp",
            location="Remote",
            is_remote=True,
            description_text="Build autonomous AI agents using Model Context Protocol (MCP), LangGraph, Python, and Generative AI.",
        ),
        NormalizedJob(
            source_slug="remotive",
            external_job_id="j2",
            original_url="https://example.com/jobs/2",
            title="Data Analyst",
            company_name="Metrics Inc",
            location="Bengaluru",
            is_remote=False,
            description_text="Analyze datasets using SQL, Power BI, and Microsoft Excel pivot tables.",
        ),
        NormalizedJob(
            source_slug="remotive",
            external_job_id="j3",
            original_url="https://example.com/jobs/3",
            title="Mystery Coordinator",
            company_name="Opaque Ltd",
            location="Delhi",
            is_remote=False,
            description_text="Work with teams on general operations.",
        ),
    ]
    disc = DiscoveryService(
        settings=Settings(db_url=db_url),
        session_factory=factory,
        connectors={"remotive": _DummyConnector(jobs)},
    )
    asyncio.run(disc.search_and_store(JobSearchQuery(query="all")))

    profile_svc = ProfileService(factory)
    match_svc = MatchingService(factory)

    # 1. With ALL skills unconfirmed: verified score MUST be 0.0 and priority MUST be needs_review!
    res_unconfirmed = match_svc.match_all_saved_jobs()
    by_title = {m["title"]: m for m in res_unconfirmed["matches"]}
    assert by_title["MCP & AI Agent Developer"]["verified_match_score"] == 0.0
    assert by_title["MCP & AI Agent Developer"]["potential_match_score"] > 0
    assert by_title["MCP & AI Agent Developer"]["confidence_status"] == "provisional_unconfirmed_skills"
    assert by_title["MCP & AI Agent Developer"]["priority_level"] == "needs_review"

    # Sparse job with no recognizable skills -> None score, insufficient_data, needs_review.
    assert by_title["Mystery Coordinator"]["verified_match_score"] is None
    assert by_title["Mystery Coordinator"]["confidence_status"] == "insufficient_data"
    assert by_title["Mystery Coordinator"]["priority_level"] == "needs_review"

    # 2. Confirm ONLY traditional data skills -> Data Analyst jumps to high_priority & reliable!
    profile_svc.upsert_skill(name="SQL", proficiency_level="advanced", experience_type="practical")
    profile_svc.upsert_skill(name="Power BI", proficiency_level="intermediate", experience_type="practical")
    profile_svc.upsert_skill(name="Microsoft Excel", proficiency_level="intermediate", experience_type="practical")

    res_confirmed = match_svc.match_all_saved_jobs()
    by_title2 = {m["title"]: m for m in res_confirmed["matches"]}
    assert by_title2["Data Analyst"]["confidence_status"] == "reliable"
    assert by_title2["Data Analyst"]["priority_level"] == "high_priority"
    assert by_title2["Data Analyst"]["verified_match_score"] >= 85
    # AI Agent role remains provisional/needs_review until AI skills are confirmed!
    assert by_title2["MCP & AI Agent Developer"]["priority_level"] == "needs_review"
    assert by_title2["MCP & AI Agent Developer"]["verified_match_score"] == 0.0


def test_independent_vs_profile_market_intelligence(tmp_path: Path) -> None:
    db_url, _engine, factory = _build_env(tmp_path)
    jobs = [
        NormalizedJob(
            source_slug="remotive",
            external_job_id="m1",
            original_url="https://example.com/m1",
            title="AI Automation Specialist",
            company_name="AutoAI",
            is_remote=True,
            description_text="Requires Generative AI, LangChain, n8n workflow automation, MCP servers, Docker, and Kubernetes.",
        ),
        NormalizedJob(
            source_slug="remotive",
            external_job_id="m2",
            original_url="https://example.com/m2",
            title="Analytics Engineer",
            company_name="DataFlow",
            is_remote=True,
            description_text="Requires SQL, dbt, Snowflake, and Python.",
        ),
    ]
    disc = DiscoveryService(
        settings=Settings(db_url=db_url),
        session_factory=factory,
        connectors={"remotive": _DummyConnector(jobs)},
    )
    asyncio.run(disc.search_and_store(JobSearchQuery(query="market")))

    market_svc = MarketIntelligenceService(factory)
    ind = market_svc.analyze_skill_demand(mode="independent")
    assert ind["sample_size"] == 2
    assert ind["confidence_level"] == "low"
    # Tracks all 5 independent AI ecosystem clusters AND non-profile market skills (Docker, dbt, Snowflake)!
    assert set(ind["ai_ecosystem_clusters"].keys()) == {
        "GenAI", "Agentic AI", "AI Orchestration", "MCP Ecosystem", "AI Automation"
    }
    ind_skills = {s["skill_name"] for s in ind["skills"]}
    assert "Docker" in ind_skills
    assert "Snowflake" in ind_skills
    assert "dbt" in ind_skills

    # Profile-based mode filters strictly to user's profile skills.
    prof = market_svc.analyze_skill_demand(mode="profile_based", persist_snapshot=False)
    prof_skills = {s["skill_name"] for s in prof["skills"]}
    assert "Docker" not in prof_skills
    assert "SQL" in prof_skills
    assert "Generative AI" in prof_skills
