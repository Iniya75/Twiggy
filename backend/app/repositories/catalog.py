"""Restaurant and dish queries. Every value is a parameter; SQL text is built only from
constants and from the number of placeholders."""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pymysql.connections import Connection

from app.database.queries import fetch_all, fetch_one
from app.guardrails.allergens import KNOWN_ALLERGENS, read_dish_allergens
from app.repositories.search_text import like_pattern, normalise

RESTAURANT_COLUMNS = (
    "r.id, r.name, r.city, r.cuisine, r.description, r.lat, r.lng, r.rating,"
    " r.open_hours, r.is_open, r.price_band, r.description_flagged"
)
DISH_COLUMNS = (
    "d.id, d.restaurant_id, d.name, d.veg_type, d.jain_friendly, d.spice_level,"
    " d.allergens, d.price, d.prep_minutes, d.rating"
)
# The only text ever placed after ORDER BY.
MENU_ORDER = {
    "id": "d.id",
    "price_asc": "d.price ASC, d.id",
    "price_desc": "d.price DESC, d.id",
    "rating_desc": "d.rating DESC, d.id",
    "name_asc": "d.name_search ASC, d.id",
}


@dataclass(frozen=True)
class DishFilter:
    veg_types: tuple[str, ...] | None = None  # () matches nothing
    jain_friendly: bool = False  # True: only dishes marked jain_friendly
    excluded_allergens: tuple[str, ...] = ()
    egg_free: bool = False  # True: nothing that lists egg, whatever its veg_type
    max_price: Decimal | None = None
    spice_min: int | None = None
    spice_max: int | None = None


@dataclass(frozen=True)
class RestaurantFilter:
    city: str | None = None
    cuisine: str | None = None
    min_rating: Decimal | None = None
    is_open: bool | None = None
    text: str | None = None


def dish_conditions(f: DishFilter, alias: str = "d") -> tuple[list[str], list[Any]]:
    parts: list[str] = []
    params: list[Any] = []
    if f.veg_types is not None:
        if f.veg_types:
            parts.append(f"{alias}.veg_type IN ({', '.join(['%s'] * len(f.veg_types))})")
            params.extend(f.veg_types)
        else:
            parts.append("1 = 0")
    if f.jain_friendly:
        parts.append(f"{alias}.jain_friendly = 1")
    if f.excluded_allergens:
        # Keep a dish only if its data is a list of recognised values with no conflict.
        parts.append(
            f"JSON_TYPE({alias}.allergens) = 'ARRAY'"
            f" AND JSON_CONTAINS(CAST(%s AS JSON), {alias}.allergens)"
            f" AND NOT JSON_OVERLAPS({alias}.allergens, CAST(%s AS JSON))"
        )
        params.append(json.dumps(list(KNOWN_ALLERGENS)))
        params.append(json.dumps(list(f.excluded_allergens)))
    if f.egg_free:
        parts.append(f"NOT JSON_CONTAINS({alias}.allergens, JSON_QUOTE('egg'))")
    if f.max_price is not None:
        parts.append(f"{alias}.price <= %s")
        params.append(f.max_price)
    if f.spice_min is not None:  # 0 is a real level, so compare with None
        parts.append(f"{alias}.spice_level >= %s")
        params.append(f.spice_min)
    if f.spice_max is not None:
        parts.append(f"{alias}.spice_level <= %s")
        params.append(f.spice_max)
    return parts, params


def _dish(row: dict[str, Any]) -> dict[str, Any]:
    row["allergens"] = read_dish_allergens(json.loads(row["allergens"])).listed
    row["jain_friendly"] = bool(row["jain_friendly"])
    return row


def _restaurant(row: dict[str, Any]) -> dict[str, Any]:
    row["is_open"] = bool(row["is_open"])
    row["description_flagged"] = bool(row["description_flagged"])
    return row


def search_restaurants(
    connection: Connection, rf: RestaurantFilter, df: DishFilter
) -> list[dict[str, Any]]:
    """Restaurants with at least one dish passing the dish filter, plus aggregates over
    those dishes. ETA, sorting and paging are done by the service."""
    dish_parts, dish_params = dish_conditions(df)
    where = list(dish_parts)
    params: list[Any] = list(dish_params)
    if rf.city:
        where.append("r.city_search = %s")
        params.append(normalise(rf.city))
    if rf.cuisine:
        where.append("r.cuisine_search = %s")
        params.append(normalise(rf.cuisine))
    if rf.min_rating is not None:
        where.append("r.rating >= %s")
        params.append(rf.min_rating)
    if rf.is_open is not None:
        where.append("r.is_open = %s")
        params.append(1 if rf.is_open else 0)
    if rf.text:
        # Restaurant name, or a dish that ALSO passes the dish filter (so a vegetarian
        # user searching "chicken" is not shown a restaurant for a dish they cannot eat).
        sub_parts, sub_params = dish_conditions(df, "dq")
        sub_where = " AND ".join(["dq.restaurant_id = r.id", "dq.name_search LIKE %s", *sub_parts])
        where.append(
            f"(r.name_search LIKE %s OR EXISTS (SELECT 1 FROM dishes dq WHERE {sub_where}))"
        )
        pattern = like_pattern(rf.text)
        params.extend([pattern, pattern, *sub_params])
    sql = (
        f"SELECT {RESTAURANT_COLUMNS}, COUNT(d.id) AS matching_dishes,"
        " MIN(d.prep_minutes) AS min_prep, MIN(d.price) AS min_price"
        " FROM restaurants r JOIN dishes d ON d.restaurant_id = r.id"
        + (f" WHERE {' AND '.join(where)}" if where else "")
        + " GROUP BY r.id"
    )
    return [_restaurant(row) for row in fetch_all(connection, sql, params)]


def get_restaurant(connection: Connection, restaurant_id: str) -> dict[str, Any] | None:
    row = fetch_one(
        connection,
        f"SELECT {RESTAURANT_COLUMNS} FROM restaurants r WHERE r.id = %s",
        (restaurant_id,),
    )
    return _restaurant(row) if row else None


def menu_summary(connection: Connection, restaurant_id: str) -> dict[str, Any]:
    return (
        fetch_one(
            connection,
            "SELECT COUNT(*) AS dish_count, MIN(prep_minutes) AS prep_min, MAX(prep_minutes) AS prep_max,"
            " MIN(price) AS price_min, MAX(price) AS price_max FROM dishes WHERE restaurant_id = %s",
            (restaurant_id,),
        )
        or {}
    )


def get_menu(
    connection: Connection,
    restaurant_id: str,
    df: DishFilter,
    sort: str,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    order = MENU_ORDER[sort]  # KeyError for anything not in the allow-list
    parts, params = dish_conditions(df)
    where = " AND ".join(["d.restaurant_id = %s", *parts])
    base = [restaurant_id, *params]
    total = fetch_one(connection, f"SELECT COUNT(*) AS n FROM dishes d WHERE {where}", base)["n"]
    rows = fetch_all(
        connection,
        f"SELECT {DISH_COLUMNS} FROM dishes d WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s",
        [*base, limit, offset],
    )
    return [_dish(row) for row in rows], int(total)


def get_dishes(
    connection: Connection, restaurant_id: str, dish_ids: list[str]
) -> list[dict[str, Any]]:
    if not dish_ids:
        return []
    marks = ", ".join(["%s"] * len(dish_ids))
    rows = fetch_all(
        connection,
        f"SELECT {DISH_COLUMNS} FROM dishes d WHERE d.restaurant_id = %s AND d.id IN ({marks})",
        [restaurant_id, *dish_ids],
    )
    return [_dish(row) for row in rows]


def get_availability(
    connection: Connection, restaurant_id: str, *, lock: bool = False
) -> dict[str, Any] | None:
    """lock=True takes a shared row lock; use it inside a checkout transaction."""
    row = fetch_one(
        connection,
        "SELECT id, name, is_open, open_hours FROM restaurants WHERE id = %s"
        + (" FOR SHARE" if lock else ""),
        (restaurant_id,),
    )
    if row:
        row["is_open"] = bool(row["is_open"])
    return row
