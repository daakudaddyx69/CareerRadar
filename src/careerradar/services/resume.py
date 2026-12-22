"""Phase 3A Resume Intelligence Service.

Features:
- Immutable versioned upload (base64 bytes or safe local path input).
- Structured extraction + user corrections (never auto-confirms AI Skills Profile).
- Soft delete (preserves linked applications/history).
- Version diffing / comparison.
- Fresher-safe general analysis (completeness, skill evidence, ATS-oriented structure, content quality).
- Job-specific resume analysis strictly separating `content_fit_score` from `JobMatch.verified_match_score`.
"""

from __future__ import annotations

import base64
import difflib
import re
from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.config import Settings, get_settings
from careerradar.db.base import utc_now
from careerradar.db.models import Job, JobMatch, Resume, ResumeAnalysis, ResumeVersion, User, UserProfile
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.document_parser import process_and_store_resume, sanitize_display_filename
from careerradar.services.matching import MatchingService
from careerradar.services.skills_taxonomy import extract_skills_from_text

_ATS_LIMITATION_NOTE = (
    "ATS-oriented score is a heuristic structure/keyword readability check only; "
    "it does NOT reproduce any vendor's proprietary ATS or guarantee shortlisting."
)
_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?%|\b\d+\+|\$\d+|₹\d+|\b\d+\s*(?:x|ms|s|sec|min|hr|hrs|hours|users|clients|records|rows|pages|projects)\b", re.IGNORECASE)
_VAGUE_START_RE = re.compile(r"^\s*(?:[-•*]\s*)?(worked on|helped with|responsible for|did|made|handled|assisted with)\b", re.IGNORECASE)
_REQ_SECTION_RE = re.compile(r"(?:requirements|required|must[\s\-]have|qualifications|what you bring)(.*?)(?:preferred|nice[\s\-]to[\s\-]have|bonus|plus|good to have|benefits|about us|$)", re.IGNORECASE | re.DOTALL)
_PREF_SECTION_RE = re.compile(r"(?:preferred|nice[\s\-]to[\s\-]have|bonus|good to have|plus)(.*?)(?:benefits|about us|how to apply|$)", re.IGNORECASE | re.DOTALL)


def _get_user(session: Session, user_id: int | None = None) -> User:
    user = (
        session.get(User, user_id)
        if user_id is not None
        else session.scalar(select(User).order_by(User.id.asc()).limit(1))
    )
    if user is None:
        raise ValueError("No CareerRadar user found.")
    return user


def _merge_extracted(base_data: dict[str, Any], corrections: dict[str, Any]) -> dict[str, Any]:
    merged = {**base_data}
    for key, val in corrections.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **val}
        else:
            merged[key] = val
    return merged


def _split_job_required_preferred(title: str, description: str, extra_tags: list[str] | None) -> tuple[list[str], list[str]]:
    """Heuristically split job skills into required vs preferred (title skills treated as required)."""
    all_skills = [s["name"] for s in extract_skills_from_text(f"{title} {description}", extra_tags=extra_tags)]
    title_skills = {s["name"] for s in extract_skills_from_text(title)}

    pref_match = _PREF_SECTION_RE.search(description or "")
    req_match = _REQ_SECTION_RE.search(description or "")
    if not pref_match:
        return all_skills, []

    pref_detected = {s["name"] for s in extract_skills_from_text(pref_match.group(1))}
    req_detected = {s["name"] for s in extract_skills_from_text(req_match.group(1))} if req_match else set()

    required: list[str] = []
    preferred: list[str] = []
    for name in all_skills:
        if name in pref_detected and name not in title_skills and name not in req_detected:
            preferred.append(name)
        else:
            required.append(name)
    return required, preferred


def _bullet_lines(data: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for key in ("experience", "internships", "projects", "achievements"):
        for line in data.get(key) or []:
            if isinstance(line, str) and len(line.strip()) >= 12:
                lines.append(line.strip())
    return lines


def _evidence_split(skills: list[str], data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Check which skills actually appear inside project/experience/internship text vs bare skills list."""
    evidence_blob = " ".join(_bullet_lines(data)).lower()
    if not evidence_blob:
        return [], list(skills)
    evidence_skills = {s["name"].lower() for s in extract_skills_from_text(evidence_blob)}
    backed = [s for s in skills if s.lower() in evidence_skills]
    unsubstantiated = [s for s in skills if s.lower() not in evidence_skills]
    return backed, unsubstantiated


def _serialize_version(v: ResumeVersion, include_text: bool = False) -> dict[str, Any]:
    effective = _merge_extracted(v.extracted_data_json or {}, v.user_corrected_data_json or {})
    out: dict[str, Any] = {
        "resume_version_id": v.id,
        "resume_id": v.resume_id,
        "version_number": v.version_number,
        "original_filename": v.original_filename,
        "file_format": v.file_format,
        "mime_type": v.mime_type,
        "file_size_bytes": v.file_size_bytes,
        "sha256_hash": v.sha256_hash,
        "parsing_status": v.parsing_status,
        "parsing_warnings": v.parsing_warnings_json or [],
        "version_note": v.version_note,
        "extracted_data": effective,
        "has_user_corrections": bool(v.user_corrected_data_json),
        "created_at": v.created_at.isoformat() if v.created_at else None,
    }
    if include_text:
        out["extracted_text"] = v.extracted_text
    return out


class ResumeService:
    def __init__(
        self,
        settings: Settings | None = None,
        session_factory: sessionmaker[Session] | None = None,
        matching_service: MatchingService | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._session_factory = session_factory or get_session_factory()
        self._matching_service = matching_service or MatchingService(self._session_factory)

    def upload_resume(
        self,
        *,
        original_filename: str,
        file_bytes: bytes | None = None,
        content_base64: str | None = None,
        local_file_path: str | None = None,
        title: str | None = None,
        description: str | None = None,
        resume_id: int | None = None,
        version_note: str | None = None,
        declared_mime: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        """Upload a new resume (or new immutable version if `resume_id` is supplied)."""
        if file_bytes is not None:
            raw = file_bytes
        elif content_base64 is not None:
            try:
                raw = base64.b64decode(content_base64, validate=True)
            except Exception as exc:
                raise ValueError("Invalid base64 resume content.") from exc
        elif local_file_path is not None:
            candidate = Path(local_file_path)
            if not candidate.exists() or not candidate.is_file():
                raise ValueError("Specified resume file does not exist or is not a regular file.")
            raw = candidate.read_bytes()
            if not original_filename:
                original_filename = candidate.name
        else:
            raise ValueError("Provide one of: file_bytes, content_base64, or local_file_path.")

        display_name = sanitize_display_filename(original_filename)
        stored_filename, parsed = process_and_store_resume(
            data=raw,
            original_filename=display_name,
            resumes_dir=self._settings.resumes_dir,
            max_bytes=self._settings.max_resume_bytes,
            declared_mime=declared_mime,
        )

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            if resume_id is not None:
                resume = session.scalar(
                    select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id, Resume.is_deleted.is_(False))
                )
                if resume is None:
                    raise ValueError(f"Active resume_id={resume_id} not found for user.")
                existing_max = session.scalar(
                    select(ResumeVersion.version_number)
                    .where(ResumeVersion.resume_id == resume.id)
                    .order_by(desc(ResumeVersion.version_number))
                    .limit(1)
                )
                next_ver = (existing_max or 0) + 1
            else:
                resume = Resume(
                    user_id=user.id,
                    title=(title or Path(display_name).stem or "Resume").strip(),
                    description=description.strip() if description else None,
                )
                session.add(resume)
                session.flush()
                next_ver = 1

            version = ResumeVersion(
                resume_id=resume.id,
                user_id=user.id,
                version_number=next_ver,
                original_filename=display_name,
                stored_filename=stored_filename,
                file_format=parsed.file_format,
                mime_type=parsed.mime_type,
                file_size_bytes=parsed.file_size_bytes,
                sha256_hash=parsed.sha256_hash,
                parsing_status=parsed.parsing_status,
                parsing_warnings_json=parsed.warnings,
                extracted_text=parsed.extracted_text,
                extracted_data_json=parsed.extracted_data,
                user_corrected_data_json={},
                version_note=version_note.strip() if version_note else None,
            )
            session.add(version)
            resume.updated_at = utc_now()
            session.flush()

            return {
                "resume_id": resume.id,
                "title": resume.title,
                "is_new_resume": resume_id is None,
                "version": _serialize_version(version),
                "profile_note": (
                    "Extracted skills are NOT automatically added or confirmed in your AI Skills Profile. "
                    "Review and confirm your real proficiency via upsert_user_skill."
                ),
            }

    def list_resumes(self, include_deleted: bool = False, user_id: int | None = None) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            stmt = select(Resume).options(joinedload(Resume.versions)).where(Resume.user_id == user.id)
            if not include_deleted:
                stmt = stmt.where(Resume.is_deleted.is_(False))
            resumes = session.scalars(stmt.order_by(desc(Resume.updated_at))).unique().all()
            out: list[dict[str, Any]] = []
            for r in resumes:
                latest = r.versions[-1] if r.versions else None
                out.append(
                    {
                        "resume_id": r.id,
                        "title": r.title,
                        "description": r.description,
                        "is_deleted": r.is_deleted,
                        "version_count": len(r.versions),
                        "latest_version_id": latest.id if latest else None,
                        "latest_version_number": latest.version_number if latest else None,
                        "latest_parsing_status": latest.parsing_status if latest else None,
                        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                    }
                )
            return out

    def get_resume_details(
        self, resume_id: int, include_text: bool = False, user_id: int | None = None
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            resume = session.scalar(
                select(Resume)
                .options(joinedload(Resume.versions))
                .where(Resume.id == resume_id, Resume.user_id == user.id)
            )
            if resume is None:
                raise ValueError(f"Resume id={resume_id} not found.")
            return {
                "resume_id": resume.id,
                "title": resume.title,
                "description": resume.description,
                "is_deleted": resume.is_deleted,
                "created_at": resume.created_at.isoformat() if resume.created_at else None,
                "updated_at": resume.updated_at.isoformat() if resume.updated_at else None,
                "versions": [_serialize_version(v, include_text=include_text) for v in resume.versions],
            }

    def update_resume_metadata(
        self,
        resume_id: int,
        *,
        title: str | None = None,
        description: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            resume = session.scalar(
                select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id, Resume.is_deleted.is_(False))
            )
            if resume is None:
                raise ValueError(f"Active resume id={resume_id} not found.")
            if title is not None:
                clean = title.strip()
                if not clean:
                    raise ValueError("Resume title cannot be empty.")
                resume.title = clean
            if description is not None:
                resume.description = description.strip()
            resume.updated_at = utc_now()
            return {"resume_id": resume.id, "title": resume.title, "description": resume.description}

    def correct_version_extraction(
        self, resume_version_id: int, corrections: dict[str, Any], user_id: int | None = None
    ) -> dict[str, Any]:
        """Store manual user corrections separately without overwriting raw extracted text/data."""
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            version = session.scalar(
                select(ResumeVersion).where(ResumeVersion.id == resume_version_id, ResumeVersion.user_id == user.id)
            )
            if version is None:
                raise ValueError(f"Resume version id={resume_version_id} not found.")
            version.user_corrected_data_json = _merge_extracted(version.user_corrected_data_json or {}, corrections)
            session.flush()
            return _serialize_version(version)

    def delete_resume(self, resume_id: int, user_id: int | None = None) -> dict[str, Any]:
        """Soft-delete a resume so historical application references remain intact."""
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            resume = session.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id))
            if resume is None:
                raise ValueError(f"Resume id={resume_id} not found.")
            resume.is_deleted = True
            resume.deleted_at = utc_now()
            return {"resume_id": resume.id, "is_deleted": True, "note": "Soft-deleted; historical references preserved."}

    def compare_versions(
        self, version_a_id: int, version_b_id: int, user_id: int | None = None
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            va = session.scalar(select(ResumeVersion).where(ResumeVersion.id == version_a_id, ResumeVersion.user_id == user.id))
            vb = session.scalar(select(ResumeVersion).where(ResumeVersion.id == version_b_id, ResumeVersion.user_id == user.id))
            if not va or not vb:
                raise ValueError("One or both resume version IDs were not found.")

            data_a = _merge_extracted(va.extracted_data_json or {}, va.user_corrected_data_json or {})
            data_b = _merge_extracted(vb.extracted_data_json or {}, vb.user_corrected_data_json or {})
            skills_a = set((data_a.get("skills") or {}).get("all_detected") or [])
            skills_b = set((data_b.get("skills") or {}).get("all_detected") or [])
            sec_a = set(data_a.get("sections_detected") or [])
            sec_b = set(data_b.get("sections_detected") or [])

            diff_lines = list(
                difflib.unified_diff(
                    va.extracted_text.splitlines(),
                    vb.extracted_text.splitlines(),
                    fromfile=f"v{va.version_number}",
                    tofile=f"v{vb.version_number}",
                    lineterm="",
                )
            )
            return {
                "version_a": {"id": va.id, "resume_id": va.resume_id, "version_number": va.version_number},
                "version_b": {"id": vb.id, "resume_id": vb.resume_id, "version_number": vb.version_number},
                "skills_added": sorted(skills_b - skills_a),
                "skills_removed": sorted(skills_a - skills_b),
                "sections_added": sorted(sec_b - sec_a),
                "sections_removed": sorted(sec_a - sec_b),
                "diff_line_count": len(diff_lines),
                "unified_diff_preview": diff_lines[:120],
            }

    def analyze_resume(self, resume_version_id: int, user_id: int | None = None) -> dict[str, Any]:
        """Run fresher-safe general quality, completeness, skill evidence, and ATS-oriented analysis."""
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            version = session.scalar(
                select(ResumeVersion).where(ResumeVersion.id == resume_version_id, ResumeVersion.user_id == user.id)
            )
            if version is None:
                raise ValueError(f"Resume version id={resume_version_id} not found.")

            profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
            data = _merge_extracted(version.extracted_data_json or {}, version.user_corrected_data_json or {})
            text = version.extracted_text or ""

            is_fresher = (profile is None) or (profile.experience_years is None) or (profile.experience_years < 1.0)
            contact = data.get("contact") or {}
            detected_skills = list((data.get("skills") or {}).get("all_detected") or [])
            backed, unsubstantiated = _evidence_split(detected_skills, data)
            sections = set(data.get("sections_detected") or [])

            # Completeness (fresher-safe: does NOT penalize missing work experience).
            checks = {
                "contact_email": bool(contact.get("email")),
                "contact_phone": bool(contact.get("phone")),
                "summary": bool(data.get("summary")),
                "education": bool((data.get("education") or {}).get("raw_lines")),
                "skills": bool(detected_skills),
                "projects_or_experience": bool(data.get("projects") or data.get("internships") or data.get("experience")),
            }
            if not is_fresher:
                checks["experience"] = bool(data.get("experience"))
            completeness = round((sum(checks.values()) / len(checks)) * 100, 1)

            # ATS-oriented readability/structure heuristic (explicitly non-authoritative).
            ats_checks = {
                "parseable_text": version.parsing_status == "parsed" and len(text) >= 150,
                "standard_sections_count": len(sections) >= 3,
                "skills_section_present": "skills" in sections,
                "education_section_present": "education" in sections,
                "reasonable_length": 150 <= len(text.split()) <= 1500,
            }
            ats_score = round((sum(ats_checks.values()) / len(ats_checks)) * 100, 1)

            # Content quality suggestions (never invent metrics/achievements).
            bullets = _bullet_lines(data)
            vague_bullets = [b for b in bullets if _VAGUE_START_RE.search(b)]
            no_metric_bullets = [b for b in bullets if not _METRIC_RE.search(b)]

            suggestions: list[dict[str, Any]] = []
            if not checks["summary"]:
                suggestions.append({
                    "area": "summary",
                    "priority": "medium",
                    "recommendation": "Add a concise 2-3 line professional summary tailored to your target role.",
                    "requires_user_approval": True,
                })
            if unsubstantiated:
                suggestions.append({
                    "area": "skills_evidence",
                    "priority": "high",
                    "recommendation": (
                        f"These skills are listed without project/experience evidence in your bullets: "
                        f"{', '.join(unsubstantiated[:8])}. Add a genuine project or note where you used them."
                    ),
                    "requires_user_approval": True,
                })
            if vague_bullets:
                suggestions.append({
                    "area": "content_clarity",
                    "priority": "medium",
                    "recommendation": (
                        f"Found {len(vague_bullets)} bullet(s) starting with weak phrases (e.g., 'worked on', 'helped with'). "
                        "Rewrite using strong action verbs describing your actual contribution."
                    ),
                    "requires_user_approval": True,
                })
            if bullets and len(no_metric_bullets) > len(bullets) * 0.7:
                suggestions.append({
                    "area": "measurable_outcomes",
                    "priority": "low",
                    "recommendation": (
                        "Most bullet points lack measurable outcomes. Where genuine data exists, add real numbers "
                        "(e.g., records processed, latency reduced, dashboards built)—never fabricate metrics."
                    ),
                    "requires_user_approval": True,
                })
            if version.parsing_status != "parsed":
                suggestions.append({
                    "area": "parsing_quality",
                    "priority": "high",
                    "recommendation": "Document parsing had warnings or extracted little text. Consider a clean single-column DOCX or text-based PDF.",
                    "requires_user_approval": True,
                })

            report_details = {
                "is_fresher_mode": is_fresher,
                "completeness_checks": checks,
                "ats_checks": ats_checks,
                "bullet_count": len(bullets),
                "vague_bullet_count": len(vague_bullets),
                "bullets_without_metrics_count": len(no_metric_bullets),
                "uncertain_fields": data.get("uncertain_fields") or [],
            }

            analysis = ResumeAnalysis(
                resume_version_id=version.id,
                user_id=user.id,
                job_id=None,
                analysis_type="general",
                completeness_score=completeness,
                ats_readability_score=ats_score,
                content_fit_score=None,
                matched_skills_json=detected_skills,
                missing_required_skills_json=[],
                missing_preferred_skills_json=[],
                evidence_backed_skills_json=backed,
                unsubstantiated_skills_json=unsubstantiated,
                relevant_projects_json=(data.get("projects") or [])[:10],
                suggestions_json=suggestions,
                report_details_json=report_details,
                limitations_note=_ATS_LIMITATION_NOTE,
            )
            session.add(analysis)
            session.flush()

            return {
                "analysis_id": analysis.id,
                "resume_version_id": version.id,
                "analysis_type": "general",
                "completeness_score": completeness,
                "ats_readability_score": ats_score,
                "detected_skills": detected_skills,
                "evidence_backed_skills": backed,
                "unsubstantiated_skills": unsubstantiated,
                "suggestions": suggestions,
                "details": report_details,
                "limitations_note": _ATS_LIMITATION_NOTE,
                "analyzed_at": analysis.analyzed_at.isoformat(),
            }

    def analyze_resume_for_job(
        self, resume_version_id: int, job_id: int, user_id: int | None = None
    ) -> dict[str, Any]:
        """Compare a resume version against a saved CareerRadar job.

        Keeps `resume_content_fit_score` strictly separate from `candidate_match_score`
        (which only counts user-confirmed AI Skills Profile proficiency).
        """
        # Evaluate candidate-to-job match first using existing MatchingService (no duplication).
        candidate_match = self._matching_service.evaluate_job(job_id, user_id=user_id)

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            version = session.scalar(
                select(ResumeVersion).where(ResumeVersion.id == resume_version_id, ResumeVersion.user_id == user.id)
            )
            if version is None:
                raise ValueError(f"Resume version id={resume_version_id} not found.")
            job = session.get(Job, job_id)
            if job is None:
                raise ValueError(f"Job id={job_id} not found.")

            data = _merge_extracted(version.extracted_data_json or {}, version.user_corrected_data_json or {})
            resume_skills = list((data.get("skills") or {}).get("all_detected") or [])
            resume_skills_lower = {s.lower() for s in resume_skills}

            req_skills, pref_skills = _split_job_required_preferred(
                job.title, job.description_raw, list(job.required_skills_json or [])
            )
            matched_req = [s for s in req_skills if s.lower() in resume_skills_lower]
            missing_req = [s for s in req_skills if s.lower() not in resume_skills_lower]
            matched_pref = [s for s in pref_skills if s.lower() in resume_skills_lower]
            missing_pref = [s for s in pref_skills if s.lower() not in resume_skills_lower]
            backed, unsubstantiated = _evidence_split(matched_req + matched_pref, data)

            # Weighted resume-content fit: required skills 75%, preferred skills 25% (or 100% if no preferred).
            content_fit: float | None
            if not req_skills and not pref_skills:
                content_fit = None
            elif not pref_skills:
                content_fit = round((len(matched_req) / len(req_skills)) * 100, 1)
            elif not req_skills:
                content_fit = round((len(matched_pref) / len(pref_skills)) * 100, 1)
            else:
                req_ratio = len(matched_req) / len(req_skills)
                pref_ratio = len(matched_pref) / len(pref_skills)
                content_fit = round((req_ratio * 0.75 + pref_ratio * 0.25) * 100, 1)

            relevant_projects = [
                p for p in (data.get("projects") or [])
                if any(s.lower() in p.lower() for s in (req_skills + pref_skills))
            ][:10]

            suggestions: list[dict[str, Any]] = []
            if missing_req:
                suggestions.append({
                    "area": "missing_required_keywords",
                    "priority": "high",
                    "recommendation": (
                        f"Your resume does not mention these job-required skills: {', '.join(missing_req)}. "
                        "Add them ONLY if you genuinely have experience or coursework in them."
                    ),
                    "requires_user_approval": True,
                })
            if missing_pref:
                suggestions.append({
                    "area": "missing_preferred_keywords",
                    "priority": "medium",
                    "recommendation": (
                        f"Optional preferred skills not mentioned: {', '.join(missing_pref)}."
                    ),
                    "requires_user_approval": True,
                })
            if unsubstantiated:
                suggestions.append({
                    "area": "project_evidence",
                    "priority": "medium",
                    "recommendation": (
                        f"Matched skills lacking project/experience proof in bullets: {', '.join(unsubstantiated)}. "
                        "Consider highlighting a real project using them."
                    ),
                    "requires_user_approval": True,
                })

            details = {
                "job_title": job.title,
                "required_skills": req_skills,
                "preferred_skills": pref_skills,
                "matched_required_skills": matched_req,
                "matched_preferred_skills": matched_pref,
                "candidate_to_job_match": {
                    "verified_match_score": candidate_match["verified_match_score"],
                    "potential_match_score": candidate_match["potential_match_score"],
                    "confidence_status": candidate_match["confidence_status"],
                    "priority_level": candidate_match["priority_level"],
                    "note": "Distinct from resume_content_fit_score; reflects confirmed AI Skills Profile proficiency only.",
                },
                "scoring_formula": "75% required skill keyword coverage + 25% preferred skill coverage (or 100% of whichever group exists).",
            }

            analysis = ResumeAnalysis(
                resume_version_id=version.id,
                user_id=user.id,
                job_id=job.id,
                analysis_type="job_specific",
                completeness_score=None,
                ats_readability_score=None,
                content_fit_score=content_fit,
                matched_skills_json=matched_req + matched_pref,
                missing_required_skills_json=missing_req,
                missing_preferred_skills_json=missing_pref,
                evidence_backed_skills_json=backed,
                unsubstantiated_skills_json=unsubstantiated,
                relevant_projects_json=relevant_projects,
                suggestions_json=suggestions,
                report_details_json=details,
                limitations_note=(
                    "Resume-to-job content fit measures keyword/evidence presence in document text ONLY; "
                    "it does NOT confirm candidate proficiency or predict hiring outcomes."
                ),
            )
            session.add(analysis)
            session.flush()

            return {
                "analysis_id": analysis.id,
                "resume_version_id": version.id,
                "job_id": job.id,
                "job_title": job.title,
                "analysis_type": "job_specific",
                "resume_content_fit_score": content_fit,
                "candidate_to_job_match": details["candidate_to_job_match"],
                "matched_required_skills": matched_req,
                "matched_preferred_skills": matched_pref,
                "missing_required_skills": missing_req,
                "missing_preferred_skills": missing_pref,
                "evidence_backed_skills": backed,
                "unsubstantiated_skills": unsubstantiated,
                "relevant_projects": relevant_projects,
                "suggestions": suggestions,
                "limitations_note": analysis.limitations_note,
                "analyzed_at": analysis.analyzed_at.isoformat(),
            }
