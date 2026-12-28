"""The migration ``e7b1d4f8a203`` (the check of the weekly review): additive on the way up, so the release before it
runs on the new schema, and on the way down a refusal while a ``check`` message or a ``check`` call is held. The role a
downgrade runs as sees no row until FORCE is lifted, so a count without the lift would read none. Made-up rows only."""

from __future__ import annotations

import uuid

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.session import dispose_engines, open_session

MIGRATION = "e7b1d4f8a203"
COLUMNS = {"check_status", "check_error", "check_points", "check_findings", "check_started_at"}


def _migrate(step, revision: str) -> None:
    dispose_engines()
    try:
        step(alembic_config(), revision)
    finally:
        dispose_engines()


def _run(*statements: str, **values) -> None:
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        for statement in statements:
            s.execute(text(statement), values)


def _turn_columns() -> dict[str, bool]:
    """Each column of ``coach_turns`` and whether it takes NULL."""
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        return {name: nullable == "YES" for name, nullable in s.execute(text(
            "SELECT column_name, is_nullable FROM information_schema.columns WHERE table_name = 'coach_turns'"))}


THREAD, TURN = uuid.uuid4(), uuid.uuid4()
#: As the release before this one writes them: no new column named.
OLD_ROWS = (
    "INSERT INTO coach_threads (id) VALUES (:thread)",
    "INSERT INTO coach_turns (id, thread_id, athlete_seq, status) VALUES (:turn, :thread, 1, 'done')",
    "INSERT INTO coach_messages (id, thread_id, seq, role, kind, content, turn_id) "
    "VALUES (gen_random_uuid(), :thread, 1, 'user', 'review', '[]', :turn)",
    "INSERT INTO tool_calls (id, tool, duration_ms, outcome, caller) "
    "VALUES (gen_random_uuid(), 'plan_week', 1, 'ok', 'coach')",
)


@pytest.mark.parametrize(("held", "said"), [
    ("INSERT INTO coach_messages (id, thread_id, seq, role, kind, content) "
     "VALUES (gen_random_uuid(), :thread, 2, 'user', 'check', '[]')", "1 review check messages"),
    ("INSERT INTO tool_calls (id, tool, duration_ms, outcome, caller) "
     "VALUES (gen_random_uuid(), 'plan_week', 1, 'ok', 'check')", "1 calls by the review check"),
])
def test_a_held_check_stops_the_downgrade_and_older_rows_go_through_both_ways(held, said):
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    keys = {"thread": THREAD, "turn": TURN}
    try:
        _run(*OLD_ROWS, **keys)
        assert {name: null for name, null in _turn_columns().items() if name in COLUMNS} == dict.fromkeys(COLUMNS, True)
        _run(held, **keys)
        with pytest.raises(RuntimeError, match=said):
            _migrate(command.downgrade, below)
        assert _turn_columns().keys() >= COLUMNS, "a refusal changes nothing"
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            assert s.execute(text("SELECT bool_and(relforcerowsecurity) FROM pg_class "
                                  "WHERE relname IN ('coach_messages', 'tool_calls')")).scalar_one()
        _run("DELETE FROM coach_messages WHERE kind = 'check'", "DELETE FROM tool_calls WHERE caller = 'check'")
        _migrate(command.downgrade, below)
        assert not _turn_columns().keys() & COLUMNS
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            assert s.execute(text("SELECT count(*) FROM coach_messages WHERE kind = 'review'")).scalar_one() == 1
    finally:
        _migrate(command.upgrade, "head")
