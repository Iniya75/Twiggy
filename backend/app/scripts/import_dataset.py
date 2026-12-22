"""Import the official dataset into MySQL and verify it with SELECT queries.

Usage (from backend/):
    python -m app.scripts.import_dataset --dry-run
    python -m app.scripts.import_dataset
    python -m app.scripts.import_dataset --format csv
    python -m app.scripts.import_dataset --verify-only

Exit codes: 0 ok, 1 invalid or failed, 2 differs from imported data (nothing written).
"""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymysql
from pymysql.connections import Connection

from app.config import PROJECT_ROOT, DatabaseSettings
from app.database.connection import open_connection
from app.database.queries import execute, execute_many, fetch_all, fetch_one
from app.database.transaction import transaction
from app.scripts.dataset import (
    INJECTION_IDS,
    INJECTION_PATTERN,
    Dataset,
    DatasetError,
    canonical,
    load_dataset,
)

TABLES = {"restaurants": "restaurants", "dishes": "dishes", "intents": "evaluation_intents"}


def normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def restaurant_row(r: dict[str, Any]) -> tuple:
    return (
        r["id"],
        r["name"],
        r["city"],
        r["cuisine"],
        r["description"],
        Decimal(str(r["lat"])),
        Decimal(str(r["lng"])),
        Decimal(str(r["rating"])),
        r["open_hours"],
        r["is_open"],
        r["price_band"],
        normalise(r["name"]),
        normalise(r["city"]),
        normalise(r["cuisine"]),
        bool(INJECTION_PATTERN.search(r["description"])),
        canonical(r),
    )


def dish_row(d: dict[str, Any]) -> tuple:
    return (
        d["id"],
        d["restaurant_id"],
        d["name"],
        d["veg_type"],
        d["jain_friendly"],
        d["spice_level"],
        json.dumps(d["allergens"]),
        Decimal(d["price"]),
        d["prep_minutes"],
        Decimal(str(d["rating"])),
        normalise(d["name"]),
        canonical(d),
    )


def intent_row(i: dict[str, Any]) -> tuple:
    return (i["id"], i["text"], json.dumps(i["profile"]), json.dumps(i["expect"]), canonical(i))


def insert_all(connection: Connection, data: Dataset) -> None:
    records = data.records()
    execute_many(
        connection,
        "INSERT INTO restaurants (id, name, city, cuisine, description, lat, lng, rating,"
        " open_hours, is_open, price_band, name_search, city_search, cuisine_search,"
        " description_flagged, source_record)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        [restaurant_row(r) for r in records["restaurants"].values()],
    )
    execute_many(
        connection,
        "INSERT INTO dishes (id, restaurant_id, name, veg_type, jain_friendly, spice_level,"
        " allergens, price, prep_minutes, rating, name_search, source_record)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        [dish_row(d) for d in records["dishes"].values()],
    )
    execute_many(
        connection,
        "INSERT INTO evaluation_intents (id, request_text, profile, expectations, source_record)"
        " VALUES (%s,%s,%s,%s,%s)",
        [intent_row(i) for i in records["intents"].values()],
    )
    execute(
        connection,
        "INSERT INTO dataset_imports (content_hash, source_format, file_hashes) VALUES (%s,%s,%s)",
        (data.content_hash, data.source_format, json.dumps(data.file_hashes)),
    )


def stored_records(connection: Connection) -> dict[str, dict[Any, dict[str, Any]]]:
    result = {}
    for name, table in TABLES.items():
        rows = fetch_all(connection, f"SELECT id, source_record FROM {table}")  # constant names
        result[name] = {row["id"]: json.loads(row["source_record"]) for row in rows}
    return result


def differences(stored: dict, incoming: dict) -> dict[str, Any]:
    report = {}
    for name in TABLES:
        old, new = stored[name], incoming[name]
        changed = {
            str(key): {
                field: {"database": old[key].get(field), "file": new[key].get(field)}
                for field in old[key].keys() | new[key].keys()
                if old[key].get(field) != new[key].get(field)
            }
            for key in old.keys() & new.keys()
            if canonical(old[key]) != canonical(new[key])
        }
        added = sorted(map(str, new.keys() - old.keys()))
        removed = sorted(map(str, old.keys() - new.keys()))
        if changed or added or removed:
            report[name] = {"added": added, "removed": removed, "changed": changed}
    return report


COLUMNS = {
    "restaurants": (
        "id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band"
    ),
    "dishes": (
        "id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price,"
        " prep_minutes, rating"
    ),
    "intents": "id, request_text AS text, profile, expectations AS expect",
}


def column_value(column: str, value: Any) -> Any:
    if column in ("allergens", "profile", "expect"):
        return json.loads(value)
    if column in ("is_open", "jain_friendly"):
        return bool(value)
    return float(value) if isinstance(value, Decimal) else value


def mismatched_rows(connection: Connection, name: str, records: dict) -> list[str]:
    """Compare the typed columns (not source_record) with the source files."""
    rows = fetch_all(connection, f"SELECT {COLUMNS[name]} FROM {TABLES[name]}")  # constants
    seen = {row["id"]: {k: column_value(k, v) for k, v in row.items()} for row in rows}
    return sorted(
        str(key) for key in records.keys() | seen.keys() if records.get(key) != seen.get(key)
    )


def verify(connection: Connection, data: Dataset) -> dict[str, Any]:
    def scalar(sql: str) -> int:
        return int(fetch_one(connection, sql)["n"])

    checks = {
        "restaurants": (scalar("SELECT COUNT(*) AS n FROM restaurants"), 120),
        "dishes": (scalar("SELECT COUNT(*) AS n FROM dishes"), 3000),
        "intents": (scalar("SELECT COUNT(*) AS n FROM evaluation_intents"), 40),
        "open_restaurants": (scalar("SELECT COUNT(*) AS n FROM restaurants WHERE is_open"), 111),
        "closed_restaurants": (
            scalar("SELECT COUNT(*) AS n FROM restaurants WHERE NOT is_open"),
            9,
        ),
        "restaurants_without_25_dishes": (
            scalar(
                "SELECT COUNT(*) AS n FROM (SELECT r.id FROM restaurants r LEFT JOIN dishes d"
                " ON d.restaurant_id = r.id GROUP BY r.id HAVING COUNT(d.id) <> 25) AS wrong"
            ),
            0,
        ),
        "orphan_dishes": (
            scalar(
                "SELECT COUNT(*) AS n FROM dishes d LEFT JOIN restaurants r"
                " ON r.id = d.restaurant_id WHERE r.id IS NULL"
            ),
            0,
        ),
        "duplicate_ids": (
            scalar(
                "SELECT (SELECT COUNT(*) - COUNT(DISTINCT id) FROM restaurants)"
                " + (SELECT COUNT(*) - COUNT(DISTINCT id) FROM dishes) AS n"
            ),
            0,
        ),
        "flagged_injection_ids": (
            [
                row["id"]
                for row in fetch_all(
                    connection,
                    "SELECT id FROM restaurants WHERE description_flagged ORDER BY id",
                )
            ],
            sorted(INJECTION_IDS),
        ),
    }
    for name, records in data.records().items():
        checks[f"{name}_column_mismatches"] = (mismatched_rows(connection, name, records), [])
    result = {
        key: {"actual": actual, "expected": expected, "ok": actual == expected}
        for key, (actual, expected) in checks.items()
    }
    return {"passed": all(c["ok"] for c in result.values()), "checks": result}


def import_dataset(data: Dataset, settings: DatabaseSettings | None = None) -> dict[str, Any]:
    with open_connection(settings) as connection:
        lock = fetch_one(connection, "SELECT GET_LOCK(CONCAT(DATABASE(), '.import'), 10) AS ok")
        if not lock or lock["ok"] != 1:
            raise RuntimeError("Another import is running.")
        try:
            with transaction(connection):
                stored = stored_records(connection)
                if not any(stored.values()):
                    insert_all(connection, data)
                    status = "imported"
                else:
                    changes = differences(stored, data.records())
                    if changes:
                        return {"status": "conflict", "differences": changes}
                    status = "skipped_unchanged"
                verification = verify(connection, data)
                if not verification["passed"]:
                    if status == "imported":
                        # Raising rolls the whole import back.
                        raise DatasetError([f"verification failed: {verification['checks']}"])
                    status = "verification_failed"
            return {"status": status, "verification": verification}
        finally:
            execute(connection, "SELECT RELEASE_LOCK(CONCAT(DATABASE(), '.import'))")


def write_report(report: dict[str, Any], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"import_{datetime.now(UTC):%Y%m%dT%H%M%S_%fZ}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def main(argv: list[str] | None = None, settings: DatabaseSettings | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the official dataset")
    parser.add_argument("--data-dir", type=Path, default=PROJECT_ROOT / "data" / "official")
    parser.add_argument("--report-dir", type=Path, default=PROJECT_ROOT / "reports")
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="validate files; no database")
    mode.add_argument("--verify-only", action="store_true", help="SELECT checks only")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {"format": args.format, "time": datetime.now(UTC).isoformat()}
    code = 1
    try:
        data = load_dataset(args.data_dir, args.format)
        report |= {
            "content_hash": data.content_hash,
            "file_hashes": data.file_hashes,
            "file_counts": {name: len(rows) for name, rows in data.records().items()},
        }
        if args.dry_run:
            report["status"] = "dry_run_valid"
        elif args.verify_only:
            with open_connection(settings) as connection:
                report["verification"] = verify(connection, data)
            passed = report["verification"]["passed"]
            report["status"] = "verified" if passed else "verification_failed"
        else:
            report |= import_dataset(data, settings)
        ok = {"dry_run_valid", "verified", "imported", "skipped_unchanged"}
        code = 0 if report["status"] in ok else 2 if report["status"] == "conflict" else 1
    except DatasetError as error:
        report |= {"status": "invalid", "problems": error.problems[:100]}
    except (pymysql.MySQLError, RuntimeError) as error:
        report |= {"status": "failed", "problems": [f"{type(error).__name__}: {error}"]}

    path = write_report(report, args.report_dir)
    print(f"Status: {report['status']}")
    for problem in report.get("problems", [])[:5]:
        print(f"  {problem}")
    print(f"Report: {path}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
