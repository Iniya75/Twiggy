"""Settings read from environment variables and the project-root .env file."""

import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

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


LOCAL_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
LOCAL_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")


class McpSettings(BaseModel):
    """Host and Origin values /mcp accepts (protection against DNS rebinding)."""

    allowed_hosts: list[str] = Field(default_factory=lambda: list(LOCAL_HOSTS))
    allowed_origins: list[str] = Field(default_factory=lambda: list(LOCAL_ORIGINS))


def _listed(name: str) -> list[str]:
    return [value.strip() for value in os.getenv(name, "").split(",") if value.strip()]


def load_mcp_settings() -> McpSettings:
    """Local values are always allowed; public names are added to them."""
    load_dotenv(PROJECT_ROOT / ".env")
    return McpSettings(
        allowed_hosts=[*LOCAL_HOSTS, *_listed("MCP_ALLOWED_HOSTS")],
        allowed_origins=[*LOCAL_ORIGINS, *_listed("MCP_ALLOWED_ORIGINS")],
    )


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


class AgentSettings(BaseModel):
    """Genie agent. The "test" provider is deterministic and must be chosen explicitly."""

    model_config = ConfigDict(hide_input_in_errors=True)

    provider: Literal["gemini", "test"] = "gemini"
    api_key: SecretStr | None = None
    model: str = Field(default="gemini-3.8-flash", min_length=1, max_length=100)
    # The agent reaches the commerce tools only through this Streamable HTTP endpoint.
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    timeout_seconds: int = Field(default=60, ge=1, le=300)
    max_model_calls: int = Field(default=8, ge=1, le=20)
    max_tool_calls: int = Field(default=12, ge=1, le=40)


def load_agent_settings() -> AgentSettings:
    load_dotenv(PROJECT_ROOT / ".env")
    names = {
        "provider": "AGENT_PROVIDER",
        "api_key": "GEMINI_API_KEY",
        "model": "GEMINI_MODEL",
        "mcp_url": "AGENT_MCP_URL",
        "timeout_seconds": "AGENT_TIMEOUT_SECONDS",
        "max_model_calls": "AGENT_MAX_MODEL_CALLS",
        "max_tool_calls": "AGENT_MAX_TOOL_CALLS",
    }
    return AgentSettings(**{f: os.environ[e] for f, e in names.items() if os.getenv(e)})
