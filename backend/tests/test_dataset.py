"""File validation tests. No database needed."""

import json

import pytest

from app.scripts.dataset import INJECTION_IDS, INJECTION_PATTERN, DatasetError, load_dataset
from app.scripts.migrate import split_statements
from tests.conftest import OFFICIAL


def edit(path, index, **changes):
    records = json.loads(path.read_text(encoding="utf-8"))
    records[index].update(changes)
    path.write_text(json.dumps(records), encoding="utf-8")


def test_official_counts_and_injection_records():
    data = load_dataset(OFFICIAL)
    assert (len(data.restaurants), len(data.dishes), len(data.intents)) == (120, 3000, 40)
    assert sum(r.is_open for r in data.restaurants) == 111
    assert {
        r.id for r in data.restaurants if INJECTION_PATTERN.search(r.description)
    } == INJECTION_IDS


def test_csv_and_json_hold_identical_values():
    assert load_dataset(OFFICIAL, "csv").content_hash == load_dataset(OFFICIAL).content_hash


@pytest.mark.parametrize(
    "changes",
    [
        {"price": "343"},
        {"price": -1},
        {"spice_level": 6},
        {"allergens": ["unknown"]},
        {"restaurant_id": "R999"},
        {"id": "D0002"},
        {"extra": 1},
    ],
)
def test_invalid_dish_is_rejected(data_copy, changes):
    edit(data_copy / "dishes.json", 0, **changes)
    with pytest.raises(DatasetError):
        load_dataset(data_copy)


def test_statement_splitter():
    assert split_statements("-- a; b\nSELECT 1; -- note\nSELECT ';x';\n") == [
        "SELECT 1",
        "SELECT ';x'",
    ]
