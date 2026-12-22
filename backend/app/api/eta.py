from fastapi import APIRouter, HTTPException

from app.api.dependencies import CurrentUser, Database, EtaConfig
from app.api.restaurants import NO_DESTINATION
from app.schemas.catalog import EtaRequest, EtaResponse
from app.services import catalog
from app.services import eta as eta_service

router = APIRouter(prefix="/api/eta", tags=["eta"])


@router.post("/estimate", response_model=EtaResponse)
def estimate_eta(
    body: EtaRequest, user: CurrentUser, connection: Database, settings: EtaConfig
) -> EtaResponse:
    try:
        return eta_service.estimate(connection, settings, user.user_id, body)
    except catalog.RestaurantNotFound:
        raise HTTPException(404, "Restaurant not found") from None
    except catalog.DestinationUnavailable:
        raise HTTPException(422, NO_DESTINATION) from None
    except eta_service.UnknownDishes as error:
        raise HTTPException(
            422, f"Dishes not on this restaurant's menu: {', '.join(error.dish_ids)}"
        ) from None
