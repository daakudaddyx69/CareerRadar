"""Phase 3B FastMCP tool registrations for Application CRM."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from careerradar.logging_config import redact_secrets
from careerradar.services.crm import CRMService


def _safe_error(exc: Exception) -> dict[str, Any]:
    return {"error": redact_secrets(str(exc)), "ok": False}


def register_crm_tools(mcp: FastMCP, service: CRMService) -> None:
    @mcp.tool()
    def create_application(
        job_id: int | None = None,
        company_name: str | None = None,
        job_title: str | None = None,
        location: str | None = None,
        job_type: str | None = None,
        application_url: str | None = None,
        company_website: str | None = None,
        resume_version_id: int | None = None,
        status: str = "interested",
        applied_at: str | None = None,
        recruiter_name: str | None = None,
        recruiter_email: str | None = None,
        contact_notes: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Create a job application from a saved CareerRadar job_id or manually. Prevents duplicate (user, job_id) applications."""
        try:
            return service.create_application(
                job_id=job_id,
                company_name=company_name,
                job_title=job_title,
                location=location,
                job_type=job_type,
                application_url=application_url,
                company_website=company_website,
                resume_version_id=resume_version_id,
                status=status,
                applied_at=applied_at,
                recruiter_name=recruiter_name,
                recruiter_email=recruiter_email,
                contact_notes=contact_notes,
                notes=notes,
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def list_applications(
        status: str | None = None,
        company: str | None = None,
        job_title: str | None = None,
        location: str | None = None,
        job_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        sort_by: str = "updated_at",
        limit: int = 50,
    ) -> dict[str, Any]:
        """Filter and sort saved job applications."""
        try:
            apps = service.list_applications(
                status=status,
                company=company,
                job_title=job_title,
                location=location,
                job_type=job_type,
                date_from=date_from,
                date_to=date_to,
                sort_by=sort_by,
                limit=limit,
            )
            return {"count": len(apps), "applications": apps}
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def get_application_details(application_id: int) -> dict[str, Any]:
        """Retrieve full application details including status history, timeline events, interviews, and follow-ups."""
        try:
            return service.get_application_details(application_id)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def update_application_status(
        application_id: int,
        new_status: str,
        reason: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Update an application status while preserving immutable status history and timeline events."""
        try:
            return service.update_status(application_id, new_status, reason=reason, force=force)
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def add_application_event(
        application_id: int,
        event_type: str,
        description: str | None = None,
        notes: str | None = None,
        event_at: str | None = None,
    ) -> dict[str, Any]:
        """Append a chronological event to an application's timeline."""
        try:
            return service.add_event(
                application_id, event_type, description=description, notes=notes, event_at=event_at
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def manage_interview(
        application_id: int,
        interview_id: int | None = None,
        round_number: int | None = None,
        interview_type: str = "general",
        scheduled_at: str | None = None,
        location_or_link: str | None = None,
        interviewer_info: str | None = None,
        prep_notes: str | None = None,
        questions_asked: str | None = None,
        outcome: str = "pending",
        follow_up_notes: str | None = None,
    ) -> dict[str, Any]:
        """Add or update an interview round (supports multiple rounds per application)."""
        try:
            return service.add_or_update_interview(
                application_id,
                interview_id=interview_id,
                round_number=round_number,
                interview_type=interview_type,
                scheduled_at=scheduled_at,
                location_or_link=location_or_link,
                interviewer_info=interviewer_info,
                prep_notes=prep_notes,
                questions_asked=questions_asked,
                outcome=outcome,
                follow_up_notes=follow_up_notes,
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def manage_follow_up(
        application_id: int,
        follow_up_id: int | None = None,
        follow_up_date: str | None = None,
        follow_up_type: str = "email",
        company_contact: str | None = None,
        notes: str | None = None,
        next_follow_up_date: str | None = None,
        is_completed: bool | None = None,
    ) -> dict[str, Any]:
        """Create or update a follow-up entry (automated reminders activate in Phase 4)."""
        try:
            return service.add_or_update_follow_up(
                application_id,
                follow_up_id=follow_up_id,
                follow_up_date=follow_up_date,
                follow_up_type=follow_up_type,
                company_contact=company_contact,
                notes=notes,
                next_follow_up_date=next_follow_up_date,
                is_completed=is_completed,
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def get_application_dashboard() -> dict[str, Any]:
        """Get CRM summary metrics (pending/no_response never counted as rejections)."""
        return service.get_dashboard()
