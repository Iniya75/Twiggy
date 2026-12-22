"""Tokens against the official MCP SDK's bearer middleware over real Streamable HTTP.

The server here is a test fixture with one probe tool. The product /mcp server is Phase 6.
"""

import asyncio
import socket
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings

from app.auth.mcp_verifier import TwiggyTokenVerifier
from app.main import create_app
from app.scripts.migrate import migrate
from tests.test_auth import EVAL, JWT, bearer


@pytest.fixture
def servers(test_db):
    migrate(test_db)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"
    mcp = MCPServer(
        "auth-probe",
        token_verifier=TwiggyTokenVerifier(test_db, JWT),
        auth=AuthSettings(
            issuer_url="http://127.0.0.1", resource_server_url=url, validate_token_resource=False
        ),
    )

    @mcp.tool()
    def whoami() -> str:
        return get_access_token().subject

    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "probe server did not start"
        time.sleep(0.02)
    with TestClient(create_app(test_db, JWT)) as api:
        yield api, url
    server.should_exit = True
    thread.join(timeout=10)


async def call_whoami(url, token):
    async with (
        httpx2.AsyncClient(headers=bearer(token)) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        result = await client.call_tool("whoami", {})
        return result.content[0].text


def test_eval_token_is_accepted_by_mcp_and_identifies_the_user(servers):
    api, url = servers
    first = api.post("/api/eval/token", json=EVAL).json()["token"]
    second = api.post("/api/eval/token", json=EVAL).json()["token"]
    a = asyncio.run(call_whoami(url, first))
    b = asyncio.run(call_whoami(url, second))
    assert a.isdigit() and b.isdigit() and a != b


def test_mcp_rejects_missing_invalid_and_logged_out_tokens(servers):
    api, url = servers
    token = api.post("/api/eval/token", json=EVAL).json()["token"]
    assert api.post("/api/auth/logout", headers=bearer(token)).status_code == 204
    for headers in ({}, bearer("garbage"), bearer(token)):
        assert httpx.post(url, json={}, headers=headers).status_code == 401
