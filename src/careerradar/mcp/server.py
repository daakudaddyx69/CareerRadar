"""CareerRadar FastMCP stdio server entry point."""

from __future__ import annotations

from fastmcp import FastMCP

from careerradar.config import get_settings
from careerradar.db.session import init_db
from careerradar.logging_config import configure_logging
from careerradar.mcp.tools.discovery_tools import register_discovery_tools
from careerradar.mcp.tools.profile_intel_tools import register_profile_intel_tools
from careerradar.services.discovery import DiscoveryService
from careerradar.services.market import MarketIntelligenceService
from careerradar.services.matching import MatchingService
from careerradar.services.profile import ProfileService


def create_server() -> FastMCP:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db()

    mcp = FastMCP(
        name="CareerRadar",
        instructions=(
            "CareerRadar is a personal job discovery and career intelligence MCP server. "
            "Always preserve source URLs and retrieval dates, distinguish verified from unverified "
            "information, never fabricate proficiency levels, and never submit applications or "
            "contact recruiters without explicit human approval."
        ),
    )

    discovery_service = DiscoveryService(settings=settings)
    register_discovery_tools(mcp, discovery_service)
    register_profile_intel_tools(
        mcp,
        ProfileService(),
        MatchingService(),
        MarketIntelligenceService(),
    )
    return mcp


mcp = create_server()


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
