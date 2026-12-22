"""ETA maths, destination fallbacks and settings. No database needed."""

import json
from collections import defaultdict

import pytest
from pydantic import ValidationError

from app.config import EtaSettings, load_eta_settings
from app.eta.calculator import estimate_eta, haversine_km, travel_minutes
from app.eta.destinations import CITY_FALLBACKS, city_fallback, resolve_destination
from app.repositories.search_text import like_pattern, normalise
from app.scripts.import_dataset import normalise as importer_normalise
from tests.conftest import OFFICIAL

RESTAURANTS = json.loads((OFFICIAL / "restaurants.json").read_text(encoding="utf-8"))
DISHES = json.loads((OFFICIAL / "dishes.json").read_text(encoding="utf-8"))


def test_haversine_known_distances():
    assert haversine_km(12.97, 77.59, 12.97, 77.59) == 0
    # Bengaluru to Mumbai city centres: about 845 km in a straight line.
    assert haversine_km(12.96801, 77.5871, 19.05897, 72.87822) == pytest.approx(845, abs=6)
    # One degree of latitude is about 111.2 km.
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.195, abs=0.05)
    assert haversine_km(1, 2, 3, 4) == pytest.approx(haversine_km(3, 4, 1, 2))


def test_travel_minutes_rounds_up_and_ignores_float_noise():
    assert travel_minutes(0, 20) == 0
    assert travel_minutes(10, 20) == 30  # exactly 30.0
    assert travel_minutes(10.001, 20) == 31
    assert travel_minutes(3.3333333333, 20) == 10  # 10.0000000x must not become 11
    with pytest.raises(ValueError):
        travel_minutes(1, 0)


def test_eta_is_prep_plus_travel():
    eta = estimate_eta(15, 12.96801, 77.5871, 12.96801 + 0.09, 77.5871, 20)
    assert eta.distance_km == pytest.approx(10.01, abs=0.02)
    assert eta.travel_minutes == 31  # 10.007 km at 20 km/h = 30.02 min, rounded up
    assert eta.total_minutes == eta.prep_minutes + eta.travel_minutes == 46


def test_faster_speed_means_shorter_travel():
    slow = estimate_eta(10, 13.0, 77.6, 13.1, 77.6, 15)
    fast = estimate_eta(10, 13.0, 77.6, 13.1, 77.6, 30)
    assert fast.travel_minutes < slow.travel_minutes
    assert fast.distance_km == slow.distance_km


def test_city_fallbacks_are_the_restaurant_centroids_of_the_official_data():
    by_city = defaultdict(list)
    for r in RESTAURANTS:
        by_city[r["city"].casefold()].append(r)
    assert set(by_city) == set(CITY_FALLBACKS)
    for key, rows in by_city.items():
        _, lat, lng = CITY_FALLBACKS[key]
        assert lat == pytest.approx(sum(r["lat"] for r in rows) / len(rows), abs=1e-5)
        assert lng == pytest.approx(sum(r["lng"] for r in rows) / len(rows), abs=1e-5)


def test_fallback_is_labelled_and_not_a_real_address():
    destination = city_fallback("  bengaluru ")
    assert destination.source == "city_fallback"
    assert destination.is_real_address is False
    assert "fallback" in destination.label
    assert city_fallback("Madurai") is None
    assert city_fallback(None) is None


def test_destination_priority():
    args = {"profile_lat": 1.0, "profile_lng": 2.0, "city": "Pune"}
    assert resolve_destination(request_lat=5.0, request_lng=6.0, **args).source == "request"
    assert resolve_destination(request_lat=None, request_lng=None, **args).source == "profile"
    no_profile = {"profile_lat": None, "profile_lng": None, "city": "Pune"}
    assert resolve_destination(request_lat=None, request_lng=None, **no_profile).source == (
        "city_fallback"
    )
    nothing = {"profile_lat": None, "profile_lng": None, "city": None}
    assert resolve_destination(request_lat=None, request_lng=None, **nothing) is None
    # A half-set pair is ignored rather than mixed with another source.
    half = {"profile_lat": 1.0, "profile_lng": None, "city": None}
    assert resolve_destination(request_lat=None, request_lng=None, **half) is None


def test_speed_setting(monkeypatch):
    monkeypatch.delenv("TRAVEL_SPEED_KMPH", raising=False)
    assert EtaSettings().travel_speed_kmph == 20
    monkeypatch.setenv("TRAVEL_SPEED_KMPH", "25")
    assert load_eta_settings().travel_speed_kmph == 25
    for bad in (0, -5, 500):
        with pytest.raises(ValidationError):
            EtaSettings(travel_speed_kmph=bad)


def test_search_text_matches_the_importer():
    for r in RESTAURANTS:
        assert normalise(r["name"]) == importer_normalise(r["name"])
    for d in DISHES:
        assert normalise(d["name"]) == importer_normalise(d["name"])


def test_like_pattern_makes_wildcards_literal():
    assert like_pattern("50%_off") == "%50\\%\\_off%"
    assert like_pattern("  Masala   DOSA ") == "%masala dosa%"
