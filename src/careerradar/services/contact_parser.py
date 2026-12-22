"""Public contact extraction and HTML-to-text sanitization helpers."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from careerradar.schemas.job import PublicContacts

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+")
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-])?\d{3,5}[\s.\-]?\d{4,6}(?!\w)"
)


def html_to_plain_text(raw: str) -> str:
    """Safely strip HTML tags from job descriptions returned by APIs."""
    if not raw:
        return ""
    if "<" not in raw:
        return re.sub(r"\s+", " ", raw).strip()
    soup = BeautifulSoup(raw, "html.parser")
    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def extract_public_contacts(text: str) -> PublicContacts:
    """Extract publicly disclosed emails, phone numbers, and URLs from text.

    Always marked `unverified` because automated parsing cannot confirm deliverability.
    """
    if not text:
        return PublicContacts()

    emails = _dedupe(EMAIL_RE.findall(text))
    urls = _dedupe([u.rstrip(".,;:)") for u in URL_RE.findall(text)])[:15]

    phones: list[str] = []
    for candidate in PHONE_RE.findall(text):
        cleaned = candidate.strip()
        digits = re.sub(r"\D", "", cleaned)
        if 10 <= len(digits) <= 13 and not re.fullmatch(r"(19|20)\d{2}.*", digits):
            phones.append(cleaned)

    return PublicContacts(
        emails=emails,
        phones=_dedupe(phones),
        urls=urls,
        verification_status="unverified",
    )
