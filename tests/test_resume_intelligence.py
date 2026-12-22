"""Phase 3A Resume Intelligence tests (security, parsing, versioning, analysis)."""

from __future__ import annotations

import asyncio
import base64
import io
import zipfile
from pathlib import Path

import httpx
import pytest
from docx import Document
from sqlalchemy.orm import sessionmaker

from careerradar.config import Settings
from careerradar.connectors.base import JobConnector
from careerradar.db.session import create_db_engine, init_db
from careerradar.schemas.job import JobSearchQuery, NormalizedJob
from careerradar.services.discovery import DiscoveryService
from careerradar.services.document_parser import sanitize_display_filename
from careerradar.services.profile import ProfileService
from careerradar.services.resume import ResumeService


class _FakeJobConnector(JobConnector):
    def __init__(self, jobs: list[NormalizedJob]) -> None:
        self.slug = "remotive"
        self.name = "Fake"
        self.access_type = "public_api"
        self._jobs = jobs

    async def search(self, query: JobSearchQuery, client: httpx.AsyncClient) -> list[NormalizedJob]:
        return self._jobs


def _make_docx_bytes(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_simple_pdf_bytes(text: str) -> bytes:
    """Create a minimal valid text-based PDF 1.4 document with zero extra deps."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 40 750 Td ({escaped}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _setup(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'p3a.db').as_posix()}"
    resumes_dir = tmp_path / "resumes"
    settings = Settings(db_url=db_url, resumes_dir=resumes_dir, max_resume_bytes=2 * 1024 * 1024)
    engine = create_db_engine(db_url)
    init_db(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    return settings, factory, resumes_dir


def test_docx_and_pdf_upload_extraction_and_profile_separation(tmp_path: Path) -> None:
    settings, factory, resumes_dir = _setup(tmp_path)
    svc = ResumeService(settings=settings, session_factory=factory)

    docx_bytes = _make_docx_bytes(
        [
            "Aditya Test",
            "aditya@example.com | +91 9876543210",
            "Bengaluru, India",
            "Summary",
            "Final year student building AI automation and data tools.",
            "Education",
            "B.Tech Computer Science 2022 - 2026",
            "Skills",
            "Python, SQL, Power BI, Generative AI, MCP, Docker",
            "Projects",
            "Worked on CareerRadar MCP server using Python, SQL, and Model Context Protocol.",
        ]
    )
    res_docx = svc.upload_resume(
        original_filename="../../evil\\path/my_resume.docx",
        content_base64=base64.b64encode(docx_bytes).decode("ascii"),
        title="Base Data & AI Resume",
        declared_mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert res_docx["is_new_resume"] is True
    v1 = res_docx["version"]
    assert v1["original_filename"] == "my_resume.docx"
    assert v1["file_format"] == "docx"
    assert v1["parsing_status"] == "parsed"
    assert v1["extracted_data"]["contact"]["email"] == "aditya@example.com"
    assert "Python" in v1["extracted_data"]["skills"]["all_detected"]
    assert "MCP Development and Integrations" in v1["extracted_data"]["skills"]["all_detected"]

    # Stored file must live strictly inside resumes_dir with UUID filename.
    stored_files = list(resumes_dir.glob("*.docx"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == docx_bytes

    # Resume keywords MUST NOT auto-confirm AI Skills Profile!
    prof = ProfileService(factory).get_profile()
    assert prof["skills_summary"]["confirmed_proficiency"] == 0

    # Valid text-based PDF upload.
    pdf_bytes = _make_simple_pdf_bytes("Jane Doe jane@example.com Python SQL Power BI")
    res_pdf = svc.upload_resume(original_filename="jane.pdf", file_bytes=pdf_bytes, declared_mime="application/pdf")
    assert res_pdf["version"]["parsing_status"] == "parsed"
    assert "Python" in res_pdf["version"]["extracted_data"]["skills"]["all_detected"]
    assert sanitize_display_filename("..\\..\\secret.pdf") == "secret.pdf"


def test_security_validation_rejects_invalid_oversized_and_corrupted_files(tmp_path: Path) -> None:
    settings, factory, _dir = _setup(tmp_path)
    settings.max_resume_bytes = 5000
    svc = ResumeService(settings=settings, session_factory=factory)

    # Unsupported extension
    with pytest.raises(ValueError, match="Unsupported file format"):
        svc.upload_resume(original_filename="notes.txt", file_bytes=b"hello")

    # Fake PDF magic bytes
    with pytest.raises(ValueError, match="Invalid PDF signature"):
        svc.upload_resume(original_filename="fake.pdf", file_bytes=b"NOT_A_PDF_HEADER")

    # MIME mismatch
    with pytest.raises(ValueError, match="MIME type"):
        svc.upload_resume(original_filename="a.pdf", file_bytes=b"%PDF-1.4\n", declared_mime="image/png")

    # Oversized file
    with pytest.raises(ValueError, match="exceeds maximum"):
        svc.upload_resume(original_filename="big.pdf", file_bytes=b"%PDF-1.4\n" + b"0" * 6000)

    # Fake ZIP missing word/document.xml
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "not a docx")
    with pytest.raises(ValueError, match="word/document.xml"):
        svc.upload_resume(original_filename="fake.docx", file_bytes=buf.getvalue())

    # Corrupted PDF with valid header -> gracefully stored with parsing_status='failed'
    corrupt = svc.upload_resume(original_filename="corrupt.pdf", file_bytes=b"%PDF-1.4\nGARBAGE_BYTES")
    assert corrupt["version"]["parsing_status"] == "failed"


def test_versioning_corrections_diff_analysis_and_soft_delete(tmp_path: Path) -> None:
    settings, factory, _dir = _setup(tmp_path)
    svc = ResumeService(settings=settings, session_factory=factory)

    v1_bytes = _make_docx_bytes(
        [
            "Summary",
            "Aspiring Data & AI Engineer.",
            "Education",
            "B.Tech CS 2026",
            "Skills",
            "Python, SQL, Power BI",
            "Projects",
            "Worked on sales dashboard using SQL and Power BI.",
        ]
    )
    r1 = svc.upload_resume(original_filename="v1.docx", file_bytes=v1_bytes, title="Main Resume")
    resume_id = r1["resume_id"]
    v1_id = r1["version"]["resume_version_id"]

    # Manual correction preserves raw text and overlays extracted_data.
    corrected = svc.correct_version_extraction(v1_id, {"contact": {"full_name": "Aditya Sharma"}})
    assert corrected["extracted_data"]["contact"]["full_name"] == "Aditya Sharma"
    assert corrected["has_user_corrections"] is True

    # Upload immutable v2 adding Generative AI & MCP.
    v2_bytes = _make_docx_bytes(
        [
            "Summary",
            "Aspiring Data & AI Engineer.",
            "Education",
            "B.Tech CS 2026",
            "Skills",
            "Python, SQL, Power BI, Generative AI, MCP",
            "Projects",
            "Built CareerRadar MCP server in Python processing 100+ job records.",
        ]
    )
    r2 = svc.upload_resume(original_filename="v2.docx", file_bytes=v2_bytes, resume_id=resume_id, version_note="Added AI projects")
    assert r2["is_new_resume"] is False
    v2_id = r2["version"]["resume_version_id"]
    assert r2["version"]["version_number"] == 2

    diff = svc.compare_versions(v1_id, v2_id)
    assert "Generative AI" in diff["skills_added"]
    assert "MCP Development and Integrations" in diff["skills_added"]

    # Fresher-safe general analysis (does NOT penalize missing work experience).
    gen_v1 = svc.analyze_resume(v1_id)
    assert gen_v1["details"]["is_fresher_mode"] is True
    assert "Power BI" in gen_v1["evidence_backed_skills"]
    assert "Python" in gen_v1["unsubstantiated_skills"]
    assert gen_v1["details"]["vague_bullet_count"] >= 1
    assert "does NOT reproduce" in gen_v1["limitations_note"]

    # Job-specific analysis keeps content_fit separate from candidate verified_match_score!
    job = NormalizedJob(
        source_slug="remotive",
        external_job_id="j100",
        original_url="https://example.com/jobs/100",
        title="AI Automation & Python Intern",
        company_name="Nova AI",
        is_remote=True,
        description_text=(
            "Requirements: Python, SQL, Generative AI, MCP servers. "
            "Preferred: Power BI, Docker."
        ),
    )
    disc = DiscoveryService(
        settings=settings,
        session_factory=factory,
        connectors={"remotive": _FakeJobConnector([job])},
    )
    stored = asyncio.run(disc.search_and_store(JobSearchQuery(query="ai")))
    job_id = stored["jobs"][0]["job_id"]

    job_report = svc.analyze_resume_for_job(v2_id, job_id)
    # Required: Python, SQL, Generative AI, MCP, AI Orchestration & Automation (4/5 matched = 60.0)
    # Preferred: Power BI, Docker (1/2 matched = 12.5) -> total 72.5
    assert job_report["resume_content_fit_score"] == 72.5
    assert "Docker" in job_report["missing_preferred_skills"]
    assert "AI Orchestration and Automation" in job_report["missing_required_skills"]
    # Candidate profile skills are still unconfirmed -> verified_match_score MUST remain 0.0!
    assert job_report["candidate_to_job_match"]["verified_match_score"] == 0.0
    assert job_report["candidate_to_job_match"]["priority_level"] == "needs_review"

    # Soft delete hides from default list but preserves record/history when include_deleted=True.
    svc.delete_resume(resume_id)
    assert len(svc.list_resumes()) == 0
    assert len(svc.list_resumes(include_deleted=True)) == 1
