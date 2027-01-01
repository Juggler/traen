"""The migration ``f6a1c9e4b275`` (the athlete card and the kept messages): a held card stops the way down. Made-up rows
only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory

from alembic import command
from tests.traen.db.test_second_opinions_migration import _migrate, _one, _run
from traen.db.migrate import alembic_config

MIGRATION = "f6a1c9e4b275"
THREAD = "INSERT INTO coach_threads (id) VALUES (gen_random_uuid())"
CARD = ("INSERT INTO coach_messages (id, thread_id, seq, role, kind, content) "
        "SELECT gen_random_uuid(), id, 1, 'user', 'card', '[]' FROM coach_threads")
COLUMN = ("SELECT count(*) FROM information_schema.columns "
          "WHERE table_name = 'coach_epochs' AND column_name = 'kept'")


def test_a_held_card_stops_the_downgrade():
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        _run(THREAD, CARD)
        with pytest.raises(RuntimeError, match="kind card"):
            _migrate(command.downgrade, below)
        assert _one(COLUMN) == 1, "a refusal changes nothing"
        _run("TRUNCATE coach_messages")
        _migrate(command.downgrade, below)
        assert _one(COLUMN) == 0
        _migrate(command.upgrade, MIGRATION)
        assert _one(COLUMN) == 1 and _one("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'coach_messages'")
    finally:
        _migrate(command.upgrade, "head")
