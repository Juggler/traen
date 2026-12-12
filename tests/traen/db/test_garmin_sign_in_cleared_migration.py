"""The migration that clears the retired Garmin sign-in where a key is stored (``d91c3cf6a075``, WORKLOG D272).

The test database goes down to the migration's ``down_revision`` (read off the script, never a hardcoded
id), takes three rows, and comes back to head: a row holding a key and the sign-in keeps its key and loses
the sign-in; a row holding only the sign-in keeps it, untouched (another athlete's stored sign-in waits for
its own word); a row holding only a key is left as it was. Run again, it changes nothing. Two rows holding
a key and the sign-in stop it, and both keep their sign-in. Made-up values only.
"""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text

from alembic import command
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.migrate import alembic_config
from traen.db.session import dispose_engines, open_session
from traen.db.tenancy import provision_user

MIGRATION = "d91c3cf6a075"
_COLUMNS = "email_enc, password_enc, token_enc, token_updated_at, token_version, api_key_enc, updated_at"


def _round_trip() -> None:
    """Down below the migration and back to head: the migration runs once on what the store holds."""
    config = alembic_config()
    below = ScriptDirectory.from_config(config).get_revision(MIGRATION).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    try:
        dispose_engines()
        command.downgrade(config, below)
    finally:
        dispose_engines()
        command.upgrade(config, "head")
        dispose_engines()


def _put(athlete, values: str) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(text(f"INSERT INTO garmin_credentials ({_COLUMNS}) VALUES ({values})"))


def _row(athlete) -> tuple:
    with use_athlete(athlete), open_session() as s:
        return tuple(s.execute(text(f"SELECT {_COLUMNS} FROM garmin_credentials")).one())


def test_the_sign_in_is_cleared_only_beside_a_key():
    sign_in_only = provision_user("test|garmin-sign-in-only")
    key_only = provision_user("test|garmin-key-only")
    _put(DEFAULT_ATHLETE_ID, "'e', 'p', 't', '2026-12-01', 4, 'k', '2026-12-09'")
    _put(sign_in_only, "'e2', 'p2', 't2', '2026-12-01', 7, NULL, '2026-11-01'")
    _put(key_only, "NULL, NULL, NULL, NULL, 0, 'k3', '2026-12-09'")

    for _ in range(2):  # run again, it changes nothing
        _round_trip()
        assert _row(DEFAULT_ATHLETE_ID) == (None, None, None, None, 0, "k", "2026-12-09")
        assert _row(sign_in_only) == ("e2", "p2", "t2", "2026-12-01", 7, None, "2026-11-01")
        assert _row(key_only) == (None, None, None, None, 0, "k3", "2026-12-09")


def test_two_rows_to_clear_stop_the_migration_and_change_nothing():
    second = provision_user("test|garmin-second-key")
    _put(DEFAULT_ATHLETE_ID, "'e', 'p', 't', '2026-12-01', 4, 'k', '2026-12-09'")
    _put(second, "'e2', 'p2', 't2', '2026-12-01', 7, 'k2', '2026-12-09'")
    config = alembic_config()
    below = ScriptDirectory.from_config(config).get_revision(MIGRATION).down_revision
    try:
        dispose_engines()
        command.downgrade(config, below)
        dispose_engines()
        with pytest.raises(RuntimeError, match="the owner's word covers one"):
            command.upgrade(config, "head")
        dispose_engines()
        assert _row(DEFAULT_ATHLETE_ID) == ("e", "p", "t", "2026-12-01", 4, "k", "2026-12-09")
        assert _row(second) == ("e2", "p2", "t2", "2026-12-01", 7, "k2", "2026-12-09")
    finally:
        with use_athlete(second), open_session() as s:
            s.execute(text("DELETE FROM garmin_credentials"))
        dispose_engines()
        command.upgrade(config, "head")
        dispose_engines()
