"""Connector registry for CareerRadar."""

from __future__ import annotations

from careerradar.config import Settings, get_settings
from careerradar.connectors.arbeitnow import ArbeitnowConnector
from careerradar.connectors.base import JobConnector
from careerradar.connectors.greenhouse import GreenhouseConnector
from careerradar.connectors.jsearch import JSearchConnector
from careerradar.connectors.lever import LeverConnector
from careerradar.connectors.remotive import RemotiveConnector


def build_connectors(settings: Settings | None = None) -> dict[str, JobConnector]:
    cfg = settings or get_settings()
    connectors: list[JobConnector] = [
        RemotiveConnector(),
        ArbeitnowConnector(),
        GreenhouseConnector(cfg.target_companies_path),
        LeverConnector(cfg.target_companies_path),
        JSearchConnector(cfg.rapidapi_key),
    ]
    return {c.slug: c for c in connectors}
