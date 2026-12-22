"""Cart changes. Each one is a transaction that first locks the user's row."""

from pymysql.connections import Connection

from app.commerce.availability import require_orderable
from app.commerce.errors import CommerceError
from app.database.transaction import transaction
from app.repositories import carts, catalog
from app.schemas.commerce import ALLERGEN_NOTICE, SIMULATION_NOTICE, CartOut, Issue
from app.services import pricing

MAX_QUANTITY = 50


def view(connection: Connection, settings: pricing.Settings, user_id: int) -> CartOut:
    with transaction(connection):
        cart = carts.active_cart(connection, user_id)
        quantities = carts.lines(connection, cart["id"]) if cart else {}
        quote = pricing.quote(
            connection, settings, user_id, quantities, cart and cart["restaurant_id"]
        )
    return CartOut(
        **quote.public(),
        issues=[Issue(code=p.code, detail=p.message) for p in quote.problems],
        notices=[ALLERGEN_NOTICE, SIMULATION_NOTICE],
    )


def _check_dish(connection: Connection, user_id: int, dish_id: str) -> str:
    """Availability, city, diet and allergens. Returns the dish's restaurant id."""
    dish = carts.dishes(connection, [dish_id], lock=True).get(dish_id)
    if dish is None:
        raise CommerceError("DISH_NOT_FOUND", "Dish not found", 404)
    restaurant_id = dish["restaurant_id"]
    require_orderable(connection, restaurant_id, lock=True)
    profile = pricing.load_profile(connection, user_id, lock=True)
    if wrong_city := pricing.city_problem(
        profile, catalog.get_restaurant(connection, restaurant_id)
    ):
        raise wrong_city
    for problem in pricing.dish_problems(profile, dish):
        raise problem
    return restaurant_id


def add_item(connection: Connection, user_id: int, dish_id: str, quantity: int) -> None:
    with transaction(connection):
        carts.lock_user(connection, user_id)
        restaurant_id = _check_dish(connection, user_id, dish_id)
        cart = carts.active_cart(connection, user_id) or carts.create_cart(connection, user_id)
        if cart["restaurant_id"] not in (None, restaurant_id):
            raise CommerceError(
                "DIFFERENT_RESTAURANT",
                "Your cart has dishes from another restaurant; clear it first",
                restaurant_id=cart["restaurant_id"],
            )
        total = carts.lines(connection, cart["id"]).get(dish_id, 0) + quantity
        if total > MAX_QUANTITY:
            raise CommerceError(
                "QUANTITY_LIMIT", f"At most {MAX_QUANTITY} of one dish per order", 422
            )
        carts.set_restaurant(connection, cart["id"], restaurant_id)
        carts.set_line(connection, cart["id"], dish_id, total)
        carts.changed(connection, cart["id"])


def _own_line(connection: Connection, user_id: int, dish_id: str) -> int:
    cart = carts.active_cart(connection, user_id)
    if not cart or dish_id not in carts.lines(connection, cart["id"]):
        raise CommerceError("ITEM_NOT_IN_CART", "That item is not in your cart", 404)
    return cart["id"]


def update_item(connection: Connection, user_id: int, dish_id: str, quantity: int) -> None:
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart_id = _own_line(connection, user_id, dish_id)
        _check_dish(connection, user_id, dish_id)
        carts.set_line(connection, cart_id, dish_id, quantity)
        carts.changed(connection, cart_id)


def remove_item(connection: Connection, user_id: int, dish_id: str) -> None:
    """Removing is always allowed, including from a restaurant that has since closed."""
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart_id = _own_line(connection, user_id, dish_id)
        carts.delete_line(connection, cart_id, dish_id)
        carts.changed(connection, cart_id)


def clear(connection: Connection, user_id: int) -> None:
    with transaction(connection):
        carts.lock_user(connection, user_id)
        if cart := carts.active_cart(connection, user_id):
            carts.delete_lines(connection, cart["id"])
            carts.changed(connection, cart["id"])
