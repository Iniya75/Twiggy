"""PyMySQL connection factory."""

from collections.abc import Iterator
from contextlib import contextmanager

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from app.config import DatabaseSettings, load_database_settings

# Duplicate key, lock wait timeout and deadlock: another request got there first.
CONFLICT_ERRORS = {1062, 1205, 1213}


def connect(settings: DatabaseSettings | None = None, *, use_database: bool = True) -> Connection:
    settings = settings or load_database_settings()
    return pymysql.connect(
        host=settings.host,
        port=settings.port,
        user=settings.user,
        password=settings.password.get_secret_value(),
        database=settings.database if use_database else None,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=10,
        init_command="SET time_zone = '+00:00'",
    )


@contextmanager
def open_connection(
    settings: DatabaseSettings | None = None, *, use_database: bool = True
) -> Iterator[Connection]:
    connection = connect(settings, use_database=use_database)
    try:
        yield connection
    finally:
        connection.close()
