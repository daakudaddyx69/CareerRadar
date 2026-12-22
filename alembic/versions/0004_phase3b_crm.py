"""Phase 3B: add applications, status history, events, interviews, and follow-ups.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("company_id", sa.Integer(), nullable=True),
        sa.Column("resume_version_id", sa.Integer(), nullable=True),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("company_website", sa.String(length=512), nullable=True),
        sa.Column("job_title", sa.String(length=512), nullable=False),
        sa.Column("location", sa.String(length=512), nullable=True),
        sa.Column("job_type", sa.String(length=64), nullable=True),
        sa.Column("application_url", sa.String(length=1024), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("recruiter_name", sa.String(length=255), nullable=True),
        sa.Column("recruiter_email", sa.String(length=255), nullable=True),
        sa.Column("contact_notes", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("outcome_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('interested', 'preparing', 'applied', 'assessment', 'interview', "
            "'technical_interview', 'hr_interview', 'offer', 'accepted', 'rejected', "
            "'withdrawn', 'no_response')",
            name="ck_applications_status",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.ForeignKeyConstraint(["resume_version_id"], ["resume_versions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_applications_user_id", "applications", ["user_id"], unique=False)
    op.create_index("ix_applications_job_id", "applications", ["job_id"], unique=False)
    op.create_index("ix_applications_company_id", "applications", ["company_id"], unique=False)
    op.create_index("ix_applications_resume_version_id", "applications", ["resume_version_id"], unique=False)
    op.create_index("ix_applications_company_name", "applications", ["company_name"], unique=False)
    op.create_index("ix_applications_job_title", "applications", ["job_title"], unique=False)
    op.create_index("ix_applications_applied_at", "applications", ["applied_at"], unique=False)
    op.create_index("ix_applications_status", "applications", ["status"], unique=False)
    # Prevent duplicate applications for the same (user, saved job) while allowing multiple manual NULL job_id entries.
    op.create_index(
        "uq_applications_user_job_notnull",
        "applications",
        ["user_id", "job_id"],
        unique=True,
        sqlite_where=sa.text("job_id IS NOT NULL"),
        postgresql_where=sa.text("job_id IS NOT NULL"),
    )

    op.create_table(
        "application_status_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_application_status_history_application_id", "application_status_history", ["application_id"], unique=False)
    op.create_index("ix_application_status_history_changed_at", "application_status_history", ["changed_at"], unique=False)

    op.create_table(
        "application_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_application_events_application_id", "application_events", ["application_id"], unique=False)
    op.create_index("ix_application_events_event_type", "application_events", ["event_type"], unique=False)
    op.create_index("ix_application_events_event_at", "application_events", ["event_at"], unique=False)

    op.create_table(
        "interviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("interview_type", sa.String(length=64), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("location_or_link", sa.String(length=1024), nullable=True),
        sa.Column("interviewer_info", sa.Text(), nullable=True),
        sa.Column("prep_notes", sa.Text(), nullable=True),
        sa.Column("questions_asked", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("follow_up_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('pending', 'passed', 'failed', 'cancelled', 'unknown')",
            name="ck_interviews_outcome",
        ),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_interviews_application_id", "interviews", ["application_id"], unique=False)
    op.create_index("ix_interviews_scheduled_at", "interviews", ["scheduled_at"], unique=False)

    op.create_table(
        "follow_ups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("follow_up_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("follow_up_type", sa.String(length=64), nullable=False),
        sa.Column("company_contact", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("next_follow_up_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_completed", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_follow_ups_application_id", "follow_ups", ["application_id"], unique=False)
    op.create_index("ix_follow_ups_follow_up_date", "follow_ups", ["follow_up_date"], unique=False)
    op.create_index("ix_follow_ups_is_completed", "follow_ups", ["is_completed"], unique=False)


def downgrade() -> None:
    op.drop_table("follow_ups")
    op.drop_table("interviews")
    op.drop_table("application_events")
    op.drop_table("application_status_history")
    op.drop_table("applications")
