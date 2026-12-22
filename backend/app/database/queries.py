"""Small parameterized query helpers. SQL text must be a constant, never user input."""

from collections.abc import Sequence
from typing import Any

from pymysql.connections import Connection

Params = Sequence[Any]


def fetch_all(connection: Connection, sql: str, params: Params = ()) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(sql, tuple(params) or None)
        return list(cursor.fetchall())


def fetch_one(connection: Connection, sql: str, params: Params = ()) -> dict[str, Any] | None:
    rows = fetch_all(connection, sql, params)
    return rows[0] if rows else None


def execute(connection: Connection, sql: str, params: Params = ()) -> int:
    with connection.cursor() as cursor:
        return cursor.execute(sql, tuple(params) or None)


def execute_many(connection: Connection, sql: str, rows: Sequence[Params]) -> None:
    if rows:
        with connection.cursor() as cursor:
            cursor.executemany(sql, rows)
