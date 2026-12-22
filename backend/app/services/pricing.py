"""Price a cart from current database rows and apply every checkout rule.

Used by the cart view (report problems), preview and placement (refuse on problems).
"""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pymysql.connections import Connection

from app.commerce.availability import is_orderable
from app.commerce.errors import CommerceError
from app.config import CommerceSettings, EtaSettings
from app.eta.calculator import estimate_eta
from app.eta.destinations import Destination, resolve_destination
from app.guardrails.allergens import read_dish_allergens
from app.guardrails.budget import effective_budget, exceeds
from app.guardrails.diet import blocking_unknowns, classify_dish
from app.repositories import carts, catalog
from app.repositories.search_text import normalise
from app.safety.passport import status_for
from app.schemas.catalog import DestinationOut, EtaOut
from app.schemas.commerce import Line, RestaurantRef


@dataclass(frozen=True)
class Settings:
    commerce: CommerceSettings
    eta: EtaSettings


def load_profile(connection: Connection, user_id: int, *, lock: bool = False) -> dict[str, Any]:
    profile = carts.checkout_profile(connection, user_id, lock=lock)
    if profile is None:
        raise CommerceError("PROFILE_MISSING", "Profile not found", 404)
    if profile["allergens"] is not None:
        profile["allergens"] = json.loads(profile["allergens"])
    return profile


def city_problem(profile: dict[str, Any], restaurant: dict[str, Any]) -> CommerceError | None:
    if not profile["city"]:
        return CommerceError("CITY_REQUIRED", "Set a city in your profile first", 422)
    if normalise(profile["city"]) != normalise(restaurant["city"]):
        return CommerceError(
            "OUTSIDE_DELIVERY_CITY",
            f"{restaurant['name']} is in {restaurant['city']}, not {profile['city']}",
            422,
        )
    return None


def _dish_allergens(dish: dict[str, Any]) -> object:
    return None if dish["allergens"] is None else json.loads(dish["allergens"])


def _jain_friendly(dish: dict[str, Any]) -> bool | None:
    return None if dish["jain_friendly"] is None else bool(dish["jain_friendly"])


def _classify(profile: dict[str, Any], dish: dict[str, Any]) -> tuple[str, list[str]]:
    return classify_dish(
        profile["diet"],
        profile["allergens"],
        veg_type=dish["veg_type"],
        jain_friendly=_jain_friendly(dish),
        dish_allergens=_dish_allergens(dish),
    )


def dish_problems(profile: dict[str, Any], dish: dict[str, Any]) -> list[CommerceError]:
    _, reasons = _classify(profile, dish)
    conflict = f"{dish['name']} conflicts with your profile"
    unverified = f"{dish['name']} cannot be verified against your profile"
    problems = []
    for code, message, matches in (
        ("ALLERGEN_CONFLICT", conflict, [r for r in reasons if r.startswith("contains_")]),
        ("DIET_CONFLICT", conflict, [r for r in reasons if r.startswith(("diet_", "not_"))]),
        (
            "NEEDS_VERIFICATION",
            unverified,
            blocking_unknowns(profile["diet"], profile["allergens"], reasons),
        ),
    ):
        if matches:
            problems.append(CommerceError(code, message, 422, dish_id=dish["id"], reasons=matches))
    return problems


def budget_problem(total: Decimal, budget: Decimal | None) -> CommerceError | None:
    if not exceeds(total, budget):
        return None
    return CommerceError(
        "BUDGET_EXCEEDED",
        f"Total {total:.2f} is above your budget of {budget:.2f}",
        422,
        total=float(total),
        budget=float(budget),
    )


@dataclass
class Quote:
    profile: dict[str, Any]
    restaurant: dict[str, Any] | None
    items: list[Line]
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal
    budget: Decimal | None
    destination: Destination | None
    eta: EtaOut | None
    address: str | None
    problems: list[CommerceError]

    def public(self) -> dict[str, Any]:
        ref = self.restaurant and RestaurantRef(
            id=self.restaurant["id"], name=self.restaurant["name"]
        )
        place = self.destination
        return {
            "restaurant": ref,
            "items": self.items,
            "subtotal": self.subtotal,
            "delivery_fee": self.delivery_fee,
            "delivery_fee_configured": self.delivery_fee > 0,
            "total": self.total,
            "eta": self.eta,
            "destination": place
            and DestinationOut(
                lat=place.lat,
                lng=place.lng,
                source=place.source,
                label=place.label,
                is_real_address=place.is_real_address,
            ),
            "budget": self.budget,
        }

    def snapshot(self) -> str:
        """Canonical text of everything the user approves. Any difference voids approval."""
        place = self.destination
        return json.dumps(
            {
                "restaurant_id": self.restaurant["id"],
                "items": [
                    [
                        i.dish_id,
                        i.name,
                        i.quantity,
                        f"{i.unit_price:.2f}",
                        i.veg_type,
                        i.jain_friendly,
                        None if i.allergens is None else sorted(i.allergens),
                    ]
                    for i in self.items
                ],
                "delivery_fee": f"{self.delivery_fee:.2f}",
                "total": f"{self.total:.2f}",
                "address": self.address,
                "destination": [f"{place.lat:.5f}", f"{place.lng:.5f}"],
            },
            sort_keys=True,
            separators=(",", ":"),
        )


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def quote(
    connection: Connection,
    settings: Settings,
    user_id: int,
    quantities: dict[str, int],
    restaurant_id: str | None,
    *,
    request_budget: Decimal | None = None,
    lock: bool = False,
) -> Quote:
    profile = load_profile(connection, user_id, lock=lock)
    budget = effective_budget(profile["default_budget"], request_budget)
    if not quantities:
        zero = Decimal(0)
        return Quote(profile, None, [], zero, zero, zero, budget, None, None, None, [])

    availability = catalog.get_availability(connection, restaurant_id, lock=lock)
    restaurant = catalog.get_restaurant(connection, restaurant_id)
    rows = carts.dishes(connection, list(quantities), lock=lock)
    problems: list[CommerceError] = []
    if not is_orderable(availability):
        problems.append(
            CommerceError("RESTAURANT_CLOSED", f"{restaurant_id} is closed and cannot take orders")
        )
    if wrong_city := city_problem(profile, restaurant):
        problems.append(wrong_city)
    if profile["diet"] is None or profile["allergens"] is None:
        problems.append(
            CommerceError(
                "PROFILE_INCOMPLETE",
                "Declare your diet and allergens (an empty list means none) before checkout",
                422,
            )
        )

    items = []
    for dish_id, quantity in sorted(quantities.items()):
        dish = rows[dish_id]
        problems.extend(dish_problems(profile, dish))
        items.append(
            Line(
                item_id=dish_id,
                dish_id=dish_id,
                name=dish["name"],
                quantity=quantity,
                unit_price=dish["price"],
                line_total=dish["price"] * quantity,
                veg_type=dish["veg_type"],
                jain_friendly=bool(dish["jain_friendly"]),
                allergens=read_dish_allergens(_dish_allergens(dish)).listed,
                safety_status=status_for(*_classify(profile, dish)),
            )
        )
    subtotal = sum((i.line_total for i in items), Decimal(0))
    fee = settings.commerce.delivery_fee
    total = subtotal + fee
    if over := budget_problem(total, budget):
        problems.append(over)

    destination = resolve_destination(
        request_lat=None,
        request_lng=None,
        profile_lat=None if profile["lat"] is None else float(profile["lat"]),
        profile_lng=None if profile["lng"] is None else float(profile["lng"]),
        city=profile["city"],
    )
    eta = address = None
    if destination:
        breakdown = estimate_eta(
            max(rows[d]["prep_minutes"] for d in quantities),
            float(restaurant["lat"]),
            float(restaurant["lng"]),
            destination.lat,
            destination.lng,
            settings.eta.travel_speed_kmph,
        )
        eta = EtaOut(**vars(breakdown), prep_basis="slowest_listed_dish")
        address = profile["address"] or f"{destination.label}; not a real address"
    return Quote(
        profile,
        restaurant,
        items,
        subtotal,
        fee,
        total,
        budget,
        destination,
        eta,
        address,
        problems,
    )
