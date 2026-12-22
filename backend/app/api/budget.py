from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import CommerceConfig, CurrentUser, Database, EtaConfig
from app.optimizer.meals import ASSUMPTION, combine, rank
from app.schemas.catalog import MenuQuery, RestaurantQuery
from app.services import catalog

router = APIRouter(prefix="/api/budget", tags=["budget"])


class OptimizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget: Decimal = Field(gt=0, le=100000, decimal_places=2)
    party_size: int = Field(default=1, ge=1, le=6)
    spice_max: int | None = Field(default=None, ge=0, le=5)


@router.post("/optimize")
def optimize(
    body: OptimizeRequest,
    user: CurrentUser,
    connection: Database,
    eta: EtaConfig,
    commerce: CommerceConfig,
) -> dict:
    filters = {"max_price": body.budget, "spice_max": body.spice_max}
    page = catalog.search_restaurants(
        connection,
        eta,
        user.user_id,
        RestaurantQuery(is_open=True, page_size=10, **filters),
    )
    if not page.applied.profile_declared:
        raise HTTPException(422, "Set your diet and allergens in your profile first")
    options = []
    for restaurant in page.items:
        menu = catalog.get_menu(
            connection, eta, user.user_id, restaurant.id, MenuQuery(page_size=100, **filters)
        )
        dishes = [d.model_dump() for d in menu.items if d.profile_fit.status == "compatible"]
        for option in combine(dishes, body.budget, body.party_size, commerce.delivery_fee):
            options.append(
                {**option, "restaurant_id": restaurant.id, "restaurant_name": restaurant.name}
            )
    return {
        "options": sorted(options, key=rank)[:5],
        "delivery_fee": commerce.delivery_fee,
        "assumptions": [ASSUMPTION, "Only the top 10 restaurants by rating are searched."],
    }
