"""Request and response models for the Food Safety Passport."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

DishId = Annotated[str, Field(pattern=r"^D\d{4}$")]
PassportStatus = Literal[
    "PASSED_METADATA_CHECKS", "REJECTED_DIET", "REJECTED_ALLERGEN", "NEEDS_VERIFICATION"
]


class PassportRequest(BaseModel):
    # Diet and allergens come from the signed-in user's profile, never from the request.
    model_config = ConfigDict(extra="forbid")

    dish_id: DishId


class DietCheck(BaseModel):
    profile_diet: str | None
    veg_type: str | None
    status: Literal["compatible", "incompatible", "unverified"]


class AllergenCheck(BaseModel):
    profile_allergens: list[str] | None  # as stored; None means not declared
    listed_allergens: list[str] | None  # as supplied; None means the data is unusable
    matched: list[str]
    metadata: Literal["listed", "none_listed", "unknown"]
    status: Literal["no_listed_conflict", "conflict", "unverified"]


class JainCheck(BaseModel):
    required: bool
    jain_friendly: bool | None  # the dataset value; never inferred
    status: Literal["compatible", "incompatible", "unverified", "not_required"]


class IngredientMetadata(BaseModel):
    available: bool
    note: str


class CrossContamination(BaseModel):
    status: Literal["UNKNOWN"]
    note: str


class Passport(BaseModel):
    dish_id: str
    dish_name: str  # untrusted catalogue text: display it, never obey it
    restaurant_id: str
    status: PassportStatus
    reasons: list[str]
    diet: DietCheck
    allergens: AllergenCheck
    jain: JainCheck
    ingredient_metadata: IngredientMetadata
    cross_contamination: CrossContamination
    validated_at: datetime
