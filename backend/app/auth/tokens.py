"""Create and check JWT access tokens (HS256)."""

import time
import uuid
from dataclasses import dataclass

import jwt

from app.config import JwtSettings

ALGORITHM = "HS256"
ISSUER = "twiggy-genie"
AUDIENCE = "twiggy-genie-api"


class InvalidToken(Exception):
    """The token is malformed, forged, expired or revoked."""


@dataclass(frozen=True)
class Claims:
    user_id: int
    jti: str
    expires_at: int


def create_token(settings: JwtSettings, user_id: int, minutes: int) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + minutes * 60,
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    return jwt.encode(payload, settings.secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(settings: JwtSettings, token: str) -> Claims:
    try:
        payload = jwt.decode(
            token,
            settings.secret.get_secret_value(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "jti", "iat", "exp", "iss", "aud"]},
        )
        return Claims(int(payload["sub"]), str(payload["jti"]), int(payload["exp"]))
    except (jwt.PyJWTError, ValueError, TypeError) as error:
        raise InvalidToken from error
