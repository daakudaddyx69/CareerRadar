"""User profile & evidence-backed skill management service.

Guarantees:
- Existing profile fields and skills are preserved unless explicitly updated.
- Duplicate skills (by normalized name or alias) are prevented.
- Proficiency levels and experience types are NEVER auto-assigned.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.db.models import Skill, User, UserProfile, UserSkill
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.skills_taxonomy import normalize_skill_key

ProficiencyLevel = Literal["beginner", "intermediate", "advanced"]
ExperienceType = Literal["practical", "theoretical"]

_VALID_PROFICIENCIES = {"beginner", "intermediate", "advanced"}
_VALID_EXPERIENCE_TYPES = {"practical", "theoretical"}


def _get_primary_user(session: Session, user_id: int | None = None) -> User:
    if user_id is not None:
        user = session.get(User, user_id)
    else:
        user = session.scalar(select(User).order_by(User.id.asc()).limit(1))
    if user is None:
        raise ValueError("No CareerRadar user found. Run init_db() first.")
    return user


def _find_skill_by_name_or_alias(session: Session, raw_name: str) -> Skill | None:
    target = normalize_skill_key(raw_name)
    if not target:
        return None
    skill = session.scalar(select(Skill).where(Skill.normalized_name == target))
    if skill is not None:
        return skill
    # Prevent duplicates via alias lookup (e.g., "powerbi" -> "Power BI", "mcp" -> "MCP Development and Integrations").
    for candidate in session.scalars(select(Skill)).all():
        aliases = {normalize_skill_key(a) for a in (candidate.aliases_json or [])}
        if target in aliases:
            return candidate
    return None


def _serialize_user_skill(row: UserSkill) -> dict[str, Any]:
    return {
        "skill_id": row.skill_id,
        "name": row.skill.name,
        "category": row.skill.category,
        "domain_label": row.skill.domain_label or row.skill.name,
        "is_ai_skill": row.skill.is_ai_skill,
        "proficiency_level": row.proficiency_level,  # None means unset / unconfirmed
        "experience_type": row.experience_type,      # None means unset / unconfirmed
        "evidence_notes": row.evidence_notes,
        "evidence_url": row.evidence_url,
        "is_confirmed": row.is_confirmed,
        "last_updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class ProfileService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def get_profile(self, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_primary_user(session, user_id)
            profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
            skills = (
                session.scalars(
                    select(UserSkill)
                    .options(joinedload(UserSkill.skill))
                    .where(UserSkill.user_id == user.id)
                )
                .unique()
                .all()
            )
            serialized_skills = sorted(
                [_serialize_user_skill(s) for s in skills],
                key=lambda s: (not s["is_ai_skill"], s["category"], s["name"]),
            )
            confirmed_count = sum(1 for s in serialized_skills if s["proficiency_level"] is not None)
            return {
                "user_id": user.id,
                "name": user.name,
                "email": user.email,
                "headline": profile.headline if profile else None,
                "education": profile.education if profile else None,
                "experience_years": profile.experience_years if profile else None,
                "summary": profile.summary if profile else None,
                "projects": (profile.projects_json if profile else []) or [],
                "certifications": (profile.certifications_json if profile else []) or [],
                "preferred_roles": (profile.preferred_roles_json if profile else []) or [],
                "preferred_locations": (profile.preferred_locations_json if profile else []) or [],
                "remote_preference": profile.remote_preference if profile else None,
                "min_salary": profile.min_salary if profile else None,
                "salary_currency": profile.salary_currency if profile else None,
                "skills_summary": {
                    "total_skills": len(serialized_skills),
                    "confirmed_proficiency": confirmed_count,
                    "unconfirmed_proficiency": len(serialized_skills) - confirmed_count,
                },
                "skills": serialized_skills,
                "updated_at": profile.updated_at.isoformat() if profile and profile.updated_at else None,
            }

    def update_profile(
        self,
        *,
        user_id: int | None = None,
        headline: str | None = None,
        education: str | None = None,
        experience_years: float | None = None,
        summary: str | None = None,
        add_projects: list[dict[str, Any]] | None = None,
        add_certifications: list[str] | None = None,
        add_preferred_roles: list[str] | None = None,
        preferred_locations: list[str] | None = None,
        remote_preference: str | None = None,
        min_salary: float | None = None,
        salary_currency: str | None = None,
    ) -> dict[str, Any]:
        """Update profile fields additively without wiping existing data."""
        with session_scope(self._session_factory) as session:
            user = _get_primary_user(session, user_id)
            profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
            if profile is None:
                profile = UserProfile(user_id=user.id)
                session.add(profile)
                session.flush()

            if headline is not None:
                profile.headline = headline.strip()
            if education is not None:
                profile.education = education.strip()
            if experience_years is not None:
                profile.experience_years = float(experience_years)
            if summary is not None:
                profile.summary = summary.strip()
            if add_projects:
                existing = list(profile.projects_json or [])
                existing_titles = {str(p.get("title", "")).lower() for p in existing}
                for proj in add_projects:
                    title_key = str(proj.get("title", "")).lower()
                    if title_key and title_key not in existing_titles:
                        existing.append(proj)
                        existing_titles.add(title_key)
                profile.projects_json = existing
            if add_certifications:
                existing_certs = list(profile.certifications_json or [])
                seen = {c.lower() for c in existing_certs}
                for cert in add_certifications:
                    clean = cert.strip()
                    if clean and clean.lower() not in seen:
                        existing_certs.append(clean)
                        seen.add(clean.lower())
                profile.certifications_json = existing_certs
            if add_preferred_roles:
                existing_roles = list(profile.preferred_roles_json or [])
                seen = {r.lower() for r in existing_roles}
                for role in add_preferred_roles:
                    clean = role.strip()
                    if clean and clean.lower() not in seen:
                        existing_roles.append(clean)
                        seen.add(clean.lower())
                profile.preferred_roles_json = existing_roles
            if preferred_locations is not None:
                profile.preferred_locations_json = [loc.strip() for loc in preferred_locations if loc.strip()]
            if remote_preference is not None:
                profile.remote_preference = remote_preference.strip().lower()
            if min_salary is not None:
                profile.min_salary = float(min_salary)
            if salary_currency is not None:
                profile.salary_currency = salary_currency.strip().upper()

        return self.get_profile(user_id=user_id)

    def upsert_skill(
        self,
        *,
        name: str,
        category: str = "other",
        is_ai_skill: bool | None = None,
        proficiency_level: str | None = None,
        experience_type: str | None = None,
        evidence_notes: str | None = None,
        evidence_url: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        """Add or update a user skill without duplicating existing canonical skills or aliases.

        Leaves `proficiency_level` and `experience_type` as None unless explicitly supplied.
        """
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Skill name cannot be empty.")

        norm_prof: str | None = None
        if proficiency_level is not None and proficiency_level.strip():
            norm_prof = proficiency_level.strip().lower()
            if norm_prof not in _VALID_PROFICIENCIES:
                raise ValueError(f"proficiency_level must be one of {sorted(_VALID_PROFICIENCIES)} or None.")

        norm_exp: str | None = None
        if experience_type is not None and experience_type.strip():
            norm_exp = experience_type.strip().lower()
            if norm_exp not in _VALID_EXPERIENCE_TYPES:
                raise ValueError(f"experience_type must be one of {sorted(_VALID_EXPERIENCE_TYPES)} or None.")

        with session_scope(self._session_factory) as session:
            user = _get_primary_user(session, user_id)
            skill = _find_skill_by_name_or_alias(session, clean_name)
            created_skill = False
            if skill is None:
                norm_key = normalize_skill_key(clean_name)
                inferred_ai = (
                    bool(is_ai_skill)
                    if is_ai_skill is not None
                    else category.startswith("ai_")
                )
                skill = Skill(
                    name=clean_name,
                    normalized_name=norm_key,
                    category=category,
                    domain_label=clean_name,
                    aliases_json=[clean_name.lower()],
                    is_ai_skill=inferred_ai,
                )
                session.add(skill)
                session.flush()
                created_skill = True

            user_skill = session.scalar(
                select(UserSkill).where(UserSkill.user_id == user.id, UserSkill.skill_id == skill.id)
            )
            action = "updated"
            if user_skill is None:
                user_skill = UserSkill(
                    user_id=user.id,
                    skill_id=skill.id,
                    proficiency_level=norm_prof,
                    experience_type=norm_exp,
                    evidence_notes=evidence_notes.strip() if evidence_notes else None,
                    evidence_url=evidence_url.strip() if evidence_url else None,
                    is_confirmed=norm_prof is not None,
                )
                session.add(user_skill)
                session.flush()
                action = "added"
            else:
                if norm_prof is not None:
                    user_skill.proficiency_level = norm_prof
                    user_skill.is_confirmed = True
                if norm_exp is not None:
                    user_skill.experience_type = norm_exp
                if evidence_notes is not None:
                    user_skill.evidence_notes = evidence_notes.strip()
                if evidence_url is not None:
                    user_skill.evidence_url = evidence_url.strip()

            session.flush()
            session.refresh(user_skill)
            user_skill_loaded = session.scalar(
                select(UserSkill)
                .options(joinedload(UserSkill.skill))
                .where(UserSkill.id == user_skill.id)
            )
            assert user_skill_loaded is not None
            return {
                "action": action,
                "created_canonical_skill": created_skill,
                "skill": _serialize_user_skill(user_skill_loaded),
            }
