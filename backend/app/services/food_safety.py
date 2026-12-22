"""Build a Food Safety Passport from current database rows. Read-only."""

import json

from pymysql.connections import Connection

from app.commerce.errors import CommerceError
from app.database.transaction import transaction
from app.repositories import carts, profiles
from app.safety.passport import assess
from app.schemas.food_safety import Passport


def passport(connection: Connection, user_id: int, dish_id: str) -> Passport:
    with transaction(connection):
        dish = carts.dishes(connection, [dish_id]).get(dish_id)
        if dish is None:
            raise CommerceError("DISH_NOT_FOUND", "Dish not found", 404)
        profile = profiles.get_catalog_profile(connection, user_id)
    jain = dish["jain_friendly"]
    raw = dish["allergens"]
    return assess(
        dish_id=dish["id"],
        dish_name=dish["name"],
        restaurant_id=dish["restaurant_id"],
        veg_type=dish["veg_type"],
        jain_friendly=None if jain is None else bool(jain),
        dish_allergens=None if raw is None else json.loads(raw),
        diet=profile["diet"],
        allergens=profile["allergens"],
    )
