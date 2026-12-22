"""Cart repair: suggestions are read-only; a change needs a separate, explicit request."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from app.api.cart import get_pricing
from app.api.dependencies import CurrentUser, Database, EtaConfig
from app.optimizer.repair import rank_replacements
from app.schemas.catalog import MenuQuery
from app.schemas.commerce import CartOut, DishId
from app.services import cart, catalog, pricing

router = APIRouter(prefix="/api/cart/repair", tags=["cart-repair"])
Pricing = Annotated[pricing.Settings, Depends(get_pricing)]


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dish_id: DishId
    replacement_id: DishId


@router.post("/suggestions")
def suggestions(
    user: CurrentUser, connection: Database, settings: Pricing, eta: EtaConfig
) -> dict:
    current = cart.view(connection, settings, user.user_id)
    if not current.items or current.restaurant is None:
        return {"items": []}
    menu = catalog.get_menu(
        connection, eta, user.user_id, current.restaurant.id, MenuQuery(page_size=100)
    )
    safe = [d.model_dump() for d in menu.items if d.profile_fit.status == "compatible"]
    over = current.budget is not None and current.total > current.budget
    in_cart = {line.dish_id for line in current.items}
    safe_ids = {d["id"] for d in safe}
    priciest = max(current.items, key=lambda line: line.line_total).dish_id
    items = []
    for line in current.items:
        reasons = []
        if not menu.orderable:
            reasons.append("The restaurant is closed.")
        if line.dish_id not in safe_ids:
            reasons.append("This dish does not pass your diet and allergen checks.")
        if over and line.dish_id == priciest:
            reasons.append("The cart is over your budget.")
        if not reasons:
            continue
        candidates = [
            d
            for d in safe
            if menu.orderable
            and d["id"] not in in_cart
            and (not over or d["price"] < line.unit_price)
        ]
        items.append(
            {
                "dish_id": line.dish_id,
                "name": line.name,
                "reasons": reasons,
                "alternatives": [
                    {
                        "dish_id": d["id"],
                        "name": d["name"],
                        "price": d["price"],
                        "price_difference": d["price"] - line.unit_price,
                        "rating": d["rating"],
                        "prep_minutes": d["prep_minutes"],
                    }
                    for d in rank_replacements(line.unit_price, candidates)
                ],
            }
        )
    return {"items": items}


@router.post("/apply", response_model=CartOut)
def apply(body: ApplyRequest, user: CurrentUser, connection: Database, settings: Pricing):
    cart.replace_item(connection, settings, user.user_id, body.dish_id, body.replacement_id)
    return cart.view(connection, settings, user.user_id)
