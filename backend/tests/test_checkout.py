"""Phase 4: cart, preview, placement, lifecycle. Real HTTP server, real MySQL, official data.

Tests that change prices, availability or time do so only in the temporary database.
"""

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal


import httpx
import pytest
import uvicorn

from app.config import CommerceSettings, EtaSettings, JwtSettings
from app.database.connection import open_connection
from app.database.queries import execute, fetch_all
from app.database.transaction import transaction
from app.main import create_app
from app.services.orders import advance_due

JWT = JwtSettings(secret="test-only-secret-" + "x" * 32)


@contextmanager
def serve(database, commerce=None):
    app = create_app(database, JWT, EtaSettings(), commerce or CommerceSettings())
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive(), "server did not start"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


@pytest.fixture(scope="module")
def url(catalog_db):
    with serve(catalog_db) as address:
        yield address


@pytest.fixture(scope="module")
def db(catalog_db):
    class Db:
        settings = catalog_db

        def all(self, sql, *params):
            with open_connection(catalog_db) as connection:
                return fetch_all(connection, sql, params)

        def one(self, sql, *params):
            return self.all(sql, *params)[0]

        def run(self, sql, *params):
            with open_connection(catalog_db) as connection, transaction(connection):
                return execute(connection, sql, params)

    return Db()


@contextmanager
def temporarily(db, table, column, row_id, value):
    old = db.one(f"SELECT {column} AS v FROM {table} WHERE id = %s", row_id)["v"]
    db.run(f"UPDATE {table} SET {column} = %s WHERE id = %s", value, row_id)
    try:
        yield
    finally:
        db.run(f"UPDATE {table} SET {column} = %s WHERE id = %s", old, row_id)


DISHES = (
    "SELECT d.id, d.price, d.restaurant_id FROM dishes d JOIN restaurants r"
    " ON r.id = d.restaurant_id WHERE r.city = 'Bengaluru' AND r.is_open = %s"
    " AND d.veg_type = %s AND JSON_LENGTH(d.allergens) = 0 ORDER BY d.id"
)


@pytest.fixture(scope="module")
def dish(db):
    return db.all(DISHES, 1, "veg")[0]


@pytest.fixture(scope="module")
def second(db, dish):
    rows = db.all(DISHES, 1, "veg")
    return next(r for r in rows if r["restaurant_id"] == dish["restaurant_id"] and r != dish)


def make_client(url, diet="veg", allergens=(), city="Bengaluru", budget=None):
    body = {"diet": diet, "allergens": list(allergens), "city": city}
    if budget is not None:
        body["budget"] = budget
    token = httpx.post(f"{url}/api/eval/token", json=body).json()["token"]
    return httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30)


def add(client, dish_id, quantity=1):
    return client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": quantity})


def preview(client, **body):
    return client.post("/api/orders/preview", json=body)


def place(client, confirmation, key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/api/orders", json={"confirmation_id": confirmation}, headers=headers)


def ready(url, dish, quantity=1, **profile):
    client = make_client(url, **profile)
    assert add(client, dish["id"], quantity).status_code == 200
    body = preview(client)
    assert body.status_code == 200, body.text
    return client, body.json()


def order_count(client):
    return len(client.get("/api/orders").json()["items"])


def code(response):
    return response.json()["code"]


# ---- access -----------------------------------------------------------------------------

ROUTES = [
    ("get", "/api/cart"),
    ("post", "/api/cart/items"),
    ("patch", "/api/cart/items/D0001"),
    ("delete", "/api/cart/items/D0001"),
    ("post", "/api/cart/clear"),
    ("post", "/api/orders/preview"),
    ("post", "/api/orders/confirm-high-value"),
    ("post", "/api/orders"),
    ("get", "/api/orders"),
    ("get", "/api/orders/1"),
    ("post", "/api/orders/1/cancel"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_needs_a_token(url, method, path):
    assert httpx.request(method, url + path).status_code == 401


# ---- cart -------------------------------------------------------------------------------


def test_cart_add_update_remove_clear(url, dish, second):
    client = make_client(url)
    add(client, dish["id"])
    cart = add(client, dish["id"], 2).json()
    price = int(dish["price"])
    assert cart["items"][0]["quantity"] == 3 and cart["items"][0]["unit_price"] == price
    assert cart["total"] == 3 * price and cart["delivery_fee"] == 0
    assert cart["issues"] == [] and cart["eta"]["total_minutes"] > 0

    add(client, second["id"])
    updated = client.patch(f"/api/cart/items/{dish['id']}", json={"quantity": 1}).json()
    assert updated["subtotal"] == price + int(second["price"])
    assert len(client.delete(f"/api/cart/items/{dish['id']}").json()["items"]) == 1
    empty = client.post("/api/cart/clear").json()
    assert empty["items"] == [] and empty["restaurant"] is None


@pytest.mark.parametrize("quantity", [0, -1, 51, 1.5, "2", True])
def test_invalid_quantity(url, dish, quantity):
    assert add(make_client(url), dish["id"], quantity).status_code == 422


def test_client_cannot_send_a_price_and_quantity_is_capped(url, dish):
    client = make_client(url)
    body = {"dish_id": dish["id"], "quantity": 1, "price": 1}
    assert client.post("/api/cart/items", json=body).status_code == 422
    assert add(client, dish["id"], 50).status_code == 200
    assert code(add(client, dish["id"])) == "QUANTITY_LIMIT"


def test_one_restaurant_per_cart(url, db, dish):
    other = next(r for r in db.all(DISHES, 1, "veg") if r["restaurant_id"] != dish["restaurant_id"])
    client = make_client(url)
    add(client, dish["id"])
    assert code(add(client, other["id"])) == "DIFFERENT_RESTAURANT"


def test_carts_are_private(url, dish):
    owner, other = make_client(url), make_client(url)
    add(owner, dish["id"])
    assert other.get("/api/cart").json()["items"] == []
    path = f"/api/cart/items/{dish['id']}"
    assert other.patch(path, json={"quantity": 9}).status_code == 404
    assert other.delete(path).status_code == 404
    assert owner.get("/api/cart").json()["items"][0]["quantity"] == 1


def test_guardrails_on_add(url, db, dish):
    vegan_off = db.all(DISHES, 1, "nonveg")[0]
    assert code(add(make_client(url), vegan_off["id"])) == "DIET_CONFLICT"
    allergic = db.one(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
        " WHERE r.city = 'Bengaluru' AND r.is_open AND d.veg_type = 'veg'"
        " AND JSON_CONTAINS(d.allergens, '\"dairy\"') LIMIT 1"
    )
    assert code(add(make_client(url, allergens=["milk"]), allergic["id"])) == "ALLERGEN_CONFLICT"
    closed = db.all(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
        " WHERE NOT r.is_open AND d.veg_type = 'veg' LIMIT 1"
    )[0]
    assert code(add(make_client(url), closed["id"])) == "RESTAURANT_CLOSED"
    assert code(add(make_client(url, city="Pune"), dish["id"])) == "OUTSIDE_DELIVERY_CITY"
    assert code(add(make_client(url), "D9999")) == "DISH_NOT_FOUND"


def test_undeclared_profile_cannot_check_out(url, dish):
    token = httpx.post(
        f"{url}/api/auth/signup",
        json={"email": "new-checkout@example.com", "password": "a long password"},
    ).json()["access_token"]
    client = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"})
    assert code(add(client, dish["id"])) == "CITY_REQUIRED"
    client.patch("/api/profile", json={"city": "Bengaluru"})
    assert add(client, dish["id"]).status_code == 200
    assert code(preview(client)) == "PROFILE_INCOMPLETE"


# ---- preview and placement --------------------------------------------------------------


def test_preview_and_place(url, db, dish):
    client, quote = ready(url, dish, 2)
    assert quote["total"] == 2 * int(dish["price"]) and quote["expires_at"].endswith("Z")
    assert quote["allergen_validation"]["status"] == "PASSED_METADATA_CHECKS"
    assert "not a real address" in quote["delivery_address"]
    assert quote["requires_high_value_confirmation"] is False
    stored = db.one(
        "SELECT TIMESTAMPDIFF(SECOND, created_at, expires_at) AS ttl, token_hash, snapshot"
        " FROM order_confirmations ORDER BY id DESC LIMIT 1"
    )
    assert stored["ttl"] == 300 and quote["confirmation_id"] not in stored["token_hash"]

    response = place(client, quote["confirmation_id"])
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PLACED" and order["total"] == quote["total"]
    assert [h["status"] for h in order["history"]] == ["PLACED"]
    assert order["cancellable"] and "Simulated" in order["notice"]
    assert client.get("/api/cart").json()["items"] == []
    # The order keeps the price it was placed at.
    with temporarily(db, "dishes", "price", dish["id"], Decimal(999)):
        later = client.get(f"/api/orders/{order['id']}").json()
    assert later["items"][0]["unit_price"] == int(dish["price"])


def test_place_needs_a_real_confirmation(url, dish):
    client = make_client(url)
    add(client, dish["id"])
    assert client.post("/api/orders", json={}).status_code == 422
    assert code(place(client, "x" * 43)) == "CONFIRMATION_NOT_FOUND"
    assert code(preview(make_client(url))) == "CART_EMPTY"


def test_wrong_user_cannot_use_confirmation_or_see_order(url, dish):
    owner, quote = ready(url, dish)
    thief, _ = ready(url, dish)
    assert code(place(thief, quote["confirmation_id"])) == "CONFIRMATION_NOT_FOUND"
    order_id = place(owner, quote["confirmation_id"]).json()["id"]
    assert thief.get(f"/api/orders/{order_id}").status_code == 404
    assert thief.post(f"/api/orders/{order_id}/cancel").status_code == 404
    assert thief.get("/api/orders").json()["items"] == []
    assert owner.get(f"/api/orders/{order_id}").json()["status"] == "PLACED"


def test_reuse_and_idempotency(url, dish):
    client, quote = ready(url, dish)
    first = place(client, quote["confirmation_id"], "retry-key-1")
    again = place(client, quote["confirmation_id"], "retry-key-1")
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["id"] == again.json()["id"]
    assert code(place(client, quote["confirmation_id"])) == "CONFIRMATION_USED"
    assert code(place(client, quote["confirmation_id"], "another-key")) == "CONFIRMATION_USED"
    add(client, dish["id"])
    fresh = preview(client).json()["confirmation_id"]
    assert code(place(client, fresh, "retry-key-1")) == "IDEMPOTENCY_KEY_REUSED"
    assert order_count(client) == 1


def test_expired_confirmation(url, db, dish):
    client, quote = ready(url, dish)
    db.run(
        "UPDATE order_confirmations SET expires_at = CURRENT_TIMESTAMP - INTERVAL 1 SECOND"
        " ORDER BY id DESC LIMIT 1"
    )
    assert code(place(client, quote["confirmation_id"])) == "CONFIRMATION_EXPIRED"
    assert order_count(client) == 0


def test_configured_expiry_and_fee(catalog_db, dish):
    settings = CommerceSettings(confirmation_ttl_seconds=1, delivery_fee=Decimal("25.50"))
    with serve(catalog_db, settings) as address:
        client, quote = ready(address, dish)
        assert quote["delivery_fee"] == 25.5 and quote["total"] == int(dish["price"]) + 25.5
        time.sleep(2.1)
        assert code(place(client, quote["confirmation_id"])) == "CONFIRMATION_EXPIRED"


@pytest.mark.parametrize("change", ["add", "update", "remove", "clear", "new_preview"])
def test_cart_change_voids_confirmation(url, dish, second, change):
    client, quote = ready(url, dish)
    path = f"/api/cart/items/{dish['id']}"
    {
        "add": lambda: add(client, second["id"]),
        "update": lambda: client.patch(path, json={"quantity": 2}),
        "remove": lambda: client.delete(path),
        "clear": lambda: client.post("/api/cart/clear"),
        "new_preview": lambda: preview(client),
    }[change]()
    assert code(place(client, quote["confirmation_id"])) == "CONFIRMATION_INVALIDATED"
    assert order_count(client) == 0


def test_price_change_voids_confirmation_for_good(url, db, dish):
    client, quote = ready(url, dish)
    with temporarily(db, "dishes", "price", dish["id"], dish["price"] + 1):
        response = place(client, quote["confirmation_id"])
        assert code(response) == "PRICE_CHANGED" and response.json()["dish_ids"] == [dish["id"]]
    # Restoring the old price does not revive it.
    assert code(place(client, quote["confirmation_id"])) == "CONFIRMATION_INVALIDATED"
    assert order_count(client) == 0


def test_restaurant_closing_after_preview(url, db, dish):
    client, quote = ready(url, dish)
    with temporarily(db, "restaurants", "is_open", dish["restaurant_id"], 0):
        assert code(place(client, quote["confirmation_id"])) == "RESTAURANT_CLOSED"
        assert code(preview(client)) == "RESTAURANT_CLOSED"
        assert client.delete(f"/api/cart/items/{dish['id']}").status_code == 200


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"allergens": ["soy"]}, None),
        ({"diet": "jain"}, None),
        ({"address": "12 Example Road"}, "CONFIRMATION_STALE"),
        ({"city": "Pune"}, "OUTSIDE_DELIVERY_CITY"),
        ({"default_budget": 1}, "BUDGET_EXCEEDED"),
    ],
)
def test_profile_is_rechecked_at_placement(url, db, change, expected):
    # A dish that lists soy and is not Jain friendly, so both rechecks can trigger.
    target = db.one(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"
        " WHERE r.city = 'Bengaluru' AND r.is_open AND d.veg_type = 'veg'"
        " AND NOT d.jain_friendly AND JSON_CONTAINS(d.allergens, '\"soy\"') ORDER BY d.id LIMIT 1"
    )
    client, quote = ready(url, target)
    assert client.patch("/api/profile", json=change).status_code == 200
    expected = expected or ("ALLERGEN_CONFLICT" if "allergens" in change else "DIET_CONFLICT")
    assert code(place(client, quote["confirmation_id"])) == expected
    assert order_count(client) == 0


def test_budget(url, dish):
    price = int(dish["price"])
    client = make_client(url, budget=price)
    add(client, dish["id"])
    assert preview(client).status_code == 200  # exactly the budget is allowed
    assert code(preview(client, budget=price - 1)) == "BUDGET_EXCEEDED"
    assert code(add(client, dish["id"])) == "BUDGET_EXCEEDED"  # refused at the cart
    assert client.get("/api/cart").json()["items"][0]["quantity"] == 1
    # The tighter limit sent with a preview stays in force; a larger one cannot loosen it.
    assert code(preview(client)) == "BUDGET_EXCEEDED"
    assert code(preview(client, budget=100000)) == "BUDGET_EXCEEDED"


def test_high_value_needs_a_separate_confirmation(url, dish):
    quantity = int(2000 // dish["price"]) + 1
    client, quote = ready(url, dish, quantity)
    token, total = quote["confirmation_id"], quote["total"]
    assert quote["requires_high_value_confirmation"] is True and total > 2000
    assert code(place(client, token)) == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    flagged = {"confirmation_id": token, "high_value_confirmed": True}
    assert client.post("/api/orders", json=flagged).status_code == 422  # no boolean bypass

    confirm = "/api/orders/confirm-high-value"
    wrong = client.post(confirm, json={"confirmation_id": token, "total": total - 1})
    assert code(wrong) == "TOTAL_MISMATCH"
    body = {"confirmation_id": token, "total": total}
    assert make_client(url).post(confirm, json=body).status_code == 404
    assert client.post(confirm, json=body).status_code == 200
    assert place(client, token).status_code == 201


@pytest.mark.parametrize(("total", "needed"), [("2000", False), ("2000.01", True)])
def test_high_value_boundary(catalog_db, dish, total, needed):
    fee = Decimal(total) - dish["price"]
    with serve(catalog_db, CommerceSettings(delivery_fee=fee)) as address:
        client, quote = ready(address, dish)
        assert quote["requires_high_value_confirmation"] is needed
        assert place(client, quote["confirmation_id"]).status_code == (409 if needed else 201)


# ---- concurrency ------------------------------------------------------------------------


def together(count, action):
    barrier = threading.Barrier(count)

    def one(number):
        barrier.wait()
        return action(number)

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(one, range(count)))


@pytest.mark.parametrize("key", [None, "same-key-123"])
def test_concurrent_placement_creates_one_order(url, db, dish, key):
    client, quote = ready(url, dish)
    results = together(8, lambda _: place(client, quote["confirmation_id"], key))
    statuses = sorted(r.status_code for r in results)
    assert statuses == ([200] * 7 + [201] if key else [201] + [409] * 7)
    assert order_count(client) == 1


def test_concurrent_cart_adds_lose_nothing(url, dish):
    client = make_client(url)
    results = together(8, lambda _: add(client, dish["id"]))
    assert [r.status_code for r in results] == [200] * 8
    assert client.get("/api/cart").json()["items"][0]["quantity"] == 8


def race_change_against_placement(client, confirmation, dish_id):
    return together(2, lambda n: place(client, confirmation) if n == 0 else add(client, dish_id))


def test_cart_change_racing_placement(url, dish):
    for _ in range(5):
        client, quote = ready(url, dish)
        placed, changed = race_change_against_placement(
            client, quote["confirmation_id"], dish["id"]
        )
        assert changed.status_code == 200
        orders = client.get("/api/orders").json()["items"]
        cart = client.get("/api/cart").json()["items"]
        if placed.status_code == 201:  # order first: the extra item starts a new cart
            assert orders[0]["total"] == int(dish["price"]) and cart[0]["quantity"] == 1
        else:  # change first: nothing was ordered
            assert code(placed) == "CONFIRMATION_INVALIDATED"
            assert orders == [] and cart[0]["quantity"] == 2


# ---- lifecycle --------------------------------------------------------------------------


def new_order(url, dish):
    client, quote = ready(url, dish)
    return client, place(client, quote["confirmation_id"]).json()["id"]


def step(db, interval=0):
    with open_connection(db.settings) as connection:
        return advance_due(connection, interval)


def status(client, order_id):
    return client.get(f"/api/orders/{order_id}").json()["status"]


def test_worker_walks_the_lifecycle(url, db, dish):
    client, order_id = new_order(url, dish)
    step(db, interval=3600)
    assert status(client, order_id) == "PLACED"  # not due yet
    for expected in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        step(db)
        assert status(client, order_id) == expected
    step(db)
    order = client.get(f"/api/orders/{order_id}").json()
    assert [h["status"] for h in order["history"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]
    assert code(client.post(f"/api/orders/{order_id}/cancel")) == "NOT_CANCELLABLE"


@pytest.mark.parametrize(("steps", "allowed"), [(0, True), (1, True), (2, False), (3, False)])
def test_cancellation_policy(url, db, dish, steps, allowed):
    client, order_id = new_order(url, dish)
    for _ in range(steps):
        step(db)
    response = client.post(f"/api/orders/{order_id}/cancel")
    assert response.status_code == (200 if allowed else 409)
    if allowed:
        body = response.json()
        assert body["status"] == "CANCELLED" and body["estimated_delivery_at"] is None
        step(db)
        assert status(client, order_id) == "CANCELLED"
        assert client.post(f"/api/orders/{order_id}/cancel").status_code == 409


def test_two_workers_and_a_cancel_stay_consistent(url, db, dish):
    client, order_id = new_order(url, dish)
    step(db)  # ACCEPTED: still cancellable, and due to move on
    together(
        3,
        lambda n: client.post(f"/api/orders/{order_id}/cancel") if n == 0 else step(db, 0),
    )
    order = client.get(f"/api/orders/{order_id}").json()
    seen = [h["status"] for h in order["history"]]
    assert seen[-1] == order["status"] and len(seen) == len(set(seen))
    if "CANCELLED" in seen:
        assert seen[-1] == "CANCELLED"



def test_worker_process_runs_and_stops_cleanly(url, db, dish):
    client, order_id = new_order(url, dish)
    settings = db.settings
    env = {
        "MYSQL_HOST": settings.host,
        "MYSQL_PORT": str(settings.port),
        "MYSQL_USER": settings.user,
        "MYSQL_PASSWORD": settings.password.get_secret_value(),
        "MYSQL_DATABASE": settings.database,
        "SIMULATOR_INTERVAL_SECONDS": "0",
        "SIMULATOR_POLL_SECONDS": "0.1",
    }

    worker = subprocess.Popen(
        [sys.executable, "-m", "app.simulator.worker"],
        env=os.environ | env,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=(
            subprocess.CREATE_NEW_PROCESS_GROUP
            if sys.platform == "win32"
            else 0
        ),
    )

    log = ""
    try:
        deadline = time.time() + 15
        while status(client, order_id) != "DELIVERED" and time.time() < deadline:
            time.sleep(0.1)

        assert status(client, order_id) == "DELIVERED"

    finally:
        if worker.poll() is None:
            if sys.platform == "win32":
                worker.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                worker.terminate()

        try:
            _, log = worker.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
            _, log = worker.communicate()
            raise AssertionError(
                f"Worker did not shut down gracefully. Log:\n{log}"
            )

    assert "stopped" in log

    if sys.platform != "win32":
        assert worker.returncode == 0