"""Where an order is delivered to, for ETA purposes.

Evaluation-token users have a city but no address or coordinates. For them (and for any
registered user without saved coordinates) the ETA uses a fixed, labelled CITY-CENTRE
FALLBACK. It is not anybody's real address and is never presented as one.

CITY_FALLBACKS are the mean latitude/longitude of the restaurants that the official dataset
places in each city, rounded to 5 decimals. tests/test_eta.py recomputes them from
data/official/restaurants.json, so they cannot drift from the data.
"""

from dataclasses import dataclass
from typing import Literal

DestinationSource = Literal["request", "profile", "city_fallback"]

CITY_FALLBACKS: dict[str, tuple[str, float, float]] = {
    "bengaluru": ("Bengaluru", 12.96801, 77.58710),
    "mumbai": ("Mumbai", 19.05897, 72.87822),
    "delhi": ("Delhi", 28.62248, 77.21457),
    "hyderabad": ("Hyderabad", 17.38923, 78.48036),
    "chennai": ("Chennai", 13.06893, 80.27467),
    "pune": ("Pune", 18.51159, 73.87447),
}


@dataclass(frozen=True)
class Destination:
    lat: float
    lng: float
    source: DestinationSource
    label: str
    is_real_address: bool


def _city_key(city: str | None) -> str:
    return " ".join((city or "").casefold().split())


def city_fallback(city: str | None) -> Destination | None:
    entry = CITY_FALLBACKS.get(_city_key(city))
    if entry is None:
        return None
    name, lat, lng = entry
    return Destination(lat, lng, "city_fallback", f"{name} city centre (fallback)", False)


def resolve_destination(
    *,
    request_lat: float | None,
    request_lng: float | None,
    profile_lat: float | None,
    profile_lng: float | None,
    city: str | None,
) -> Destination | None:
    """Request coordinates, then saved profile coordinates, then the city fallback."""
    if request_lat is not None and request_lng is not None:
        return Destination(request_lat, request_lng, "request", "Coordinates in request", True)
    if profile_lat is not None and profile_lng is not None:
        return Destination(profile_lat, profile_lng, "profile", "Saved profile location", True)
    return city_fallback(city)
