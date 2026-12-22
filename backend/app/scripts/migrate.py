"""Create the database if absent and apply new migrations. Never drops anything.

Usage (from backend/): python -m app.scripts.migrate
"""

import hashlib
import re
from pathlib import Path

import pymysql
from pymysql.connections import Connection

from app.config import DatabaseSettings, load_database_settings
from app.database.connection import open_connection
from app.database.queries import execute, fetch_all, fetch_one

DATABASE_DIR = Path(__file__).resolve().parents[1] / "database"
MIGRATIONS_DIR = DATABASE_DIR / "migrations"


class MigrationError(RuntimeError):
    pass


# "This change is already there": table, column, key, foreign key or check already exists.
ALREADY_APPLIED = {1050, 1060, 1061, 1826, 3822}


def split_statements(sql: str) -> list[str]:
    """Split on a semicolon at end of line, after removing full-line comments."""
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    parts = re.split(r";[ \t]*(?:--[^\n]*)?(?:\n|$)", body)
    return [part.strip() for part in parts if part.strip()]


def _guard_existing_tables(connection: Connection, name: str, sql: str) -> None:
    wanted = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql))
    rows = fetch_all(
        connection,
        "SELECT table_name AS t FROM information_schema.tables WHERE table_schema = DATABASE()",
    )
    clashes = sorted(wanted & {row["t"] for row in rows})
    if clashes:
        raise MigrationError(
            f"{name}: tables already exist and were not created by this project: {clashes}. "
            "Nothing was changed. Use a different MYSQL_DATABASE."
        )


def migrate(settings: DatabaseSettings | None = None) -> list[str]:
    settings = settings or load_database_settings()
    bootstrap = (DATABASE_DIR / "schema.sql").read_text(encoding="utf-8")
    with open_connection(settings, use_database=False) as connection:
        for statement in split_statements(bootstrap.replace("{database}", settings.database)):
            execute(connection, statement)
        connection.commit()

    applied: list[str] = []
    with open_connection(settings) as connection:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            sql = path.read_text(encoding="utf-8")
            # Normalise newlines so Windows checkouts give the same checksum.
            checksum = hashlib.sha256(sql.replace("\r\n", "\n").encode()).hexdigest()
            row = fetch_one(
                connection,
                "SELECT checksum, applied_at FROM schema_migrations WHERE name = %s",
                (path.name,),
            )
            if row and row["checksum"] != checksum:
                raise MigrationError(f"{path.name} changed after use. Add a new migration.")
            if row and row["applied_at"]:
                continue
            if not row:
                _guard_existing_tables(connection, path.name, sql)
                execute(
                    connection,
                    "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                    (path.name, checksum),
                )
                connection.commit()
            # MySQL commits DDL immediately; an unfinished row lets a rerun resume.
            for statement in split_statements(sql):
                try:
                    execute(connection, statement)
                except pymysql.MySQLError as error:
                    # Only a resumed migration may skip work that an earlier run committed.
                    if not (row and error.args[0] in ALREADY_APPLIED):
                        raise
            execute(
                connection,
                "UPDATE schema_migrations SET applied_at = CURRENT_TIMESTAMP WHERE name = %s",
                (path.name,),
            )
            connection.commit()
            applied.append(path.name)
    return applied


if __name__ == "__main__":
    done = migrate()
    print("Applied: " + ", ".join(done) if done else "Schema already up to date.")
