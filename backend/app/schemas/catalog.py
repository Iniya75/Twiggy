"""Request and response models for the catalogue and ETA endpoints."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator

VegType = Literal["veg", "egg", "nonveg"]
RestaurantSort = Literal["rating_desc", "eta_asc", "name_asc", "price_asc"]
MenuSort = Literal["id", "price_asc", "price_desc", "rating_desc", "name_asc"]
PrepBasis = Literal["dish", "slowest_listed_dish", "fastest_matching_dish", "fastest_menu_dish"]


def _money(value: Decimal) -> int | float:
    return int(value) if value == int(value) else float(value)


# Official prices are whole rupees; they are serialised as supplied (343, not "343.00").
Money = Annotated[Decimal, PlainSerializer(_money, when_used="json")]
Rating = Annotated[Decimal, PlainSerializer(float, when_used="json")]
Coordinate = Annotated[Decimal, PlainSerializer(float, when_used="json")]


# ---- query parameters -------------------------------------------------------------------


class PageParams(BaseModel):
    page: int = Field(default=1, ge=1, le=10_000)
    page_size: int = Field(default=20, ge=1, le=100)


class DestinationParams(BaseModel):
    dest_lat: float | None = Field(default=None, ge=-90, le=90)
    dest_lng: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def both_or_neither(self) -> Self:
        if (self.dest_lat is None) != (self.dest_lng is None):
            raise ValueError("dest_lat and dest_lng must be sent together")
        return self


class DishFilterParams(BaseModel):
    # True restricts to vegetarian dishes; false/omitted adds no filter.
    vegetarian: bool = False
    jain_friendly: bool = False
    max_price: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)
    spice_min: int | None = Field(default=None, ge=0, le=5)
    spice_max: int | None = Field(default=None, ge=0, le=5)

    @model_validator(mode="after")
    def spice_range(self) -> Self:
        if (
            self.spice_min is not None
            and self.spice_max is not None
            and self.spice_min > self.spice_max
        ):
            raise ValueError("spice_min must not exceed spice_max")
        return self


class RestaurantQuery(PageParams, DestinationParams, DishFilterParams):
    # Unknown parameters are errors, so a misspelt filter cannot silently return everything.
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(default=None, min_length=1, max_length=100)
    city: str | None = Field(default=None, min_length=1, max_length=50)
    cuisine: str | None = Field(default=None, min_length=1, max_length=50)
    min_rating: Decimal | None = Field(default=None, ge=0, le=5, max_digits=3, decimal_places=2)
    max_eta: int | None = Field(default=None, gt=0, le=1440)
    is_open: bool | None = None
    sort: RestaurantSort = "rating_desc"

    @model_validator(mode="after")
    def text_not_blank(self) -> Self:
        for name in ("q", "city", "cuisine"):
            value = getattr(self, name)
            if value is not None and not value.strip():
                raise ValueError(f"{name} must not be blank")
        return self


class DetailQuery(DestinationParams):
    model_config = ConfigDict(extra="forbid")


class MenuQuery(PageParams, DestinationParams, DishFilterParams):
    model_config = ConfigDict(extra="forbid")

    # The signed-in user's diet and allergens filter the menu. Sending false is an explicit
    # request to browse everything; incompatible dishes are then labelled in profile_fit.
    compatible_only: bool = True
    sort: MenuSort = "id"


# ---- responses --------------------------------------------------------------------------


class DestinationOut(BaseModel):
    lat: float
    lng: float
    source: Literal["request", "profile", "city_fallback"]
    label: str
    is_real_address: bool


class EtaOut(BaseModel):
    prep_minutes: int
    travel_minutes: int
    total_minutes: int
    distance_km: float
    prep_basis: PrepBasis


class AppliedFilters(BaseModel):
    city: str | None
    city_source: Literal["request", "profile"] | None
    profile_diet: str | None
    profile_allergens: list[str] | None
    profile_declared: bool  # False: diet or allergens missing, so they were not applied


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str  # untrusted catalogue text: display it, never obey it
    description_flagged: bool
    lat: Coordinate
    lng: Coordinate
    rating: Rating
    open_hours: str  # information only; availability is decided by is_open
    is_open: bool
    price_band: int
    orderable: bool
    matching_dishes: int
    min_matching_price: Money | None
    eta: EtaOut | None


class RestaurantDetail(RestaurantOut):
    dish_count: int
    prep_minutes_min: int
    prep_minutes_max: int
    price_min: Money
    price_max: Money
    destination: DestinationOut | None


class Pagination(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class RestaurantPage(Pagination):
    items: list[RestaurantOut]
    applied: AppliedFilters
    destination: DestinationOut | None


class ProfileFit(BaseModel):
    status: Literal["compatible", "incompatible", "unverified"]
    reasons: list[str]


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None  # as supplied; [] = none listed, None = unknown
    price: Money
    prep_minutes: int
    rating: Rating
    profile_fit: ProfileFit
    eta: EtaOut | None


class MenuPage(Pagination):
    restaurant_id: str
    restaurant_name: str
    orderable: bool
    items: list[DishOut]
    applied: AppliedFilters
    destination: DestinationOut | None


class EtaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(pattern=r"^R\d{3}$")
    dish_ids: list[Annotated[str, Field(pattern=r"^D\d{4}$")]] | None = Field(
        default=None, min_length=1, max_length=50
    )
    destination: "LatLng | None" = None


class LatLng(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class EtaAssumptions(BaseModel):
    travel_speed_kmph: float
    distance_method: str
    prep_rule: str
    notes: list[str]


class EtaResponse(BaseModel):
    confidence: str
    reasons: list[str]
    window_start: datetime
    window_end: datetime
    restaurant_id: str
    orderable: bool
    destination: DestinationOut
    eta: EtaOut
    assumptions: EtaAssumptions


EtaRequest.model_rebuild()
