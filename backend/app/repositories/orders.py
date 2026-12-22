"""Confirmation and order SQL."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pymysql.connections import Connection

from app.database.queries import execute, execute_many, fetch_all, fetch_one


def _last_id(connection: Connection) -> int:
    return int(fetch_one(connection, "SELECT LAST_INSERT_ID() AS id")["id"])


def insert_confirmation(
    connection: Connection,
    user_id: int,
    cart: dict[str, Any],
    token_hash: str,
    snapshot_hash: str,
    snapshot: str,
    total: Decimal,
    request_budget: Decimal | None,
    ttl_seconds: int,
) -> datetime:
    execute(
        connection,
        "INSERT INTO order_confirmations (user_id, cart_id, cart_version, token_hash, cart_hash,"
        " snapshot, total, request_budget, expires_at) VALUES"
        " (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP + INTERVAL %s SECOND)",
        (
            user_id,
            cart["id"],
            cart["version"],
            token_hash,
            snapshot_hash,
            snapshot,
            total,
            request_budget,
            ttl_seconds,
        ),
    )
    return fetch_one(
        connection,
        "SELECT expires_at FROM order_confirmations WHERE id = %s",
        (_last_id(connection),),
    )["expires_at"]


def find_confirmation(
    connection: Connection, user_id: int, token_hash: str
) -> dict[str, Any] | None:
    """Scoped by owner: another user's confirmation looks exactly like a missing one."""
    return fetch_one(
        connection,
        "SELECT id, cart_id, cart_version, cart_hash, snapshot, total, request_budget, used_at,"
        " invalidated_at, high_value_confirmed_at, expires_at <= CURRENT_TIMESTAMP AS expired"
        " FROM order_confirmations WHERE token_hash = %s AND user_id = %s FOR UPDATE",
        (token_hash, user_id),
    )


def invalidate_confirmation(connection: Connection, confirmation_id: int) -> None:
    execute(
        connection,
        "UPDATE order_confirmations SET invalidated_at = CURRENT_TIMESTAMP"
        " WHERE id = %s AND used_at IS NULL",
        (confirmation_id,),
    )


def mark_high_value_confirmed(connection: Connection, confirmation_id: int) -> None:
    execute(
        connection,
        "UPDATE order_confirmations SET high_value_confirmed_at = CURRENT_TIMESTAMP WHERE id = %s",
        (confirmation_id,),
    )


def consume_confirmation(connection: Connection, confirmation_id: int) -> bool:
    return (
        execute(
            connection,
            "UPDATE order_confirmations SET used_at = CURRENT_TIMESTAMP"
            " WHERE id = %s AND used_at IS NULL AND invalidated_at IS NULL",
            (confirmation_id,),
        )
        == 1
    )


def find_by_idempotency_key(
    connection: Connection, user_id: int, key: str
) -> dict[str, Any] | None:
    return fetch_one(
        connection,
        "SELECT o.id, c.token_hash FROM orders o JOIN order_confirmations c"
        " ON c.id = o.confirmation_id WHERE o.user_id = %s AND o.idempotency_key = %s",
        (user_id, key),
    )


def insert_order(connection: Connection, values: tuple, items: list[tuple]) -> int:
    execute(
        connection,
        "INSERT INTO orders (user_id, restaurant_id, confirmation_id, subtotal, delivery_fee,"
        " total, delivery_address, eta_minutes, idempotency_key)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        values,
    )
    order_id = _last_id(connection)
    execute_many(
        connection,
        "INSERT INTO order_items (order_id, dish_id, dish_name, unit_price, quantity)"
        " VALUES (%s, %s, %s, %s, %s)",
        [(order_id, *item) for item in items],
    )
    add_history(connection, order_id, "placed")
    return order_id


def add_history(connection: Connection, order_id: int, status: str) -> None:
    execute(
        connection,
        "INSERT INTO order_status_history (order_id, status) VALUES (%s, %s)",
        (order_id, status),
    )


ORDER_SELECT = (
    "SELECT o.id, o.restaurant_id, r.name AS restaurant_name, o.status, o.subtotal,"
    " o.delivery_fee, o.total, o.delivery_address, o.eta_minutes, o.created_at"
    " FROM orders o JOIN restaurants r ON r.id = o.restaurant_id"
)


def get_order(connection: Connection, user_id: int, order_id: int) -> dict[str, Any] | None:
    return fetch_one(
        connection, ORDER_SELECT + " WHERE o.id = %s AND o.user_id = %s", (order_id, user_id)
    )


def lock_order(connection: Connection, user_id: int, order_id: int) -> dict[str, Any] | None:
    return fetch_one(
        connection,
        "SELECT id, status FROM orders WHERE id = %s AND user_id = %s FOR UPDATE",
        (order_id, user_id),
    )


def list_orders(connection: Connection, user_id: int, limit: int, offset: int) -> list[dict]:
    return fetch_all(
        connection,
        ORDER_SELECT + " WHERE o.user_id = %s ORDER BY o.id DESC LIMIT %s OFFSET %s",
        (user_id, limit, offset),
    )


def items(connection: Connection, order_id: int) -> list[dict[str, Any]]:
    return fetch_all(
        connection,
        "SELECT dish_id, dish_name AS name, unit_price, quantity FROM order_items"
        " WHERE order_id = %s ORDER BY dish_id",
        (order_id,),
    )


def history(connection: Connection, order_id: int) -> list[dict[str, Any]]:
    return fetch_all(
        connection,
        "SELECT status, changed_at FROM order_status_history WHERE order_id = %s ORDER BY id",
        (order_id,),
    )


def set_status(connection: Connection, order_id: int, old: str, new: str) -> bool:
    """Compare-and-set, with the history row in the same transaction."""
    updated = execute(
        connection,
        "UPDATE orders SET status = %s, status_changed_at = CURRENT_TIMESTAMP"
        " WHERE id = %s AND status = %s",
        (new, order_id, old),
    )
    if updated:
        add_history(connection, order_id, new)
    return bool(updated)


def use_read_committed(connection: Connection) -> None:
    """No gap locks, so the worker's scan never blocks the insert of a new order."""
    execute(connection, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")


def next_due(connection: Connection, interval_seconds: int, after_id: int) -> dict[str, Any] | None:
    return fetch_one(
        connection,
        "SELECT id, status FROM orders WHERE id > %s"
        " AND status IN ('placed', 'accepted', 'preparing', 'out_for_delivery')"
        " AND status_changed_at <= CURRENT_TIMESTAMP - INTERVAL %s SECOND"
        " ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED",
        (after_id, interval_seconds),
    )
