"""Bearer verifier for the official MCP SDK. The /mcp server (Phase 6) plugs this in."""

import asyncio

from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.auth.session import authenticate
from app.auth.tokens import AUDIENCE, InvalidToken
from app.config import DatabaseSettings, JwtSettings
from app.database.connection import open_connection


class TwiggyTokenVerifier(TokenVerifier):
    def __init__(self, database: DatabaseSettings, jwt_settings: JwtSettings) -> None:
        self._database = database
        self._jwt = jwt_settings

    def _verify(self, token: str) -> AccessToken | None:
        with open_connection(self._database) as connection:
            try:
                claims = authenticate(connection, self._jwt, token)
            except InvalidToken:
                return None
        return AccessToken(
            token=token,
            client_id=str(claims.user_id),
            subject=str(claims.user_id),
            scopes=[],
            expires_at=claims.expires_at,
            resource=AUDIENCE,
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        return await asyncio.to_thread(self._verify, token)  # PyMySQL is blocking
