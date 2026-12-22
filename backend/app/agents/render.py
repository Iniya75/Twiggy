"""Text built by the application from MCP results, so money and order facts are exact."""

import re
from typing import Any

# A claim that an order went through. Checked only when no order tool succeeded this turn.
_CLAIM = re.compile(
    r"\b(?:i(?:'ve| have)? (?:successfully )?(?:placed|ordered)"
    r"|order (?:has been|was|is|is now) (?:successfully )?(?:placed|confirmed)"
    r"|successfully placed|order placed)\b",
    re.IGNORECASE,
)
_NEGATED = re.compile(r"(?:\bnot\b|\bno\b|n't)[^.!?]{0,20}$", re.IGNORECASE)


def claims_order_placed(text: str) -> bool:
    text = text.replace("\u2019", "'")
    return any(not _NEGATED.search(text[: m.start()]) for m in _CLAIM.finditer(text))


def _money(value: Any) -> str:
    return f"₹{float(value):,.2f}"


def preview(data: dict[str, Any]) -> str:
    lines = [f"Order preview: {data['restaurant']['name']}"]
    lines += [
        f"- {i['quantity']} × {i['name']} @ {_money(i['unit_price'])} = {_money(i['line_total'])}"
        for i in data["items"]
    ]
    lines.append(f"Subtotal {_money(data['subtotal'])}")
    lines.append(f"Delivery fee {_money(data['delivery_fee'])}")
    lines.append(f"Total {_money(data['total'])}")
    if data.get("budget") is not None:
        lines.append(f"Budget limit {_money(data['budget'])}")
    if eta := data.get("eta"):
        lines.append(f"Estimated delivery: about {eta['total_minutes']} minutes (an estimate)")
    lines.append(f"Deliver to: {data['delivery_address']}")
    lines.append(data["allergen_validation"]["note"])
    if data["allergen_validation"]["status"] == "NEEDS_VERIFICATION":
        lines.append("Some items could not be fully verified from the catalogue data.")
    lines.append("Simulated order: no real food is delivered and no money is charged.")
    if data["requires_high_value_confirmation"]:
        lines.append(
            "This total needs a second approval that I cannot give for you. Approve it with the"
            " high-value confirmation (POST /api/orders/confirm-high-value), then reply yes."
        )
    else:
        lines.append("Reply yes to place this order. Nothing has been ordered yet.")
    return "\n".join(lines)


def receipt(order: dict[str, Any]) -> str:
    text = f"Order #{order['id']} placed (simulated). Status {order['status']}."
    text += f" Total {_money(order['total'])}."
    if order.get("eta_minutes"):
        text += f" Estimated delivery in about {order['eta_minutes']} minutes."
    return text
