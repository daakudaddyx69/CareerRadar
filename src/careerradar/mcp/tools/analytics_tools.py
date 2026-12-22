"""Phase 3C FastMCP tool registrations for Career Analytics."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from careerradar.logging_config import redact_secrets
from careerradar.services.analytics import CareerAnalyticsService


def _safe_error(exc: Exception) -> dict[str, Any]:
    return {"error": redact_secrets(str(exc)), "ok": False}


def register_analytics_tools(mcp: FastMCP, service: CareerAnalyticsService) -> None:
    @mcp.tool()
    def get_application_analytics(
        date_from: str | None = None,
        date_to: str | None = None,
        job_type: str | None = None,
        location: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Compute application conversion rates and response times using mature denominators (pending/no_response excluded from rejections)."""
        try:
            return service.get_application_analytics(
                date_from=date_from,
                date_to=date_to,
                job_type=job_type,
                location=location,
                status=status,
            )
        except Exception as exc:
            return _safe_error(exc)

    @mcp.tool()
    def get_resume_analytics() -> dict[str, Any]:
        """Analyze resume version usage, job content-fit averages, and observed outcome correlations (with sample sizes)."""
        return service.get_resume_analytics()

    @mcp.tool()
    def get_skill_gap_analysis() -> dict[str, Any]:
        """Compare confirmed profile skills, unconfirmed skills, resume-mentioned skills, and job-market demand."""
        return service.get_skill_gap_analysis()

    @mcp.tool()
    def get_role_readiness(target_role: str | None = None) -> dict[str, Any]:
        """Report measured skill coverage for target roles against locally saved jobs (NOT a probability of getting hired)."""
        return service.get_role_readiness(target_role=target_role)

    @mcp.tool()
    def get_market_career_progress() -> dict[str, Any]:
        """Summarize geography, remote/onsite, opportunity-type breakdowns, and stored independent market skill demand."""
        return service.get_market_career_progress()

    @mcp.tool()
    def get_career_recommendations() -> dict[str, Any]:
        """Generate evidence-backed next career actions citing actual CareerRadar database records."""
        return service.get_recommendations()
