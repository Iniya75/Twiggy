import json
from typing import Any

from pymysql.connections import Connection

from app.database.queries import execute, fetch_one

# The only column names that may be placed into the UPDATE statement.
COLUMNS = ("full_name", "diet", "allergens", "default_budget", "city", "address")


def insert_profile(connection: Connection, user_id: int) -> None:
    execute(connection, "INSERT INTO user_profiles (user_id) VALUES (%s)", (user_id,))


def update_profile(connection: Connection, user_id: int, values: dict[str, Any]) -> None:
    columns = [name for name in COLUMNS if name in values]
    if len(columns) != len(values):
        raise ValueError("unknown profile column")
    if not columns:
        return
    assignments = ", ".join(f"{name} = %s" for name in columns)
    params = [json.dumps(values[name]) if name == "allergens" else values[name] for name in columns]
    execute(
        connection,
        f"UPDATE user_profiles SET {assignments} WHERE user_id = %s",
        (*params, user_id),
    )


def get_profile(connection: Connection, user_id: int) -> dict[str, Any] | None:
    row = fetch_one(
        connection,
        "SELECT u.email, p.full_name, p.diet, p.allergens, p.default_budget, p.city, p.address"
        " FROM users u JOIN user_profiles p ON p.user_id = u.id WHERE u.id = %s",
        (user_id,),
    )
    if row and row["allergens"] is not None:
        row["allergens"] = json.loads(row["allergens"])
    return row


def get_catalog_profile(connection: Connection, user_id: int) -> dict[str, Any]:
    """Diet, allergens, city and saved coordinates for catalogue filtering and ETA."""
    row = fetch_one(
        connection,
        "SELECT diet, allergens, city, lat, lng FROM user_profiles WHERE user_id = %s",
        (user_id,),
    )
    row = row or {"diet": None, "allergens": None, "city": None, "lat": None, "lng": None}
    if row["allergens"] is not None:
        row["allergens"] = json.loads(row["allergens"])
    for key in ("lat", "lng"):
        row[key] = float(row[key]) if row[key] is not None else None
    return row
