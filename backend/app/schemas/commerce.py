"""Request and response models for cart, checkout and orders.

Requests carry ids and quantities only. Unknown fields (such as a price) are rejected.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.schemas.catalog import DestinationOut, EtaOut, Money
from app.schemas.food_safety import PassportStatus
from app.schemas.profile import Budget

DishId = Annotated[str, Field(pattern=r"^D\d{4}$")]
Quantity = Annotated[int, Field(strict=True, ge=1, le=50)]
ConfirmationId = Annotated[str, Field(min_length=20, max_length=100)]
# MySQL returns naive UTC values (the session time zone is +00:00); label them.
UtcTime = Annotated[datetime, AfterValidator(lambda v: v.replace(tzinfo=v.tzinfo or UTC))]
OrderStatus = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]

SIMULATION_NOTICE = "Simulated order: no real food is delivered and no money is charged."
ALLERGEN_NOTICE = (
    "Checked against listed catalogue metadata only. This does not rule out cross-contamination."
)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddItemRequest(Request):
    dish_id: DishId
    quantity: Quantity = 1
    # A limit for this order. It can only tighten the one already in force.
    budget: Budget | None = None


class UpdateItemRequest(Request):
    quantity: Quantity
    budget: Budget | None = None


class BudgetRequest(Request):
    # An explicit change by the user. null removes the order limit; the profile budget stays.
    budget: Budget | None


class PreviewRequest(Request):
    # A limit for this order. It can only tighten the profile budget.
    budget: Budget | None = None


class HighValueRequest(Request):
    confirmation_id: ConfirmationId
    total: Budget  # the user restates the amount they are approving


class PlaceOrderRequest(Request):
    confirmation_id: ConfirmationId


class Issue(BaseModel):
    code: str
    detail: str


class RestaurantRef(BaseModel):
    id: str
    name: str


class Line(BaseModel):
    item_id: str  # the dish id: a cart has one line per dish
    dish_id: str
    name: str
    quantity: int
    unit_price: Money
    line_total: Money
    veg_type: str
    jain_friendly: bool
    allergens: list[str] | None  # None means the allergen data is unusable
    safety_status: PassportStatus


class Priced(BaseModel):
    restaurant: RestaurantRef | None
    items: list[Line]
    subtotal: Money
    delivery_fee: Money
    delivery_fee_configured: bool
    total: Money
    eta: EtaOut | None
    destination: DestinationOut | None
    budget: Money | None


class CartOut(Priced):
    issues: list[Issue]  # anything that would currently block checkout
    notices: list[str]


class Validation(BaseModel):
    status: Literal["PASSED_METADATA_CHECKS", "NEEDS_VERIFICATION"]
    profile_diet: str | None = None
    profile_allergens: list[str] | None = None
    note: str


class PreviewOut(Priced):
    confirmation_id: str
    expires_at: UtcTime
    delivery_address: str
    dietary_validation: Validation
    allergen_validation: Validation
    requires_high_value_confirmation: bool
    notices: list[str]


class HighValueOut(BaseModel):
    status: Literal["HIGH_VALUE_CONFIRMED"]
    total: Money


class OrderItemOut(BaseModel):
    dish_id: str
    name: str
    unit_price: Money
    quantity: int


class OrderSummary(BaseModel):
    id: int
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    subtotal: Money
    delivery_fee: Money
    total: Money
    created_at: UtcTime


class StatusChange(BaseModel):
    status: OrderStatus
    changed_at: UtcTime


class OrderOut(OrderSummary):
    delivery_address: str
    eta_minutes: int | None
    estimated_delivery_at: UtcTime | None  # an estimate; null once cancelled
    cancellable: bool
    items: list[OrderItemOut]
    history: list[StatusChange]
    notice: str = SIMULATION_NOTICE


class OrderPage(BaseModel):
    items: list[OrderSummary]
    page: int
    page_size: int
