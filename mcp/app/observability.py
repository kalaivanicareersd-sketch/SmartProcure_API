"""Structured JSON logging and correlation tracing."""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any


def get_logger(name: str = "smartprocure.mcp") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    logger.info(json.dumps({"event": event, **fields}, default=str))


def ensure_correlation_id(candidate: str | None = None) -> str:
    return candidate.strip() if candidate and candidate.strip() else str(uuid.uuid4())


def strip_sensitive_fields(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(payload)
    ctx = cleaned.get("context")
    if isinstance(ctx, dict) and "user_token" in ctx:
        cleaned["context"] = {k: v for k, v in ctx.items() if k != "user_token"}
    return cleaned


@dataclass
class SpanTimer:
    started_at: float = 0.0

    def __enter__(self) -> "SpanTimer":
        self.started_at = time.perf_counter()
        return self

    def __exit__(self, *_: object) -> None:
        return None

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.started_at) * 1000.0, 2)
