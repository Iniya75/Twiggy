"""Registration, login, logout, evaluation users and profiles."""

import uuid
from typing import Any

import pymysql
from pymysql.connections import Connection
from pymysql.constants import ER

from app.auth.passwords import NO_PASSWORD, hash_password, verify_password
from app.auth.tokens import Claims, create_token
from app.config import JwtSettings
from app.database.transaction import transaction
from app.repositories import profiles, revoked_tokens, users
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse
from app.schemas.profile import EvalTokenRequest, Profile, ProfileUpdate


class EmailTaken(Exception):
    pass


class BadCredentials(Exception):
    pass


class ProfileMissing(Exception):
    pass


def _session(settings: JwtSettings, user_id: int) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(settings, user_id, settings.expires_minutes),
        expires_in=settings.expires_minutes * 60,
    )


def signup(connection: Connection, settings: JwtSettings, body: SignupRequest) -> TokenResponse:
    password_hash = hash_password(body.password.get_secret_value())
    try:
        with transaction(connection):
            user_id = users.insert_user(connection, body.email, password_hash)
            profiles.insert_profile(connection, user_id)
    except pymysql.IntegrityError as error:
        if error.args[0] == ER.DUP_ENTRY:
            raise EmailTaken from error
        raise
    return _session(settings, user_id)


def login(connection: Connection, settings: JwtSettings, body: LoginRequest) -> TokenResponse:
    user = users.find_by_email(connection, body.email)
    stored = user["password_hash"] if user else None
    if not verify_password(stored, body.password.get_secret_value()):
        raise BadCredentials
    return _session(settings, user["id"])


def logout(connection: Connection, claims: Claims) -> None:
    with transaction(connection):
        revoked_tokens.revoke(connection, claims.jti, claims.user_id, claims.expires_at)


def create_eval_user(connection: Connection, settings: JwtSettings, body: EvalTokenRequest) -> str:
    email = f"eval-{uuid.uuid4().hex}@eval.invalid"
    with transaction(connection):
        user_id = users.insert_user(connection, email, NO_PASSWORD)
        profiles.insert_profile(connection, user_id)
        profiles.update_profile(
            connection,
            user_id,
            {
                "diet": body.diet,
                "allergens": body.allergens,
                "city": body.city,
                "default_budget": body.budget,
            },
        )
    return create_token(settings, user_id, settings.eval_expires_minutes)


def get_profile(connection: Connection, user_id: int) -> Profile:
    row: dict[str, Any] | None = profiles.get_profile(connection, user_id)
    if row is None:
        raise ProfileMissing
    return Profile(**row)


def update_profile(connection: Connection, user_id: int, body: ProfileUpdate) -> Profile:
    with transaction(connection):
        profiles.update_profile(connection, user_id, body.model_dump(exclude_unset=True))
    return get_profile(connection, user_id)
