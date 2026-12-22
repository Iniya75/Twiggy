"""Integration tests against a real MySQL server, using a temporary database."""

import json

import pymysql
import pytest

from app.database.connection import open_connection
from app.database.queries import execute, fetch_all, fetch_one
from app.database.transaction import transaction
from app.scripts.dataset import load_dataset
from app.scripts.import_dataset import import_dataset, main
from app.scripts.migrate import MigrationError, migrate
from tests.conftest import OFFICIAL


def count(settings, table):
    with open_connection(settings) as connection:
        return fetch_one(connection, f"SELECT COUNT(*) AS n FROM {table}")["n"]


def test_migrate_is_repeatable(test_db):
    assert len(migrate(test_db)) == 7
    assert migrate(test_db) == []


def test_migrate_refuses_foreign_tables(test_db):
    with open_connection(test_db, use_database=False) as connection:
        execute(connection, f"CREATE DATABASE `{test_db.database}`")
        execute(connection, f"CREATE TABLE `{test_db.database}`.users (x INT)")
    with pytest.raises(MigrationError):
        migrate(test_db)


def test_import_verify_and_reimport(test_db):
    migrate(test_db)
    data = load_dataset(OFFICIAL)
    first = import_dataset(data, test_db)
    assert first["status"] == "imported" and first["verification"]["passed"]
    assert import_dataset(data, test_db)["status"] == "skipped_unchanged"
    assert import_dataset(load_dataset(OFFICIAL, "csv"), test_db)["status"] == "skipped_unchanged"
    assert count(test_db, "dishes") == 3000
    assert count(test_db, "dataset_imports") == 1


def test_changed_source_is_reported_not_written(test_db, data_copy, tmp_path):
    migrate(test_db)
    import_dataset(load_dataset(OFFICIAL), test_db)
    path = data_copy / "dishes.json"
    dishes = json.loads(path.read_text(encoding="utf-8"))
    dishes[0]["price"] += 1
    path.write_text(json.dumps(dishes), encoding="utf-8")

    result = import_dataset(load_dataset(data_copy), test_db)
    assert result["status"] == "conflict"
    assert "price" in result["differences"]["dishes"]["changed"]["D0001"]
    args = ["--data-dir", str(data_copy), "--report-dir", str(tmp_path / "r")]
    assert main(args, test_db) == 2
    with open_connection(test_db) as connection:
        row = fetch_one(connection, "SELECT price FROM dishes WHERE id = %s", ("D0001",))
    assert row["price"] == 343


def test_verification_detects_edited_row(test_db):
    migrate(test_db)
    data = load_dataset(OFFICIAL)
    import_dataset(data, test_db)
    with open_connection(test_db) as connection, transaction(connection):
        execute(connection, "UPDATE dishes SET price = 1 WHERE id = %s", ("D0001",))
    assert import_dataset(data, test_db)["status"] == "verification_failed"


def test_failed_insert_rolls_back_everything(test_db):
    migrate(test_db)
    data = load_dataset(OFFICIAL)
    data.dishes[-1].restaurant_id = "R999"  # foreign key failure after restaurants insert
    with pytest.raises(pymysql.IntegrityError):
        import_dataset(data, test_db)
    assert count(test_db, "restaurants") == 0


def test_tamil_text_and_parameters_are_safe(test_db):
    migrate(test_db)
    text = "சென்னை'; DROP TABLE users; --"
    with open_connection(test_db) as connection:
        with transaction(connection):
            execute(
                connection,
                "INSERT INTO users (email, password_hash) VALUES (%s, %s)",
                (text, "x"),
            )
        rows = fetch_all(connection, "SELECT email FROM users WHERE email = %s", (text,))
    assert rows == [{"email": text}]


@pytest.mark.parametrize(
    "name",
    ["004_auth.sql", "005_catalog_indexes.sql", "006_checkout.sql", "007_cart_budget.sql"],
)
def test_interrupted_migration_resumes(test_db, name):
    migrate(test_db)
    with open_connection(test_db) as connection, transaction(connection):
        execute(
            connection, "UPDATE schema_migrations SET applied_at = NULL WHERE name = %s", (name,)
        )
    assert migrate(test_db) == [name]
