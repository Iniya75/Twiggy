"""Tool argument types and the outputs that differ from the REST responses."""

from typing import Annotated

from pydantic import Field

from app.schemas.catalog import RestaurantOut, RestaurantPage
from app.schemas.commerce import PreviewOut

RestaurantId = Annotated[str, Field(pattern=r"^R\d{3}$", description="For example R001")]
OrderId = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
# 0 removes the line.
NewQuantity = Annotated[int, Field(strict=True, ge=0, le=50)]
SpiceLevel = Annotated[int, Field(strict=True, ge=0, le=5)]
PageNumber = Annotated[int, Field(strict=True, ge=1, le=10_000)]
PageSize = Annotated[int, Field(strict=True, ge=1, le=100)]


class McpRestaurant(RestaurantOut):
    # None when the catalogue description is flagged as a prompt injection.
    description: str | None


class McpRestaurantPage(RestaurantPage):
    items: list[McpRestaurant]


class McpPreview(PreviewOut):
    next_step: str
