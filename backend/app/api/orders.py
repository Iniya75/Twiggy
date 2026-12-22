from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Response

from app.api.cart import Pricing
from app.api.dependencies import CurrentUser, Database
from app.schemas.commerce import (
    HighValueOut,
    HighValueRequest,
    OrderOut,
    OrderPage,
    PlaceOrderRequest,
    PreviewOut,
    PreviewRequest,
)
from app.services import checkout, orders

router = APIRouter(prefix="/api/orders", tags=["orders"])
OrderId = Annotated[int, Path(ge=1, le=2**63 - 1)]
IdempotencyKey = Annotated[
    str | None, Header(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")
]


@router.post("/preview", response_model=PreviewOut)
def preview_order(
    user: CurrentUser,
    connection: Database,
    settings: Pricing,
    body: PreviewRequest | None = None,
) -> PreviewOut:
    return checkout.preview(connection, settings, user.user_id, body.budget if body else None)


@router.post("/confirm-high-value", response_model=HighValueOut)
def confirm_high_value(
    body: HighValueRequest, user: CurrentUser, connection: Database, settings: Pricing
) -> HighValueOut:
    """For a direct user action. Do not expose this to an AI agent as a tool."""
    return checkout.confirm_high_value(
        connection, settings, user.user_id, body.confirmation_id, body.total
    )


@router.post("", status_code=201, response_model=OrderOut)
def place_order(
    body: PlaceOrderRequest,
    response: Response,
    user: CurrentUser,
    connection: Database,
    settings: Pricing,
    idempotency_key: IdempotencyKey = None,
) -> OrderOut:
    order_id, replayed = checkout.place_order(
        connection, settings, user.user_id, body.confirmation_id, idempotency_key
    )
    if replayed:
        response.status_code = 200
    return orders.get(connection, user.user_id, order_id)


@router.get("", response_model=OrderPage)
def list_orders(
    user: CurrentUser,
    connection: Database,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OrderPage:
    return orders.list_page(connection, user.user_id, page, page_size)


@router.get("/{order_id}", response_model=OrderOut)
def track_order(order_id: OrderId, user: CurrentUser, connection: Database) -> OrderOut:
    return orders.get(connection, user.user_id, order_id)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(order_id: OrderId, user: CurrentUser, connection: Database) -> OrderOut:
    return orders.cancel(connection, user.user_id, order_id)
