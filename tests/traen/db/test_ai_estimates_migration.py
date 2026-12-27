"""The downgrade of ``c4f7a2d9e618`` (WORKLOG D318) refuses while the table holds an estimate: nothing brings one
back, and the role a downgrade runs as sees no row until FORCE is lifted. Made-up values only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.session import dispose_engines, open_session

MIGRATION = "c4f7a2d9e618"


def _migrate(step, revision: str) -> None:
    dispose_engines()
    try:
        step(alembic_config(), revision)
    finally:
        dispose_engines()


def test_a_stored_estimate_stops_the_downgrade():
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.execute(text("INSERT INTO ai_estimates (id, sport, estimated_on, source, curve, zones, evidence) "
                       "VALUES (gen_random_uuid(), 'bike', '2026-12-07', 'opus-1', '{}', '{}', 'invented')"))
    try:
        with pytest.raises(RuntimeError, match="1 row"):
            _migrate(command.downgrade, below)
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            assert s.execute(text("SELECT source FROM ai_estimates")).scalar_one() == "opus-1"
            s.execute(text("DELETE FROM ai_estimates"))
        _migrate(command.downgrade, below)
    finally:
        _migrate(command.upgrade, "head")
