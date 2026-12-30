"""The migration ``b4d8f2a6c913`` (the coach's looks between two weekly reviews): switched on where the weekly review
was, and on the way down a refusal while a look or a coach's look day is held. Made-up rows only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory

from alembic import command
from tests.traen.db.test_second_opinions_migration import _migrate, _one, _run
from traen.db.migrate import alembic_config

MIGRATION = "b4d8f2a6c913"
THREAD = "INSERT INTO coach_threads (id, weekly_review) VALUES (gen_random_uuid(), "
LOOK = ("INSERT INTO coach_messages (id, thread_id, seq, role, kind, content) "
        "SELECT gen_random_uuid(), id, 1, 'user', 'look', '[]' FROM coach_threads")
CHECK_IN = ("INSERT INTO questions (id, prompt, kind, active_from, active_to, cadence, created_at, look_when) VALUES "
            "('q_madeup', 'A made-up scale', 'scale_0_10', '2027-01-04', '2027-01-10', 'daily', '2027-01-04', '>=4')")


@pytest.mark.parametrize("reviewed", [True, False])
@pytest.mark.parametrize(("held", "said", "gone"), [
    (LOOK, "look", "TRUNCATE coach_messages"),
    (CHECK_IN, "look_when", "UPDATE questions SET look_when = NULL"),
])
def test_what_is_held_stops_the_downgrade_and_the_switch_follows_the_review(reviewed, held, said, gone):
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        _run(THREAD + f"{reviewed})", held)
        with pytest.raises(RuntimeError, match=said):
            _migrate(command.downgrade, below)
        assert _one("SELECT count(*) FROM coach_looks") == 0, "a refusal changes nothing"
        _run(gone)
        _migrate(command.downgrade, below)
        assert _one("SELECT to_regclass('coach_looks') IS NULL")
        _migrate(command.upgrade, MIGRATION)
        assert _one("SELECT between_reviews FROM coach_threads") is reviewed
        assert _one("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'coach_looks'")
    finally:
        _migrate(command.upgrade, "head")
