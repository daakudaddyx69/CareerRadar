"""Phase 3A FastMCP tool registrations for Resume Intelligence."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from careerradar.logging_config import redact_secrets
from careerradar.services.resume import ResumeService


def _safe_error(exc: Exception) -> dict[str, Any]:
    return {"error": redact_secrets(str(exc)), "ok": False}


def register_resume_tools(mcp: FastMCP, service: ResumeService) -> None:
    @mcp.tool()
    def upload_resume(
        original_filename: str,
        content_base64: str | None = None,
        local_file_path: str | None = None,
        title: str | None = None,
        description: str | None = None,
        resume_id: int | None = None,
        version_note: str | None = None,
        declared_mime: str | None = None,
    ) -> dict[str, Any]:
        """Upload a PDF or DOCX resume (or add a new immutable version when resume_id is given). Extracted skills do NOT auto-confirm your AI Skills Profile."""
        try:
            return service.upload_resume(
                original_filename=original_filename,
                content_base64=content_base64,
                local_file_path=local_file_path,
                title=title,
                description=description,
                resume_id=resume_id,
                version_note=version_note,
                declared_mime=declared_mime,
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def list_resumes(include_deleted: bool = False) -> dict[str, Any]:
        """List stored resumes with version counts and latest parsing status."""
        resumes = service.list_resumes(include_deleted=include_deleted)
        return {"count": len(resumes), "resumes": resumes}

    @mcp.tool()
    def get_resume_details(resume_id: int, include_text: bool = False) -> dict[str, Any]:
        """Retrieve metadata, all versions, and extracted structured fields for a resume."""
        try:
            return service.get_resume_details(resume_id, include_text=include_text)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def update_resume_metadata(
        resume_id: int,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Rename a resume or update its description without altering uploaded files."""
        try:
            return service.update_resume_metadata(resume_id, title=title, description=description)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def correct_resume_extraction(
        resume_version_id: int,
        corrections: dict[str, Any],
    ) -> dict[str, Any]:
        """Save manual user corrections for uncertain extracted fields without overwriting original parsed text."""
        try:
            return service.correct_version_extraction(resume_version_id, corrections)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def compare_resume_versions(version_a_id: int, version_b_id: int) -> dict[str, Any]:
        """Compare two resume versions showing added/removed skills, sections, and unified text diff."""
        try:
            return service.compare_versions(version_a_id, version_b_id)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def analyze_resume(resume_version_id: int) -> dict[str, Any]:
        """Run fresher-safe general completeness, skill-evidence, ATS-oriented readability, and content quality analysis."""
        try:
            return service.analyze_resume(resume_version_id)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def analyze_resume_for_job(resume_version_id: int, job_id: int) -> dict[str, Any]:
        """Analyze resume content fit against a saved job. Keeps resume_content_fit_score separate from candidate verified_match_score."""
        try:
            return service.analyze_resume_for_job(resume_version_id, job_id)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def delete_resume(resume_id: int) -> dict[str, Any]:
        """Soft-delete a resume while preserving historical application and analytics references."""
        try:
            return service.delete_resume(resume_id)
        except Exception as exc:
            return _safe_error(exc)
