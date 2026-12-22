"""Milestone 1 migration & database integrity tests."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from careerradar.db.models import Company, Job, Skill, User, UserSkill
from careerradar.db.session import create_db_engine, init_db, make_alembic_config

BACKUP_DB = Path(r"C:\Users\mradi\.gemini\antigravity\scratch\CareerRadar_backups\careerradar_pre_m1_20261223.db")


def _table_counts(db_path: Path) -> dict[str, int]:
    con = sqlite3.connect(str(db_path))
    try:
        tables = sorted(
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if r[0] != "alembic_version"
        )
        return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}
    finally:
        con.close()


def test_fresh_db_applies_alembic_migrations_and_enforces_constraints(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)

    insp = inspect(engine)
    tables = set(insp.get_table_names())
    assert "alembic_version" in tables
    assert {"jobs", "skills", "user_skills", "job_matches", "skill_demand_records"}.issubset(tables)

    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"

    # Constraints must reject invalid proficiency, experience_type, and inverted salary range.
    factory = sessionmaker(bind=engine, future=True)
    with factory() as session:
        user = session.query(User).first()
        skill = Skill(name="TestOnly", normalized_name="testonly", category="other")
        session.add(skill)
        session.flush()
        session.add(UserSkill(user_id=user.id, skill_id=skill.id, proficiency_level="invalid_lvl"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    with factory() as session:
        user = session.query(User).first()
        skill = Skill(name="TestOnly2", normalized_name="testonly2", category="other")
        session.add(skill)
        session.flush()
        session.add(UserSkill(user_id=user.id, skill_id=skill.id, experience_type="hands_on"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    with factory() as session:
        comp = Company(name="CheckCo", normalized_name="checkco")
        session.add(comp)
        session.flush()
        session.add(
            Job(
                company_id=comp.id,
                title="Bad Salary",
                normalized_title="bad salary",
                fingerprint_hash="bad-sal-1",
                salary_min=100000.0,
                salary_max=50000.0,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_existing_backup_copy_stamps_upgrades_downgrades_preserving_all_rows(tmp_path: Path) -> None:
    if not BACKUP_DB.exists():
        pytest.skip("Pre-M1 backup not present")

    copy_path = tmp_path / "live_copy.db"
    shutil.copy2(BACKUP_DB, copy_path)
    before_counts = _table_counts(copy_path)
    assert before_counts["jobs"] == 14
    assert before_counts["user_skills"] == 9

    db_url = f"sqlite:///{copy_path.as_posix()}"
    engine = create_db_engine(db_url)

    # Guardrail: init_db must refuse silent auto-create on pre-Alembic DBs.
    with pytest.raises(RuntimeError, match="alembic_version"):
        init_db(engine)

    cfg = make_alembic_config(db_url)
    command.stamp(cfg, "0001")
    command.upgrade(cfg, "head")

    after_upgrade_counts = _table_counts(copy_path)
    for k, v in before_counts.items():
        assert after_upgrade_counts[k] == v
    assert after_upgrade_counts["resumes"] == 0
    assert after_upgrade_counts["resume_versions"] == 0
    assert after_upgrade_counts["resume_analyses"] == 0

    # Re-run init_db cleanly (should succeed now that alembic_version is present).
    init_db(engine)
    assert _table_counts(copy_path) == after_upgrade_counts

    # Verify new columns exist & have clean defaults.
    insp = inspect(engine)
    assert "related_tools_json" in {c["name"] for c in insp.get_columns("skills")}
    assert "missing_preferred_skills_json" in {c["name"] for c in insp.get_columns("job_matches")}
    assert "period_bucket" in {c["name"] for c in insp.get_columns("skill_demand_records")}
    assert {"resumes", "resume_versions", "resume_analyses"}.issubset(set(insp.get_table_names()))

    # Verify downgrade 0003 -> 0002 -> 0001 -> upgrade head round-trip preserves every original row.
    command.downgrade(cfg, "0002")
    assert "resumes" not in set(inspect(engine).get_table_names())
    command.downgrade(cfg, "0001")
    assert _table_counts(copy_path) == before_counts
    assert "related_tools_json" not in {c["name"] for c in inspect(engine).get_columns("skills")}

    command.upgrade(cfg, "head")
    assert _table_counts(copy_path) == after_upgrade_counts
    assert "related_tools_json" in {c["name"] for c in inspect(engine).get_columns("skills")}
    assert {"resumes", "resume_versions", "resume_analyses"}.issubset(set(inspect(engine).get_table_names()))
