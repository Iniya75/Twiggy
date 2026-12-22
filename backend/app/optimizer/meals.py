"""Deterministic meal combinations. Assumes one dish per person: the data has no serving sizes."""

from decimal import Decimal
from itertools import combinations_with_replacement

ASSUMPTION = "Assumes one dish per person; the dataset has no serving sizes."


def combine(dishes: list[dict], budget: Decimal, party: int, fee: Decimal) -> list[dict]:
    """Best combinations of `party` dishes from one restaurant, within budget including fee."""
    ranked = sorted(dishes, key=lambda d: (-d["rating"], d["price"], d["id"]))[:8]
    cheap = sorted(dishes, key=lambda d: (d["price"], d["id"]))[:8]
    pool = list({d["id"]: d for d in ranked + cheap}.values())
    found = []
    for combo in combinations_with_replacement(pool, party):
        total = sum((d["price"] for d in combo), fee)
        if total <= budget:
            found.append(
                {
                    "dishes": list(combo),
                    "total": total,
                    "variety": len({d["id"] for d in combo}),
                    "rating": round(float(sum(d["rating"] for d in combo)) / party, 2),
                    "prep_minutes": max(d["prep_minutes"] for d in combo),
                }
            )
    return sorted(found, key=rank)[:3]


def rank(option: dict) -> tuple:
    return (-option["variety"], -option["rating"], option["prep_minutes"], -option["total"])
