"""Remotive public remote jobs API connector (no authentication required)."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from careerradar.connectors.base import JobConnector
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.contact_parser import html_to_plain_text
from careerradar.services.dedup import classify_opportunity_type

REMOTIVE_URL = "https://remotive.com/api/remote-jobs"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class RemotiveConnector(JobConnector):
    slug = "remotive"
    name = "Remotive Public API"
    access_type = "public_api"

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        resp = await client.get(REMOTIVE_URL, params={"search": query.query}, timeout=20.0)
        resp.raise_for_status()
        payload = resp.json()

        results: list[NormalizedJob] = []
        now = datetime.now(timezone.utc)
        for item in payload.get("jobs", []):
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue

            emp_type = item.get("job_type")
            opp_type = classify_opportunity_type(title, emp_type)
            if query.opportunity_type and opp_type != query.opportunity_type:
                continue

            location = item.get("candidate_required_location") or "Worldwide"
            if query.location and query.location.lower() not in location.lower() and "worldwide" not in location.lower():
                continue

            results.append(
                NormalizedJob(
                    source_slug=self.slug,
                    external_job_id=str(item.get("id")),
                    original_url=url,
                    publisher_name="Remotive",
                    title=title,
                    company_name=str(item.get("company_name") or "Unknown").strip(),
                    location=location,
                    country="global" if "worldwide" in location.lower() else None,
                    is_remote=True,
                    employment_type=emp_type,
                    opportunity_type=opp_type,
                    description_text=html_to_plain_text(str(item.get("description") or "")),
                    skills=[str(t) for t in (item.get("tags") or [])],
                    posted_at=_parse_iso(item.get("publication_date")),
                    retrieved_at=now,
                    raw_payload={"id": item.get("id"), "category": item.get("category"), "salary": item.get("salary")},
                )
            )
            if len(results) >= query.limit_per_source:
                break
        return results
