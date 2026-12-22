"""Food Safety Passport: a structured, deterministic assessment of one dish for one profile."""

from collections.abc import Iterable
from datetime import UTC, datetime

from app.guardrails.allergens import canonical_allergens, read_dish_allergens
from app.guardrails.diet import classify_dish, requires_jain_friendly
from app.schemas.food_safety import (
    AllergenCheck,
    CrossContamination,
    DietCheck,
    IngredientMetadata,
    JainCheck,
    Passport,
    PassportStatus,
)

INGREDIENT_NOTE = "The catalogue has no ingredient lists, so ingredients cannot be checked."
CROSS_CONTAMINATION_NOTE = (
    "No kitchen data is available. Cross-contamination cannot be ruled out, even when no "
    "allergens are listed."
)
_DIET_REASONS = ("diet_", "not_marked_")


def status_for(compatibility: str, reasons: list[str]) -> PassportStatus:
    """An allergen conflict is reported ahead of a diet conflict: it is the health risk."""
    if any(reason.startswith("contains_allergen:") for reason in reasons):
        return "REJECTED_ALLERGEN"
    if any(reason.startswith(_DIET_REASONS) for reason in reasons):
        return "REJECTED_DIET"
    return "PASSED_METADATA_CHECKS" if compatibility == "compatible" else "NEEDS_VERIFICATION"


def assess(
    *,
    dish_id: str,
    dish_name: str,
    restaurant_id: str,
    veg_type: str | None,
    jain_friendly: bool | None,
    dish_allergens: object,
    diet: str | None,
    allergens: Iterable[str] | None,
) -> Passport:
    profile_allergens = None if allergens is None else list(allergens)
    compatibility, reasons = classify_dish(
        diet,
        profile_allergens,
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        dish_allergens=dish_allergens,
    )
    listed = read_dish_allergens(dish_allergens)
    matched = sorted(listed.known & canonical_allergens(profile_allergens or []))

    if diet is None:
        diet_status = "unverified"
    elif any(r.startswith(_DIET_REASONS) for r in reasons):
        diet_status = "incompatible"
    elif {"veg_type_unknown", "jain_status_unknown"} & set(reasons):
        diet_status = "unverified"
    else:
        diet_status = "compatible"

    if matched:
        allergen_status = "conflict"
    elif profile_allergens is None or not listed.complete:
        allergen_status = "unverified"
    else:
        allergen_status = "no_listed_conflict"

    if not requires_jain_friendly(diet):
        jain_status = "not_required"
    elif jain_friendly is None or veg_type is None:
        jain_status = "unverified"
    else:
        jain_status = "compatible" if jain_friendly and veg_type == "veg" else "incompatible"

    if not listed.complete:
        metadata = "unknown"
    else:
        metadata = "listed" if listed.known else "none_listed"

    return Passport(
        dish_id=dish_id,
        dish_name=dish_name,
        restaurant_id=restaurant_id,
        status=status_for(compatibility, reasons),
        reasons=reasons,
        diet=DietCheck(profile_diet=diet, veg_type=veg_type, status=diet_status),
        allergens=AllergenCheck(
            profile_allergens=profile_allergens,
            listed_allergens=listed.listed,
            matched=matched,
            metadata=metadata,
            status=allergen_status,
        ),
        jain=JainCheck(
            required=requires_jain_friendly(diet),
            jain_friendly=jain_friendly,
            status=jain_status,
        ),
        ingredient_metadata=IngredientMetadata(available=False, note=INGREDIENT_NOTE),
        cross_contamination=CrossContamination(status="UNKNOWN", note=CROSS_CONTAMINATION_NOTE),
        validated_at=datetime.now(UTC),
    )
