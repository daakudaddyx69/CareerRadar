"""Abstract base class for legitimate job discovery connectors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from careerradar.schemas.job import JobSearchQuery, NormalizedJob


class JobConnector(ABC):
    slug: str
    name: str
    access_type: str  # "public_api" | "authorized_api"

    def is_configured(self) -> tuple[bool, str]:
        """Return (ready, reason). Override when API credentials are required."""
        return True, "Ready (no API key required)"

    @abstractmethod
    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        """Fetch matching jobs and normalize them into NormalizedJob objects."""

    async def health_check(self, client: httpx.AsyncClient) -> dict[str, Any]:
        ok, message = self.is_configured()
        return {
            "slug": self.slug,
            "name": self.name,
            "access_type": self.access_type,
            "configured": ok,
            "message": message,
        }


def matches_query(text: str, query: str) -> bool:
    """Simple keyword relevance filter for bulk public feeds."""
    tokens = [tok.lower() for tok in query.split() if len(tok) > 1]
    if not tokens:
        return True
    haystack = text.lower()
    return all(tok in haystack for tok in tokens)
