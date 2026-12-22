"""CareerRadar FastMCP server entry point (stdio local & Streamable HTTP for Render)."""

from __future__ import annotations

import os

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from careerradar.config import get_settings
from careerradar.db.session import init_db
from careerradar.logging_config import configure_logging
from careerradar.mcp.tools.analytics_tools import register_analytics_tools
from careerradar.mcp.tools.crm_tools import register_crm_tools
from careerradar.mcp.tools.discovery_tools import register_discovery_tools
from careerradar.mcp.tools.profile_intel_tools import register_profile_intel_tools
from careerradar.mcp.tools.resume_tools import register_resume_tools
from careerradar.services.analytics import CareerAnalyticsService
from careerradar.services.crm import CRMService
from careerradar.services.discovery import DiscoveryService
from careerradar.services.market import MarketIntelligenceService
from careerradar.services.matching import MatchingService
from careerradar.services.profile import ProfileService
from careerradar.services.resume import ResumeService


def create_server() -> FastMCP:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db()

    mcp = FastMCP(
        name="CareerRadar",
        instructions=(
            "CareerRadar is a personal job discovery and career intelligence MCP server. "
            "Always preserve source URLs and retrieval dates, distinguish verified from unverified "
            "information, never fabricate proficiency levels or resume achievements, and never submit "
            "applications or contact recruiters without explicit human approval."
        ),
    )

    discovery_service = DiscoveryService(settings=settings)
    matching_service = MatchingService()
    register_discovery_tools(mcp, discovery_service)
    register_profile_intel_tools(
        mcp,
        ProfileService(),
        matching_service,
        MarketIntelligenceService(),
    )
    register_resume_tools(mcp, ResumeService(settings=settings, matching_service=matching_service))
    register_crm_tools(mcp, CRMService())
    register_analytics_tools(mcp, CareerAnalyticsService())

    @mcp.custom_route("/health", methods=["GET"])
    async def health_check(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "CareerRadar"})

    return mcp


mcp = create_server()


def main() -> None:
    transport = os.getenv("CAREERRADAR_TRANSPORT", "stdio").strip().lower()
    if transport in {"http", "streamable-http"}:
        host = os.getenv("HOST", "0.0.0.0")
        port = int(os.getenv("PORT", "8000"))
        path = os.getenv("CAREERRADAR_MCP_PATH", "/mcp")
        mcp.run(
            transport="http",
            host=host,
            port=port,
            path=path,
            stateless_http=True,
        )
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
