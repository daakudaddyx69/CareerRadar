"""Phase 2 hardening: add integrity CHECK constraints and Phase 2 columns.

Uses SQLite-compatible batch_alter_table with explicit server_default values so
existing populated rows migrate cleanly without data loss.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.create_check_constraint(
            "ck_jobs_salary_range",
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
        )

    with op.batch_alter_table("skills") as batch_op:
        batch_op.add_column(
            sa.Column("related_tools_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )

    with op.batch_alter_table("user_skills") as batch_op:
        batch_op.create_check_constraint(
            "ck_user_skills_proficiency",
            "proficiency_level IS NULL OR proficiency_level IN ('beginner', 'intermediate', 'advanced')",
        )
        batch_op.create_check_constraint(
            "ck_user_skills_experience_type",
            "experience_type IS NULL OR experience_type IN ('practical', 'theoretical')",
        )

    with op.batch_alter_table("job_matches") as batch_op:
        batch_op.add_column(
            sa.Column("missing_preferred_skills_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
        batch_op.add_column(
            sa.Column("score_breakdown_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch_op.add_column(
            sa.Column("eligibility_notes", sa.Text(), nullable=False, server_default=sa.text("''"))
        )

    with op.batch_alter_table("skill_demand_records") as batch_op:
        batch_op.add_column(
            sa.Column("segment", sa.String(length=64), nullable=False, server_default=sa.text("'all'"))
        )
        batch_op.add_column(
            sa.Column("period_bucket", sa.String(length=32), nullable=False, server_default=sa.text("''"))
        )
        batch_op.create_index("ix_skill_demand_records_segment", ["segment"], unique=False)
        batch_op.create_index("ix_skill_demand_records_period_bucket", ["period_bucket"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("skill_demand_records") as batch_op:
        batch_op.drop_index("ix_skill_demand_records_period_bucket")
        batch_op.drop_index("ix_skill_demand_records_segment")
        batch_op.drop_column("period_bucket")
        batch_op.drop_column("segment")

    with op.batch_alter_table("job_matches") as batch_op:
        batch_op.drop_column("eligibility_notes")
        batch_op.drop_column("score_breakdown_json")
        batch_op.drop_column("missing_preferred_skills_json")

    with op.batch_alter_table("user_skills") as batch_op:
        batch_op.drop_constraint("ck_user_skills_experience_type", type_="check")
        batch_op.drop_constraint("ck_user_skills_proficiency", type_="check")

    with op.batch_alter_table("skills") as batch_op:
        batch_op.drop_column("related_tools_json")

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_constraint("ck_jobs_salary_range", type_="check")
