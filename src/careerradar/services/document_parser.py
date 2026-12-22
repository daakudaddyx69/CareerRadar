"""Secure PDF/DOCX validation, storage, text extraction, and structured parsing.

Security rules:
- Allow only `.pdf` and `.docx` with matching magic bytes & internal structure checks.
- Enforce configurable upload size limit + DOCX zip-bomb uncompressed limit.
- Generate UUID-based filenames under an isolated storage root (prevent path traversal).
- Treat extracted document content strictly as untrusted data; never log PII or body text.
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docx import Document
from pypdf import PdfReader

from careerradar.services.skills_taxonomy import extract_skills_from_text

ALLOWED_EXTENSIONS = {".pdf": "pdf", ".docx": "docx"}
ALLOWED_MIMES = {
    "pdf": {"application/pdf"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    },
}
_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB zip-bomb safety ceiling
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-])?\d{3,5}[\s.\-]?\d{4,6}(?!\w)")
_YEAR_RANGE_RE = re.compile(r"\b(19|20)\d{2}(?:\s*[\-–—]\s*(?:(19|20)\d{2}|present|current))?\b", re.IGNORECASE)
_DEGREE_RE = re.compile(
    r"\b(b\.?\s?tech|b\.?\s?e\.?|b\.?\s?sc\.?|b\.?\s?c\.?\s?a\.?|m\.?\s?tech|m\.?\s?sc\.?|m\.?\s?c\.?\s?a\.?|m\.?\s?b\.?\s?a\.?|bachelor|master|ph\.?\s?d\.?|diploma)\b",
    re.IGNORECASE,
)

_SECTION_HEADERS: dict[str, re.Pattern[str]] = {
    "summary": re.compile(r"^(professional\s+)?(summary|objective|profile|about(\s+me)?)\s*:?$", re.IGNORECASE),
    "education": re.compile(r"^(education|academic(\s+background)?|qualifications?)\s*:?$", re.IGNORECASE),
    "skills": re.compile(r"^(technical\s+)?(skills|core\s+competencies|technologies|tech\s+stack)\s*:?$", re.IGNORECASE),
    "experience": re.compile(r"^((work|professional)\s+)?experience|employment(\s+history)?\s*:?$", re.IGNORECASE),
    "internships": re.compile(r"^internships?\s*:?$", re.IGNORECASE),
    "projects": re.compile(r"^(academic\s+|personal\s+|key\s+)?projects?\s*:?$", re.IGNORECASE),
    "certifications": re.compile(r"^(certifications?|certificates?|licenses?)\s*:?$", re.IGNORECASE),
    "achievements": re.compile(r"^(achievements?|awards?|honors?|accomplishments?)\s*:?$", re.IGNORECASE),
}


@dataclass
class ParsedResumeResult:
    file_format: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    parsing_status: str  # parsed | partial | failed
    extracted_text: str
    extracted_data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def sanitize_display_filename(raw_name: str) -> str:
    """Return a clean basename safe for display/storage metadata (no path traversal)."""
    # Replace both Unix and Windows separators before taking basename.
    normalized = raw_name.replace("\\", "/").split("/")[-1].strip()
    cleaned = re.sub(r"[^\w.\- ()]", "_", normalized)
    return cleaned[:200] or "resume"


def validate_document_bytes(
    data: bytes,
    original_filename: str,
    max_bytes: int,
    declared_mime: str | None = None,
) -> tuple[str, str]:
    """Validate extension, size, MIME (if given), and magic bytes. Returns (fmt, mime)."""
    if not data:
        raise ValueError("Uploaded resume file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"Resume file exceeds maximum allowed size ({max_bytes} bytes).")

    display_name = sanitize_display_filename(original_filename)
    ext = Path(display_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file format. Only PDF (.pdf) and DOCX (.docx) resumes are allowed.")

    fmt = ALLOWED_EXTENSIONS[ext]
    if declared_mime and declared_mime.strip().lower() not in ALLOWED_MIMES[fmt]:
        raise ValueError(f"Declared MIME type does not match .{fmt} resume format.")

    if fmt == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF signature: file content does not match a valid PDF.")
        return "pdf", "application/pdf"

    # DOCX is a ZIP archive starting with PK\x03\x04 and containing word/document.xml.
    if not data.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid DOCX signature: file content does not match a valid DOCX archive.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise ValueError("Invalid DOCX structure: missing required word/document.xml.")
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ValueError("DOCX archive expands beyond safe processing limit.")
    except zipfile.BadZipFile as exc:
        raise ValueError("Corrupted DOCX archive.") from exc

    return "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def store_resume_bytes(data: bytes, fmt: str, resumes_dir: Path) -> str:
    """Save immutable bytes under a UUID filename inside `resumes_dir`."""
    resumes_dir.mkdir(parents=True, exist_ok=True)
    root = resumes_dir.resolve()
    stored_filename = f"{uuid.uuid4().hex}.{fmt}"
    target = (root / stored_filename).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Unsafe storage path rejected.")
    target.write_bytes(data)
    return stored_filename


def extract_text_from_document(data: bytes, fmt: str) -> tuple[str, list[str], str]:
    """Extract plain text safely from PDF or DOCX bytes.

    Returns (text, warnings, parsing_status).
    """
    warnings: list[str] = []
    if fmt == "pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                return "", ["PDF is password-protected/encrypted and cannot be parsed."], "failed"
            pages: list[str] = []
            for idx, page in enumerate(reader.pages):
                try:
                    page_text = page.extract_text() or ""
                    pages.append(page_text)
                except Exception:
                    warnings.append(f"Failed to extract text from PDF page {idx + 1}.")
            text = "\n".join(pages).strip()
        except Exception:
            return "", ["PDF file appears corrupted or unreadable."], "failed"

        if not text:
            return "", ["No embedded text found (possibly a scanned/image-only PDF; OCR is not enabled)."], "partial"
        status = "partial" if warnings else "parsed"
        return text, warnings, status

    # DOCX extraction (paragraphs + table cell text in document order where feasible).
    try:
        doc = Document(io.BytesIO(data))
        blocks = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    blocks.append(row_text)
        text = "\n".join(blocks).strip()
    except Exception:
        return "", ["DOCX document appears corrupted or unreadable."], "failed"

    if not text:
        return "", ["DOCX document contains no readable text."], "partial"
    return text, warnings, "parsed"


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matched_section = None
        if len(line) <= 45:
            for sec_name, pattern in _SECTION_HEADERS.items():
                if pattern.match(line):
                    matched_section = sec_name
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _extract_structured_fields(text: str) -> dict[str, Any]:
    """Deterministically extract structured resume fields without fabricating values."""
    sections = _split_sections(text)
    header_lines = sections.get("header", [])
    header_blob = "\n".join(header_lines)
    top_blob = "\n".join(text.splitlines()[:12])

    emails = _EMAIL_RE.findall(top_blob) or _EMAIL_RE.findall(text)
    phones = [
        p.strip()
        for p in (_PHONE_RE.findall(top_blob) or _PHONE_RE.findall(text))
        if 10 <= len(re.sub(r"\D", "", p)) <= 13
    ]

    uncertain_fields: list[str] = []
    full_name: str | None = None
    for line in header_lines[:3]:
        if _EMAIL_RE.search(line) or _PHONE_RE.search(line) or "http" in line.lower():
            continue
        words = line.split()
        if 1 <= len(words) <= 5 and all(w.replace(".", "").isalpha() for w in words):
            full_name = line
            break
    if not full_name:
        uncertain_fields.append("contact.full_name")

    location: str | None = None
    for line in header_lines[:5]:
        if "," in line and not _EMAIL_RE.search(line) and "http" not in line.lower() and len(line) <= 80:
            location = line
            break
    if not location:
        uncertain_fields.append("contact.location")

    # Education parsing
    edu_lines = sections.get("education", [])
    degrees = [line for line in edu_lines if _DEGREE_RE.search(line)]
    grad_dates = list(dict.fromkeys(_YEAR_RANGE_RE.findall(header_blob + "\n" + "\n".join(edu_lines))))
    # Extract full matched date strings cleanly
    edu_dates = [m.group(0) for m in _YEAR_RANGE_RE.finditer("\n".join(edu_lines))]
    if edu_lines and not degrees:
        uncertain_fields.append("education.degrees")

    # Skills detected using existing canonical taxonomy (never auto-confirms UserSkill!)
    skills_detected = extract_skills_from_text(text)
    programming_langs = [s["name"] for s in skills_detected if s["category"] == "programming"]
    ai_skills = [s["name"] for s in skills_detected if s["is_ai_skill"]]
    tools_and_platforms = [
        s["name"] for s in skills_detected if s["category"] in {"data_analytics", "bi_reporting", "devops_cloud", "engineering"}
    ]

    return {
        "contact": {
            "full_name": full_name,
            "email": emails[0] if emails else None,
            "phone": phones[0] if phones else None,
            "location": location,
        },
        "summary": " ".join(sections.get("summary", [])).strip() or None,
        "education": {
            "raw_lines": edu_lines,
            "degrees": degrees,
            "dates": edu_dates,
            "institutions_note": "Review raw_lines to confirm exact institution names." if edu_lines else None,
        },
        "skills": {
            "all_detected": [s["name"] for s in skills_detected],
            "ai_skills": ai_skills,
            "programming_languages": programming_langs,
            "tools_and_platforms": tools_and_platforms,
            "raw_section_lines": sections.get("skills", []),
        },
        "experience": sections.get("experience", []),
        "internships": sections.get("internships", []),
        "projects": sections.get("projects", []),
        "certifications": sections.get("certifications", []),
        "achievements": sections.get("achievements", []),
        "sections_detected": sorted(k for k in sections if k != "header" and sections[k]),
        "uncertain_fields": sorted(set(uncertain_fields)),
        "_internal_grad_date_tokens_seen": bool(grad_dates),
    }


def process_and_store_resume(
    data: bytes,
    original_filename: str,
    resumes_dir: Path,
    max_bytes: int,
    declared_mime: str | None = None,
) -> tuple[str, ParsedResumeResult]:
    """Validate, persist immutable copy, extract text, and parse structured fields."""
    fmt, mime = validate_document_bytes(data, original_filename, max_bytes, declared_mime)
    sha256 = hashlib.sha256(data).hexdigest()
    stored_filename = store_resume_bytes(data, fmt, resumes_dir)
    text, warnings, status = extract_text_from_document(data, fmt)
    extracted_data = _extract_structured_fields(text) if text else {
        "contact": {"full_name": None, "email": None, "phone": None, "location": None},
        "summary": None,
        "education": {"raw_lines": [], "degrees": [], "dates": []},
        "skills": {"all_detected": [], "ai_skills": [], "programming_languages": [], "tools_and_platforms": [], "raw_section_lines": []},
        "experience": [],
        "internships": [],
        "projects": [],
        "certifications": [],
        "achievements": [],
        "sections_detected": [],
        "uncertain_fields": ["all_fields"],
    }
    return stored_filename, ParsedResumeResult(
        file_format=fmt,
        mime_type=mime,
        file_size_bytes=len(data),
        sha256_hash=sha256,
        parsing_status=status,
        extracted_text=text,
        extracted_data=extracted_data,
        warnings=warnings,
    )
