"""Lever public Postings API connector (read-only, no auth required)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from careerradar.connectors.base import JobConnector, matches_query
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.contact_parser import html_to_plain_text
from careerradar.services.dedup import classify_opportunity_type


def _load_sites(config_path: Path) -> list[dict[str, str]]:
    if not config_path.exists():
        return []
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return [s for s in data.get("lever", []) if s.get("token")]


class LeverConnector(JobConnector):
    slug = "lever"
    name = "Lever Public Postings API"
    access_type = "public_api"

    def __init__(self, target_companies_path: Path) -> None:
        self._config_path = target_companies_path

    def is_configured(self) -> tuple[bool, str]:
        sites = _load_sites(self._config_path)
        if not sites:
            return False, f"No Lever company tokens configured in {self._config_path}"
        return True, f"Monitoring {len(sites)} Lever boards"

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        sites = _load_sites(self._config_path)
        now = datetime.now(timezone.utc)
        sem = asyncio.Semaphore(8)

        async def _fetch_site(site: dict[str, str]) -> list[NormalizedJob]:
            token = site["token"]
            company_name = site.get("name") or token
            api_url = f"https://api.lever.co/v0/postings/{token}"
            async with sem:
                try:
                    resp = await client.get(api_url, params={"mode": "json", "limit": 100}, timeout=20.0)
                    if resp.status_code == 404:
                        return []
                    resp.raise_for_status()
                except httpx.HTTPError:
                    return []

            postings = resp.json()
            if not isinstance(postings, list):
                return []

            matched: list[NormalizedJob] = []
            for item in postings:
                title = str(item.get("text") or "").strip()
                url = str(item.get("hostedUrl") or "").strip()
                if not title or not url:
                    continue

                categories = item.get("categories") or {}
                location = str(categories.get("location") or "").strip()
                workplace = str(item.get("workplaceType") or "").lower()
                is_remote = workplace == "remote" or "remote" in location.lower()
                if query.remote_only and not is_remote:
                    continue
                if query.location and query.location.lower() not in location.lower():
                    continue

                emp_type = categories.get("commitment")
                opp_type = classify_opportunity_type(title, emp_type)
                if query.opportunity_type and opp_type != query.opportunity_type:
                    continue

                desc_text = html_to_plain_text(str(item.get("descriptionPlain") or item.get("description") or ""))
                if not matches_query(f"{title} {company_name} {desc_text}", query.query):
                    continue

                created_ms = item.get("createdAt")
                posted_at = (
                    datetime.fromtimestamp(created_ms / 1000, tz=timezone.utc)
                    if isinstance(created_ms, (int, float))
                    else None
                )

                matched.append(
                    NormalizedJob(
                        source_slug=self.slug,
                        external_job_id=f"{token}:{item.get('id')}",
                        original_url=url,
                        publisher_name=f"{company_name} Careers (Lever)",
                        title=title,
                        company_name=company_name,
                        location=location or None,
                        is_remote=is_remote,
                        employment_type=emp_type,
                        opportunity_type=opp_type,
                        description_text=desc_text,
                        posted_at=posted_at,
                        retrieved_at=now,
                        raw_payload={"site_token": token, "id": item.get("id")},
                    )
                )
                if len(matched) >= query.limit_per_source:
                    break
            return matched

        batches = await asyncio.gather(*[_fetch_site(s) for s in sites])
        results: list[NormalizedJob] = []
        for batch in batches:
            results.extend(batch)
            if len(results) >= query.limit_per_source:
                return results[: query.limit_per_source]
        return results
