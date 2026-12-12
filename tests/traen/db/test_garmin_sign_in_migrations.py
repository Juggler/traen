"""The two migrations that retire the Garmin sign-in's stored values (WORKLOG D272).

``d91c3cf6a075`` clears the sign-in where a key is stored: the test database goes down below it (each
revision read off the scripts, never a hardcoded chain), takes rows, and comes back up to it. A row
holding a key and the sign-in keeps its key and loses the sign-in; a row holding only the sign-in keeps
it (its own word came later); a row holding only a key is left as it was; run again, it changes nothing;
two rows holding a key and the sign-in stop it, and both keep their sign-in.

``faa863afeb58`` then drops the sign-in's columns: at head they are gone and a stored key is untouched;
down below it they come back empty; two rows still holding a sign-in stop it, and both keep it. Made-up
values only.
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

CLEAR = "d91c3cf6a075"
DROP = "faa863afeb58"
_SIGN_IN = ("email_enc", "password_enc", "token_enc", "token_updated_at", "token_version")
_COLUMNS = ", ".join((*_SIGN_IN, "api_key_enc", "updated_at"))


def _below(revision: str) -> str:
    below = ScriptDirectory.from_config(alembic_config()).get_revision(revision).down_revision
    assert isinstance(below, str), "the migration revises exactly one revision"
    return below


def _migrate(step, revision: str) -> None:
    dispose_engines()
    try:
        step(alembic_config(), revision)
    finally:
        dispose_engines()


def _put(athlete, values: str) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(text(f"INSERT INTO garmin_credentials ({_COLUMNS}) VALUES ({values})"))


def _row(athlete, columns: str = _COLUMNS) -> tuple:
    with use_athlete(athlete), open_session() as s:
        return tuple(s.execute(text(f"SELECT {columns} FROM garmin_credentials")).one())


def _table_columns() -> set[str]:
    with open_session() as s:
        return set(
            s.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'garmin_credentials'")
            ).scalars()
        )


def test_the_sign_in_is_cleared_only_beside_a_key():
    sign_in_only = provision_user("test|garmin-sign-in-only")
    key_only = provision_user("test|garmin-key-only")
    try:
        _migrate(command.downgrade, _below(CLEAR))
        _put(DEFAULT_ATHLETE_ID, "'e', 'p', 't', '2026-12-01', 4, 'k', '2026-12-09'")
        _put(sign_in_only, "'e2', 'p2', 't2', '2026-12-01', 7, NULL, '2026-11-01'")
        _put(key_only, "NULL, NULL, NULL, NULL, 0, 'k3', '2026-12-09'")
        for _ in range(2):  # run again, it changes nothing
            _migrate(command.upgrade, CLEAR)
            assert _row(DEFAULT_ATHLETE_ID) == (None, None, None, None, 0, "k", "2026-12-09")
            assert _row(sign_in_only) == ("e2", "p2", "t2", "2026-12-01", 7, None, "2026-11-01")
            assert _row(key_only) == (None, None, None, None, 0, "k3", "2026-12-09")
            _migrate(command.downgrade, _below(CLEAR))
    finally:
        _migrate(command.upgrade, "head")


def test_two_rows_to_clear_stop_the_clear_and_change_nothing():
    second = provision_user("test|garmin-second-key")
    try:
        _migrate(command.downgrade, _below(CLEAR))
        _put(DEFAULT_ATHLETE_ID, "'e', 'p', 't', '2026-12-01', 4, 'k', '2026-12-09'")
        _put(second, "'e2', 'p2', 't2', '2026-12-01', 7, 'k2', '2026-12-09'")
        with pytest.raises(RuntimeError, match="the owner's word covers one"):
            _migrate(command.upgrade, CLEAR)
        assert _row(DEFAULT_ATHLETE_ID) == ("e", "p", "t", "2026-12-01", 4, "k", "2026-12-09")
        assert _row(second) == ("e2", "p2", "t2", "2026-12-01", 7, "k2", "2026-12-09")
    finally:
        with use_athlete(second), open_session() as s:
            s.execute(text("DELETE FROM garmin_credentials"))
        _migrate(command.upgrade, "head")


def test_the_drop_takes_the_sign_in_columns_and_leaves_the_key():
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        s.execute(text("INSERT INTO garmin_credentials (api_key_enc, updated_at) VALUES ('k', '2026-12-09')"))
    assert _table_columns().isdisjoint(_SIGN_IN)
    try:
        _migrate(command.downgrade, _below(DROP))
        assert set(_SIGN_IN) <= _table_columns()
        assert _row(DEFAULT_ATHLETE_ID) == (None, None, None, None, 0, "k", "2026-12-09")
    finally:
        _migrate(command.upgrade, "head")
    assert _table_columns().isdisjoint(_SIGN_IN)
    assert _row(DEFAULT_ATHLETE_ID, "api_key_enc, updated_at") == ("k", "2026-12-09")


def test_two_rows_holding_a_sign_in_stop_the_drop_and_change_nothing():
    second = provision_user("test|garmin-second-sign-in")
    try:
        _migrate(command.downgrade, _below(DROP))
        _put(DEFAULT_ATHLETE_ID, "'e', 'p', NULL, NULL, 0, NULL, '2026-11-01'")
        _put(second, "NULL, NULL, 't2', '2026-12-01', 2, NULL, '2026-12-01'")
        with pytest.raises(RuntimeError, match="the owner's word covers one"):
            _migrate(command.upgrade, DROP)
        assert set(_SIGN_IN) <= _table_columns()
        assert _row(DEFAULT_ATHLETE_ID) == ("e", "p", None, None, 0, None, "2026-11-01")
        assert _row(second) == (None, None, "t2", "2026-12-01", 2, None, "2026-12-01")
    finally:
        with use_athlete(second), open_session() as s:
            s.execute(text("DELETE FROM garmin_credentials"))
        _migrate(command.upgrade, "head")
    assert _table_columns().isdisjoint(_SIGN_IN)
