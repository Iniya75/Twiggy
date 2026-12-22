"""Serve the MCP server at exactly /mcp inside the web application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.config import McpSettings

PATH = "/mcp"


class _Endpoint:
    """Hands /mcp requests to the MCP application built at startup."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await scope["app"].state.mcp_app(scope, receive, send)


def route() -> Route:
    return Route(PATH, endpoint=_Endpoint())


@asynccontextmanager
async def running(app: Starlette, server: MCPServer, settings: McpSettings) -> AsyncIterator[None]:
    """Build the Streamable HTTP application and keep its session manager running."""
    app.state.mcp_app = server.streamable_http_app(
        streamable_http_path=PATH,
        # No server-side session: every request is authenticated on its own.
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.allowed_hosts,
            allowed_origins=settings.allowed_origins,
        ),
    )
    async with server.session_manager.run():
        yield
