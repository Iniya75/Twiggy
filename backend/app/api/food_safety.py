from fastapi import APIRouter

from app.api.dependencies import CurrentUser, Database
from app.schemas.food_safety import Passport, PassportRequest
from app.services import food_safety

router = APIRouter(prefix="/api/food-safety", tags=["food-safety"])


@router.post("/passport", response_model=Passport)
def food_safety_passport(
    body: PassportRequest, user: CurrentUser, connection: Database
) -> Passport:
    return food_safety.passport(connection, user.user_id, body.dish_id)
