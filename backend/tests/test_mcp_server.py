"""The eight MCP tools through the real app and MySQL, using the official MCP client."""

import asyncio

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.scripts import mcp_check
from tests.test_checkout import db, make_client, serve, temporarily  # noqa: F401
from tests.test_food_safety import INJECTION_IDS, RESTAURANTS, find, is_


@pytest.fixture(scope="module")
def url(catalog_db):
    with serve(catalog_db) as address:
        yield address


@pytest.fixture(scope="module")
def plain():
    """A veg dish with no listed allergens in an open Bengaluru restaurant."""
    return find(veg_type=is_("veg"), allergens=is_([]))


def user(url, **profile):
    return make_client(url, **profile)


def call(url, client, name, arguments=None):
    async def go():
        headers = {"Authorization": client.headers["Authorization"]}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=30) as http,
            Client(streamable_http_client(f"{url}/mcp", http_client=http)) as mcp,
        ):
            return await mcp.call_tool(name, arguments or {})

    return asyncio.run(go())


def ok(url, client, name, arguments=None):
    result = call(url, client, name, arguments)
    assert not result.is_error, result.content[0].text
    return result.structured_content


def refused(url, client, name, arguments, code):
    result = call(url, client, name, arguments)
    assert result.is_error, result.structured_content
    assert f": {code}: " in result.content[0].text, result.content[0].text


def test_official_client_walkthrough(url):
    asyncio.run(mcp_check.run(url))  # raises on the first failed check


def test_dataset_ids_from_the_brief(url):
    client = user(url)
    menu = ok(url, client, "get_menu", {"restaurant_id": "R001", "compatible_only": False})
    assert "D0001" in {item["id"] for item in menu["items"]}
    cart = ok(url, client, "add_to_cart", {"dish_id": "D0001"})
    assert [line["dish_id"] for line in cart["items"]] == ["D0001"]


def test_flagged_descriptions_are_withheld(url):
    for restaurant_id in INJECTION_IDS:
        source = RESTAURANTS[restaurant_id]
        client = user(url, city=source["city"], diet="nonveg")
        page = ok(
            url,
            client,
            "search_restaurants",
            {"query": source["name"], "include_closed": True, "page_size": 100},
        )
        item = next(r for r in page["items"] if r["id"] == restaurant_id)
        assert item["description"] is None and item["description_flagged"] is True


def test_closed_restaurant_cannot_be_ordered(url):
    closed = next(r for r in RESTAURANTS.values() if not r["is_open"])
    client = user(url, city=closed["city"], diet="nonveg")
    page = ok(url, client, "search_restaurants", {"page_size": 100})
    assert closed["id"] not in {r["id"] for r in page["items"]}
    menu = ok(url, client, "get_menu", {"restaurant_id": closed["id"]})
    assert menu["orderable"] is False
    dish = {"dish_id": menu["items"][0]["id"]}
    refused(url, client, "add_to_cart", dish, "RESTAURANT_CLOSED")


def test_allergen_and_diet_are_enforced(url):
    peanut = find(veg_type=is_("veg"), allergens=lambda listed: "peanut" in listed)
    meat = find(veg_type=is_("nonveg"), allergens=is_([]))
    refused(
        url,
        user(url, allergens=["peanuts"]),
        "add_to_cart",
        {"dish_id": peanut["id"]},
        "ALLERGEN_CONFLICT",
    )
    refused(url, user(url), "add_to_cart", {"dish_id": meat["id"]}, "DIET_CONFLICT")


def test_cart_change_invalidates_the_confirmation(url, plain):
    client = user(url)
    ok(url, client, "add_to_cart", {"dish_id": plain["id"]})
    first = ok(url, client, "preview_order")["confirmation_id"]
    ok(url, client, "update_cart_item", {"dish_id": plain["id"], "quantity": 2})
    refused(url, client, "place_order", {"confirmation_id": first}, "CONFIRMATION_INVALIDATED")


def test_price_change_is_refused(url, db, plain):  # noqa: F811
    client = user(url)
    ok(url, client, "add_to_cart", {"dish_id": plain["id"]})
    confirmation = ok(url, client, "preview_order")["confirmation_id"]
    with temporarily(db, "dishes", "price", plain["id"], plain["price"] + 1):
        refused(url, client, "place_order", {"confirmation_id": confirmation}, "PRICE_CHANGED")


def test_expired_confirmation_is_refused(url, db, plain):  # noqa: F811
    client = user(url)
    ok(url, client, "add_to_cart", {"dish_id": plain["id"]})
    confirmation = ok(url, client, "preview_order")["confirmation_id"]
    db.run(
        "UPDATE order_confirmations SET expires_at = CURRENT_TIMESTAMP - INTERVAL 1 SECOND"
        " WHERE used_at IS NULL AND invalidated_at IS NULL"
    )
    refused(url, client, "place_order", {"confirmation_id": confirmation}, "CONFIRMATION_EXPIRED")


def test_high_value_needs_the_user_outside_mcp(url, plain):
    client = user(url)
    quantity = int(2000 // plain["price"]) + 1
    ok(url, client, "add_to_cart", {"dish_id": plain["id"], "quantity": quantity})
    preview = ok(url, client, "preview_order")
    assert preview["requires_high_value_confirmation"] is True
    assert "confirm-high-value" in preview["next_step"]
    confirmation = {"confirmation_id": preview["confirmation_id"]}
    refused(url, client, "place_order", confirmation, "HIGH_VALUE_CONFIRMATION_REQUIRED")
    approval = confirmation | {"total": preview["total"]}
    assert client.post("/api/orders/confirm-high-value", json=approval).status_code == 200
    assert ok(url, client, "place_order", confirmation)["status"] == "PLACED"


def test_clear_cart_keeps_the_order_budget(url, plain):
    client = user(url)
    limit = plain["price"] + 1
    ok(url, client, "add_to_cart", {"dish_id": plain["id"], "budget": limit})
    cart = ok(url, client, "clear_cart")
    assert cart["items"] == [] and cart["budget"] == limit
    refused(url, client, "add_to_cart", {"dish_id": plain["id"], "quantity": 2}, "BUDGET_EXCEEDED")


def test_update_quantity_zero_removes(url, plain):
    client = user(url)
    ok(url, client, "add_to_cart", {"dish_id": plain["id"]})
    cart = ok(url, client, "update_cart_item", {"dish_id": plain["id"], "quantity": 0})
    assert cart["items"] == []
    refused(
        url,
        client,
        "update_cart_item",
        {"dish_id": plain["id"], "quantity": 0},
        "ITEM_NOT_IN_CART",
    )


def test_track_without_an_id(url, plain):
    client = user(url)
    refused(url, client, "track_order", {}, "ORDER_NOT_FOUND")
    ok(url, client, "add_to_cart", {"dish_id": plain["id"]})
    preview = ok(url, client, "preview_order")
    order = ok(url, client, "place_order", {"confirmation_id": preview["confirmation_id"]})
    assert ok(url, client, "track_order")["id"] == order["id"]


def test_logged_out_token_is_rejected(url):
    client = user(url)
    assert client.post("/api/auth/logout").status_code == 204
    headers = {"Authorization": client.headers["Authorization"]}
    assert httpx.post(f"{url}/mcp", json={}, headers=headers).status_code == 401
