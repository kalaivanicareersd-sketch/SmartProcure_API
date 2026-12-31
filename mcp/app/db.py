"""PostgreSQL connection helper for the 24-table SmartProcure database."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Iterator
import psycopg
from psycopg.rows import dict_row

from app.config import settings


def get_connection() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(
        host=settings.pghost,
        port=settings.pgport,
        dbname=settings.pgdatabase,
        user=settings.pguser,
        password=settings.pgpassword,
        row_factory=dict_row,
    )


@contextmanager
def db_cursor() -> Iterator[psycopg.Cursor[dict[str, Any]]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            yield cur


def to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)
