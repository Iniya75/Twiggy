"""The closed-restaurant rule, against real imported data."""

import json

import pytest

from app.commerce.availability import (
    RestaurantClosed,
    RestaurantNotFound,
    is_orderable,
    require_orderable,
)
from app.database.connection import open_connection
from app.database.transaction import transaction
from tests.conftest import OFFICIAL

RESTAURANTS = json.loads((OFFICIAL / "restaurants.json").read_text(encoding="utf-8"))
CLOSED = sorted(r["id"] for r in RESTAURANTS if not r["is_open"])
OPEN = sorted(r["id"] for r in RESTAURANTS if r["is_open"])


def test_dataset_has_nine_closed_restaurants():
    assert len(CLOSED) == 9


def test_every_closed_restaurant_is_refused_and_every_open_one_allowed(catalog_db):
    with open_connection(catalog_db) as connection:
        for restaurant_id in CLOSED:
            with pytest.raises(RestaurantClosed):
                require_orderable(connection, restaurant_id)
        for restaurant_id in OPEN:
            assert require_orderable(connection, restaurant_id)["id"] == restaurant_id


def test_unknown_restaurant(catalog_db):
    with open_connection(catalog_db) as connection, pytest.raises(RestaurantNotFound):
        require_orderable(connection, "R999")


def test_check_works_with_a_row_lock_inside_a_transaction(catalog_db):
    with open_connection(catalog_db) as connection:
        with transaction(connection):
            assert require_orderable(connection, "R001", lock=True)["is_open"] is True
        with pytest.raises(RestaurantClosed), transaction(connection):
            require_orderable(connection, CLOSED[0], lock=True)


def test_open_hours_do_not_decide_availability():
    overnight = next(r for r in RESTAURANTS if r["open_hours"] == "18:00-02:00" and r["is_open"])
    assert is_orderable({"is_open": overnight["is_open"]}) is True
    assert is_orderable({"is_open": 0}) is False
