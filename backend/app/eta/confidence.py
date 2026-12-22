"""Confidence in an ETA. HIGH is unreachable: there is no road routing or traffic data."""

from datetime import datetime, timedelta


def assess(total_minutes: int, real_address: bool, dishes_listed: bool, now: datetime) -> dict:
    reasons = ["No live traffic or road routing: distance is a straight line."]
    if not real_address:
        reasons.append("Destination is a city-centre fallback.")
    if not dishes_listed:
        reasons.append("No dishes listed, so preparation time is a lower bound.")
    level = "MEDIUM" if real_address and dishes_listed else "LOW"
    margin = 0.15 if level == "MEDIUM" else 0.3
    return {
        "confidence": level,
        "reasons": reasons,
        "window_start": now + timedelta(minutes=round(total_minutes * (1 - margin))),
        "window_end": now + timedelta(minutes=round(total_minutes * (1 + margin))),
    }
