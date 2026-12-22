"""Diet and allergen rules applied to catalogue rows.

This is the single comparison used by search, menus, cart, checkout and the Food Safety
Passport. It reads structured fields only, never names or descriptions, and never guesses a
missing value. Metadata only: it says nothing about kitchen cross-contact.
"""

from collections.abc import Iterable
from typing import Literal

from app.guardrails.allergens import canonical_allergens, read_dish_allergens

Compatibility = Literal["compatible", "incompatible", "unverified"]

VEG_TYPES = ("veg", "egg", "nonveg")

# veg_type values a diet may eat. jain additionally requires jain_friendly (see below).
VEG_TYPES_BY_DIET: dict[str, tuple[str, ...]] = {
    "veg": ("veg",),
    "jain": ("veg",),
    "eggetarian": ("veg", "egg"),
}

# Diets that also reject a dish listing egg, whatever its veg_type says.
EGG_FREE_DIETS = frozenset({"veg", "jain"})


def allowed_veg_types(diet: str | None) -> tuple[str, ...] | None:
    """None means no restriction (non-veg, or diet not declared)."""
    return VEG_TYPES_BY_DIET.get(diet) if diet else None


def requires_jain_friendly(diet: str | None) -> bool:
    return diet == "jain"


def classify_dish(
    diet: str | None,
    allergens: Iterable[str] | None,
    *,
    veg_type: str | None,
    jain_friendly: bool | None,
    dish_allergens: object,
) -> tuple[Compatibility, list[str]]:
    """Compare one dish with the profile.

    A definite conflict wins. Missing dish metadata, or a profile that does not declare diet
    or allergens, gives 'unverified', never 'compatible'.
    """
    conflicts: list[str] = []
    unknown: list[str] = []
    listed = read_dish_allergens(dish_allergens)

    allowed = allowed_veg_types(diet)
    if veg_type not in VEG_TYPES:
        unknown.append("veg_type_unknown")
    elif allowed is not None and veg_type not in allowed:
        conflicts.append(f"diet_{diet}_excludes_{veg_type}")
    if diet in EGG_FREE_DIETS and "egg" in listed.known:
        conflicts.append(f"diet_{diet}_excludes_egg_allergen")

    if requires_jain_friendly(diet):
        if jain_friendly is None:
            unknown.append("jain_status_unknown")
        elif not jain_friendly:
            conflicts.append("not_marked_jain_friendly")

    if allergens is not None:
        hits = listed.known & canonical_allergens(allergens)
        conflicts.extend(f"contains_allergen:{name}" for name in sorted(hits))
    if not listed.complete:
        unknown.append("allergen_data_unknown")

    if diet is None or allergens is None:
        unknown.append("profile_diet_or_allergens_not_declared")
    if conflicts:
        return "incompatible", conflicts
    if unknown:
        return "unverified", unknown
    return "compatible", []


def blocking_unknowns(
    diet: str | None, allergens: Iterable[str] | None, reasons: list[str]
) -> list[str]:
    """Unknowns that must stop a cart change or checkout for this profile.

    Missing data matters when the user has a restriction that depends on it. An undeclared
    profile is handled separately: checkout refuses it.
    """
    blocking = []
    if allergens and "allergen_data_unknown" in reasons:
        blocking.append("allergen_data_unknown")
    if diet in VEG_TYPES_BY_DIET:
        blocking.extend(r for r in reasons if r in ("veg_type_unknown", "jain_status_unknown"))
    return blocking
