"""Settings read from environment variables and the project-root .env file."""

import os
import re
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class DatabaseSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=3306, ge=1, le=65535)
    user: str
    password: SecretStr
    database: str = "twiggy_genie"

    @field_validator("database")
    @classmethod
    def safe_identifier(cls, value: str) -> str:
        # The name is placed in CREATE DATABASE, which cannot take a parameter.
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", value):
            raise ValueError("database name may contain only letters, digits and _")
        return value


def load_database_settings() -> DatabaseSettings:
    load_dotenv(PROJECT_ROOT / ".env")
    names = ("host", "port", "user", "password", "database")
    values = {n: os.environ[f"MYSQL_{n.upper()}"] for n in names if os.getenv(f"MYSQL_{n.upper()}")}
    missing = [f"MYSQL_{n.upper()}" for n in ("user", "password") if n not in values]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)}. Add them to .env.")
    return DatabaseSettings(**values)


class JwtSettings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    secret: SecretStr
    expires_minutes: int = Field(default=60, ge=1, le=10080)
    # Longer, so that an automated evaluation run does not outlive its token.
    eval_expires_minutes: int = Field(default=1440, ge=1, le=10080)

    @field_validator("secret")
    @classmethod
    def long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return value


def load_jwt_settings() -> JwtSettings:
    load_dotenv(PROJECT_ROOT / ".env")
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("Missing settings: JWT_SECRET. Add it to .env.")
    names = {
        "expires_minutes": "JWT_EXPIRES_MINUTES",
        "eval_expires_minutes": "JWT_EVAL_EXPIRES_MINUTES",
    }
    values = {field: os.environ[env] for field, env in names.items() if os.getenv(env)}
    return JwtSettings(secret=secret, **values)


class EtaSettings(BaseModel):
    """Delivery ETA assumptions. See docs/ETA.md."""

    # Average door-to-door courier speed over a straight-line (Haversine) distance.
    travel_speed_kmph: float = Field(default=20.0, gt=0, le=120)


class CommerceSettings(BaseModel):
    """Checkout and order-simulator settings."""

    delivery_fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=10, decimal_places=2)
    confirmation_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    # Totals strictly above this need a second, separate confirmation.
    # Configuration may lower the threshold, never raise it above 2000.
    high_value_threshold: Decimal = Field(default=Decimal(2000), gt=0, le=2000)
    simulator_interval_seconds: int = Field(default=30, ge=0, le=86400)
    simulator_poll_seconds: float = Field(default=2.0, gt=0, le=60)


def load_commerce_settings() -> CommerceSettings:
    load_dotenv(PROJECT_ROOT / ".env")
    values = {
        name: os.environ[name.upper()]
        for name in CommerceSettings.model_fields
        if os.getenv(name.upper())
    }
    return CommerceSettings(**values)


def load_eta_settings() -> EtaSettings:
    load_dotenv(PROJECT_ROOT / ".env")
    speed = os.getenv("TRAVEL_SPEED_KMPH")
    return EtaSettings(travel_speed_kmph=speed) if speed else EtaSettings()
