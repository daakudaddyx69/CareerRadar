"""Greenhouse public Job Board API connector (read-only, no auth required)."""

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


def _load_boards(config_path: Path) -> list[dict[str, str]]:
    if not config_path.exists():
        return []
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return [b for b in data.get("greenhouse", []) if b.get("token")]


class GreenhouseConnector(JobConnector):
    slug = "greenhouse"
    name = "Greenhouse Public Job Boards"
    access_type = "public_api"

    def __init__(self, target_companies_path: Path) -> None:
        self._config_path = target_companies_path

    def is_configured(self) -> tuple[bool, str]:
        boards = _load_boards(self._config_path)
        if not boards:
            return False, f"No Greenhouse company tokens configured in {self._config_path}"
        return True, f"Monitoring {len(boards)} Greenhouse boards"

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        boards = _load_boards(self._config_path)
        now = datetime.now(timezone.utc)
        sem = asyncio.Semaphore(8)

        async def _fetch_board(board: dict[str, str]) -> list[NormalizedJob]:
            token = board["token"]
            company_name = board.get("name") or token
            api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
            async with sem:
                try:
                    resp = await client.get(api_url, params={"content": "true"}, timeout=20.0)
                    if resp.status_code == 404:
                        return []
                    resp.raise_for_status()
                except httpx.HTTPError:
                    return []

            matched: list[NormalizedJob] = []
            for item in resp.json().get("jobs", []):
                title = str(item.get("title") or "").strip()
                url = str(item.get("absolute_url") or "").strip()
                if not title or not url:
                    continue

                location = str((item.get("location") or {}).get("name") or "").strip()
                is_remote = "remote" in location.lower() or "anywhere" in location.lower()
                if query.remote_only and not is_remote:
                    continue
                if query.location and query.location.lower() not in location.lower():
                    continue

                desc_text = html_to_plain_text(str(item.get("content") or ""))
                if not matches_query(f"{title} {company_name} {desc_text}", query.query):
                    continue

                opp_type = classify_opportunity_type(title)
                if query.opportunity_type and opp_type != query.opportunity_type:
                    continue

                updated_at = None
                raw_updated = item.get("updated_at")
                if isinstance(raw_updated, str):
                    try:
                        updated_at = datetime.fromisoformat(raw_updated.replace("Z", "+00:00"))
                    except ValueError:
                        updated_at = None

                matched.append(
                    NormalizedJob(
                        source_slug=self.slug,
                        external_job_id=f"{token}:{item.get('id')}",
                        original_url=url,
                        publisher_name=f"{company_name} Careers (Greenhouse)",
                        title=title,
                        company_name=company_name,
                        location=location or None,
                        is_remote=is_remote,
                        opportunity_type=opp_type,
                        description_text=desc_text,
                        posted_at=updated_at,
                        retrieved_at=now,
                        raw_payload={"board_token": token, "id": item.get("id")},
                    )
                )
                if len(matched) >= query.limit_per_source:
                    break
            return matched

        batches = await asyncio.gather(*[_fetch_board(b) for b in boards])
        results: list[NormalizedJob] = []
        for batch in batches:
            results.extend(batch)
            if len(results) >= query.limit_per_source:
                return results[: query.limit_per_source]
        return results
