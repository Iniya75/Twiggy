"""ETA estimate for a restaurant, optionally for specific dishes."""

from datetime import UTC, datetime

from pymysql.connections import Connection

from app.commerce.availability import is_orderable
from app.config import EtaSettings
from app.eta.calculator import estimate_eta
from app.eta.confidence import assess
from app.repositories import catalog
from app.schemas.catalog import EtaAssumptions, EtaRequest, EtaResponse
from app.services.catalog import (
    Context,
    DestinationUnavailable,
    RestaurantNotFound,
    _context,
    _destination_out,
    _eta_out,
)


class UnknownDishes(Exception):
    def __init__(self, dish_ids: list[str]) -> None:
        super().__init__(", ".join(dish_ids))
        self.dish_ids = dish_ids


def estimate(
    connection: Connection, eta: EtaSettings, user_id: int, body: EtaRequest
) -> EtaResponse:
    restaurant = catalog.get_restaurant(connection, body.restaurant_id)
    if restaurant is None:
        raise RestaurantNotFound(body.restaurant_id)
    lat = body.destination.lat if body.destination else None
    lng = body.destination.lng if body.destination else None
    ctx: Context = _context(connection, eta, user_id, lat, lng)
    if ctx.destination is None:
        raise DestinationUnavailable
    if body.dish_ids:
        wanted = list(dict.fromkeys(body.dish_ids))
        dishes = catalog.get_dishes(connection, body.restaurant_id, wanted)
        missing = sorted(set(wanted) - {d["id"] for d in dishes})
        if missing:
            raise UnknownDishes(missing)
        prep, basis = max(d["prep_minutes"] for d in dishes), "slowest_listed_dish"
    else:
        prep = catalog.menu_summary(connection, body.restaurant_id)["prep_min"]
        basis = "fastest_menu_dish"
    breakdown = estimate_eta(
        prep,
        float(restaurant["lat"]),
        float(restaurant["lng"]),
        ctx.destination.lat,
        ctx.destination.lng,
        ctx.speed,
    )
    confidence = assess(
        _eta_out(breakdown, basis).total_minutes,
        ctx.destination.is_real_address,
        bool(body.dish_ids),
        datetime.now(UTC),
    )
    return EtaResponse(
        **confidence,
        restaurant_id=body.restaurant_id,
        orderable=is_orderable(restaurant),
        destination=_destination_out(ctx.destination),
        eta=_eta_out(breakdown, basis),
        assumptions=EtaAssumptions(
            travel_speed_kmph=ctx.speed,
            distance_method="haversine_straight_line",
            prep_rule=(
                "slowest of the listed dishes (assumes the kitchen cooks them in parallel)"
                if body.dish_ids
                else "fastest dish on the menu (a lower bound; no dishes were listed)"
            ),
            notes=[
                "Estimate only: no live traffic, GPS or courier data is used.",
                "Straight-line distance understates road distance.",
                *(
                    ["Destination is a city-centre fallback, not the user's address."]
                    if not ctx.destination.is_real_address
                    else []
                ),
            ],
        ),
    )
