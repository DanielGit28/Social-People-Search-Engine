"""Requires `make up && make seed` (any USERS)."""

import subprocess

import pytest

from seed import stats

pytestmark = pytest.mark.integration


def test_models_match_migrations():
    """`alembic check` fails if the ORM models drift from the migration history."""
    result = subprocess.run(
        ["alembic", "-c", "packages/core/alembic.ini", "check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_seeded_database_is_consistent():
    s = stats.collect()
    assert s["missing_people"] == []
    assert s["asymmetric_connection_rows"] == 0
    assert s["counts"]["users"] >= 2000
    assert s["collisions"]["María Rodríguez"] == 15
    newbie = next(p for p in s["people"] if p["handle"] == "newbie")
    assert newbie["connections"] == 0
