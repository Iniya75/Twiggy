"""Single rule for 'may this restaurant take an order'.

The official dataset says restaurants with is_open = false must not take orders. open_hours
is returned to clients for information but is NOT used to decide, because the dataset's
README makes is_open the rule and the tests must not depend on the clock.

Phase 4 calls require_orderable on every cart change, on preview and again inside the
placement transaction (lock=True).
"""

from typing import Any

from pymysql.connections import Connection

from app.repositories import catalog


class RestaurantNotFound(Exception):
    pass


class RestaurantClosed(Exception):
    def __init__(self, restaurant_id: str) -> None:
        super().__init__(f"{restaurant_id} is closed and cannot take orders")
        self.restaurant_id = restaurant_id


def is_orderable(restaurant: dict[str, Any]) -> bool:
    return bool(restaurant["is_open"])


def require_orderable(
    connection: Connection, restaurant_id: str, *, lock: bool = False
) -> dict[str, Any]:
    restaurant = catalog.get_availability(connection, restaurant_id, lock=lock)
    if restaurant is None:
        raise RestaurantNotFound(restaurant_id)
    if not is_orderable(restaurant):
        raise RestaurantClosed(restaurant_id)
    return restaurant
