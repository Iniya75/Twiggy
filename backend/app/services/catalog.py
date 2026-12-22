"""Restaurant search, details and menus for the signed-in user."""

import math
from dataclasses import dataclass
from typing import Any

from pymysql.connections import Connection

from app.commerce.availability import is_orderable
from app.config import EtaSettings
from app.eta.calculator import EtaBreakdown, estimate_eta
from app.eta.destinations import Destination, resolve_destination
from app.guardrails.allergens import canonical_allergens
from app.guardrails.diet import (
    EGG_FREE_DIETS,
    allowed_veg_types,
    classify_dish,
    requires_jain_friendly,
)
from app.repositories import catalog, profiles
from app.repositories.search_text import normalise
from app.schemas.catalog import (
    AppliedFilters,
    DestinationOut,
    DetailQuery,
    DishFilterParams,
    DishOut,
    EtaOut,
    MenuPage,
    MenuQuery,
    ProfileFit,
    RestaurantDetail,
    RestaurantOut,
    RestaurantPage,
    RestaurantQuery,
)


class RestaurantNotFound(Exception):
    pass


class DestinationUnavailable(Exception):
    """No coordinates, no saved location and no known city: an ETA cannot be computed."""


@dataclass(frozen=True)
class Context:
    profile: dict[str, Any]
    destination: Destination | None
    speed: float


def _context(
    connection: Connection, eta: EtaSettings, user_id: int, lat: float | None, lng: float | None
) -> Context:
    profile = profiles.get_catalog_profile(connection, user_id)
    destination = resolve_destination(
        request_lat=lat,
        request_lng=lng,
        profile_lat=profile["lat"],
        profile_lng=profile["lng"],
        city=profile["city"],
    )
    return Context(profile, destination, eta.travel_speed_kmph)


def _destination_out(destination: Destination | None) -> DestinationOut | None:
    if destination is None:
        return None
    return DestinationOut(
        lat=destination.lat,
        lng=destination.lng,
        source=destination.source,
        label=destination.label,
        is_real_address=destination.is_real_address,
    )


def _eta_out(breakdown: EtaBreakdown, basis: str) -> EtaOut:
    return EtaOut(
        prep_minutes=breakdown.prep_minutes,
        travel_minutes=breakdown.travel_minutes,
        total_minutes=breakdown.total_minutes,
        distance_km=breakdown.distance_km,
        prep_basis=basis,  # type: ignore[arg-type]
    )


def _eta(ctx: Context, restaurant: dict[str, Any], prep: int) -> EtaBreakdown | None:
    if ctx.destination is None:
        return None
    return estimate_eta(
        prep,
        float(restaurant["lat"]),
        float(restaurant["lng"]),
        ctx.destination.lat,
        ctx.destination.lng,
        ctx.speed,
    )


def _declared(profile: dict[str, Any]) -> bool:
    return profile["diet"] is not None and profile["allergens"] is not None


def _applied(profile: dict[str, Any], city: str | None, source: str | None) -> AppliedFilters:
    return AppliedFilters(
        city=city,
        city_source=source,  # type: ignore[arg-type]
        profile_diet=profile["diet"],
        profile_allergens=profile["allergens"],
        profile_declared=_declared(profile),
    )


def _dish_filter(
    params: DishFilterParams, profile: dict[str, Any], *, use_profile: bool = True
) -> catalog.DishFilter:
    """The profile is a hard constraint; request filters can only narrow it further."""
    veg_types = allowed_veg_types(profile["diet"]) if use_profile else None
    if params.vegetarian:
        veg_types = ("veg",) if veg_types is None else tuple(t for t in veg_types if t == "veg")
    allergens: tuple[str, ...] = ()
    if use_profile and profile["allergens"]:
        allergens = tuple(sorted(canonical_allergens(profile["allergens"])))
    return catalog.DishFilter(
        veg_types=veg_types,
        jain_friendly=params.jain_friendly
        or (use_profile and requires_jain_friendly(profile["diet"])),
        excluded_allergens=allergens,
        egg_free=use_profile and profile["diet"] in EGG_FREE_DIETS,
        max_price=params.max_price,
        spice_min=params.spice_min,
        spice_max=params.spice_max,
    )


def _restaurant_out(
    row: dict[str, Any], ctx: Context, basis: str = "fastest_matching_dish"
) -> RestaurantOut:
    breakdown = _eta(ctx, row, row["min_prep"])
    return RestaurantOut(
        **{k: row[k] for k in RestaurantOut.model_fields if k in row},
        min_matching_price=row["min_price"],
        orderable=is_orderable(row),
        eta=_eta_out(breakdown, basis) if breakdown else None,
    )


def _page_meta(total: int, page: int, size: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": size,
        "total": total,
        "total_pages": math.ceil(total / size),
    }


def search_restaurants(
    connection: Connection, eta: EtaSettings, user_id: int, q: RestaurantQuery
) -> RestaurantPage:
    ctx = _context(connection, eta, user_id, q.dest_lat, q.dest_lng)
    if (q.max_eta is not None or q.sort == "eta_asc") and ctx.destination is None:
        raise DestinationUnavailable
    profile = ctx.profile
    city, source = (q.city, "request") if q.city else (profile["city"], "profile")
    if not city:
        source = None
    rows = catalog.search_restaurants(
        connection,
        catalog.RestaurantFilter(
            city=city, cuisine=q.cuisine, min_rating=q.min_rating, is_open=q.is_open, text=q.q
        ),
        _dish_filter(q, profile),
    )
    items = [_restaurant_out(row, ctx) for row in rows]
    if q.max_eta is not None:
        items = [i for i in items if i.eta and i.eta.total_minutes <= q.max_eta]

    def key(item: RestaurantOut) -> tuple:
        if q.sort == "eta_asc":
            return (item.eta.total_minutes if item.eta else 0, item.id)
        if q.sort == "name_asc":
            return (normalise(item.name), item.id)
        if q.sort == "price_asc":
            return (item.min_matching_price, item.id)
        return (-item.rating, item.id)

    items.sort(key=key)
    start = (q.page - 1) * q.page_size
    return RestaurantPage(
        items=items[start : start + q.page_size],
        applied=_applied(profile, city, source),
        destination=_destination_out(ctx.destination),
        **_page_meta(len(items), q.page, q.page_size),
    )


def get_restaurant(
    connection: Connection, eta: EtaSettings, user_id: int, restaurant_id: str, q: DetailQuery
) -> RestaurantDetail:
    row = catalog.get_restaurant(connection, restaurant_id)
    if row is None:
        raise RestaurantNotFound(restaurant_id)
    ctx = _context(connection, eta, user_id, q.dest_lat, q.dest_lng)
    summary = catalog.menu_summary(connection, restaurant_id)
    row |= {
        "matching_dishes": summary["dish_count"],
        "min_prep": summary["prep_min"],
        "min_price": summary["price_min"],
    }
    base = _restaurant_out(row, ctx, "fastest_menu_dish")
    return RestaurantDetail(
        **base.model_dump(),
        dish_count=summary["dish_count"],
        prep_minutes_min=summary["prep_min"],
        prep_minutes_max=summary["prep_max"],
        price_min=summary["price_min"],
        price_max=summary["price_max"],
        destination=_destination_out(ctx.destination),
    )


def get_menu(
    connection: Connection, eta: EtaSettings, user_id: int, restaurant_id: str, q: MenuQuery
) -> MenuPage:
    restaurant = catalog.get_restaurant(connection, restaurant_id)
    if restaurant is None:
        raise RestaurantNotFound(restaurant_id)
    ctx = _context(connection, eta, user_id, q.dest_lat, q.dest_lng)
    profile = ctx.profile
    rows, total = catalog.get_menu(
        connection,
        restaurant_id,
        _dish_filter(q, profile, use_profile=q.compatible_only),
        q.sort,
        q.page_size,
        (q.page - 1) * q.page_size,
    )
    items = []
    for row in rows:
        status, reasons = classify_dish(
            profile["diet"],
            profile["allergens"],
            veg_type=row["veg_type"],
            jain_friendly=row["jain_friendly"],
            dish_allergens=row["allergens"],
        )
        breakdown = _eta(ctx, restaurant, row["prep_minutes"])
        items.append(
            DishOut(
                **row,
                profile_fit=ProfileFit(status=status, reasons=reasons),
                eta=_eta_out(breakdown, "dish") if breakdown else None,
            )
        )
    return MenuPage(
        restaurant_id=restaurant["id"],
        restaurant_name=restaurant["name"],
        orderable=is_orderable(restaurant),
        items=items,
        applied=_applied(profile, None, None),
        destination=_destination_out(ctx.destination),
        **_page_meta(total, q.page, q.page_size),
    )
