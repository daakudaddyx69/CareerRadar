"""Phase 3C Career Analytics Service (read-only cross-module intelligence).

Joins UserProfile, UserSkill, ResumeVersion/ResumeAnalysis, Job, JobMatch,
SkillDemandRecord, and Application CRM without duplicating tables or conflating:
- Confirmed user proficiency vs unconfirmed skills vs resume keywords.
- Pending / no_response / unknown outcomes vs confirmed rejections.
- Correlation (resume conversion) vs causation.
- Personal application activity vs broader market demand.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.db.models import (
    Application,
    ApplicationStatusHistory,
    Interview,
    Job,
    JobMatch,
    Resume,
    ResumeAnalysis,
    ResumeVersion,
    SkillDemandRecord,
    User,
    UserProfile,
    UserSkill,
)
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.skills_taxonomy import detect_role_family, extract_skills_from_text

_RESPONSE_STATUSES = {"assessment", "interview", "technical_interview", "hr_interview", "offer", "accepted", "rejected"}
_INTERVIEW_STATUSES = {"interview", "technical_interview", "hr_interview", "offer", "accepted"}
_ASSESSMENT_STATUSES = {"assessment", "interview", "technical_interview", "hr_interview", "offer", "accepted"}
_OFFER_STATUSES = {"offer", "accepted"}
_PENDING_STATUSES = {"interested", "preparing", "applied", "no_response"}


def _get_user(session: Session, user_id: int | None = None) -> User:
    user = (
        session.get(User, user_id)
        if user_id is not None
        else session.scalar(select(User).order_by(User.id.asc()).limit(1))
    )
    if user is None:
        raise ValueError("No CareerRadar user found.")
    return user


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _safe_rate(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round((num / den) * 100, 1)


def _avg_days(deltas: list[float]) -> float | None:
    if not deltas:
        return None
    return round(sum(deltas) / len(deltas), 1)


def _confidence_label(n: int) -> str:
    if n >= 30:
        return "high"
    if n >= 10:
        return "medium"
    return "low"


class CareerAnalyticsService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def get_application_analytics(
        self,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        job_type: str | None = None,
        location: str | None = None,
        status: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        dt_from = _parse_iso(date_from)
        dt_to = _parse_iso(date_to)

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            stmt = (
                select(Application)
                .options(joinedload(Application.status_history), joinedload(Application.interviews))
                .where(Application.user_id == user.id)
            )
            if job_type:
                stmt = stmt.where(Application.job_type == job_type.strip().lower())
            if location:
                stmt = stmt.where(Application.location.ilike(f"%{location.strip()}%"))
            if status:
                stmt = stmt.where(Application.status == status.strip().lower())
            apps = session.scalars(stmt).unique().all()

            if dt_from or dt_to:
                filtered: list[Application] = []
                for a in apps:
                    ref = a.applied_at or a.created_at
                    if ref and ref.tzinfo is None:
                        ref = ref.replace(tzinfo=timezone.utc)
                    if dt_from and (not ref or ref < dt_from):
                        continue
                    if dt_to and (not ref or ref > dt_to):
                        continue
                    filtered.append(a)
                apps = filtered

            # Classify every application strictly — never mix pending/no_response into rejections!
            submitted_statuses = _RESPONSE_STATUSES | {"applied", "no_response", "withdrawn"}
            total = len(apps)
            submitted = [a for a in apps if a.status in submitted_statuses or a.applied_at is not None]
            pending_or_unknown = [a for a in apps if a.status in _PENDING_STATUSES]
            confirmed_rejections = [a for a in apps if a.status == "rejected"]
            withdrawn = [a for a in apps if a.status == "withdrawn"]

            # Eligible denominator for response/conversion = submitted minus withdrawn.
            reached_statuses_by_app: dict[int, set[str]] = {}
            time_to_response: list[float] = []
            time_to_interview: list[float] = []
            time_to_offer: list[float] = []
            per_week: Counter[str] = Counter()
            per_month: Counter[str] = Counter()

            for a in apps:
                hist_statuses = {h.to_status for h in a.status_history} | {a.status}
                reached_statuses_by_app[a.id] = hist_statuses
                ref = a.applied_at or a.created_at
                if ref:
                    if ref.tzinfo is None:
                        ref = ref.replace(tzinfo=timezone.utc)
                    iso = ref.isocalendar()
                    per_week[f"{iso.year}-W{iso.week:02d}"] += 1
                    per_month[ref.strftime("%Y-%m")] += 1

                    def _first_time(targets: set[str]) -> datetime | None:
                        times = [h.changed_at for h in a.status_history if h.to_status in targets and h.changed_at]
                        if not times:
                            return None
                        t = min(times)
                        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)

                    first_resp = _first_time(_RESPONSE_STATUSES)
                    if first_resp and first_resp >= ref:
                        time_to_response.append((first_resp - ref).total_seconds() / 86400.0)
                    first_int = _first_time(_INTERVIEW_STATUSES)
                    if first_int and first_int >= ref:
                        time_to_interview.append((first_int - ref).total_seconds() / 86400.0)
                    first_off = _first_time(_OFFER_STATUSES)
                    if first_off and first_off >= ref:
                        time_to_offer.append((first_off - ref).total_seconds() / 86400.0)

            eligible_submitted = [a for a in submitted if a.status != "withdrawn"]
            eligible_n = len(eligible_submitted)
            # Mature outcomes = reached a confirmed response or final outcome (not awaiting/no_response).
            mature_apps = [a for a in eligible_submitted if a.status in _RESPONSE_STATUSES]
            mature_n = len(mature_apps)

            responded_count = sum(1 for a in eligible_submitted if reached_statuses_by_app[a.id] & _RESPONSE_STATUSES)
            assessment_count = sum(1 for a in eligible_submitted if reached_statuses_by_app[a.id] & _ASSESSMENT_STATUSES)
            interview_count = sum(1 for a in eligible_submitted if reached_statuses_by_app[a.id] & _INTERVIEW_STATUSES)
            offer_count = sum(1 for a in eligible_submitted if reached_statuses_by_app[a.id] & _OFFER_STATUSES)
            accepted_count = sum(1 for a in eligible_submitted if a.status == "accepted")

            return {
                "total_applications": total,
                "submitted_applications": len(submitted),
                "eligible_denominator": eligible_n,
                "mature_outcomes_count": mature_n,
                "outcomes_breakdown": {
                    "pending_or_no_response": len(pending_or_unknown),
                    "confirmed_rejections": len(confirmed_rejections),
                    "withdrawn": len(withdrawn),
                    "unknown_or_pre_apply": sum(1 for a in apps if a.status in {"interested", "preparing"}),
                    "offers_reached": offer_count,
                    "accepted": accepted_count,
                },
                "rates_pct": {
                    "response_rate_of_eligible": _safe_rate(responded_count, eligible_n),
                    "assessment_conversion_of_mature": _safe_rate(assessment_count, mature_n),
                    "interview_conversion_of_mature": _safe_rate(interview_count, mature_n),
                    "offer_conversion_of_mature": _safe_rate(offer_count, mature_n),
                    "rejection_rate_of_mature": _safe_rate(len(confirmed_rejections), mature_n),
                    "acceptance_rate_of_offers": _safe_rate(accepted_count, offer_count),
                },
                "avg_days": {
                    "time_to_first_response": _avg_days(time_to_response),
                    "time_to_interview": _avg_days(time_to_interview),
                    "time_to_offer": _avg_days(time_to_offer),
                },
                "volume": {
                    "per_week": dict(sorted(per_week.items())),
                    "per_month": dict(sorted(per_month.items())),
                },
                "sample_confidence": _confidence_label(mature_n),
                "methodology_note": (
                    "Conversion rates use mature responded outcomes (excluding pending, 'no_response', and withdrawn "
                    "applications). Pending/'no_response' applications are NEVER counted as rejections."
                ),
            }

    def get_resume_analytics(self, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            versions = (
                session.scalars(
                    select(ResumeVersion)
                    .options(joinedload(ResumeVersion.resume), joinedload(ResumeVersion.analyses))
                    .where(ResumeVersion.user_id == user.id)
                )
                .unique()
                .all()
            )
            apps = (
                session.scalars(
                    select(Application)
                    .options(joinedload(Application.status_history))
                    .where(Application.user_id == user.id, Application.resume_version_id.is_not(None))
                )
                .unique()
                .all()
            )
            apps_by_rv: dict[int, list[Application]] = defaultdict(list)
            for a in apps:
                if a.resume_version_id is not None:
                    apps_by_rv[a.resume_version_id].append(a)

            rows: list[dict[str, Any]] = []
            for v in versions:
                rv_apps = apps_by_rv.get(v.id, [])
                mature = [a for a in rv_apps if a.status in _RESPONSE_STATUSES]
                interviews = sum(
                    1
                    for a in rv_apps
                    if ({h.to_status for h in a.status_history} | {a.status}) & _INTERVIEW_STATUSES
                )
                fit_scores = [a.content_fit_score for a in v.analyses if a.content_fit_score is not None]
                gen_comp = [a.completeness_score for a in v.analyses if a.completeness_score is not None]
                gen_ats = [a.ats_readability_score for a in v.analyses if a.ats_readability_score is not None]
                rows.append(
                    {
                        "resume_version_id": v.id,
                        "resume_id": v.resume_id,
                        "resume_title": v.resume.title if v.resume else None,
                        "version_number": v.version_number,
                        "is_resume_deleted": bool(v.resume.is_deleted) if v.resume else False,
                        "applications_count": len(rv_apps),
                        "mature_outcomes_count": len(mature),
                        "interviews_reached": interviews,
                        "interview_rate_of_mature_pct": _safe_rate(interviews, len(mature)),
                        "avg_job_content_fit_pct": _avg_days(fit_scores),
                        "latest_completeness_pct": gen_comp[-1] if gen_comp else None,
                        "latest_ats_readability_pct": gen_ats[-1] if gen_ats else None,
                        "analyses_count": len(v.analyses),
                        "sample_confidence": _confidence_label(len(mature)),
                    }
                )

            return {
                "version_count": len(rows),
                "versions": rows,
                "causation_note": (
                    "Observed outcomes per resume version reflect correlation only, NOT causation. "
                    "Small sample sizes (low confidence) should not be over-interpreted."
                ),
            }

    def get_skill_gap_analysis(self, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            user_skills = (
                session.scalars(
                    select(UserSkill).options(joinedload(UserSkill.skill)).where(UserSkill.user_id == user.id)
                )
                .unique()
                .all()
            )
            confirmed = sorted(
                us.skill.name for us in user_skills if us.is_confirmed and us.proficiency_level is not None
            )
            unconfirmed = sorted(
                us.skill.name for us in user_skills if not us.is_confirmed or us.proficiency_level is None
            )
            confirmed_lower = {s.lower() for s in confirmed}
            unconfirmed_lower = {s.lower() for s in unconfirmed}

            # Resume-mentioned skills (strictly separate from confirmed proficiency!).
            latest_versions = (
                session.scalars(
                    select(ResumeVersion).where(ResumeVersion.user_id == user.id).order_by(ResumeVersion.created_at.desc())
                ).all()
            )
            resume_mentioned: set[str] = set()
            for v in latest_versions:
                resume_mentioned.update(((v.extracted_data_json or {}).get("skills") or {}).get("all_detected") or [])

            jobs = session.scalars(select(Job).where(Job.is_active.is_(True))).all()
            demand_counter: Counter[str] = Counter()
            for job in jobs:
                for sk in extract_skills_from_text(
                    f"{job.title} {job.description_raw}", extra_tags=list(job.required_skills_json or [])
                ):
                    demand_counter[sk["name"]] += 1

            matches = session.scalars(select(JobMatch).where(JobMatch.user_id == user.id)).all()
            missing_req_counter: Counter[str] = Counter()
            missing_pref_counter: Counter[str] = Counter()
            for m in matches:
                for s in m.missing_skills_json or []:
                    missing_req_counter[s] += 1
                for s in m.missing_preferred_skills_json or []:
                    missing_pref_counter[s] += 1

            frequently_demanded_missing = [
                {"skill": s, "job_postings_count": cnt}
                for s, cnt in demand_counter.most_common(15)
                if s.lower() not in confirmed_lower and s.lower() not in unconfirmed_lower
            ]
            return {
                "confirmed_profile_skills": confirmed,
                "unconfirmed_profile_skills": unconfirmed,
                "resume_mentioned_skills": sorted(resume_mentioned),
                "mentioned_on_resume_but_unconfirmed_in_profile": sorted(
                    s for s in resume_mentioned if s.lower() not in confirmed_lower
                ),
                "most_demanded_skills_in_saved_jobs": [
                    {"skill": s, "job_postings_count": cnt} for s, cnt in demand_counter.most_common(15)
                ],
                "frequently_missing_required": [
                    {"skill": s, "match_count": cnt} for s, cnt in missing_req_counter.most_common(10)
                ],
                "frequently_missing_preferred": [
                    {"skill": s, "match_count": cnt} for s, cnt in missing_pref_counter.most_common(10)
                ],
                "frequently_demanded_outside_profile": frequently_demanded_missing[:10],
                "jobs_sample_size": len(jobs),
                "sample_confidence": _confidence_label(len(jobs)),
                "separation_note": (
                    "Resume mentions do NOT confirm proficiency. Only UserSkill rows with confirmed proficiency "
                    "count in `confirmed_profile_skills`."
                ),
            }

    def get_role_readiness(self, target_role: str | None = None, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
            roles = [target_role] if target_role else list((profile.preferred_roles_json if profile else []) or [])
            user_skills = (
                session.scalars(
                    select(UserSkill).options(joinedload(UserSkill.skill)).where(UserSkill.user_id == user.id)
                )
                .unique()
                .all()
            )
            confirmed_lower = {
                us.skill.name.lower() for us in user_skills if us.is_confirmed and us.proficiency_level is not None
            }
            unconfirmed_lower = {
                us.skill.name.lower() for us in user_skills if not us.is_confirmed or us.proficiency_level is None
            }
            jobs = session.scalars(select(Job).where(Job.is_active.is_(True))).all()

            reports: list[dict[str, Any]] = []
            for role in roles:
                role_jobs = [
                    j for j in jobs
                    if role.lower() in j.title.lower() or detect_role_family(j.title, j.description_raw).lower() == role.lower()
                ]
                req_counts: Counter[str] = Counter()
                for j in role_jobs:
                    for sk in extract_skills_from_text(
                        f"{j.title} {j.description_raw}", extra_tags=list(j.required_skills_json or [])
                    ):
                        req_counts[sk["name"]] += 1

                observed_skills = [s for s, _ in req_counts.most_common(10)]
                confirmed_cov = [s for s in observed_skills if s.lower() in confirmed_lower]
                unconfirmed_cov = [s for s in observed_skills if s.lower() in unconfirmed_lower]
                missing = [s for s in observed_skills if s.lower() not in confirmed_lower and s.lower() not in unconfirmed_lower]
                reports.append(
                    {
                        "role": role,
                        "matching_saved_jobs": len(role_jobs),
                        "observed_skills_from_jobs": observed_skills,
                        "confirmed_skill_coverage_pct": _safe_rate(len(confirmed_cov), len(observed_skills)),
                        "confirmed_skills": confirmed_cov,
                        "unconfirmed_skills": unconfirmed_cov,
                        "missing_skills": missing,
                        "data_status": "measured" if role_jobs else "insufficient_job_samples",
                    }
                )

            return {
                "roles": reports,
                "disclaimer": (
                    "Readiness coverage measures observed skill overlap against locally saved jobs ONLY. "
                    "It is NOT an objective probability of getting hired."
                ),
            }

    def get_market_career_progress(self, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            jobs = session.scalars(select(Job)).all()
            geo = {"india": 0, "international_or_other": 0}
            mode = {"remote": 0, "onsite_or_unspecified": 0}
            opp_type: Counter[str] = Counter()
            for j in jobs:
                loc = f"{j.location or ''} {j.country or ''}".lower()
                if "in" == (j.country or "").lower() or "india" in loc or "bengaluru" in loc or "delhi" in loc or "mumbai" in loc:
                    geo["india"] += 1
                else:
                    geo["international_or_other"] += 1
                if j.is_remote:
                    mode["remote"] += 1
                else:
                    mode["onsite_or_unspecified"] += 1
                opp_type[j.opportunity_type or "unknown"] += 1

            records = session.scalars(
                select(SkillDemandRecord).order_by(SkillDemandRecord.recorded_at.desc())
            ).all()
            distinct_dates = sorted({r.recorded_at.date().isoformat() for r in records if r.recorded_at})
            top_latest: list[dict[str, Any]] = []
            seen_skills: set[str] = set()
            for r in records:
                if r.research_mode == "independent" and r.skill_name not in seen_skills:
                    seen_skills.add(r.skill_name)
                    top_latest.append(
                        {
                            "skill_name": r.skill_name,
                            "category": r.category,
                            "job_postings_count": r.job_postings_count,
                            "demand_share_pct": r.demand_share_pct,
                            "sample_size": r.sample_size,
                            "confidence_level": r.confidence_level,
                        }
                    )
                if len(top_latest) >= 12:
                    break

            return {
                "tracked_jobs_total": len(jobs),
                "geography_breakdown": geo,
                "work_mode_breakdown": mode,
                "opportunity_type_breakdown": dict(opp_type),
                "historical_snapshot_dates": distinct_dates,
                "trend_deltas_available": len(distinct_dates) >= 2,
                "trend_note": (
                    "Insufficient historical snapshot dates (<2) to compute reliable growth percentages."
                    if len(distinct_dates) < 2
                    else f"Multiple snapshot dates recorded ({len(distinct_dates)}); compare periods cautiously with sample sizes."
                ),
                "latest_independent_skills": top_latest,
            }

    def get_recommendations(self, user_id: int | None = None) -> dict[str, Any]:
        gaps = self.get_skill_gap_analysis(user_id=user_id)
        app_stats = self.get_application_analytics(user_id=user_id)
        res_stats = self.get_resume_analytics(user_id=user_id)

        recs: list[dict[str, Any]] = []
        if gaps["unconfirmed_profile_skills"]:
            recs.append(
                {
                    "priority": "high",
                    "what": "Confirm your actual proficiency for unset AI Skills Profile domains.",
                    "why": "Unconfirmed skills are intentionally excluded from verified match scores, keeping roles in 'needs_review'.",
                    "evidence": f"{len(gaps['unconfirmed_profile_skills'])} unconfirmed skill(s): {', '.join(gaps['unconfirmed_profile_skills'][:6])}",
                    "next_action": "Call upsert_user_skill with your real beginner/intermediate/advanced level and project evidence.",
                }
            )
        if gaps["frequently_demanded_outside_profile"]:
            top_miss = gaps["frequently_demanded_outside_profile"][0]
            recs.append(
                {
                    "priority": "medium",
                    "what": f"Evaluate learning or verifying '{top_miss['skill']}'.",
                    "why": "It appears frequently in locally tracked jobs outside your saved profile.",
                    "evidence": f"Seen in {top_miss['job_postings_count']} / {gaps['jobs_sample_size']} tracked jobs (confidence={gaps['sample_confidence']}).",
                    "next_action": "Confirm whether this skill fits your target roles before investing study time.",
                }
            )
        if res_stats["version_count"] == 0:
            recs.append(
                {
                    "priority": "high",
                    "what": "Upload at least one resume version (PDF or DOCX).",
                    "why": "Resume-to-job content analysis and resume outcome tracking cannot run without an uploaded document.",
                    "evidence": "0 resume versions stored in CareerRadar.",
                    "next_action": "Call upload_resume to store and analyze your baseline resume.",
                }
            )
        if app_stats["total_applications"] == 0:
            recs.append(
                {
                    "priority": "medium",
                    "what": "Track active applications inside the CRM.",
                    "why": "Conversion rates and response-time insights require real application lifecycle records.",
                    "evidence": "0 applications stored in CareerRadar.",
                    "next_action": "Convert shortlisted saved jobs using create_application(job_id=...).",
                }
            )

        return {
            "count": len(recs),
            "recommendations": recs,
            "evidence_note": "All recommendations cite actual database records only; no speculative hiring predictions are generated.",
        }
