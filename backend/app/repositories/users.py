from typing import Any

from pymysql.connections import Connection

from app.database.queries import execute, fetch_one


def insert_user(connection: Connection, email: str, password_hash: str) -> int:
    execute(
        connection,
        "INSERT INTO users (email, password_hash) VALUES (%s, %s)",
        (email, password_hash),
    )
    return int(fetch_one(connection, "SELECT LAST_INSERT_ID() AS id")["id"])


def find_by_email(connection: Connection, email: str) -> dict[str, Any] | None:
    return fetch_one(connection, "SELECT id, password_hash FROM users WHERE email = %s", (email,))
