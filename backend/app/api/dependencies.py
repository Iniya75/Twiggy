from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymysql.connections import Connection

from app.auth.session import authenticate
from app.auth.tokens import Claims, InvalidToken
from app.config import CommerceSettings, EtaSettings, JwtSettings
from app.database.connection import open_connection


def get_connection(request: Request) -> Iterator[Connection]:
    with open_connection(request.app.state.database) as connection:
        yield connection


def get_jwt_settings(request: Request) -> JwtSettings:
    return request.app.state.jwt


def get_eta_settings(request: Request) -> EtaSettings:
    return request.app.state.eta


def get_commerce_settings(request: Request) -> CommerceSettings:
    return request.app.state.commerce


Database = Annotated[Connection, Depends(get_connection)]
Jwt = Annotated[JwtSettings, Depends(get_jwt_settings)]
EtaConfig = Annotated[EtaSettings, Depends(get_eta_settings)]
CommerceConfig = Annotated[CommerceSettings, Depends(get_commerce_settings)]
_bearer = HTTPBearer(auto_error=False)


def current_claims(
    connection: Database,
    settings: Jwt,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Claims:
    """The only source of user identity for private routes."""
    if credentials:
        try:
            claims = authenticate(connection, settings, credentials.credentials)
            connection.commit()  # end the read snapshot before the route does its work
            return claims
        except InvalidToken:
            pass
    raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


CurrentUser = Annotated[Claims, Depends(current_claims)]
