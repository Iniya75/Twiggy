from fastapi import APIRouter, HTTPException, Response

from app.api.dependencies import CurrentUser, Database, Jwt
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse
from app.services import accounts

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", status_code=201, response_model=TokenResponse)
def signup(body: SignupRequest, connection: Database, settings: Jwt) -> TokenResponse:
    try:
        return accounts.signup(connection, settings, body)
    except accounts.EmailTaken:
        raise HTTPException(409, "Email is already registered") from None


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, connection: Database, settings: Jwt) -> TokenResponse:
    try:
        return accounts.login(connection, settings, body)
    except accounts.BadCredentials:
        raise HTTPException(401, "Invalid email or password") from None


@router.post("/logout", status_code=204)
def logout(user: CurrentUser, connection: Database) -> Response:
    accounts.logout(connection, user)
    return Response(status_code=204)
