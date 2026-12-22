"""The one token check used by both the REST API and MCP."""

from pymysql.connections import Connection

from app.auth.tokens import Claims, InvalidToken, decode_token
from app.config import JwtSettings
from app.repositories import revoked_tokens


def authenticate(connection: Connection, settings: JwtSettings, token: str) -> Claims:
    claims = decode_token(settings, token)
    if not revoked_tokens.is_active_session(connection, claims.user_id, claims.jti):
        raise InvalidToken
    return claims
