"""Preview, high-value confirmation and atomic order placement.

The confirmation id is random, stored only as a SHA-256 hash, owned by one user, short
lived, single use and tied to an exact snapshot of the cart and its prices.
"""

import json
import secrets
from decimal import Decimal
from typing import Any

from pymysql.connections import Connection

from app.commerce.errors import CommerceError
from app.database.transaction import transaction
from app.guardrails.budget import effective_budget
from app.repositories import carts, orders
from app.schemas.commerce import (
    ALLERGEN_NOTICE,
    SIMULATION_NOTICE,
    HighValueOut,
    PreviewOut,
    Validation,
)
from app.services import cart as cart_service
from app.services import pricing

# Failures after which the confirmation can never be used, even if values change back.
VOIDING = {"PRICE_CHANGED", "CONFIRMATION_STALE"}


def preview(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    budget: Decimal | None,
) -> PreviewOut:
    token = secrets.token_urlsafe(32)
    cart_service.tighten_budget(connection, user_id, budget)
    with transaction(connection):
        carts.lock_user(connection, user_id)
        cart = carts.active_cart(connection, user_id)
        quantities = carts.lines(connection, cart["id"]) if cart else {}
        if not quantities:
            raise CommerceError("CART_EMPTY", "Your cart is empty", 422)
        quote = pricing.quote(
            connection,
            settings,
            user_id,
            quantities,
            cart["restaurant_id"],
            request_budget=cart["request_budget"],
            lock=True,
        )
        for problem in quote.problems:
            raise problem
        snapshot = quote.snapshot()
        carts.invalidate_confirmations(connection, cart["id"])  # one live preview per cart
        expires_at = orders.insert_confirmation(
            connection,
            user_id,
            cart,
            pricing.digest(token),
            pricing.digest(snapshot),
            snapshot,
            quote.total,
            cart["request_budget"],
            settings.commerce.confirmation_ttl_seconds,
        )
    high = quote.total > settings.commerce.high_value_threshold
    # Only a user with no dependent restriction can reach here with an unverified item.
    checked = (
        "NEEDS_VERIFICATION"
        if any(i.safety_status == "NEEDS_VERIFICATION" for i in quote.items)
        else "PASSED_METADATA_CHECKS"
    )
    return PreviewOut(
        **quote.public(),
        confirmation_id=token,
        expires_at=expires_at,
        delivery_address=quote.address,
        dietary_validation=Validation(
            status=checked,
            profile_diet=quote.profile["diet"],
            note="Based on the catalogue's veg_type and jain_friendly fields.",
        ),
        allergen_validation=Validation(
            status=checked,
            profile_allergens=quote.profile["allergens"],
            note=ALLERGEN_NOTICE,
        ),
        requires_high_value_confirmation=high,
        notices=[SIMULATION_NOTICE],
    )


def _live_confirmation(connection: Connection, user_id: int, token: str) -> dict[str, Any]:
    row = orders.find_confirmation(connection, user_id, pricing.digest(token))
    if row is None:
        raise CommerceError("CONFIRMATION_NOT_FOUND", "Unknown confirmation id", 404)
    if row["used_at"]:
        raise CommerceError("CONFIRMATION_USED", "This confirmation was already used")
    if row["invalidated_at"]:
        raise CommerceError(
            "CONFIRMATION_INVALIDATED", "The cart or a newer preview replaced this confirmation"
        )
    if row["expired"]:
        raise CommerceError("CONFIRMATION_EXPIRED", "This confirmation expired; preview again")
    return row


def confirm_high_value(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    token: str,
    total: Decimal,
) -> HighValueOut:
    """Records the second approval as server state. No boolean flag can stand in for it."""
    with transaction(connection):
        carts.lock_user(connection, user_id)
        row = _live_confirmation(connection, user_id, token)
        if row["total"] <= settings.commerce.high_value_threshold:
            raise CommerceError(
                "HIGH_VALUE_NOT_REQUIRED", "This order does not need a second confirmation"
            )
        if total != row["total"]:
            raise CommerceError("TOTAL_MISMATCH", "The total does not match the preview", 422)
        orders.mark_high_value_confirmed(connection, row["id"])
    return HighValueOut(status="HIGH_VALUE_CONFIRMED", total=row["total"])


def _verify_snapshot(quote: pricing.Quote, row: dict[str, Any]) -> str:
    snapshot = quote.snapshot()
    if pricing.digest(snapshot) == row["cart_hash"]:
        return snapshot
    before = {i[0]: i[3] for i in json.loads(row["snapshot"])["items"]}
    changed = [i.dish_id for i in quote.items if before.get(i.dish_id) != f"{i.unit_price:.2f}"]
    if changed:
        raise CommerceError(
            "PRICE_CHANGED", "Prices changed since the preview; preview again", dish_ids=changed
        )
    raise CommerceError("CONFIRMATION_STALE", "Order details changed; preview again")


def place_order(
    connection: Connection,
    settings: pricing.Settings,
    user_id: int,
    token: str,
    idempotency_key: str | None,
) -> tuple[int, bool]:
    """Returns (order id, replayed). Everything below commits together or not at all."""
    row = None
    try:
        with transaction(connection):
            carts.lock_user(connection, user_id)  # concurrent attempts now run one at a time
            if idempotency_key and (
                earlier := orders.find_by_idempotency_key(connection, user_id, idempotency_key)
            ):
                if earlier["token_hash"] != pricing.digest(token):
                    raise CommerceError(
                        "IDEMPOTENCY_KEY_REUSED",
                        "That Idempotency-Key was used for a different order",
                    )
                return earlier["id"], True

            row = _live_confirmation(connection, user_id, token)
            cart = carts.active_cart(connection, user_id)
            if not cart or (cart["id"], cart["version"]) != (row["cart_id"], row["cart_version"]):
                raise CommerceError("CONFIRMATION_STALE", "The cart changed; preview again")
            quote = pricing.quote(
                connection,
                settings,
                user_id,
                carts.lines(connection, cart["id"]),
                cart["restaurant_id"],
                request_budget=effective_budget(row["request_budget"], cart["request_budget"]),
                lock=True,
            )
            # Safety and availability first, then the price snapshot, then the budget.
            for problem in quote.problems:
                if problem.code != "BUDGET_EXCEEDED":
                    raise problem
            _verify_snapshot(quote, row)
            for problem in quote.problems:
                raise problem
            if (
                quote.total > settings.commerce.high_value_threshold
                and not row["high_value_confirmed_at"]
            ):
                raise CommerceError(
                    "HIGH_VALUE_CONFIRMATION_REQUIRED",
                    "This total needs a second, explicit confirmation",
                    total=float(quote.total),
                )

            if not orders.consume_confirmation(connection, row["id"]):
                raise CommerceError("CONFIRMATION_USED", "This confirmation was already used")
            order_id = orders.insert_order(
                connection,
                (
                    user_id,
                    cart["restaurant_id"],
                    row["id"],
                    quote.subtotal,
                    quote.delivery_fee,
                    quote.total,
                    quote.address,
                    quote.eta.total_minutes,
                    idempotency_key,
                ),
                [(i.dish_id, i.name, i.unit_price, i.quantity) for i in quote.items],
            )
            carts.mark_ordered(connection, cart["id"])
            return order_id, False
    except CommerceError as error:
        if row and error.code in VOIDING:
            with transaction(connection):
                orders.invalidate_confirmation(connection, row["id"])
        raise
