from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import Settings


def create_pool(settings: Settings) -> ConnectionPool:
    return ConnectionPool(
        kwargs={
            "host": settings.pghost,
            "port": settings.pgport,
            "dbname": settings.pgdatabase,
            "user": settings.pguser,
            "password": settings.pgpassword.get_secret_value(),
            "row_factory": dict_row,
            "autocommit": True,
            "connect_timeout": 5,
            # Every current endpoint only reads. PostgreSQL enforces that here;
            # remove the read-only option when the first write endpoint is added.
            "options": (
                "-c default_transaction_read_only=on "
                f"-c search_path={settings.db_schema}"
            ),
        },
        min_size=1,
        max_size=settings.db_pool_max_size,
        timeout=5,
        open=False,
    )


def get_connection(request: Request) -> Iterator[Connection]:
    with request.app.state.pool.connection() as conn:
        yield conn


DbConnection = Annotated[Connection, Depends(get_connection)]
