"""JSearch (RapidAPI) authorized aggregator connector (LinkedIn, Indeed, Glassdoor, etc.)."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from careerradar.connectors.base import JobConnector
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.dedup import classify_opportunity_type

JSEARCH_HOST = "jsearch.p.rapidapi.com"
JSEARCH_SEARCH_URL = f"https://{JSEARCH_HOST}/search-v2"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class JSearchConnector(JobConnector):
    slug = "jsearch"
    name = "JSearch (RapidAPI)"
    access_type = "authorized_api"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key.strip()

    def is_configured(self) -> tuple[bool, str]:
        if not self._api_key:
            return False, "Set RAPIDAPI_KEY in .env to enable LinkedIn/Indeed/Glassdoor aggregated search."
        return True, "Ready (RAPIDAPI_KEY configured)"

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        if not self._api_key:
            return []

        full_query = f"{query.query} in {query.location}" if query.location else query.query
        params: dict[str, str | int] = {
            "query": full_query,
            "country": query.country.lower(),
            "num_pages": 1,
        }
        if query.remote_only:
            params["work_from_home"] = "true"
        if query.opportunity_type == "internship":
            params["employment_types"] = "INTERN"
        elif query.opportunity_type == "full_time":
            params["employment_types"] = "FULLTIME"
        elif query.opportunity_type == "contract":
            params["employment_types"] = "CONTRACTOR"
        elif query.opportunity_type == "part_time":
            params["employment_types"] = "PARTTIME"

        resp = await client.get(
            JSEARCH_SEARCH_URL,
            params=params,
            headers={"X-RapidAPI-Key": self._api_key, "X-RapidAPI-Host": JSEARCH_HOST},
            timeout=25.0,
        )
        resp.raise_for_status()
        payload = resp.json()

        now = datetime.now(timezone.utc)
        raw_data = payload.get("data")
        if isinstance(raw_data, dict):
            jobs_raw = raw_data.get("jobs", [])
        elif isinstance(raw_data, list):
            jobs_raw = raw_data
        else:
            jobs_raw = []

        results: list[NormalizedJob] = []
        for item in jobs_raw[: query.limit_per_source]:
            title = str(item.get("job_title") or "").strip()
            url = str(item.get("job_apply_link") or "").strip()
            if not title or not url:
                continue

            loc_parts = [p for p in (item.get("job_city"), item.get("job_state"), item.get("job_country")) if p]
            location = ", ".join(loc_parts) or item.get("job_location") or None
            emp_type = item.get("job_employment_type")

            results.append(
                NormalizedJob(
                    source_slug=self.slug,
                    external_job_id=str(item.get("job_id")),
                    original_url=url,
                    publisher_name=item.get("job_publisher"),
                    title=title,
                    company_name=str(item.get("employer_name") or "Unknown").strip(),
                    company_website=item.get("employer_website"),
                    location=location,
                    country=(item.get("job_country") or "").lower() or None,
                    is_remote=bool(item.get("job_is_remote")),
                    employment_type=emp_type,
                    opportunity_type=classify_opportunity_type(title, emp_type),
                    salary_min=item.get("job_min_salary"),
                    salary_max=item.get("job_max_salary"),
                    salary_currency=item.get("job_salary_currency"),
                    salary_period=item.get("job_salary_period"),
                    description_text=str(item.get("job_description") or ""),
                    posted_at=_parse_iso(item.get("job_posted_at_datetime_utc")),
                    application_deadline=_parse_iso(item.get("job_offer_expiration_datetime_utc")),
                    retrieved_at=now,
                    raw_payload={
                        "job_publisher": item.get("job_publisher"),
                        "job_id": item.get("job_id"),
                        "job_salary_string": item.get("job_salary_string"),
                        "job_apply_is_direct": item.get("job_apply_is_direct"),
                    },
                )
            )
        return results
