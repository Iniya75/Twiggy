"""Diet and allergen rules applied to catalogue rows.

Phase 3 uses these for search filtering and for labelling menu dishes. Phase 5 builds the
Food Safety Passport on top. Metadata only: it says nothing about kitchen cross-contact.
"""

from collections.abc import Iterable
from typing import Literal

from app.guardrails.allergens import canonical_allergens

Compatibility = Literal["compatible", "incompatible", "unverified"]

# veg_type values a diet may eat. jain additionally requires jain_friendly (see below).
VEG_TYPES_BY_DIET: dict[str, tuple[str, ...]] = {
    "veg": ("veg",),
    "jain": ("veg",),
    "eggetarian": ("veg", "egg"),
}


def allowed_veg_types(diet: str | None) -> tuple[str, ...] | None:
    """None means no restriction (non-veg, or diet not declared)."""
    return VEG_TYPES_BY_DIET.get(diet) if diet else None


def requires_jain_friendly(diet: str | None) -> bool:
    return diet == "jain"


def classify_dish(
    diet: str | None,
    allergens: Iterable[str] | None,
    *,
    veg_type: str,
    jain_friendly: bool,
    dish_allergens: Iterable[str],
) -> tuple[Compatibility, list[str]]:
    """Compare one dish with the profile. A definite conflict wins; otherwise a profile that
    does not declare diet or allergens can only be 'unverified', never 'compatible'."""
    reasons: list[str] = []
    allowed = allowed_veg_types(diet)
    if allowed is not None and veg_type not in allowed:
        reasons.append(f"diet_{diet}_excludes_{veg_type}")
    if requires_jain_friendly(diet) and not jain_friendly:
        reasons.append("not_marked_jain_friendly")
    if allergens is not None:
        hits = canonical_allergens(dish_allergens) & canonical_allergens(allergens)
        reasons.extend(f"contains_allergen:{name}" for name in sorted(hits))
    if reasons:
        return "incompatible", reasons
    if diet is None or allergens is None:
        return "unverified", ["profile_diet_or_allergens_not_declared"]
    return "compatible", []
