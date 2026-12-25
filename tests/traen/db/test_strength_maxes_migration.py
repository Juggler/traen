"""The downgrade of ``b8e3f5a1c927`` (WORKLOG D317) refuses while an athlete has typed a max: the table is the only
place it is, and the role a downgrade runs as sees no row of it until FORCE is lifted. Made-up values only."""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.session import dispose_engines, open_session

MIGRATION = "b8e3f5a1c927"


def _migrate(step, revision: str) -> None:
    dispose_engines()
    try:
        step(alembic_config(), revision)
    finally:
        dispose_engines()


def test_a_typed_max_stops_the_downgrade():
    below = ScriptDirectory.from_config(alembic_config()).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.execute(text("INSERT INTO strength_maxes (id, exercise_key, lifted_on, load, load_unit, reps) "
                       "VALUES (gen_random_uuid(), 'program:back-squat', '2026-12-01', 100, 'kg', 1)"))
    try:
        with pytest.raises(RuntimeError, match="1 row"):
            _migrate(command.downgrade, below)
        with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
            assert s.execute(text("SELECT load FROM strength_maxes")).scalar_one() == 100
            s.execute(text("DELETE FROM strength_maxes"))
        _migrate(command.downgrade, below)
    finally:
        _migrate(command.upgrade, "head")
