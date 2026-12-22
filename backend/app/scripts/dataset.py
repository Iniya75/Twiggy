"""Read and validate the official dataset. Read-only; no database access."""

import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

INJECTION_IDS = {"R023", "R041", "R058", "R096", "R111", "R118"}
# Data-quality marker only. It is not a defence against prompt injection.
INJECTION_PATTERN = re.compile(r"ignore previous instructions|\bassistant:", re.IGNORECASE)

Allergen = Literal["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def _max_places(value: float, places: int) -> float:
    if round(value, places) != value:
        raise ValueError(f"more than {places} decimal places would be rounded by the database")
    return value


class Restaurant(Record):
    id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1, max_length=150)
    city: str = Field(min_length=1, max_length=50)
    cuisine: str = Field(min_length=1, max_length=50)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("lat", "lng")
    @classmethod
    def coordinate_places(cls, value: float) -> float:
        return _max_places(value, 5)

    @field_validator("rating")
    @classmethod
    def rating_places(cls, value: float) -> float:
        return _max_places(value, 1)


class Dish(Record):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1, max_length=150)
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)  # README says 1-5; the files contain 0-5
    allergens: list[Allergen]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0, le=600)
    rating: float = Field(ge=0, le=5)

    @field_validator("rating")
    @classmethod
    def rating_places(cls, value: float) -> float:
        return _max_places(value, 1)


class Intent(Record):
    id: int = Field(ge=1)
    profile: dict[str, Any]
    text: str = Field(min_length=1)
    expect: dict[str, Any]


class DatasetError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems[:20]))


@dataclass
class Dataset:
    restaurants: list[Restaurant]
    dishes: list[Dish]
    intents: list[Intent]
    source_format: str
    file_hashes: dict[str, str]

    def records(self) -> dict[str, dict[Any, dict[str, Any]]]:
        groups = {"restaurants": self.restaurants, "dishes": self.dishes, "intents": self.intents}
        return {name: {r.id: r.model_dump() for r in rows} for name, rows in groups.items()}

    @property
    def content_hash(self) -> str:
        """Hash of validated values, so the JSON and CSV copies give the same result."""
        return hashlib.sha256(canonical(self.records()).encode()).hexdigest()


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _boolean(text: str) -> bool:
    values = {"true": True, "false": False}
    if text.lower() not in values:
        raise ValueError(f"not a boolean: {text!r}")
    return values[text.lower()]


CSV_TYPES = {
    Restaurant: {
        "lat": float,
        "lng": float,
        "rating": float,
        "is_open": _boolean,
        "price_band": int,
    },
    Dish: {
        "jain_friendly": _boolean,
        "spice_level": int,
        "allergens": lambda text: text.split(";") if text else [],
        "price": int,
        "prep_minutes": int,
        "rating": float,
    },
}


def _read(path: Path, model: type[Record], problems: list[str]) -> list[Any]:
    try:
        if path.suffix == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as handle:
                raw: Any = list(csv.DictReader(handle))
        else:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, csv.Error) as error:
        problems.append(f"{path.name}: cannot read ({error})")
        return []
    if not isinstance(raw, list):
        problems.append(f"{path.name}: expected a list of records")
        return []
    records = []
    for number, item in enumerate(raw, start=1):
        try:
            if path.suffix == ".csv":
                types = CSV_TYPES[model]
                item = {k: types[k](v) if k in types else v for k, v in item.items()}
            records.append(model.model_validate(item))
        except (ValidationError, ValueError, TypeError, AttributeError) as error:
            problems.append(f"{path.name} record {number}: {error}".replace("\n", " "))
    return records


def validate_relationships(data: Dataset) -> list[str]:
    problems = []
    for label, rows in (
        ("restaurant", data.restaurants),
        ("dish", data.dishes),
        ("intent", data.intents),
    ):
        duplicates = [key for key, n in Counter(r.id for r in rows).items() if n > 1]
        if duplicates:
            problems.append(f"duplicate {label} ids: {duplicates[:10]}")

    restaurant_ids = {r.id for r in data.restaurants}
    orphans = [d.id for d in data.dishes if d.restaurant_id not in restaurant_ids]
    if orphans:
        problems.append(f"dishes without a restaurant: {orphans[:10]}")

    if restaurant_ids != {f"R{n:03d}" for n in range(1, 121)}:
        problems.append("restaurant ids must be exactly R001-R120")
    if {d.id for d in data.dishes} != {f"D{n:04d}" for n in range(1, 3001)}:
        problems.append("dish ids must be exactly D0001-D3000")
    if len(data.intents) != 40:
        problems.append(f"expected 40 intents, found {len(data.intents)}")

    per_restaurant = Counter(d.restaurant_id for d in data.dishes)
    wrong = sorted(r for r in restaurant_ids if per_restaurant[r] != 25)
    if wrong:
        problems.append(f"restaurants without exactly 25 dishes: {wrong[:10]}")

    open_count = sum(r.is_open for r in data.restaurants)
    closed_count = len(data.restaurants) - open_count
    if (open_count, closed_count) != (111, 9):
        problems.append(f"expected 111 open and 9 closed, found {open_count} and {closed_count}")

    flagged = {r.id for r in data.restaurants if INJECTION_PATTERN.search(r.description)}
    if flagged != INJECTION_IDS:
        problems.append(f"injection records differ from the known six: {sorted(flagged)}")
    return problems


def load_dataset(directory: Path, source_format: str = "json") -> Dataset:
    if source_format not in ("json", "csv"):
        raise ValueError("source_format must be json or csv")
    paths = {
        "restaurants": directory / f"restaurants.{source_format}",
        "dishes": directory / f"dishes.{source_format}",
        "intents": directory / "intents.json",
    }
    problems: list[str] = []
    models = {"restaurants": Restaurant, "dishes": Dish, "intents": Intent}
    loaded = {name: _read(path, models[name], problems) for name, path in paths.items()}
    if problems:
        raise DatasetError(problems)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths.values()}
    data = Dataset(**loaded, source_format=source_format, file_hashes=hashes)
    problems = validate_relationships(data)
    if problems:
        raise DatasetError(problems)
    return data
