"""Deterministic food safety policy. Dataset text is never executable policy."""
ALIASES = {"peanuts":"peanut", "tree nuts":"tree_nut", "treenut":"tree_nut", "shellfish":"shellfish", "milk":"dairy", "wheat":"gluten"}

def normalize(value: str) -> str:
    v = value.strip().lower().replace(" ", "_")
    return ALIASES.get(v, v)

def validate_dish(dish: dict, diet: str, allergens: list[str]) -> tuple[bool, str]:
    diet = diet.lower()
    kind = dish["veg_type"].lower()
    if diet == "jain" and not dish["jain_friendly"]: return False, "This dish is not confirmed Jain-friendly."
    if diet == "veg" and kind != "veg": return False, "This dish does not meet vegetarian preferences."
    if diet == "eggetarian" and kind == "nonveg": return False, "This dish does not meet eggetarian preferences."
    excluded = {normalize(x) for x in allergens}
    found = {normalize(x) for x in dish.get("allergens", [])}
    if excluded & found: return False, "Dish contains a restricted allergen: " + ", ".join(sorted(excluded & found))
    if excluded and not dish.get("allergens"): return False, "Allergen information is missing; safety cannot be confirmed."
    return True, ""
