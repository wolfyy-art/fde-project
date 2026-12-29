"""
app/observability/logging_config.py

Structured JSON logging configuration that masks PII and avoids logging
secrets, tokens, or raw document payloads.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from app.security.masking import mask_pii


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with basic PII masking."""

    def format(self, record: logging.LogRecord) -> str:
        message = mask_pii(record.getMessage())
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logger once with either JSON or plain-text output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    if log_format.strip().lower() == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )

    root.handlers.clear()
    root.addHandler(handler)
