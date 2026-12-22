"""Application settings loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CAREERRADAR_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    db_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'careerradar.db').as_posix()}"
    log_level: str = "INFO"
    default_country: str = "in"
    cache_ttl_minutes: int = 360
    timezone: str = "Asia/Kolkata"

    # External API keys (accept bare standard names as well as CAREERRADAR_-prefixed names)
    rapidapi_key: str = Field(
        default="",
        validation_alias=AliasChoices("RAPIDAPI_KEY", "CAREERRADAR_RAPIDAPI_KEY"),
    )
    hunter_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("HUNTER_API_KEY", "CAREERRADAR_HUNTER_API_KEY"),
    )

    target_companies_path: Path = PROJECT_ROOT / "config" / "target_companies.json"
    resumes_dir: Path = PROJECT_ROOT / "data" / "resumes"
    max_resume_bytes: int = 5 * 1024 * 1024  # 5 MB default upload limit

    def model_post_init(self, __context: object) -> None:
        # Resolve relative sqlite:///data/... paths against PROJECT_ROOT.
        if self.db_url.startswith("sqlite:///") and not self.db_url.startswith("sqlite:///:memory:"):
            raw_path = self.db_url.removeprefix("sqlite:///")
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                resolved = (PROJECT_ROOT / candidate).resolve()
                self.db_url = f"sqlite:///{resolved.as_posix()}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
