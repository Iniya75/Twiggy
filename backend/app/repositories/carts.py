"""Cart SQL. Every query is scoped by the authenticated user's id or their own cart id."""

from decimal import Decimal
from typing import Any

from pymysql.connections import Connection

from app.database.queries import execute, fetch_all, fetch_one


def lock_user(connection: Connection, user_id: int) -> None:
    """Serialise one user's cart, preview and placement writes. Call first in a transaction."""
    fetch_one(connection, "SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def checkout_profile(connection: Connection, user_id: int, *, lock: bool) -> dict[str, Any] | None:
    return fetch_one(
        connection,
        "SELECT diet, allergens, city, address, lat, lng, default_budget"
        " FROM user_profiles WHERE user_id = %s" + (" FOR SHARE" if lock else ""),
        (user_id,),
    )


def active_cart(connection: Connection, user_id: int) -> dict[str, Any] | None:
    return fetch_one(
        connection,
        "SELECT id, restaurant_id, version, request_budget FROM carts"
        " WHERE user_id = %s AND status = 'active'",
        (user_id,),
    )


def create_cart(connection: Connection, user_id: int) -> dict[str, Any]:
    execute(connection, "INSERT INTO carts (user_id) VALUES (%s)", (user_id,))
    return active_cart(connection, user_id)


def lines(connection: Connection, cart_id: int) -> dict[str, int]:
    rows = fetch_all(
        connection,
        "SELECT dish_id, quantity FROM cart_items WHERE cart_id = %s ORDER BY dish_id",
        (cart_id,),
    )
    return {row["dish_id"]: row["quantity"] for row in rows}


def dishes(connection: Connection, dish_ids: list[str], *, lock: bool = False) -> dict[str, dict]:
    """Current price and attributes from MySQL: the only source used for money and safety."""
    if not dish_ids:
        return {}
    marks = ", ".join(["%s"] * len(dish_ids))
    rows = fetch_all(
        connection,
        "SELECT id, restaurant_id, name, veg_type, jain_friendly, allergens, price, prep_minutes"
        f" FROM dishes WHERE id IN ({marks})" + (" FOR SHARE" if lock else ""),
        dish_ids,
    )
    return {row["id"]: row for row in rows}


def set_line(connection: Connection, cart_id: int, dish_id: str, quantity: int) -> None:
    execute(
        connection,
        "INSERT INTO cart_items (cart_id, dish_id, quantity) VALUES (%s, %s, %s) AS new"
        " ON DUPLICATE KEY UPDATE quantity = new.quantity",
        (cart_id, dish_id, quantity),
    )


def delete_line(connection: Connection, cart_id: int, dish_id: str) -> None:
    execute(
        connection, "DELETE FROM cart_items WHERE cart_id = %s AND dish_id = %s", (cart_id, dish_id)
    )


def delete_lines(connection: Connection, cart_id: int) -> None:
    execute(connection, "DELETE FROM cart_items WHERE cart_id = %s", (cart_id,))


def changed(connection: Connection, cart_id: int) -> None:
    """After any line change: bump the version, reset an empty cart, void confirmations."""
    execute(
        connection,
        "UPDATE carts SET version = version + 1, restaurant_id = IF(EXISTS("
        "SELECT 1 FROM cart_items WHERE cart_id = %s), restaurant_id, NULL) WHERE id = %s",
        (cart_id, cart_id),
    )
    invalidate_confirmations(connection, cart_id)


def set_restaurant(connection: Connection, cart_id: int, restaurant_id: str) -> None:
    execute(
        connection, "UPDATE carts SET restaurant_id = %s WHERE id = %s", (restaurant_id, cart_id)
    )


def set_budget(connection: Connection, cart_id: int, budget: Decimal | None) -> None:
    execute(connection, "UPDATE carts SET request_budget = %s WHERE id = %s", (budget, cart_id))


def mark_ordered(connection: Connection, cart_id: int) -> None:
    execute(connection, "UPDATE carts SET status = 'ordered' WHERE id = %s", (cart_id,))


def invalidate_confirmations(connection: Connection, cart_id: int) -> None:
    execute(
        connection,
        "UPDATE order_confirmations SET invalidated_at = CURRENT_TIMESTAMP"
        " WHERE cart_id = %s AND used_at IS NULL AND invalidated_at IS NULL",
        (cart_id,),
    )
