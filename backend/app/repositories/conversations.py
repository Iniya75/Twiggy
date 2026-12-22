"""Conversation and model-usage SQL. Every conversation query is scoped by user id."""

import json
from typing import Any

from pymysql.connections import Connection

from app.database.queries import execute, fetch_all, fetch_one


def create(connection: Connection, user_id: int, state: dict[str, Any]) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO conversations (user_id, messages) VALUES (%s, %s)",
            (user_id, json.dumps(state)),
        )
        return cursor.lastrowid


def get(connection: Connection, user_id: int, conversation_id: int) -> dict[str, Any] | None:
    row = fetch_one(
        connection,
        "SELECT id, messages, created_at, updated_at FROM conversations"
        " WHERE id = %s AND user_id = %s",
        (conversation_id, user_id),
    )
    if row:
        row["messages"] = json.loads(row["messages"])
    return row


def save(connection: Connection, user_id: int, conversation_id: int, state: dict) -> None:
    execute(
        connection,
        "UPDATE conversations SET messages = %s WHERE id = %s AND user_id = %s",
        (json.dumps(state), conversation_id, user_id),
    )


def recent(connection: Connection, user_id: int, limit: int) -> list[dict[str, Any]]:
    return fetch_all(
        connection,
        "SELECT id, JSON_UNQUOTE(JSON_EXTRACT(messages, '$.title')) AS title, created_at,"
        " updated_at FROM conversations WHERE user_id = %s ORDER BY updated_at DESC, id DESC"
        " LIMIT %s",
        (user_id, limit),
    )


def try_lock(connection: Connection, conversation_id: int) -> bool:
    """A named lock, held by this connection until it closes, across all API processes."""
    row = fetch_one(
        connection,
        # Hashed: MySQL limits lock names to 64 characters.
        "SELECT GET_LOCK(SHA2(CONCAT(DATABASE(), ':genie:', %s), 256), 0) AS got",
        (conversation_id,),
    )
    return row["got"] == 1


def log_usage(
    connection: Connection,
    user_id: int,
    conversation_id: int,
    model: str,
    prompt_tokens: int | None,
    output_tokens: int | None,
    latency_ms: int,
    error_code: str | None,
) -> None:
    execute(
        connection,
        "INSERT INTO model_usage_logs (user_id, conversation_id, model, prompt_tokens,"
        " output_tokens, latency_ms, status, error_code)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            user_id,
            conversation_id,
            model,
            prompt_tokens,
            output_tokens,
            latency_ms,
            "error" if error_code else "ok",
            error_code,
        ),
    )
