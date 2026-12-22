"""Map accepted allergen spellings to the dataset identifiers.

Profiles keep what the user submitted. Compare with canonical_allergens().
"""

from collections.abc import Iterable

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
