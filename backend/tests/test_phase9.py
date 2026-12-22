from datetime import datetime
from decimal import Decimal

from app.eta.confidence import assess
from app.optimizer.meals import combine
from app.optimizer.repair import rank_replacements


def dish(i, price, rating=4):
    return {"id": i, "price": Decimal(price), "rating": Decimal(rating), "prep_minutes": 10}


def test_never_exceeds_budget_including_fee():
    options = combine([dish("a", 100), dish("b", 200)], Decimal(450), 3, Decimal(50))
    assert options and all(o["total"] <= 450 for o in options)


def test_nothing_fits():
    assert combine([dish("a", 100)], Decimal(299), 3, Decimal(0)) == []


def test_eta_confidence_levels():
    now = datetime(2026, 1, 1)
    assert assess(40, True, True, now)["confidence"] == "MEDIUM"
    assert assess(40, False, True, now)["confidence"] == "LOW"


def test_replacements_closest_price_then_rating():
    found = rank_replacements(
        Decimal(100), [dish("far", 200, 5), dish("low", 110, 3), dish("high", 90, 5)]
    )
    assert [d["id"] for d in found] == ["high", "low", "far"]
