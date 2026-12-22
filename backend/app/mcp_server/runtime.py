"""Identity, database access and error mapping shared by every tool."""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

import pymysql
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from pymysql.connections import Connection

from app.commerce import availability
from app.commerce.errors import CommerceError
from app.config import CommerceSettings, DatabaseSettings, EtaSettings
from app.database.connection import CONFLICT_ERRORS, open_connection
from app.services import catalog, pricing

logger = logging.getLogger("twiggy.mcp")
Result = TypeVar("Result")


def tool_error(code: str, message: str, details: dict | None = None) -> ToolError:
    """Every tool failure reads "CODE: message", with JSON details when there are any."""
    suffix = f" {json.dumps(details, default=str)}" if details else ""
    return ToolError(f"{code}: {message}{suffix}")


@dataclass(frozen=True)
class Runtime:
    database: DatabaseSettings
    eta: EtaSettings
    commerce: CommerceSettings

    @property
    def pricing(self) -> pricing.Settings:
        return pricing.Settings(self.commerce, self.eta)

    async def run(self, operation: Callable[[Connection, int], Result]) -> Result:
        """Run operation(connection, user_id) off the event loop (PyMySQL is blocking).

        The verified bearer token is the only source of user_id. No tool has an argument
        for it.
        """
        token = get_access_token()
        if token is None:
            raise tool_error("NOT_AUTHENTICATED", "Not authenticated")
        user_id = int(token.subject)

        def execute() -> Result:
            with open_connection(self.database) as connection:
                return operation(connection, user_id)

        try:
            return await asyncio.to_thread(execute)
        except CommerceError as error:
            raise tool_error(error.code, error.message, error.details) from None
        except availability.RestaurantClosed as error:
            raise tool_error("RESTAURANT_CLOSED", str(error)) from None
        except (availability.RestaurantNotFound, catalog.RestaurantNotFound):
            raise tool_error("RESTAURANT_NOT_FOUND", "Restaurant not found") from None
        except catalog.DestinationUnavailable:
            raise tool_error(
                "DESTINATION_UNAVAILABLE", "Set a city in your profile to estimate delivery"
            ) from None
        except pymysql.MySQLError as error:
            if error.args and error.args[0] in CONFLICT_ERRORS:
                raise tool_error("CONFLICT", "Conflicting request; check state and retry") from None
            logger.error("database error: %s", type(error).__name__)
            raise tool_error("SERVICE_UNAVAILABLE", "Database unavailable") from None
