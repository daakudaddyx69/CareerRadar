"""Arbeitnow public job board API connector (no authentication required)."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from careerradar.connectors.base import JobConnector, matches_query
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.contact_parser import html_to_plain_text
from careerradar.services.dedup import classify_opportunity_type

ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"


class ArbeitnowConnector(JobConnector):
    slug = "arbeitnow"
    name = "Arbeitnow Job Board API"
    access_type = "public_api"

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        resp = await client.get(ARBEITNOW_URL, timeout=20.0)
        resp.raise_for_status()
        payload = resp.json()

        results: list[NormalizedJob] = []
        now = datetime.now(timezone.utc)
        for item in payload.get("data", []):
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue

            is_remote = bool(item.get("remote"))
            if query.remote_only and not is_remote:
                continue

            desc_text = html_to_plain_text(str(item.get("description") or ""))
            tags = [str(t) for t in (item.get("tags") or [])]
            searchable = f"{title} {item.get('company_name') or ''} {' '.join(tags)} {desc_text}"
            if not matches_query(searchable, query.query):
                continue

            job_types = item.get("job_types") or []
            emp_type = ", ".join(str(t) for t in job_types) if job_types else None
            opp_type = classify_opportunity_type(title, emp_type)
            if query.opportunity_type and opp_type != query.opportunity_type:
                continue

            location = str(item.get("location") or "").strip() or None
            if query.location and location and query.location.lower() not in location.lower():
                continue

            created_ts = item.get("created_at")
            posted_at = (
                datetime.fromtimestamp(int(created_ts), tz=timezone.utc)
                if isinstance(created_ts, (int, float))
                else None
            )

            results.append(
                NormalizedJob(
                    source_slug=self.slug,
                    external_job_id=str(item.get("slug") or url),
                    original_url=url,
                    publisher_name="Arbeitnow",
                    title=title,
                    company_name=str(item.get("company_name") or "Unknown").strip(),
                    location=location,
                    is_remote=is_remote,
                    employment_type=emp_type,
                    opportunity_type=opp_type,
                    description_text=desc_text,
                    skills=tags,
                    posted_at=posted_at,
                    retrieved_at=now,
                    raw_payload={"slug": item.get("slug"), "job_types": job_types},
                )
            )
            if len(results) >= query.limit_per_source:
                break
        return results
