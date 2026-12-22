"""Map accepted allergen spellings to the dataset identifiers.

Profiles keep what the user submitted and dish rows keep what the dataset supplied. Aliases are
applied only here, at comparison time.
"""

from collections.abc import Iterable
from dataclasses import dataclass

KNOWN_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

_ALIASES = {
    "eggs": "egg",
    "milk": "dairy",
    "peanuts": "peanut",
    "soya": "soy",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nuts": "tree_nut",
}


def canonical_allergen(value: str) -> str:
    """Return the dataset identifier, or raise if the allergen cannot be enforced."""
    name = value.strip().casefold()
    name = _ALIASES.get(name, name)
    if name not in KNOWN_ALLERGENS:
        raise ValueError(f"unknown allergen; supported: {', '.join(KNOWN_ALLERGENS)}")
    return name


def canonical_allergens(values: Iterable[str]) -> set[str]:
    return {canonical_allergen(value) for value in values}


@dataclass(frozen=True)
class DishAllergens:
    """What a dish's allergen metadata tells us.

    listed: the values as supplied, or None if the field is missing or not a list of text.
    known: the recognised identifiers. A conflict with any of them is still a conflict.
    complete: False if anything is missing or unrecognised, so "no conflict" proves nothing.
    """

    listed: list[str] | None
    known: frozenset[str]
    complete: bool


def read_dish_allergens(raw: object) -> DishAllergens:
    if not isinstance(raw, list | tuple):
        return DishAllergens(None, frozenset(), False)
    known: set[str] = set()
    complete = True
    for value in raw:
        try:
            known.add(canonical_allergen(value))
        except (ValueError, AttributeError):  # unrecognised text, or not text at all
            complete = False
    listed = list(raw) if all(isinstance(value, str) for value in raw) else None
    return DishAllergens(listed, frozenset(known), complete)
