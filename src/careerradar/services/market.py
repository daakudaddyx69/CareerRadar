"""Dual-Mode Market & Skill Intelligence Service.

Modes:
- `independent`: Tracks broader employment market skills & emerging AI roles
  (GenAI, Agentic AI, AI Orchestration, MCP ecosystem, AI Automation, plus non-AI skills)
  WITHOUT restricting results to the user's profile or preferred roles.
- `profile_based`: Focuses on demand signals intersecting the user's saved profile skills.

Always reports sample size, sources covered, and confidence level to distinguish
measured job-posting evidence from hype.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.db.base import utc_now
from careerradar.db.models import Job, JobListing, Skill, SkillDemandRecord, User, UserSkill
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.skills_taxonomy import (
    INDEPENDENT_AI_CLUSTERS,
    detect_role_family,
    extract_skills_from_text,
)

ResearchMode = Literal["independent", "profile_based"]


def _confidence_from_sample(sample_size: int) -> str:
    if sample_size >= 100:
        return "high"
    if sample_size >= 30:
        return "medium"
    return "low"


class MarketIntelligenceService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def analyze_skill_demand(
        self,
        *,
        mode: ResearchMode = "independent",
        persist_snapshot: bool = True,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with session_scope(self._session_factory) as session:
            jobs = (
                session.scalars(
                    select(Job).options(joinedload(Job.listings).joinedload(JobListing.source))
                )
                .unique()
                .all()
            )
            sample_size = len(jobs)
            if sample_size == 0:
                return {
                    "mode": mode,
                    "sample_size": 0,
                    "confidence_level": "low",
                    "note": "No jobs stored yet. Run search_jobs first to measure real job-posting demand.",
                    "skills": [],
                    "ai_ecosystem_clusters": {},
                    "emerging_roles": [],
                }

            profile_skill_names: set[str] = set()
            if mode == "profile_based":
                user = (
                    session.get(User, user_id)
                    if user_id is not None
                    else session.scalar(select(User).order_by(User.id.asc()).limit(1))
                )
                if user is not None:
                    us_rows = (
                        session.scalars(
                            select(UserSkill)
                            .options(joinedload(UserSkill.skill))
                            .where(UserSkill.user_id == user.id)
                        )
                        .unique()
                        .all()
                    )
                    profile_skill_names = {r.skill.name.lower() for r in us_rows}

            skill_counts: Counter[str] = Counter()
            skill_categories: dict[str, str] = {}
            skill_is_ai: dict[str, bool] = {}
            skill_roles: dict[str, Counter[str]] = defaultdict(Counter)
            skill_cooccur: dict[str, Counter[str]] = defaultdict(Counter)
            role_counts: Counter[str] = Counter()
            sources_seen: set[str] = set()
            period_start: datetime | None = None
            period_end: datetime | None = None

            for job in jobs:
                for listing in job.listings:
                    if listing.source:
                        sources_seen.add(listing.source.slug)
                if job.first_seen_at:
                    period_start = min(period_start, job.first_seen_at) if period_start else job.first_seen_at
                    period_end = max(period_end, job.first_seen_at) if period_end else job.first_seen_at

                role_family = detect_role_family(job.title, job.description_raw)
                role_counts[role_family] += 1

                extracted = extract_skills_from_text(
                    f"{job.title} {job.description_raw}",
                    extra_tags=list(job.required_skills_json or []),
                )
                names_in_job = [e["name"] for e in extracted]
                for entry in extracted:
                    sname = entry["name"]
                    skill_counts[sname] += 1
                    skill_categories[sname] = entry["category"]
                    skill_is_ai[sname] = entry["is_ai_skill"]
                    skill_roles[sname][role_family] += 1
                    for other in names_in_job:
                        if other != sname:
                            skill_cooccur[sname][other] += 1

            # Ensure all 5 AI ecosystem clusters always appear in independent mode (even when count=0).
            if mode == "independent":
                for cluster_skills in INDEPENDENT_AI_CLUSTERS.values():
                    for cname in cluster_skills:
                        skill_counts.setdefault(cname, 0)
                        skill_categories.setdefault(cname, "ai_ecosystem")
                        skill_is_ai.setdefault(cname, True)

            confidence = _confidence_from_sample(sample_size)
            skills_by_name = {s.name.lower(): s for s in session.scalars(select(Skill)).all()}

            rows_out: list[dict[str, Any]] = []
            for sname, count in skill_counts.most_common():
                if mode == "profile_based" and sname.lower() not in profile_skill_names:
                    continue
                share = round((count / sample_size) * 100, 1)
                top_roles = [r for r, _ in skill_roles[sname].most_common(5)]
                complementary = [c for c, _ in skill_cooccur[sname].most_common(5)]
                item = {
                    "skill_name": sname,
                    "category": skill_categories.get(sname, "other"),
                    "is_ai_skill": skill_is_ai.get(sname, False),
                    "job_postings_count": count,
                    "sample_size": sample_size,
                    "demand_share_pct": share,
                    "associated_roles": top_roles,
                    "complementary_skills": complementary,
                    "confidence_level": confidence,
                }
                rows_out.append(item)

                if persist_snapshot and count > 0:
                    skill_obj = skills_by_name.get(sname.lower())
                    session.add(
                        SkillDemandRecord(
                            skill_id=skill_obj.id if skill_obj else None,
                            skill_name=sname,
                            category=item["category"],
                            research_mode=mode,
                            job_postings_count=count,
                            sample_size=sample_size,
                            demand_share_pct=share,
                            period_start=period_start,
                            period_end=period_end,
                            sources_covered_json=sorted(sources_seen),
                            associated_roles_json=top_roles,
                            complementary_skills_json=complementary,
                            confidence_level=confidence,
                            recorded_at=now,
                        )
                    )

            ai_clusters: dict[str, dict[str, Any]] = {}
            for cluster_label, member_skills in INDEPENDENT_AI_CLUSTERS.items():
                member_counts = {ms: skill_counts.get(ms, 0) for ms in member_skills}
                ai_clusters[cluster_label] = {
                    "tracked_skills": member_skills,
                    "observed_postings_by_skill": member_counts,
                    "total_mentions": sum(member_counts.values()),
                }

            emerging_roles = [
                {"role_family": role, "job_postings_count": cnt}
                for role, cnt in role_counts.most_common()
            ]

            return {
                "mode": mode,
                "sample_size": sample_size,
                "sources_covered": sorted(sources_seen),
                "confidence_level": confidence,
                "period_start": period_start.isoformat() if period_start else None,
                "period_end": period_end.isoformat() if period_end else None,
                "evidence_note": (
                    "Counts reflect ONLY locally stored job postings (not internet hype). "
                    f"Sample size={sample_size} -> confidence={confidence}."
                ),
                "ai_ecosystem_clusters": ai_clusters if mode == "independent" else {},
                "emerging_roles": emerging_roles,
                "skills": rows_out,
            }
