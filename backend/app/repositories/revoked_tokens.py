from pymysql.connections import Connection

from app.database.queries import execute, fetch_one


def revoke(connection: Connection, jti: str, user_id: int, expires_at: int) -> None:
    execute(connection, "DELETE FROM revoked_tokens WHERE expires_at < CURRENT_TIMESTAMP")
    execute(
        connection,
        "INSERT INTO revoked_tokens (jti, user_id, expires_at)"
        " VALUES (%s, %s, FROM_UNIXTIME(%s)) ON DUPLICATE KEY UPDATE jti = jti",
        (jti, user_id, expires_at),
    )


def is_active_session(connection: Connection, user_id: int, jti: str) -> bool:
    """True if the user still exists and this token has not been logged out."""
    row = fetch_one(
        connection,
        "SELECT 1 AS ok FROM users u WHERE u.id = %s"
        " AND NOT EXISTS (SELECT 1 FROM revoked_tokens r WHERE r.jti = %s)",
        (user_id, jti),
    )
    return row is not None
