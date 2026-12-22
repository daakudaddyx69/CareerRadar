"""FastMCP tool registrations for AI Skills Profile, Job Matching, and Market Intelligence."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from careerradar.services.market import MarketIntelligenceService, ResearchMode
from careerradar.services.matching import MatchingService
from careerradar.services.profile import ProfileService


def register_profile_intel_tools(
    mcp: FastMCP,
    profile_service: ProfileService,
    matching_service: MatchingService,
    market_service: MarketIntelligenceService,
) -> None:
    @mcp.tool()
    def get_user_profile() -> dict[str, Any]:
        """Get the current CareerRadar user profile, target roles, and all tracked skills (showing confirmed vs unset proficiency)."""
        return profile_service.get_profile()

    @mcp.tool()
    def update_user_profile(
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
        """Update CareerRadar user profile fields additively without deleting existing data."""
        return profile_service.update_profile(
            headline=headline,
            education=education,
            experience_years=experience_years,
            summary=summary,
            add_projects=add_projects,
            add_certifications=add_certifications,
            add_preferred_roles=add_preferred_roles,
            preferred_locations=preferred_locations,
            remote_preference=remote_preference,
            min_salary=min_salary,
            salary_currency=salary_currency,
        )

    @mcp.tool()
    def upsert_user_skill(
        name: str,
        category: str = "other",
        proficiency_level: str | None = None,
        experience_type: str | None = None,
        evidence_notes: str | None = None,
        evidence_url: str | None = None,
    ) -> dict[str, Any]:
        """Add or update a user skill with duplicate prevention. Leave proficiency_level unset unless explicitly confirmed."""
        return profile_service.upsert_skill(
            name=name,
            category=category,
            proficiency_level=proficiency_level,
            experience_type=experience_type,
            evidence_notes=evidence_notes,
            evidence_url=evidence_url,
        )

    @mcp.tool()
    def evaluate_job_match(job_id: int) -> dict[str, Any]:
        """Evaluate a saved job against the user's confirmed skills (keeps unconfirmed skills separate to prevent misleading scores)."""
        return matching_service.evaluate_job(job_id)

    @mcp.tool()
    def match_saved_jobs(
        limit: int = 25,
        priority_filter: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate and prioritize saved active jobs into high_priority, medium_priority, low_priority, or needs_review."""
        return matching_service.match_all_saved_jobs(limit=limit, priority_filter=priority_filter)

    @mcp.tool()
    def analyze_market_skills(
        mode: ResearchMode = "independent",
        persist_snapshot: bool = True,
    ) -> dict[str, Any]:
        """Analyze skill & emerging-role demand from stored jobs. `independent` mode tracks GenAI, Agentic AI, AI Orchestration, MCP ecosystem, AI Automation, and broader market roles unrestricted by user profile."""
        return market_service.analyze_skill_demand(mode=mode, persist_snapshot=persist_snapshot)
