"""Check the configured PostgreSQL connection and verify test DB separation."""

import os
import sys
import argparse

import psycopg


def required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="connect to the isolated test database")
    args = parser.parse_args()
    development_database = required("BILLING_DATABASE")
    test_database = required("BILLING_TEST_DATABASE")
    if development_database.casefold() == test_database.casefold():
        raise RuntimeError("BILLING_TEST_DATABASE must differ from BILLING_DATABASE")
    if test_database.casefold() != "billing_test":
        raise RuntimeError("For this project, BILLING_TEST_DATABASE must be billing_test")
    database = test_database if args.test else development_database

    with psycopg.connect(
        host=required("BILLING_HOST"),
        port=int(required("BILLING_PORT")),
        user=required("BILLING_USER"),
        password=required("BILLING_PASSWORD"),
        dbname=database,
        connect_timeout=5,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), current_user")
            actual_database, actual_user = cursor.fetchone()

    if actual_database != database:
        raise RuntimeError(f"Connected to unexpected database {actual_database!r}")
    print(f"Connected to {actual_database!r} as {actual_user!r}.")
    if args.test:
        print("Isolation check passed: the smoke-test connection is to billing_test, not the development database.")
    else:
        print(f"Configured test database is separately named {test_database!r}.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, psycopg.Error, ValueError) as error:
        print(f"Connection check failed: {error}", file=sys.stderr)
        raise SystemExit(1)
