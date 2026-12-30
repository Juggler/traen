"""The migration ``c7e2a9d4f158`` (the coach's wake-ups): on the way down a refusal while one is held, and rows that say
two things at once refused by the table itself. Made-up rows only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError

from alembic import command
from tests.traen.db.test_second_opinions_migration import _migrate, _one, _run
from traen.db.migrate import alembic_config

MIGRATION = "c7e2a9d4f158"


def _wake_up(columns: str = "", values: str = "") -> str:
    return (f"INSERT INTO coach_wake_ups (id, note, awaited, latest{columns}) "
            f"VALUES ('wake_1', 'A made-up note', false, '2027-01-08'{values})")


def test_a_wake_up_that_is_held_stops_the_downgrade():
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        _run(_wake_up())
        with pytest.raises(RuntimeError, match=r"coach_wake_ups holds 1 row"):
            _migrate(command.downgrade, below)
        assert _one("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'coach_wake_ups'"), "nothing changed"
        _run("TRUNCATE coach_wake_ups")
        _migrate(command.downgrade, below)
        assert _one("SELECT to_regclass('coach_wake_ups') IS NULL")
    finally:
        _migrate(command.upgrade, "head")


@pytest.mark.parametrize(("columns", "values"), [
    (", sooner", ", 'session'"),  # which session?
    (", sooner_ref", ", 's_made_up'"),
    (", sooner_level", ", '>=4'"),
    (", sooner, sooner_ref, sooner_level", ", 'session', 's_made_up', '>=4'"),
    (", ended", ", 'closed'"),  # when?
    (", ended, ended_at", ", 'latest', now()"),  # in which turn?
])
def test_the_table_refuses_a_row_that_says_half_of_something(columns, values):
    with pytest.raises(IntegrityError):
        _run(_wake_up(columns, values))
