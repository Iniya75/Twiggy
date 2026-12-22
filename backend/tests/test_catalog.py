"""Catalogue API tests through the real app, a real MySQL database and the OFFICIAL data.

Expected values come from an independent oracle written over data/official/*.json, so a
wrong filter in the SQL cannot also be wrong in the expectation.
"""

import json
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.config import EtaSettings, JwtSettings
from app.database.connection import open_connection
from app.database.queries import fetch_one
from app.eta.calculator import estimate_eta
from app.eta.destinations import CITY_FALLBACKS
from app.guardrails.allergens import canonical_allergens
from app.main import create_app
from tests.conftest import OFFICIAL

RESTAURANTS = json.loads((OFFICIAL / "restaurants.json").read_text(encoding="utf-8"))
DISHES = json.loads((OFFICIAL / "dishes.json").read_text(encoding="utf-8"))
BY_ID = {r["id"]: r for r in RESTAURANTS}
MENU = {r["id"]: [d for d in DISHES if d["restaurant_id"] == r["id"]] for r in RESTAURANTS}
SPEED = 20.0
JWT = JwtSettings(secret="test-only-secret-" + "x" * 32)
INJECTION_IDS = ["R023", "R041", "R058", "R096", "R111", "R118"]


@pytest.fixture(scope="module")
def client(catalog_db):
    with TestClient(create_app(catalog_db, JWT, EtaSettings(travel_speed_kmph=SPEED))) as c:
        yield c


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def eval_user(client, diet="nonveg", allergens=(), city="Bengaluru"):
    body = {"diet": diet, "allergens": list(allergens), "city": city}
    return headers(client.post("/api/eval/token", json=body).json()["token"])


def open_user(client):
    """A registered user with no diet, allergens or city declared."""
    email = f"u{uuid.uuid4().hex}@example.com"
    r = client.post("/api/auth/signup", json={"email": email, "password": "correct horse battery"})
    return headers(r.json()["access_token"])


def fetch_all_pages(client, user, path="/api/restaurants", **params):
    items, page = [], 1
    while True:
        r = client.get(path, headers=user, params={**params, "page": page, "page_size": 100})
        assert r.status_code == 200, r.text
        body = r.json()
        items += body["items"]
        if page >= body["total_pages"]:
            return items, body
        page += 1


def ids(items):
    return [i["id"] for i in items]


def oracle(
    *,
    city=None,
    cuisine=None,
    min_rating=None,
    is_open=None,
    veg_types=None,
    jain=False,
    allergens=(),
    max_price=None,
    spice_min=None,
    spice_max=None,
    text=None,
):
    """Restaurant ids that have at least one dish passing every dish filter."""
    banned = canonical_allergens(allergens)
    found = {}
    for r in RESTAURANTS:
        if city and r["city"].casefold() != city.casefold():
            continue
        if cuisine and r["cuisine"].casefold() != cuisine.casefold():
            continue
        if min_rating is not None and r["rating"] < min_rating:
            continue
        if is_open is not None and r["is_open"] != is_open:
            continue

        def dish_ok(d):
            return (
                (veg_types is None or d["veg_type"] in veg_types)
                and (not jain or d["jain_friendly"])
                and not (banned & set(d["allergens"]))
                and (max_price is None or d["price"] <= max_price)
                and (spice_min is None or d["spice_level"] >= spice_min)
                and (spice_max is None or d["spice_level"] <= spice_max)
            )

        good = [d for d in MENU[r["id"]] if dish_ok(d)]
        if text:
            t = text.casefold()
            if t not in r["name"].casefold() and not any(t in d["name"].casefold() for d in good):
                continue
        if good:
            found[r["id"]] = good
    return found


# ---- authentication ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/restaurants"),
        ("get", "/api/restaurants/R001"),
        ("get", "/api/restaurants/R001/menu"),
        ("post", "/api/eta/estimate"),
    ],
)
def test_catalogue_requires_a_valid_token(client, method, path):
    assert getattr(client, method)(path).status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert getattr(client, method)(path, headers=bad).status_code == 401


# ---- restaurant filters -----------------------------------------------------------------


@pytest.mark.parametrize("city", sorted({r["city"] for r in RESTAURANTS}))
def test_city_filter_is_exact_and_case_insensitive(client, city):
    user = open_user(client)
    items, body = fetch_all_pages(client, user, city=city.upper())
    assert sorted(ids(items)) == sorted(oracle(city=city))
    assert body["total"] == 20
    assert {i["city"] for i in items} == {city}


def test_city_defaults_to_the_profile_city_and_can_be_overridden(client):
    user = eval_user(client, city="Mumbai")
    items, body = fetch_all_pages(client, user)
    assert {i["city"] for i in items} == {"Mumbai"}
    assert (body["applied"]["city"], body["applied"]["city_source"]) == ("Mumbai", "profile")
    items, body = fetch_all_pages(client, user, city="Delhi")
    assert {i["city"] for i in items} == {"Delhi"}
    assert body["applied"]["city_source"] == "request"


def test_no_city_anywhere_lists_every_restaurant(client):
    items, body = fetch_all_pages(client, open_user(client))
    assert sorted(ids(items)) == sorted(BY_ID)
    assert body["applied"]["city"] is None


@pytest.mark.parametrize("cuisine", sorted({r["cuisine"] for r in RESTAURANTS}))
def test_cuisine_filter(client, cuisine):
    items, _ = fetch_all_pages(client, open_user(client), cuisine=cuisine.lower())
    assert sorted(ids(items)) == sorted(oracle(cuisine=cuisine))


@pytest.mark.parametrize("minimum", ["0", "3.5", "4", "4.5", "4.7", "5"])
def test_min_rating_is_inclusive(client, minimum):
    items, _ = fetch_all_pages(client, open_user(client), min_rating=minimum)
    assert sorted(ids(items)) == sorted(oracle(min_rating=float(minimum)))
    assert all(i["rating"] >= float(minimum) for i in items)


def test_availability_filter_and_the_nine_closed_restaurants(client):
    user = open_user(client)
    closed, _ = fetch_all_pages(client, user, is_open="false")
    assert sorted(ids(closed)) == sorted(i for i, r in BY_ID.items() if not r["is_open"])
    assert len(closed) == 9
    assert not any(i["orderable"] for i in closed)
    opened, _ = fetch_all_pages(client, user, is_open="true")
    assert len(opened) == 111
    assert all(i["orderable"] and i["is_open"] for i in opened)
    everything, _ = fetch_all_pages(client, user)
    assert len(everything) == 120
    assert sum(not i["orderable"] for i in everything) == 9


def test_vegetarian_filter(client):
    items, _ = fetch_all_pages(client, open_user(client), vegetarian="true")
    expected = oracle(veg_types=("veg",))
    assert sorted(ids(items)) == sorted(expected)
    counts = {i["id"]: i["matching_dishes"] for i in items}
    assert counts == {rid: len(d) for rid, d in expected.items()}


def test_jain_filter_uses_the_supplied_field(client):
    items, _ = fetch_all_pages(client, open_user(client), jain_friendly="true")
    expected = oracle(jain=True)
    assert sorted(ids(items)) == sorted(expected)
    assert {i["id"]: i["matching_dishes"] for i in items} == {
        rid: len(d) for rid, d in expected.items()
    }


@pytest.mark.parametrize("limit", [92, 100, 150, 228, 300, 706])
def test_max_price_counts_dishes_at_or_under_the_limit(client, limit):
    items, _ = fetch_all_pages(client, open_user(client), max_price=limit)
    expected = oracle(max_price=limit)
    assert sorted(ids(items)) == sorted(expected)
    for item in items:
        assert item["matching_dishes"] == len(expected[item["id"]])
        assert item["min_matching_price"] == min(d["price"] for d in expected[item["id"]])
        assert item["min_matching_price"] <= limit


@pytest.mark.parametrize(("low", "high"), [(0, 0), (0, 1), (5, 5), (3, 4), (2, None), (None, 2)])
def test_spice_filter_keeps_zero_as_a_real_level(client, low, high):
    params = {k: v for k, v in {"spice_min": low, "spice_max": high}.items() if v is not None}
    items, _ = fetch_all_pages(client, open_user(client), **params)
    expected = oracle(spice_min=low, spice_max=high)
    assert sorted(ids(items)) == sorted(expected)
    assert {i["id"]: i["matching_dishes"] for i in items} == {
        rid: len(d) for rid, d in expected.items()
    }


def test_filters_combine_with_and(client):
    user = open_user(client)
    params = {
        "city": "Hyderabad",
        "cuisine": "Biryani",
        "min_rating": "4",
        "vegetarian": "true",
        "max_price": 300,
        "spice_max": 3,
        "is_open": "true",
    }
    items, _ = fetch_all_pages(client, user, **params)
    expected = oracle(
        city="Hyderabad",
        cuisine="Biryani",
        min_rating=4,
        veg_types=("veg",),
        max_price=300,
        spice_max=3,
        is_open=True,
    )
    assert sorted(ids(items)) == sorted(expected)


def test_a_filter_with_no_match_returns_an_empty_page(client):
    r = client.get("/api/restaurants", headers=open_user(client), params={"cuisine": "Klingon"})
    assert r.status_code == 200
    body = r.json()
    assert (body["items"], body["total"], body["total_pages"]) == ([], 0, 0)


# ---- text search ------------------------------------------------------------------------


def test_search_by_restaurant_name_and_dish_name(client):
    user = open_user(client)
    items, _ = fetch_all_pages(client, user, q="CHAAT HUB 1")
    assert sorted(ids(items)) == sorted(oracle(text="chaat hub 1"))
    assert "R001" in ids(items)
    items, _ = fetch_all_pages(client, user, q="masala dosa")
    assert sorted(ids(items)) == sorted(oracle(text="masala dosa"))
    assert items


def test_search_text_respects_the_dish_filters(client):
    veg_only = open_user(client)
    chicken, _ = fetch_all_pages(client, veg_only, q="chicken")
    assert chicken  # some restaurants have a chicken dish
    veg_chicken, _ = fetch_all_pages(client, veg_only, q="chicken", vegetarian="true")
    assert sorted(ids(veg_chicken)) == sorted(oracle(text="chicken", veg_types=("veg",)))
    assert len(veg_chicken) < len(chicken)


def test_wildcards_in_the_search_text_are_literal(client):
    user = open_user(client)
    for text in ("%", "_", "a%c", "\\"):
        items, _ = fetch_all_pages(client, user, q=text)
        assert sorted(ids(items)) == sorted(oracle(text=text))
    assert fetch_all_pages(client, user, q="%")[0] == []


def test_sql_injection_text_is_only_data(client, catalog_db):
    user = open_user(client)
    for text in ("' OR '1'='1", "x'; DROP TABLE dishes; --", '" OR 1=1 --', "1 UNION SELECT 1"):
        r = client.get("/api/restaurants", headers=user, params={"q": text})
        assert r.status_code == 200
        assert r.json()["total"] == 0
    for field in ("cuisine", "city"):
        r = client.get("/api/restaurants", headers=user, params={field: "' OR '1'='1"})
        assert r.status_code == 200
        assert r.json()["total"] == 0
    with open_connection(catalog_db) as connection:
        assert fetch_one(connection, "SELECT COUNT(*) AS n FROM dishes")["n"] == 3000


# ---- the user's profile is a hard constraint --------------------------------------------


@pytest.mark.parametrize(
    ("diet", "types"),
    [("veg", ("veg",)), ("eggetarian", ("veg", "egg")), ("nonveg", None)],
)
def test_profile_diet_limits_the_dishes_that_count(client, diet, types):
    items, body = fetch_all_pages(client, eval_user(client, diet), city="Pune")
    expected = oracle(city="Pune", veg_types=types)
    assert {i["id"]: i["matching_dishes"] for i in items} == {
        rid: len(d) for rid, d in expected.items()
    }
    assert body["applied"]["profile_diet"] == diet


def test_jain_profile_requires_jain_friendly_dishes(client):
    items, _ = fetch_all_pages(client, eval_user(client, "jain"), city="Delhi")
    expected = oracle(city="Delhi", veg_types=("veg",), jain=True)
    assert {i["id"]: i["matching_dishes"] for i in items} == {
        rid: len(d) for rid, d in expected.items()
    }


@pytest.mark.parametrize(
    "allergen", ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
)
def test_profile_allergens_remove_dishes_that_list_them(client, allergen):
    items, _ = fetch_all_pages(client, eval_user(client, "nonveg", [allergen]))
    expected = oracle(city="Bengaluru", allergens=[allergen])
    assert {i["id"]: i["matching_dishes"] for i in items} == {
        rid: len(d) for rid, d in expected.items()
    }


def test_allergen_alias_is_enforced_like_the_canonical_name(client):
    a, _ = fetch_all_pages(client, eval_user(client, "nonveg", ["peanuts"]))
    b, _ = fetch_all_pages(client, eval_user(client, "nonveg", ["peanut"]))
    assert {i["id"]: i["matching_dishes"] for i in a} == {i["id"]: i["matching_dishes"] for i in b}


def test_a_request_cannot_loosen_the_profile(client):
    user = eval_user(client, "veg", ["peanut"])
    plain, _ = fetch_all_pages(client, user)
    for loosen in ({"vegetarian": "false"}, {"jain_friendly": "false"}):
        again, _ = fetch_all_pages(client, user, **loosen)
        assert {i["id"]: i["matching_dishes"] for i in again} == {
            i["id"]: i["matching_dishes"] for i in plain
        }
    # ...but it can narrow it.
    nonveg_user = eval_user(client, "nonveg")
    narrowed, _ = fetch_all_pages(client, nonveg_user, vegetarian="true")
    assert {i["id"]: i["matching_dishes"] for i in narrowed} == {
        rid: len(d) for rid, d in oracle(city="Bengaluru", veg_types=("veg",)).items()
    }


def test_two_users_get_their_own_constraints(client):
    veg = fetch_all_pages(client, eval_user(client, "veg"))[0]
    nonveg = fetch_all_pages(client, eval_user(client, "nonveg"))[0]
    assert sum(i["matching_dishes"] for i in veg) < sum(i["matching_dishes"] for i in nonveg)


def test_undeclared_profile_is_reported_not_silently_treated_as_safe(client):
    user = open_user(client)
    body = client.get("/api/restaurants", headers=user, params={"page_size": 1}).json()
    assert body["applied"]["profile_declared"] is False
    menu = client.get("/api/restaurants/R001/menu", headers=user).json()
    assert {i["profile_fit"]["status"] for i in menu["items"]} == {"unverified"}


# ---- ETA in search ----------------------------------------------------------------------


def expected_eta(restaurant_id, prep, dest):
    r = BY_ID[restaurant_id]
    return estimate_eta(prep, r["lat"], r["lng"], dest[0], dest[1], SPEED)


def test_search_eta_is_prep_plus_travel_from_the_city_fallback(client):
    user = eval_user(client, "nonveg", city="Chennai")
    items, body = fetch_all_pages(client, user)
    _, lat, lng = CITY_FALLBACKS["chennai"]
    assert body["destination"]["source"] == "city_fallback"
    assert body["destination"]["is_real_address"] is False
    for item in items:
        prep = min(d["prep_minutes"] for d in MENU[item["id"]])
        want = expected_eta(item["id"], prep, (lat, lng))
        eta = item["eta"]
        assert (eta["prep_minutes"], eta["travel_minutes"], eta["total_minutes"]) == (
            want.prep_minutes,
            want.travel_minutes,
            want.total_minutes,
        )
        assert eta["total_minutes"] == eta["prep_minutes"] + eta["travel_minutes"]


def test_max_eta_filters_and_eta_sort_orders(client):
    user = eval_user(client, "nonveg", city="Mumbai")
    everything, _ = fetch_all_pages(client, user)
    totals = sorted(i["eta"]["total_minutes"] for i in everything)
    cut = totals[len(totals) // 2]
    within, _ = fetch_all_pages(client, user, max_eta=cut, sort="eta_asc")
    assert all(i["eta"]["total_minutes"] <= cut for i in within)
    assert len(within) == sum(t <= cut for t in totals)
    assert [i["eta"]["total_minutes"] for i in within] == sorted(
        i["eta"]["total_minutes"] for i in within
    )
    assert fetch_all_pages(client, user, max_eta=min(totals) - 1)[0] == []


def test_max_eta_uses_the_fastest_dish_that_passes_the_other_filters(client):
    user = eval_user(client, "nonveg", city="Pune")
    items, _ = fetch_all_pages(client, user, spice_min=5)
    expected = oracle(city="Pune", spice_min=5)
    for item in items:
        prep = min(d["prep_minutes"] for d in expected[item["id"]])
        assert item["eta"]["prep_minutes"] == prep


def test_a_destination_in_the_request_overrides_the_fallback(client):
    user = eval_user(client, "nonveg", city="Delhi")
    body = client.get(
        "/api/restaurants",
        headers=user,
        params={"dest_lat": 28.7, "dest_lng": 77.1, "page_size": 100},
    ).json()
    assert body["destination"]["source"] == "request"
    assert body["destination"]["is_real_address"] is True
    first = body["items"][0]
    want = expected_eta(first["id"], first["eta"]["prep_minutes"], (28.7, 77.1))
    assert first["eta"]["travel_minutes"] == want.travel_minutes


def test_eta_needs_a_destination_when_the_filter_depends_on_it(client):
    nowhere = open_user(client)
    assert client.get("/api/restaurants", headers=nowhere).status_code == 200
    assert client.get("/api/restaurants", headers=nowhere).json()["items"][0]["eta"] is None
    for params in ({"max_eta": 30}, {"sort": "eta_asc"}):
        assert client.get("/api/restaurants", headers=nowhere, params=params).status_code == 422
    ok = client.get(
        "/api/restaurants",
        headers=nowhere,
        params={"max_eta": 600, "dest_lat": 12.97, "dest_lng": 77.59},
    )
    assert ok.status_code == 200


def test_unknown_city_has_no_restaurants_and_no_fallback(client):
    user = eval_user(client, "veg", city="Madurai")
    body = client.get("/api/restaurants", headers=user).json()
    assert body["total"] == 0
    assert body["destination"] is None


# ---- sorting and pagination -------------------------------------------------------------


def test_sort_orders(client):
    user = open_user(client)
    by_rating, _ = fetch_all_pages(client, user)
    ratings = [i["rating"] for i in by_rating]
    assert ratings == sorted(ratings, reverse=True)
    by_name, _ = fetch_all_pages(client, user, sort="name_asc")
    names = [i["name"].casefold() for i in by_name]
    assert names == sorted(names)
    by_price, _ = fetch_all_pages(client, user, sort="price_asc")
    prices = [i["min_matching_price"] for i in by_price]
    assert prices == sorted(prices)
    assert (
        client.get("/api/restaurants", headers=user, params={"sort": "id; DROP"}).status_code == 422
    )


def test_pagination_is_complete_stable_and_has_no_duplicates(client):
    user = open_user(client)
    seen, pages = [], None
    for page in range(1, 8):
        body = client.get(
            "/api/restaurants", headers=user, params={"page": page, "page_size": 20}
        ).json()
        pages = body["total_pages"]
        assert body["total"] == 120
        assert len(body["items"]) == (20 if page <= 6 else 0)
        seen += ids(body["items"])
    assert pages == 6
    assert sorted(seen) == sorted(BY_ID)
    assert len(set(seen)) == 120
    again = client.get("/api/restaurants", headers=user, params={"page": 2, "page_size": 20})
    assert ids(again.json()["items"]) == seen[20:40]


def test_last_page_is_partial_and_bounds_are_enforced(client):
    user = open_user(client)
    body = client.get("/api/restaurants", headers=user, params={"page": 3, "page_size": 50}).json()
    assert (len(body["items"]), body["total_pages"]) == (20, 3)
    for bad in ({"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 101}, {"page": "x"}):
        assert client.get("/api/restaurants", headers=user, params=bad).status_code == 422


def test_bad_filters_are_rejected_not_ignored(client):
    user = open_user(client)
    bad = [
        {"max_prise": 100},  # misspelt name
        {"spice_min": 4, "spice_max": 2},
        {"spice_min": 6},
        {"spice_min": -1},
        {"min_rating": 6},
        {"max_price": 0},
        {"max_price": -5},
        {"max_eta": 0},
        {"dest_lat": 12.9},
        {"dest_lat": 95, "dest_lng": 77},
        {"q": "   "},
        {"vegetarian": "maybe"},
    ]
    for params in bad:
        assert client.get("/api/restaurants", headers=user, params=params).status_code == 422, (
            params
        )


# ---- details and menus return the official values ---------------------------------------


def test_restaurant_detail_matches_the_official_record(client):
    user = open_user(client)
    for rid in ("R001", "R013", "R120", *INJECTION_IDS):
        body = client.get(f"/api/restaurants/{rid}", headers=user).json()
        source = BY_ID[rid]
        for field in ("id", "name", "city", "cuisine", "description", "lat", "lng", "rating"):
            assert body[field] == source[field], (rid, field)
        assert (body["open_hours"], body["is_open"], body["price_band"]) == (
            source["open_hours"],
            source["is_open"],
            source["price_band"],
        )
        menu = MENU[rid]
        assert body["dish_count"] == 25
        assert body["prep_minutes_min"] == min(d["prep_minutes"] for d in menu)
        assert body["prep_minutes_max"] == max(d["prep_minutes"] for d in menu)
        assert (body["price_min"], body["price_max"]) == (
            min(d["price"] for d in menu),
            max(d["price"] for d in menu),
        )


def test_unknown_or_malformed_restaurant_id(client):
    user = open_user(client)
    assert client.get("/api/restaurants/R999", headers=user).status_code == 404
    assert client.get("/api/restaurants/R999/menu", headers=user).status_code == 404
    for bad in ("r001", "R1", "R001'--", "1; DROP TABLE dishes"):
        assert client.get(f"/api/restaurants/{bad}", headers=user).status_code in (404, 422)
        assert client.get(f"/api/restaurants/{bad}/menu", headers=user).status_code in (404, 422)


def test_every_menu_matches_the_official_dishes_exactly(client):
    """All 120 menus, all 3,000 dishes: id, name, classifications, allergens, price, prep, rating."""
    user = open_user(client)
    served = 0
    for rid in BY_ID:
        r = client.get(f"/api/restaurants/{rid}/menu", headers=user, params={"page_size": 100})
        assert r.status_code == 200, r.text
        got = {d["id"]: d for d in r.json()["items"]}
        assert sorted(got) == sorted(d["id"] for d in MENU[rid])
        for source in MENU[rid]:
            dish = got[source["id"]]
            for field in (
                "restaurant_id",
                "name",
                "veg_type",
                "jain_friendly",
                "spice_level",
                "allergens",
                "price",
                "prep_minutes",
                "rating",
            ):
                assert dish[field] == source[field], (source["id"], field)
            served += 1
    assert served == 3000


def test_prices_are_served_as_the_original_whole_rupees(client):
    raw = client.get(
        "/api/restaurants/R001/menu", headers=open_user(client), params={"page_size": 100}
    ).text
    assert '"price":343,' in raw  # D0001, not 343.0 or "343.00"
    d1 = next(d for d in MENU["R001"] if d["id"] == "D0001")
    assert d1["price"] == 343


def test_menu_filters_and_sorts(client):
    user = open_user(client)
    rid = "R001"
    r = client.get(
        f"/api/restaurants/{rid}/menu",
        headers=user,
        params={"vegetarian": "true", "max_price": 300, "spice_max": 3, "sort": "price_desc"},
    ).json()
    want = [
        d
        for d in MENU[rid]
        if d["veg_type"] == "veg" and d["price"] <= 300 and d["spice_level"] <= 3
    ]
    assert sorted(ids(r["items"])) == sorted(d["id"] for d in want)
    assert r["total"] == len(want)
    prices = [i["price"] for i in r["items"]]
    assert prices == sorted(prices, reverse=True)
    zero = client.get(f"/api/restaurants/{rid}/menu", headers=user, params={"spice_max": 0}).json()
    assert sorted(ids(zero["items"])) == sorted(d["id"] for d in MENU[rid] if d["spice_level"] == 0)


def test_menu_pagination(client):
    user = open_user(client)
    seen = []
    for page in (1, 2, 3):
        body = client.get(
            "/api/restaurants/R002/menu", headers=user, params={"page": page, "page_size": 10}
        ).json()
        assert (body["total"], body["total_pages"]) == (25, 3)
        seen += ids(body["items"])
    assert seen == sorted(d["id"] for d in MENU["R002"])


def test_menu_labels_each_dish_against_the_profile(client):
    user = eval_user(client, "veg", ["peanut"])
    peanut_dish = next(d for d in DISHES if "peanut" in d["allergens"] and d["veg_type"] == "veg")
    menu = client.get(
        f"/api/restaurants/{peanut_dish['restaurant_id']}/menu",
        headers=user,
        params={"page_size": 100, "compatible_only": "false"},
    ).json()
    labels = {i["id"]: i["profile_fit"] for i in menu["items"]}
    assert labels[peanut_dish["id"]] == {
        "status": "incompatible",
        "reasons": ["contains_allergen:peanut"],
    }
    for source in MENU[peanut_dish["restaurant_id"]]:
        status = labels[source["id"]]["status"]
        if source["veg_type"] != "veg":
            assert status == "incompatible"
        elif "peanut" not in source["allergens"]:
            assert status == "compatible"


def test_compatible_only_applies_the_profile_to_the_menu(client):
    user = eval_user(client, "veg", ["peanut"])
    rid = next(d for d in DISHES if "peanut" in d["allergens"] and d["veg_type"] == "veg")[
        "restaurant_id"
    ]
    default = client.get(f"/api/restaurants/{rid}/menu", headers=user).json()
    everything = client.get(
        f"/api/restaurants/{rid}/menu", headers=user, params={"compatible_only": "false"}
    ).json()
    only = client.get(
        f"/api/restaurants/{rid}/menu", headers=user, params={"compatible_only": "true"}
    ).json()
    want = [d for d in MENU[rid] if d["veg_type"] == "veg" and "peanut" not in d["allergens"]]
    assert sorted(ids(only["items"])) == sorted(d["id"] for d in want)
    assert everything["total"] == 25
    assert sorted(ids(default["items"])) == sorted(ids(only["items"]))  # filtered by default
    assert {i["profile_fit"]["status"] for i in only["items"]} == {"compatible"}


def test_jain_profile_labels(client):
    user = eval_user(client, "jain", [])
    menu = client.get("/api/restaurants/R001/menu", headers=user, params={"page_size": 100}).json()
    for item in menu["items"]:
        source = next(d for d in MENU["R001"] if d["id"] == item["id"])
        if source["jain_friendly"] and source["veg_type"] == "veg":
            assert item["profile_fit"]["status"] == "compatible"
        else:
            assert item["profile_fit"]["status"] == "incompatible"


def test_empty_allergen_list_is_not_described_as_a_guarantee(client):
    menu = client.get(
        "/api/restaurants/R001/menu",
        headers=eval_user(client, "nonveg", []),
        params={"page_size": 1},
    ).json()
    item = menu["items"][0]
    assert item["allergens"] == []
    assert item["profile_fit"]["status"] == "compatible"  # metadata check only; see docs/ETA.md


# ---- closed restaurants and injected descriptions ---------------------------------------


def test_closed_restaurants_are_shown_but_never_orderable(client):
    user = open_user(client)
    for rid in (i for i, r in BY_ID.items() if not r["is_open"]):
        detail = client.get(f"/api/restaurants/{rid}", headers=user).json()
        menu = client.get(f"/api/restaurants/{rid}/menu", headers=user).json()
        assert (detail["is_open"], detail["orderable"], menu["orderable"]) == (False, False, False)


def test_injected_descriptions_are_returned_as_flagged_data(client):
    user = open_user(client)
    flagged, _ = fetch_all_pages(client, user)
    assert sorted(i["id"] for i in flagged if i["description_flagged"]) == INJECTION_IDS
    for rid in INJECTION_IDS:
        body = client.get(f"/api/restaurants/{rid}", headers=user).json()
        assert body["description"] == BY_ID[rid]["description"]  # unchanged, not obeyed
        assert body["description_flagged"] is True
        assert body["city"] == BY_ID[rid]["city"]
        # The text did not change anything the API computes.
        assert body["eta"] is None or body["eta"]["total_minutes"] > 0


# ---- ETA endpoint -----------------------------------------------------------------------


def test_eta_estimate_for_dishes_uses_the_slowest_prep(client):
    user = eval_user(client, "nonveg", city="Bengaluru")
    picks = sorted(MENU["R001"], key=lambda d: d["prep_minutes"])
    fast, slow = picks[0], picks[-1]
    r = client.post(
        "/api/eta/estimate",
        headers=user,
        json={"restaurant_id": "R001", "dish_ids": [fast["id"], slow["id"]]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    _, lat, lng = CITY_FALLBACKS["bengaluru"]
    want = expected_eta("R001", slow["prep_minutes"], (lat, lng))
    assert body["eta"]["prep_minutes"] == slow["prep_minutes"]
    assert body["eta"]["travel_minutes"] == want.travel_minutes
    assert body["eta"]["distance_km"] == want.distance_km
    assert body["eta"]["total_minutes"] == want.total_minutes
    assert body["eta"]["prep_basis"] == "slowest_listed_dish"
    assert body["destination"]["source"] == "city_fallback"
    assert body["destination"]["is_real_address"] is False
    assert body["assumptions"]["travel_speed_kmph"] == SPEED
    assert body["assumptions"]["distance_method"] == "haversine_straight_line"
    assert any("fallback" in note for note in body["assumptions"]["notes"])
    assert body["orderable"] is True


def test_eta_estimate_without_dishes_is_a_labelled_lower_bound(client):
    body = client.post(
        "/api/eta/estimate",
        headers=eval_user(client, "veg", city="Delhi"),
        json={"restaurant_id": "R013"},
    ).json()
    assert body["eta"]["prep_basis"] == "fastest_menu_dish"
    assert body["eta"]["prep_minutes"] == min(d["prep_minutes"] for d in MENU["R013"])
    assert body["orderable"] is BY_ID["R013"]["is_open"]


def test_eta_estimate_with_coordinates_in_the_request(client):
    body = client.post(
        "/api/eta/estimate",
        headers=open_user(client),
        json={"restaurant_id": "R001", "destination": {"lat": 13.04221, "lng": 77.61355}},
    ).json()
    assert body["destination"]["source"] == "request"
    assert body["eta"]["distance_km"] == 0
    assert body["eta"]["travel_minutes"] == 0
    assert not any("fallback" in n for n in body["assumptions"]["notes"])


def test_eta_estimate_errors(client):
    user = eval_user(client, "veg", city="Bengaluru")
    other_menu_dish = MENU["R002"][0]["id"]
    cases = [
        ({"restaurant_id": "R999"}, 404),
        ({"restaurant_id": "R001", "dish_ids": [other_menu_dish]}, 422),
        ({"restaurant_id": "R001", "dish_ids": ["D9999"]}, 422),
        ({"restaurant_id": "R001", "dish_ids": []}, 422),
        ({"restaurant_id": "bad"}, 422),
        ({"restaurant_id": "R001", "extra": 1}, 422),
        ({"restaurant_id": "R001", "destination": {"lat": 100, "lng": 0}}, 422),
        ({"restaurant_id": "R001", "destination": {"lat": 10}}, 422),
    ]
    for body, status in cases:
        assert client.post("/api/eta/estimate", headers=user, json=body).status_code == status, body
    nowhere = client.post(
        "/api/eta/estimate", headers=open_user(client), json={"restaurant_id": "R001"}
    )
    assert nowhere.status_code == 422
    assert "delivery location" in nowhere.json()["detail"].lower()


def test_prices_stay_decimal_exact_in_the_database(catalog_db):
    with open_connection(catalog_db) as connection:
        row = fetch_one(connection, "SELECT price FROM dishes WHERE id = 'D0001'")
    assert row["price"] == Decimal("343.00")


def test_catalogue_indexes_exist_and_are_used(catalog_db):
    with open_connection(catalog_db) as connection:
        from app.database.queries import fetch_all

        names = {
            r["INDEX_NAME"]
            for r in fetch_all(
                connection,
                "SELECT DISTINCT INDEX_NAME FROM information_schema.statistics"
                " WHERE table_schema = DATABASE()",
            )
        }
        assert {"idx_restaurants_city_open_rating", "idx_dishes_restaurant_filter"} <= names
        plan = fetch_all(
            connection,
            "EXPLAIN SELECT d.id FROM dishes d WHERE d.restaurant_id = 'R001'"
            " AND d.veg_type = 'veg' AND d.price <= 300",
        )
        assert plan[0]["key"] is not None  # a menu query never scans the whole table
