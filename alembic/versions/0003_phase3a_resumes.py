"""Phase 3A: add resumes, resume_versions, and resume_analyses tables.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-23
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "resumes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_resumes_user_id", "resumes", ["user_id"], unique=False)
    op.create_index("ix_resumes_is_deleted", "resumes", ["is_deleted"], unique=False)

    op.create_table(
        "resume_versions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("resume_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("stored_filename", sa.String(length=128), nullable=False),
        sa.Column("file_format", sa.String(length=16), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("parsing_status", sa.String(length=16), nullable=False),
        sa.Column("parsing_warnings_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("extracted_text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("extracted_data_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("user_corrected_data_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("version_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("file_format IN ('pdf', 'docx')", name="ck_resume_versions_format"),
        sa.CheckConstraint(
            "parsing_status IN ('parsed', 'partial', 'failed')",
            name="ck_resume_versions_parsing_status",
        ),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_resume_versions_size"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("resume_id", "version_number", name="uq_resume_version_num"),
        sa.UniqueConstraint("stored_filename"),
    )
    op.create_index("ix_resume_versions_resume_id", "resume_versions", ["resume_id"], unique=False)
    op.create_index("ix_resume_versions_user_id", "resume_versions", ["user_id"], unique=False)
    op.create_index("ix_resume_versions_sha256_hash", "resume_versions", ["sha256_hash"], unique=False)

    op.create_table(
        "resume_analyses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("resume_version_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("analysis_type", sa.String(length=32), nullable=False),
        sa.Column("completeness_score", sa.Float(), nullable=True),
        sa.Column("ats_readability_score", sa.Float(), nullable=True),
        sa.Column("content_fit_score", sa.Float(), nullable=True),
        sa.Column("matched_skills_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("missing_required_skills_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("missing_preferred_skills_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("evidence_backed_skills_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("unsubstantiated_skills_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("relevant_projects_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("suggestions_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("report_details_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("limitations_note", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "analysis_type IN ('general', 'job_specific')",
            name="ck_resume_analyses_type",
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.ForeignKeyConstraint(["resume_version_id"], ["resume_versions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_resume_analyses_resume_version_id", "resume_analyses", ["resume_version_id"], unique=False)
    op.create_index("ix_resume_analyses_user_id", "resume_analyses", ["user_id"], unique=False)
    op.create_index("ix_resume_analyses_job_id", "resume_analyses", ["job_id"], unique=False)
    op.create_index("ix_resume_analyses_analyzed_at", "resume_analyses", ["analyzed_at"], unique=False)


def downgrade() -> None:
    op.drop_table("resume_analyses")
    op.drop_table("resume_versions")
    op.drop_table("resumes")
