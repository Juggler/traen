"""The migration ``a9c3e6f1b742`` (the second opinions): additive on the way up, so the release before it runs on the
new schema, and on the way down a refusal while an opinion, or a call its reader made, is held. Made-up rows only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.session import dispose_engines, open_session

MIGRATION = "a9c3e6f1b742"
OPINION = ("INSERT INTO second_opinions (id, caller, decision, starts_on, ends_on, asked) "
           "VALUES ('o_1', 'coach', 'block', '2027-01-04', '2027-01-31', '{}')")
CALL = ("INSERT INTO tool_calls (id, tool, duration_ms, outcome, caller) "
        "VALUES (gen_random_uuid(), 'plan_week', 1, 'ok', ")


def _migrate(step, revision: str) -> None:
    dispose_engines()
    try:
        step(alembic_config(), revision)
    finally:
        dispose_engines()


def _run(*statements: str) -> None:
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        for statement in statements:
            s.execute(text(statement))


def _one(query: str):
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        return s.execute(text(query)).scalar_one()


@pytest.mark.parametrize(("held", "said", "gone"), [
    (OPINION, "second_opinions holds 1 row", "TRUNCATE second_opinions"),
    (CALL + "'opinion')", "1 calls by the second reader", "DELETE FROM tool_calls WHERE caller = 'opinion'"),
])
def test_what_is_held_stops_the_downgrade_and_an_older_call_goes_through_both_ways(held, said, gone):
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        _run(CALL + "'coach')", held)
        with pytest.raises(RuntimeError, match=said):
            _migrate(command.downgrade, below)
        assert _one("SELECT bool_and(relforcerowsecurity) FROM pg_class "
                    "WHERE relname IN ('second_opinions', 'tool_calls')"), "a refusal changes nothing"
        _run(gone)
        _migrate(command.downgrade, below)
        assert _one("SELECT to_regclass('second_opinions') IS NULL")
        assert _one("SELECT count(*) FROM tool_calls WHERE caller = 'coach'") == 1
    finally:
        _migrate(command.upgrade, "head")
