"""Controlled category rules for the official restaurant and dish catalogue."""
from __future__ import annotations
import re
import unicodedata

CATEGORIES = ("All Eats", "Indian", "South Indian", "North Indian", "Chinese", "Biryani", "Cafe", "Desserts", "Seafood", "Street Food", "Healthy")

# Cuisine metadata is authoritative where it directly names a category. Name terms
# below cover the known official menu dishes when a cuisine label is broader.
CATEGORY_RULES = {
    "Indian": {"cuisines": ("North Indian", "South Indian", "Indian"), "terms": ("aloo paratha", "chole bhature", "dal makhani", "kadai paneer", "paneer butter masala", "rogan josh", "masala dosa", "mysore masala dosa", "idli sambar", "medu vada", "rava upma", "lemon rice", "chettinad chicken")},
    "South Indian": {"cuisines": ("South Indian",), "terms": ("masala dosa", "mysore dosa", "idli", "sambar", "medu vada", "rava upma", "lemon rice", "chettinad chicken")},
    "North Indian": {"cuisines": ("North Indian",), "terms": ("aloo paratha", "chole bhature", "dal makhani", "kadai paneer", "paneer butter masala", "rogan josh")},
    "Chinese": {"cuisines": ("Chinese",), "terms": ("fried rice", "hakka noodles", "manchurian", "kung pao", "chilli paneer")},
    "Biryani": {"cuisines": ("Biryani",), "terms": ("biryani",)},
    "Cafe": {"cuisines": ("Cafe",), "terms": ()},
    "Desserts": {"cuisines": ("Desserts",), "terms": ("brownie", "fruit custard", "gulab jamun", "rasmalai", "chikki")},
    "Seafood": {"cuisines": ("Seafood",), "terms": ("crab", "fish fry", "prawn", "seafood")},
    "Street Food": {"cuisines": ("Street Food",), "terms": ("bhel puri", "dabeli", "kathi roll", "pani puri", "pav bhaji", "sprouts chaat", "vada pav")},
    "Healthy": {"cuisines": ("Healthy",), "terms": ("grilled chicken bowl", "millet khichdi", "paneer tikka salad", "quinoa salad", "sprouts chaat")},
}

def normalize_category(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", value or "").strip().casefold()
    return next((category for category in CATEGORIES if category.casefold() == text), "")

def matches_category(cuisine: str, dish_name: str, category: str) -> bool:
    category = normalize_category(category)
    if category == "All Eats": return True
    rule = CATEGORY_RULES.get(category)
    if not rule: return False
    c = unicodedata.normalize("NFKC", cuisine or "").strip().casefold()
    name = re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", dish_name or "").lower()).strip()
    return c in {x.casefold() for x in rule["cuisines"]} or any(term in name for term in rule["terms"])

def category_sql(category: str) -> tuple[str, list[str]]:
    category = normalize_category(category)
    if category == "All Eats": return "1=1", []
    rule = CATEGORY_RULES.get(category)
    if not rule: raise ValueError("Unsupported food category")
    clauses=[]; params=[]
    if rule["cuisines"]:
        clauses.append("lower(trim(r.cuisine)) IN (" + ",".join("?" for _ in rule["cuisines"]) + ")")
        params.extend(x.lower() for x in rule["cuisines"] )
    for term in rule["terms"]:
        clauses.append("lower(d.name) LIKE ?"); params.append("%"+term.lower()+"%")
    return "("+" OR ".join(clauses)+")", params
