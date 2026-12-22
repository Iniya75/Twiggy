"""get_food_safety_passport through the official MCP client over Streamable HTTP.

The server is built here because the application's /mcp endpoint is Phase 6.
"""

import asyncio
import socket
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings

from app.auth.mcp_verifier import TwiggyTokenVerifier
from app.mcp_server import food_safety
from tests.test_checkout import JWT, make_client, serve
from tests.test_food_safety import find, has, is_


@pytest.fixture(scope="module")
def servers(catalog_db):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"
    mcp = MCPServer(
        "food-safety-test",
        token_verifier=TwiggyTokenVerifier(catalog_db, JWT),
        auth=AuthSettings(
            issuer_url="http://127.0.0.1", resource_server_url=url, validate_token_resource=False
        ),
    )
    food_safety.register(mcp, catalog_db)
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "MCP server did not start"
        time.sleep(0.02)
    with serve(catalog_db) as api:
        yield api, url
    server.should_exit = True
    thread.join(timeout=10)


def token(api, **profile):
    return make_client(api, **profile).headers["Authorization"]


async def session(url, authorization, action):
    async with (
        httpx2.AsyncClient(headers={"Authorization": authorization}) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        return await action(client)


def call(url, authorization, arguments):
    async def action(client):
        return await client.call_tool("get_food_safety_passport", arguments)

    return asyncio.run(session(url, authorization, action))


def test_tool_is_listed_with_only_a_dish_id(servers):
    api, url = servers

    async def action(client):
        return await client.list_tools()

    tools = asyncio.run(session(url, token(api), action)).tools
    assert [t.name for t in tools] == ["get_food_safety_passport"]
    assert list(tools[0].input_schema["properties"]) == ["dish_id"]
    assert "status" in tools[0].output_schema["properties"]


def test_tool_uses_the_token_owners_profile(servers):
    api, url = servers
    dish = find(allergens=has("peanut"), veg_type=is_("veg"))
    allergic = call(url, token(api, allergens=["peanut"]), {"dish_id": dish["id"]})
    other = call(url, token(api), {"dish_id": dish["id"]})
    # An extra argument cannot switch identity or drop the allergy.
    spoof = {"dish_id": dish["id"], "user_id": 1, "allergens": []}
    smuggled = call(url, token(api, allergens=["peanut"]), spoof)
    assert smuggled.is_error or smuggled.structured_content["status"] == "REJECTED_ALLERGEN"
    assert allergic.structured_content["status"] == "REJECTED_ALLERGEN"
    assert other.structured_content["status"] == "PASSED_METADATA_CHECKS"


@pytest.mark.parametrize("arguments", [{}, {"dish_id": "R001"}, {"dish_id": "D9999"}])
def test_tool_reports_bad_arguments_as_errors(servers, arguments):
    api, url = servers
    assert call(url, token(api), arguments).is_error


def test_tool_rejects_missing_token(servers):
    _, url = servers
    assert httpx.post(url, json={}).status_code == 401
