"""Local smoke checks that do not create, replace, or delete database objects."""

import os

import pytest


def test_configured_test_database_is_separate() -> None:
    test_database = os.environ.get("BILLING_TEST_DATABASE", "billing_test")
    development_database = os.environ.get("BILLING_DATABASE", "billing_dev")
    assert test_database == "billing_test"
    assert test_database.casefold() != development_database.casefold()
