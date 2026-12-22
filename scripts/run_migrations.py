"""Apply versioned PostgreSQL migrations to a local billing database."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path

import psycopg


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "warehouse" / "migrations"


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def connect_database(target="test") -> psycopg.Connection:
    dev_db = env("BILLING_DATABASE")
    test_db = env("BILLING_TEST_DATABASE")
    if test_db != "billing_test" or test_db.casefold() == dev_db.casefold():
        raise RuntimeError("Migrations are restricted to the separate billing_test database")
    if target not in ("test", "dev") or (target == "dev" and dev_db != "billing_dev"):
        raise RuntimeError("Unexpected target database")
    database = test_db if target == "test" else dev_db
    connection = psycopg.connect(
        host=env("BILLING_HOST"),
        port=int(env("BILLING_PORT")),
        user=env("BILLING_USER"),
        password=env("BILLING_PASSWORD"),
        dbname=database, autocommit=True, options='-c timezone=UTC',
        connect_timeout=5,
    )
    if connection.execute("select current_database()").fetchone()[0] != database:
        connection.close()
        raise RuntimeError("Unexpected database")
    return connection


def migrate_once(connection: psycopg.Connection) -> int:
    files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (741923061,))
        connection.execute("CREATE SCHEMA IF NOT EXISTS meta")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS meta.schema_migrations (
                version text PRIMARY KEY,
                sha256 char(64) NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        applied = dict(connection.execute("SELECT version, sha256 FROM meta.schema_migrations").fetchall())
        if sorted(applied) != [path.stem for path in files[:len(applied)]]:
            raise RuntimeError("Migration history does not match local files")
        changed = 0
        for path in files:
            version = path.stem
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if version in applied:
                if applied[version].strip() != checksum:
                    raise RuntimeError(f"Applied migration {version} was edited; add a new migration instead")
                continue
            connection.execute(sql)
            connection.execute(
                "INSERT INTO meta.schema_migrations (version, sha256) VALUES (%s, %s)",
                (version, checksum),
            )
            changed += 1
    return changed


def verify_month_end(connection: psycopg.Connection) -> None:
    rows = connection.execute(
        """SELECT billing.next_renewal_date(DATE '2025-01-31', cycles.cycle_number)
           FROM generate_series(0, 2) AS cycles(cycle_number) ORDER BY cycles.cycle_number"""
    ).fetchall()
    actual = [row[0].isoformat() for row in rows]
    expected = ["2025-01-31", "2025-02-28", "2025-03-31"]
    if actual != expected:
        raise RuntimeError(f"Month-end renewal check failed: expected {expected}, got {actual}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["test", "dev"], default="test")
    args = parser.parse_args()
    with connect_database(args.target) as connection:
        actual_database = connection.execute("SELECT current_database()").fetchone()[0]
        first = migrate_once(connection)
        second = migrate_once(connection)
        if second:
            raise RuntimeError("Second pass changed the schema")
        verify_month_end(connection)
        count = connection.execute("SELECT count(*) FROM meta.schema_migrations").fetchone()[0]
    print(f"Database: {actual_database}; migrations applied on first pass: {first}; second pass changes: {second}.")
    print(f"Recorded versions: {count}; January 31 -> February 28 -> March 31, 2025: passed.")


if __name__ == "__main__":
    main()
