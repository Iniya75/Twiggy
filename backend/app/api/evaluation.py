from fastapi import APIRouter

from app.api.dependencies import Database, Jwt
from app.schemas.profile import EvalTokenRequest, EvalTokenResponse
from app.services import accounts

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/token", response_model=EvalTokenResponse)
def evaluation_token(
    body: EvalTokenRequest, connection: Database, settings: Jwt
) -> EvalTokenResponse:
    return EvalTokenResponse(token=accounts.create_eval_user(connection, settings, body))
