"""Cart changes. Each one is a transaction that first locks the user's row.

A budget stated for the current order is saved first, in its own transaction, so it stays in
force even when the change that carried it is rejected.
"""

from decimal import Decimal

from pymysql.connections import Connection

from app.commerce.availability import require_orderable
from app.commerce.errors import CommerceError
from app.database.transaction import transaction
from app.guardrails.budget import effective_budget
from app.repositories import carts, catalog
from app.schemas.commerce import ALLERGEN_NOTICE, SIMULATION_NOTICE, CartOut, Issue
from app.services import pricing

MAX_QUANTITY = 50


def view(connection: Connection, settings: pricing.Settings, user_id: int) -> CartOut:
    with transaction(connection):
        cart = carts.active_cart(connection, user_id)
        quantities = carts.lines(connection, cart["id"]) if cart else {}
        quote = pricing.quote(
            connection,
            settings,
            user_id,
            quantities,
            cart and cart["restaurant_id"],
            request_budget=cart and cart["request_budget"],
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


def tighten_budget(connection: Connection, user_id: int, budget: Decimal | None) -> None:
    """Keep the lower of the saved order limit and the new one. Never raises a limit."""
    if budget is None:
        return
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart = carts.active_cart(connection, user_id) or carts.create_cart(connection, user_id)
        limit = effective_budget(cart["request_budget"], budget)
        if limit != cart["request_budget"]:
            carts.set_budget(connection, cart["id"], limit)
            carts.changed(connection, cart["id"])  # any earlier preview is now out of date


def set_budget(connection: Connection, user_id: int, budget: Decimal | None) -> None:
    """The user's explicit choice: the only way to raise or remove an order limit."""
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart = carts.active_cart(connection, user_id) or carts.create_cart(connection, user_id)
        carts.set_budget(connection, cart["id"], budget)
        carts.changed(connection, cart["id"])


def _check_budget(
    connection: Connection, settings: pricing.Settings, user_id: int, cart_id: int
) -> None:
    """Raise (and so roll back) if the cart as it now stands is over the limit."""
    quantities = carts.lines(connection, cart_id)
    rows = carts.dishes(connection, list(quantities), lock=True)
    subtotal = sum((rows[d]["price"] * n for d, n in quantities.items()), Decimal(0))
    profile = pricing.load_profile(connection, user_id)
    cart = carts.active_cart(connection, user_id)
    budget = effective_budget(profile["default_budget"], cart["request_budget"])
    if over := pricing.budget_problem(subtotal + settings.commerce.delivery_fee, budget):
        raise over


def add_item(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    dish_id: str,
    quantity: int,
    budget: Decimal | None = None,
) -> None:
    tighten_budget(connection, user_id, budget)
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
        _check_budget(connection, settings, user_id, cart["id"])
        carts.changed(connection, cart["id"])


def _own_line(connection: Connection, user_id: int, dish_id: str) -> int:
    cart = carts.active_cart(connection, user_id)
    if not cart or dish_id not in carts.lines(connection, cart["id"]):
        raise CommerceError("ITEM_NOT_IN_CART", "That item is not in your cart", 404)
    return cart["id"]


def update_item(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    dish_id: str,
    quantity: int,
    budget: Decimal | None = None,
) -> None:
    tighten_budget(connection, user_id, budget)
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart_id = _own_line(connection, user_id, dish_id)
        _check_dish(connection, user_id, dish_id)
        increased = quantity > carts.lines(connection, cart_id)[dish_id]
        carts.set_line(connection, cart_id, dish_id, quantity)
        if increased:  # reducing is always allowed, so an over-budget cart can be fixed
            _check_budget(connection, settings, user_id, cart_id)
        carts.changed(connection, cart_id)


def remove_item(connection: Connection, user_id: int, dish_id: str) -> None:
    """Removing is always allowed, including from a restaurant that has since closed."""
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart_id = _own_line(connection, user_id, dish_id)
        carts.delete_line(connection, cart_id, dish_id)
        carts.changed(connection, cart_id)


def clear(connection: Connection, user_id: int, *, keep_budget: bool = False) -> None:
    with transaction(connection):
        carts.lock_user(connection, user_id)
        if cart := carts.active_cart(connection, user_id):
            carts.delete_lines(connection, cart["id"])
            if not keep_budget:  # a direct user clear starts the order over
                carts.set_budget(connection, cart["id"], None)
            carts.changed(connection, cart["id"])


def replace_item(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    dish_id: str,
    replacement_id: str,
) -> None:
    """Swap one line, keeping its quantity. Any failed check rolls the whole swap back."""
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart_id = _own_line(connection, user_id, dish_id)
        quantities = carts.lines(connection, cart_id)
        if replacement_id in quantities:
            raise CommerceError("ALREADY_IN_CART", "That dish is already in your cart")
        restaurant_id = _check_dish(connection, user_id, replacement_id)
        if restaurant_id != carts.active_cart(connection, user_id)["restaurant_id"]:
            raise CommerceError("DIFFERENT_RESTAURANT", "Choose a dish from the same restaurant")
        carts.delete_line(connection, cart_id, dish_id)
        carts.set_line(connection, cart_id, replacement_id, quantities[dish_id])
        _check_budget(connection, settings, user_id, cart_id)
        carts.changed(connection, cart_id)
