"""Profile fields shared by the profile API and the evaluation endpoint."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    model_validator,
)

from app.guardrails.allergens import canonical_allergen

Diet = Literal["veg", "nonveg", "jain", "eggetarian"]


def _json_number(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise ValueError("budget must be a number")  # noqa: TRY004 (Pydantic needs ValueError)
    return Decimal(str(value))


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value  # unchanged: the submitted text is what gets stored


def _allergen(value: str) -> str:
    canonical_allergen(value)
    return value


Budget = Annotated[
    Decimal,
    BeforeValidator(_json_number),
    Field(gt=0, max_digits=10, decimal_places=2),
    PlainSerializer(lambda v: int(v) if v == int(v) else float(v), when_used="json"),
]
Allergens = Annotated[
    list[Annotated[str, Field(max_length=30), AfterValidator(_allergen)]], Field(max_length=20)
]
City = Annotated[str, Field(min_length=1, max_length=50), AfterValidator(_not_blank)]
Address = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_not_blank)]
FullName = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_not_blank)]


class ProfileUpdate(BaseModel):
    """PATCH body: only the fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid")

    full_name: FullName | None = None
    diet: Diet | None = None
    allergens: Allergens | None = None
    default_budget: Budget | None = None
    city: City | None = None
    address: Address | None = None

    @model_validator(mode="after")
    def safety_fields_cannot_be_cleared(self) -> "ProfileUpdate":
        for name in ("diet", "allergens"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null; send [] for no allergens")
        return self


class Profile(BaseModel):
    email: str
    full_name: str | None
    diet: Diet | None
    allergens: list[str] | None  # None means not declared; [] means none
    default_budget: Budget | None
    city: str | None
    address: str | None


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet
    allergens: Allergens
    city: City
    # May be omitted: 39 of the 40 official intent profiles have no budget.
    budget: Budget | None = None

    @model_validator(mode="after")
    def budget_is_not_null(self) -> "EvalTokenRequest":
        if "budget" in self.model_fields_set and self.budget is None:
            raise ValueError("budget must be a number when it is sent")
        return self


class EvalTokenResponse(BaseModel):
    token: str
