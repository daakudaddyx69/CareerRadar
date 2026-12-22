"""Phase 1 FastMCP tool registrations for unified job discovery."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from careerradar.schemas.job import JobSearchQuery, OpportunityType, SearchMode
from careerradar.services.contact_parser import extract_public_contacts as parse_contacts
from careerradar.services.discovery import DiscoveryService


def register_discovery_tools(mcp: FastMCP, service: DiscoveryService) -> None:
    @mcp.tool()
    async def search_jobs(
        query: str,
        location: str | None = None,
        country: str = "in",
        remote_only: bool = False,
        opportunity_type: OpportunityType | None = None,
        sources: list[str] | None = None,
        mode: SearchMode = "personalized",
        limit_per_source: int = 20,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Search legitimate job sources through one unified interface, deduplicate across platforms, and store results in CareerRadar DB."""
        req = JobSearchQuery(
            query=query,
            location=location,
            country=country,
            remote_only=remote_only,
            opportunity_type=opportunity_type,
            sources=sources,
            mode=mode,
            limit_per_source=limit_per_source,
            force_refresh=force_refresh,
        )
        return await service.search_and_store(req)

    @mcp.tool()
    def get_job_details(job_id: int) -> dict[str, Any]:
        """Retrieve full stored details, description, public contacts, and all source URLs for a canonical CareerRadar job_id."""
        job = service.get_job_details(job_id)
        if not job:
            return {"found": False, "message": f"No job found with job_id={job_id}."}
        return {"found": True, "job": job}

    @mcp.tool()
    def filter_saved_jobs(
        keyword: str | None = None,
        location: str | None = None,
        opportunity_type: OpportunityType | None = None,
        remote_only: bool = False,
        only_active: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Filter previously discovered jobs stored in the local CareerRadar database."""
        jobs = service.filter_saved_jobs(
            keyword=keyword,
            location=location,
            opportunity_type=opportunity_type,
            remote_only=remote_only,
            only_active=only_active,
            limit=limit,
        )
        return {"count": len(jobs), "jobs": jobs}

    @mcp.tool()
    def list_job_sources() -> dict[str, Any]:
        """List all registered CareerRadar connectors, access types, configuration status, and last fetch timestamps."""
        return {"sources": service.list_sources()}

    @mcp.tool()
    def extract_public_contacts(text: str) -> dict[str, Any]:
        """Extract publicly disclosed email addresses, phone numbers, and URLs from raw job description text (unverified)."""
        return parse_contacts(text).model_dump()
