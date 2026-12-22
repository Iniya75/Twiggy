"""Tracking, cancellation and the simulated status lifecycle."""

from datetime import timedelta

from pymysql.connections import Connection

from app.commerce.errors import CommerceError
from app.database.transaction import transaction
from app.repositories import orders
from app.schemas.commerce import OrderOut, OrderPage, OrderSummary

NEXT_STATUS = {
    "placed": "accepted",
    "accepted": "preparing",
    "preparing": "out_for_delivery",
    "out_for_delivery": "delivered",
}
# Policy: cancel only before the kitchen starts preparing.
CANCELLABLE = {"placed", "accepted"}


def _not_found() -> CommerceError:
    return CommerceError("ORDER_NOT_FOUND", "Order not found", 404)


def get(connection: Connection, user_id: int, order_id: int) -> OrderOut:
    with transaction(connection):  # one consistent read of order and history
        row = orders.get_order(connection, user_id, order_id)
        if row is None:
            raise _not_found()
        items = orders.items(connection, order_id)
        history = orders.history(connection, order_id)
    status = row.pop("status")
    estimate = None
    if status != "cancelled" and row["eta_minutes"] is not None:
        estimate = row["created_at"] + timedelta(minutes=row["eta_minutes"])
    return OrderOut(
        **row,
        status=status.upper(),
        estimated_delivery_at=estimate,
        cancellable=status in CANCELLABLE,
        items=items,
        history=[h | {"status": h["status"].upper()} for h in history],
    )


def list_page(connection: Connection, user_id: int, page: int, page_size: int) -> OrderPage:
    with transaction(connection):
        rows = orders.list_orders(connection, user_id, page_size, (page - 1) * page_size)
    return OrderPage(
        items=[OrderSummary(**(row | {"status": row["status"].upper()})) for row in rows],
        page=page,
        page_size=page_size,
    )


def cancel(connection: Connection, user_id: int, order_id: int) -> OrderOut:
    with transaction(connection):
        row = orders.lock_order(connection, user_id, order_id)  # also blocks the worker
        if row is None:
            raise _not_found()
        if row["status"] not in CANCELLABLE:
            raise CommerceError(
                "NOT_CANCELLABLE", f"An order that is {row['status'].upper()} cannot be cancelled"
            )
        orders.set_status(connection, order_id, row["status"], "cancelled")
    return get(connection, user_id, order_id)


def advance_due(connection: Connection, interval_seconds: int) -> int:
    """Move each due order forward one step, one short transaction per order."""
    orders.use_read_committed(connection)
    advanced, last_id = 0, 0
    while True:
        with transaction(connection):
            row = orders.next_due(connection, interval_seconds, last_id)
            if row is None:
                return advanced
            last_id = row["id"]
            advanced += orders.set_status(
                connection, row["id"], row["status"], NEXT_STATUS[row["status"]]
            )
