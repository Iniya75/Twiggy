"""Order replacement candidates. Safety filtering happens before this, in the menu service."""


def rank_replacements(original_price, candidates: list[dict], limit: int = 3) -> list[dict]:
    """Closest price first, then better rating, then faster preparation."""
    return sorted(
        candidates,
        key=lambda d: (abs(d["price"] - original_price), -d["rating"], d["prep_minutes"], d["id"]),
    )[:limit]
