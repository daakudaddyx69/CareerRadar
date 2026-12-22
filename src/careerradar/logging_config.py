"""Structured logging with automatic secret redaction.

Important for stdio MCP servers: always log to stderr, never stdout.
"""

from __future__ import annotations

import logging
import re
import sys

_SECRET_PATTERNS = [
    re.compile(r"(X-RapidAPI-Key['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9_\-]{8,})", re.IGNORECASE),
    re.compile(r"(api[_-]?key['\"]?\s*[:=]\s*['\"]?)([^&\s'\"]{8,})", re.IGNORECASE),
    re.compile(r"(Bearer\s+)([A-Za-z0-9._\-]{10,})", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """Redact API keys, query-string api_key params, and bearer tokens from any text."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(r"\1***REDACTED***", redacted)
    return redacted


class SecretRedactingFilter(logging.Filter):
    """Mask API keys and tokens if they ever appear in log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_secrets(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("careerradar")
    if logger.handlers:
        return logger

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    handler.addFilter(SecretRedactingFilter())

    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.addHandler(handler)
    logger.propagate = False
    return logger
