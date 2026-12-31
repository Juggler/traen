"""The migration ``d3e8b5c1a946`` (``tool_calls.caller`` takes ``subagent``): on the way down a refusal while a
subagent's call is held, and every other call goes through both ways. Made-up rows only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory

from alembic import command
from tests.traen.db.test_second_opinions_migration import CALL, _migrate, _one, _run
from traen.db.migrate import alembic_config

MIGRATION = "d3e8b5c1a946"


def test_a_held_call_stops_the_downgrade_and_an_older_one_goes_through_both_ways():
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        _run(CALL + "'opinion')", CALL + "'subagent')")
        with pytest.raises(RuntimeError, match="1 calls by a subagent"):
            _migrate(command.downgrade, below)
        assert _one("SELECT relforcerowsecurity FROM pg_class "
                    "WHERE relname = 'tool_calls'"), "a refusal changes nothing"
        _run("DELETE FROM tool_calls WHERE caller = 'subagent'")
        _migrate(command.downgrade, below)
        assert _one("SELECT count(*) FROM tool_calls WHERE caller = 'opinion'") == 1
    finally:
        _migrate(command.upgrade, "head")
