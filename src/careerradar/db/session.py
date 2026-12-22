"""Database engine & session lifecycle (SQLite WAL mode, PostgreSQL-ready)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from careerradar.config import PROJECT_ROOT, get_settings
from careerradar.db.models import JobSource, Skill, User, UserProfile, UserSkill
from careerradar.services.skills_taxonomy import (
    DEFAULT_PREFERRED_ROLES,
    USER_PROFILE_SKILL_DOMAINS,
    all_taxonomy_skills,
    normalize_skill_key,
)

_DEFAULT_SOURCES = [
    ("remotive", "Remotive Public API", "public_api"),
    ("arbeitnow", "Arbeitnow Job Board API", "public_api"),
    ("greenhouse", "Greenhouse Public Job Boards", "public_api"),
    ("lever", "Lever Public Postings API", "public_api"),
    ("jsearch", "JSearch (RapidAPI)", "authorized_api"),
]


def _configure_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()


def create_db_engine(db_url: str | None = None) -> Engine:
    url = db_url or get_settings().db_url
    is_sqlite = url.startswith("sqlite")
    if is_sqlite and not url.startswith("sqlite:///:memory:"):
        db_file = Path(url.removeprefix("sqlite:///"))
        db_file.parent.mkdir(parents=True, exist_ok=True)

    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)
    if is_sqlite:
        _configure_sqlite_pragmas(engine)
    return engine


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)
    return _session_factory


def make_alembic_config(db_url: str | None = None) -> Config:
    ini_path = PROJECT_ROOT / "alembic.ini"
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    target_url = db_url or get_settings().db_url
    cfg.set_main_option("sqlalchemy.url", target_url.replace("%", "%%"))
    return cfg


def run_migrations(db_url: str | None = None, revision: str = "head") -> None:
    """Apply versioned Alembic migrations up to `revision` (default: head)."""
    cfg = make_alembic_config(db_url)
    command.upgrade(cfg, revision)


def init_db(engine: Engine | None = None) -> None:
    """Run Alembic migrations (for file/Postgres DBs) and seed default rows idempotently.

    Refuses to silently replace migrations with create_all() for persistent DBs.
    """
    target_engine = engine or get_engine()
    url_str = str(target_engine.url.render_as_string(hide_password=False))

    if ":memory:" in url_str:
        raise ValueError(
            "In-memory SQLite cannot share state with Alembic subprocesses; use a tmp_path file DB."
        )

    existing_tables = set(inspect(target_engine).get_table_names())
    if existing_tables and "alembic_version" not in existing_tables:
        raise RuntimeError(
            "Existing pre-Alembic database detected without 'alembic_version'. "
            "Verify schema against revision 0001 and stamp explicitly (`alembic stamp 0001`) before upgrading."
        )

    run_migrations(url_str, "head")

    factory = sessionmaker(bind=target_engine, expire_on_commit=False, future=True)
    with factory() as session:
        user = session.scalar(select(User).limit(1))
        if user is None:
            user = User(email="local@careerradar.local", name="CareerRadar User")
            session.add(user)
            session.flush()

        existing_sources = {s.slug for s in session.scalars(select(JobSource)).all()}
        for slug, name, access_type in _DEFAULT_SOURCES:
            if slug not in existing_sources:
                session.add(JobSource(slug=slug, name=name, access_type=access_type, is_enabled=True))

        # Idempotently create UserProfile without overwriting existing data.
        profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
        if profile is None:
            session.add(
                UserProfile(
                    user_id=user.id,
                    preferred_roles_json=list(DEFAULT_PREFERRED_ROLES),
                )
            )
        else:
            current_roles = list(profile.preferred_roles_json or [])
            seen_roles = {r.lower() for r in current_roles}
            merged = current_roles + [r for r in DEFAULT_PREFERRED_ROLES if r.lower() not in seen_roles]
            if len(merged) != len(current_roles):
                profile.preferred_roles_json = merged

        # Seed canonical skills catalog (traditional + AI + broader market).
        skills_by_norm = {s.normalized_name: s for s in session.scalars(select(Skill)).all()}
        for spec in all_taxonomy_skills():
            norm = normalize_skill_key(spec["name"])
            if norm not in skills_by_norm:
                skill_row = Skill(
                    name=spec["name"],
                    normalized_name=norm,
                    category=spec["category"],
                    domain_label=spec.get("domain_label", spec["name"]),
                    aliases_json=list(spec.get("aliases") or []),
                    is_ai_skill=bool(spec.get("is_ai_skill")),
                )
                session.add(skill_row)
                session.flush()
                skills_by_norm[norm] = skill_row

        # Link the 9 requested profile skill domains with UNSET proficiency & experience.
        existing_user_skill_ids = set(
            session.scalars(select(UserSkill.skill_id).where(UserSkill.user_id == user.id)).all()
        )
        for spec in USER_PROFILE_SKILL_DOMAINS:
            norm = normalize_skill_key(spec["name"])
            skill_row = skills_by_norm[norm]
            if skill_row.id not in existing_user_skill_ids:
                session.add(
                    UserSkill(
                        user_id=user.id,
                        skill_id=skill_row.id,
                        proficiency_level=None,
                        experience_type=None,
                        is_confirmed=False,
                    )
                )
        session.commit()


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    maker = factory or get_session_factory()
    session = maker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
