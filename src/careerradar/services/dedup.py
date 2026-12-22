"""Canonicalization, deduplication fingerprinting, and change detection."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from careerradar.schemas.job import NormalizedJob, OpportunityType

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "gh_src", "lever-source"}


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", value.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_company_name(name: str) -> str:
    norm = normalize_text(name)
    norm = re.sub(r"\b(inc|llc|ltd|limited|corp|corporation|pvt|private|technologies|labs)\b$", "", norm)
    return re.sub(r"\s+", " ", norm).strip() or normalize_text(name)


def canonicalize_url(url: str) -> str:
    """Strip tracking query params and fragments for consistent URL deduplication."""
    parts = urlsplit(url.strip())
    kept_query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING_PARAMS]
    kept_query.sort()
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(kept_query), ""))


def classify_opportunity_type(title: str, employment_type: str | None = None) -> OpportunityType:
    """Infer standardized opportunity type for discovery filters and Daily Briefings."""
    haystack = f"{title} {employment_type or ''}".lower()
    if re.search(r"\b(interns?|internship|trainee|apprentice)\b", haystack):
        return "internship"
    if re.search(r"\b(contract|contractor|freelance|consultant)\b", haystack):
        return "contract"
    if re.search(r"\b(part[\s\-_]?time)\b", haystack):
        return "part_time"
    if re.search(r"\b(full[\s\-_]?time|permanent|regular)\b", haystack):
        return "full_time"
    return "unknown"


def compute_fingerprint(job: NormalizedJob) -> str:
    """Cross-platform fingerprint hash combining company + title + coarse location/remote."""
    company_key = normalize_company_name(job.company_name)
    title_key = normalize_text(job.title)
    loc_key = "remote" if job.is_remote else normalize_text(job.location or job.country or "unspecified")
    raw = f"{company_key}|{title_key}|{loc_key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_change_hash(job: NormalizedJob) -> str:
    """Content hash used to detect meaningful updates (suppressing noise in briefings)."""
    parts = [
        normalize_text(job.title),
        normalize_text(job.location or ""),
        str(job.is_remote),
        job.opportunity_type,
        str(job.salary_min or ""),
        str(job.salary_max or ""),
        str(job.application_deadline or ""),
        normalize_text(job.description_text[:1000]),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
