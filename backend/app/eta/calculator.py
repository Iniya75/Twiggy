"""Delivery ETA = preparation time + distance-based travel time.

Distance is the straight-line Haversine distance between the restaurant and the delivery
point. There is no road network, traffic or courier data behind it: the result is an
estimate from a configurable average speed (see docs/ETA.md).
"""

import math
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0088  # IUGG mean Earth radius


@dataclass(frozen=True)
class EtaBreakdown:
    prep_minutes: int
    travel_minutes: int
    total_minutes: int
    distance_km: float


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def travel_minutes(distance_km: float, speed_kmph: float) -> int:
    """Whole minutes, rounded up. The rounding of the float first avoids 12.0000001 -> 13."""
    if speed_kmph <= 0:
        raise ValueError("speed must be positive")
    return math.ceil(round(distance_km / speed_kmph * 60, 6))


def estimate_eta(
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    destination_lat: float,
    destination_lng: float,
    speed_kmph: float,
) -> EtaBreakdown:
    distance = haversine_km(restaurant_lat, restaurant_lng, destination_lat, destination_lng)
    travel = travel_minutes(distance, speed_kmph)
    return EtaBreakdown(
        prep_minutes=prep_minutes,
        travel_minutes=travel,
        total_minutes=prep_minutes + travel,
        distance_km=round(distance, 2),
    )
