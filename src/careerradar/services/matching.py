"""Honest Job Matching & Opportunity Prioritization Engine.

Key safety guarantee:
- Unconfirmed user skills (proficiency_level=None) NEVER inflate verified_match_score
  and NEVER falsely promote a job to high_priority.
- Sparse job descriptions produce needs_review instead of invented scores.
- High match score does NOT imply guaranteed selection.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.db.base import utc_now
from careerradar.db.models import Job, JobMatch, User, UserProfile, UserSkill
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.skills_taxonomy import detect_role_family, extract_skills_from_text

_PROFICIENCY_WEIGHT = {
    "beginner": 0.60,
    "intermediate": 0.85,
    "advanced": 1.00,
}

_EXPERIENCE_BONUS = {
    "practical": 0.05,
    "theoretical": 0.00,
}


def _evaluate_job(
    job: Job,
    user_skills_map: dict[str, UserSkill],
    profile: UserProfile | None,
) -> dict[str, Any]:
    detected = extract_skills_from_text(
        f"{job.title} {job.description_raw}",
        extra_tags=list(job.required_skills_json or []),
    )
    role_family = detect_role_family(job.title, job.description_raw)

    # Sparse job with no recognizable skill signals -> refuse to fabricate a match score.
    if not detected:
        return {
            "role_family": role_family,
            "verified_match_score": None,
            "potential_match_score": None,
            "confidence_status": "insufficient_data",
            "priority_level": "needs_review",
            "priority_reason": "No recognizable skills found in title or description; review manually.",
            "matched_skills": [],
            "unconfirmed_skills": [],
            "missing_skills": [],
            "explanation": (
                f"Role classified as '{role_family}', but job description lacks structured skill requirements. "
                "No match score assigned to avoid misleading results."
            ),
        }

    confirmed_credit = 0.0
    potential_credit = 0.0
    matched_confirmed: list[str] = []
    matched_unconfirmed: list[str] = []
    missing: list[str] = []

    for req in detected:
        key = req["name"].lower()
        us = user_skills_map.get(key)
        if us is None:
            missing.append(req["name"])
            continue

        if us.proficiency_level is None or not us.is_confirmed:
            # Unconfirmed skill: excluded from verified score; tracked separately as potential only.
            matched_unconfirmed.append(req["name"])
            potential_credit += 0.75  # Conservative placeholder ONLY for potential upper-bound view.
        else:
            weight = _PROFICIENCY_WEIGHT.get(us.proficiency_level, 0.5)
            bonus = _EXPERIENCE_BONUS.get(us.experience_type or "", 0.0)
            score_unit = min(1.0, weight + bonus)
            confirmed_credit += score_unit
            potential_credit += score_unit
            matched_confirmed.append(
                f"{req['name']} ({us.proficiency_level}"
                + (f", {us.experience_type}" if us.experience_type else "")
                + ")"
            )

    total_required = len(detected)
    verified_score = round((confirmed_credit / total_required) * 100, 1)
    potential_score = round((potential_credit / total_required) * 100, 1)

    # Check if location / remote matches profile preferences when set.
    loc_note = ""
    if profile and profile.remote_preference == "remote" and not job.is_remote:
        loc_note = " Location preference mismatch (role is not marked remote)."

    if matched_unconfirmed:
        confidence_status = "provisional_unconfirmed_skills"
        # Never promote to high_priority solely on unconfirmed skills.
        if verified_score >= 40 and not missing:
            priority_level = "medium_priority"
            priority_reason = (
                "Some matching skills are confirmed, but others still have unset proficiency levels."
            )
        else:
            priority_level = "needs_review"
            priority_reason = (
                f"{len(matched_unconfirmed)} relevant skill(s) have unset proficiency levels; "
                "confirm your actual level before trusting the score."
            )
    else:
        confidence_status = "reliable"
        if verified_score >= 70:
            priority_level = "high_priority"
            priority_reason = (
                f"Strong confirmed skill compatibility ({verified_score}%). "
                "Still not a guarantee of selection; verify eligibility and experience fit."
            )
        elif verified_score >= 40:
            priority_level = "medium_priority"
            priority_reason = (
                f"Partial confirmed match ({verified_score}%) with {len(missing)} missing skill(s). "
                "Applying may still be reasonable for entry-level/adjacent roles."
            )
        else:
            priority_level = "low_priority"
            priority_reason = (
                f"Weak confirmed skill overlap ({verified_score}%) with {len(missing)} missing skill(s)."
            )

    explanation = (
        f"Detected role family: {role_family}. "
        f"Required skills recognized: {total_required} ({len(matched_confirmed)} confirmed match, "
        f"{len(matched_unconfirmed)} unconfirmed/unset proficiency, {len(missing)} missing). "
        f"Verified score: {verified_score}% (excludes unconfirmed skills); "
        f"Potential upper bound if unconfirmed skills are validated: {potential_score}%.{loc_note}"
    )

    return {
        "role_family": role_family,
        "verified_match_score": verified_score,
        "potential_match_score": potential_score,
        "confidence_status": confidence_status,
        "priority_level": priority_level,
        "priority_reason": priority_reason,
        "matched_skills": matched_confirmed,
        "unconfirmed_skills": matched_unconfirmed,
        "missing_skills": missing,
        "explanation": explanation,
    }


class MatchingService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def evaluate_job(self, job_id: int, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = (
                session.get(User, user_id)
                if user_id is not None
                else session.scalar(select(User).order_by(User.id.asc()).limit(1))
            )
            if user is None:
                raise ValueError("No CareerRadar user found.")

            job = session.scalar(
                select(Job).options(joinedload(Job.company)).where(Job.id == job_id)
            )
            if job is None:
                raise ValueError(f"No job found with job_id={job_id}.")

            profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
            user_skills = (
                session.scalars(
                    select(UserSkill)
                    .options(joinedload(UserSkill.skill))
                    .where(UserSkill.user_id == user.id)
                )
                .unique()
                .all()
            )
            user_skills_map = {us.skill.name.lower(): us for us in user_skills}

            result = _evaluate_job(job, user_skills_map, profile)
            now = utc_now()

            existing = session.scalar(
                select(JobMatch).where(JobMatch.user_id == user.id, JobMatch.job_id == job.id)
            )
            if existing is None:
                existing = JobMatch(user_id=user.id, job_id=job.id)
                session.add(existing)

            existing.role_family = result["role_family"]
            existing.verified_match_score = result["verified_match_score"]
            existing.potential_match_score = result["potential_match_score"]
            existing.confidence_status = result["confidence_status"]
            existing.priority_level = result["priority_level"]
            existing.priority_reason = result["priority_reason"]
            existing.matched_skills_json = result["matched_skills"]
            existing.unconfirmed_skills_json = result["unconfirmed_skills"]
            existing.missing_skills_json = result["missing_skills"]
            existing.explanation = result["explanation"]
            existing.evaluated_at = now

            return {
                "job_id": job.id,
                "title": job.title,
                "company": job.company.name if job.company else None,
                "opportunity_type": job.opportunity_type,
                "evaluated_at": now.isoformat(),
                **result,
            }

    def match_all_saved_jobs(
        self,
        *,
        limit: int = 50,
        priority_filter: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            job_ids = list(
                session.scalars(
                    select(Job.id).where(Job.is_active.is_(True)).order_by(Job.last_seen_at.desc()).limit(limit)
                ).all()
            )

        evaluations = [self.evaluate_job(jid, user_id=user_id) for jid in job_ids]
        if priority_filter:
            evaluations = [e for e in evaluations if e["priority_level"] == priority_filter]

        evaluations.sort(
            key=lambda e: (
                {"high_priority": 0, "medium_priority": 1, "needs_review": 2, "low_priority": 3}.get(
                    e["priority_level"], 4
                ),
                -(e["verified_match_score"] if e["verified_match_score"] is not None else -1),
            )
        )
        return {"count": len(evaluations), "matches": evaluations}
