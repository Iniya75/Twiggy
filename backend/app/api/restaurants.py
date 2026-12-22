from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query

from app.api.dependencies import CurrentUser, Database, EtaConfig
from app.schemas.catalog import (
    DetailQuery,
    MenuPage,
    MenuQuery,
    RestaurantDetail,
    RestaurantPage,
    RestaurantQuery,
)
from app.services import catalog

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])
RestaurantId = Annotated[str, Path(pattern=r"^R\d{3}$")]
NO_DESTINATION = "No delivery location: set a city in your profile or send dest_lat and dest_lng."


@router.get("", response_model=RestaurantPage)
def list_restaurants(
    query: Annotated[RestaurantQuery, Query()],
    user: CurrentUser,
    connection: Database,
    eta: EtaConfig,
) -> RestaurantPage:
    try:
        return catalog.search_restaurants(connection, eta, user.user_id, query)
    except catalog.DestinationUnavailable:
        raise HTTPException(422, NO_DESTINATION) from None


@router.get("/{restaurant_id}", response_model=RestaurantDetail)
def restaurant_detail(
    restaurant_id: RestaurantId,
    query: Annotated[DetailQuery, Query()],
    user: CurrentUser,
    connection: Database,
    eta: EtaConfig,
) -> RestaurantDetail:
    try:
        return catalog.get_restaurant(connection, eta, user.user_id, restaurant_id, query)
    except catalog.RestaurantNotFound:
        raise HTTPException(404, "Restaurant not found") from None


@router.get("/{restaurant_id}/menu", response_model=MenuPage)
def restaurant_menu(
    restaurant_id: RestaurantId,
    query: Annotated[MenuQuery, Query()],
    user: CurrentUser,
    connection: Database,
    eta: EtaConfig,
) -> MenuPage:
    try:
        return catalog.get_menu(connection, eta, user.user_id, restaurant_id, query)
    except catalog.RestaurantNotFound:
        raise HTTPException(404, "Restaurant not found") from None
