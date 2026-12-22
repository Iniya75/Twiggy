"""FastAPI application. Run from backend/: uvicorn app.main:app --port 8000"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pymysql
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import (
    auth,
    cart,
    eta,
    evaluation,
    food_safety,
    health,
    orders,
    profile,
    restaurants,
)
from app.commerce.availability import RestaurantClosed
from app.commerce.errors import CommerceError
from app.config import (
    CommerceSettings,
    DatabaseSettings,
    EtaSettings,
    JwtSettings,
    load_commerce_settings,
    load_database_settings,
    load_eta_settings,
    load_jwt_settings,
)

logger = logging.getLogger("twiggy")


async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    # The default response echoes the input, which can contain a password.
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


async def commerce_error(_: Request, error: CommerceError) -> JSONResponse:
    return JSONResponse(error.body(), status_code=error.status)


async def closed_error(_: Request, error: RestaurantClosed) -> JSONResponse:
    return JSONResponse({"code": "RESTAURANT_CLOSED", "detail": str(error)}, status_code=409)


# Duplicate key, lock wait timeout and deadlock: another request got there first.
CONFLICT_ERRORS = {1062, 1205, 1213}


async def database_error(_: Request, error: pymysql.MySQLError) -> JSONResponse:
    if error.args and error.args[0] in CONFLICT_ERRORS:
        return JSONResponse(
            {"code": "CONFLICT", "detail": "Conflicting request; check state and retry"},
            status_code=409,
        )
    logger.error("database error: %s", type(error).__name__)
    return JSONResponse({"detail": "Database unavailable"}, status_code=503)


def create_app(
    database: DatabaseSettings | None = None,
    jwt_settings: JwtSettings | None = None,
    eta_settings: EtaSettings | None = None,
    commerce_settings: CommerceSettings | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Fails at startup, not on the first request, if configuration is missing.
        app.state.database = database or load_database_settings()
        app.state.jwt = jwt_settings or load_jwt_settings()
        app.state.eta = eta_settings or load_eta_settings()
        app.state.commerce = commerce_settings or load_commerce_settings()
        yield

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(pymysql.MySQLError, database_error)
    app.add_exception_handler(CommerceError, commerce_error)
    app.add_exception_handler(RestaurantClosed, closed_error)
    routed = (health, auth, profile, evaluation, restaurants, eta, food_safety, cart, orders)
    for module in routed:
        app.include_router(module.router)
    return app


app = create_app()
