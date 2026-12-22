from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.api.dependencies import CommerceConfig, CurrentUser, Database, EtaConfig
from app.schemas.commerce import AddItemRequest, CartOut, UpdateItemRequest
from app.services import cart, pricing

router = APIRouter(prefix="/api/cart", tags=["cart"])
ItemId = Annotated[str, Path(pattern=r"^D\d{4}$")]


def get_pricing(commerce: CommerceConfig, eta: EtaConfig) -> pricing.Settings:
    return pricing.Settings(commerce, eta)


Pricing = Annotated[pricing.Settings, Depends(get_pricing)]


@router.get("", response_model=CartOut)
def view_cart(user: CurrentUser, connection: Database, settings: Pricing) -> CartOut:
    return cart.view(connection, settings, user.user_id)


@router.post("/items", response_model=CartOut)
def add_item(
    body: AddItemRequest, user: CurrentUser, connection: Database, settings: Pricing
) -> CartOut:
    cart.add_item(connection, user.user_id, body.dish_id, body.quantity)
    return cart.view(connection, settings, user.user_id)


@router.patch("/items/{item_id}", response_model=CartOut)
def update_item(
    item_id: ItemId,
    body: UpdateItemRequest,
    user: CurrentUser,
    connection: Database,
    settings: Pricing,
) -> CartOut:
    cart.update_item(connection, user.user_id, item_id, body.quantity)
    return cart.view(connection, settings, user.user_id)


@router.delete("/items/{item_id}", response_model=CartOut)
def remove_item(
    item_id: ItemId, user: CurrentUser, connection: Database, settings: Pricing
) -> CartOut:
    cart.remove_item(connection, user.user_id, item_id)
    return cart.view(connection, settings, user.user_id)


@router.post("/clear", response_model=CartOut)
def clear_cart(user: CurrentUser, connection: Database, settings: Pricing) -> CartOut:
    cart.clear(connection, user.user_id)
    return cart.view(connection, settings, user.user_id)
