"""Check a running Twiggy MCP server with the official MCP Python client.

    python -m app.scripts.mcp_check --url http://localhost:8000

Creates two evaluation users, walks through ordering, and checks isolation and replay.
It places one simulated order and cancels it. Tokens are never printed.
"""

import argparse
import asyncio
import sys
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

REQUIRED = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
)
PROFILE = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru"}


class CheckFailed(Exception):
    pass


def check(condition: bool, label: str) -> None:
    if not condition:
        raise CheckFailed(label)
    print(f"PASS  {label}")


async def call(client: Client, name: str, arguments: dict[str, Any] | None = None) -> Any:
    result = await client.call_tool(name, arguments or {})
    if result.is_error:
        raise CheckFailed(f"{name}: {result.content[0].text}")
    return result.structured_content


async def refused(client: Client, name: str, arguments: dict[str, Any], code: str) -> None:
    result = await client.call_tool(name, arguments)
    text = result.content[0].text if result.content else ""
    check(result.is_error and code in text, f"{name} refused with {code}")


async def token(http: httpx2.AsyncClient, base: str) -> str:
    response = await http.post(f"{base}/api/eval/token", json=PROFILE)
    response.raise_for_status()
    return response.json()["token"]


async def run(base: str) -> None:
    base = base.rstrip("/")
    url = f"{base}/mcp"
    async with httpx2.AsyncClient(timeout=30) as http:
        response = await http.post(url, json={})
        check(response.status_code == 401, "request without a token is rejected (401)")
        first, second = await token(http, base), await token(http, base)

    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {first}"}, timeout=30) as http_a,
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {second}"}, timeout=30) as http_b,
        Client(streamable_http_client(url, http_client=http_a)) as a,
        Client(streamable_http_client(url, http_client=http_b)) as b,
    ):
        tools = {tool.name: tool for tool in (await a.list_tools()).tools}
        check(set(REQUIRED) <= set(tools), "all eight required tools are listed")
        check(
            all(
                tools[n].output_schema and "user_id" not in tools[n].input_schema["properties"]
                for n in REQUIRED
            ),
            "every tool has an output schema and no user_id argument",
        )

        found = await call(a, "search_restaurants", {"sort": "rating_desc"})
        check(bool(found["items"]), "search_restaurants returns restaurants")
        check(all(r["orderable"] for r in found["items"]), "no closed restaurant is listed")
        menu = await call(a, "get_menu", {"restaurant_id": found["items"][0]["id"]})
        check(bool(menu["items"]), "get_menu returns dishes")
        dish = min(menu["items"], key=lambda item: item["price"])

        cart = await call(a, "add_to_cart", {"dish_id": dish["id"]})
        check(cart["total"] >= dish["price"], "add_to_cart uses the database price")
        check(len((await call(a, "view_cart"))["items"]) == 1, "view_cart shows the item")
        check((await call(b, "view_cart"))["items"] == [], "user B cannot see user A's cart")

        preview = await call(a, "preview_order")
        confirmation = {"confirmation_id": preview["confirmation_id"]}
        await refused(b, "place_order", confirmation, "CONFIRMATION_NOT_FOUND")
        order = await call(a, "place_order", confirmation)
        check(order["status"] == "PLACED", "place_order places the confirmed order")
        await refused(a, "place_order", confirmation, "CONFIRMATION_USED")

        wanted = {"order_id": order["id"]}
        check((await call(a, "track_order", wanted))["id"] == order["id"], "track_order works")
        await refused(b, "track_order", wanted, "ORDER_NOT_FOUND")
        await refused(b, "cancel_order", wanted, "ORDER_NOT_FOUND")
        cancelled = await call(a, "cancel_order", wanted)
        check(cancelled["status"] == "CANCELLED", "cancel_order cancels the order")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8000", help="API base URL")
    try:
        asyncio.run(run(parser.parse_args().url))
    except Exception as error:  # noqa: BLE001 (report any failure, including connecting)
        leaf = error
        while isinstance(leaf, BaseExceptionGroup):  # the client wraps errors in groups
            leaf = leaf.exceptions[0]
        print(f"FAIL  {type(leaf).__name__}: {leaf}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
