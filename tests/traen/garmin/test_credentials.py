"""The athlete's Garmin Personal API key at rest (WORKLOG D219, D272): Fernet-encrypted, athlete-scoped
(RLS), and a row's retired sign-in columns neither read nor touched."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from traen.db.context import use_athlete
from traen.db.garmin_models import RETIRED_SIGN_IN_COLUMNS, GarminCredential
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import store, vault

_KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _vault_key(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)


def test_a_key_is_stored_stripped_and_as_ciphertext():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_api_key(s, key="  pk-secret-123  ", expires_on=dt.date(2027, 12, 9))
    with use_athlete(aid), open_session() as s:
        key = store.get_api_key(s)
        row = s.execute(select(GarminCredential)).scalar_one()
        status = store.key_status(s)
    assert key == "pk-secret-123"
    assert "pk-secret-123" not in row.api_key_enc and vault.decrypt(row.api_key_enc) == "pk-secret-123"
    assert status == {"saved_at": row.api_key_saved_at, "expires_on": dt.date(2027, 12, 9)}


def test_no_row_and_a_row_without_a_key_both_read_as_none():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        assert store.get_api_key(s) is None and store.key_status(s) is None
        s.execute(text("INSERT INTO garmin_credentials (email_enc, password_enc, updated_at) VALUES ('e', 'p', 'x')"))
    with use_athlete(aid), open_session() as s:
        assert store.get_api_key(s) is None and store.key_status(s) is None


def test_a_replacement_key_leaves_the_retired_sign_in_columns_as_they_were():
    """The ORM maps none of them, so a write to the row never names, clears or rewrites them."""
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        s.execute(text(
            "INSERT INTO garmin_credentials (email_enc, password_enc, token_enc, token_version, updated_at) "
            "VALUES ('e', 'p', 't', 3, 'x')"
        ))
    with use_athlete(aid), open_session() as s:
        store.put_api_key(s, key="pk-1", expires_on=None)
        store.put_api_key(s, key="pk-2", expires_on=None)
    with use_athlete(aid), open_session() as s:
        retired = s.execute(text(f"SELECT {', '.join(RETIRED_SIGN_IN_COLUMNS)} FROM garmin_credentials")).one()
        assert store.get_api_key(s) == "pk-2"
    assert tuple(retired) == ("e", "p", "t", None, 3)


def test_the_orm_selects_none_of_the_retired_columns():
    selected = {c.name for c in select(GarminCredential).selected_columns}
    assert selected.isdisjoint(RETIRED_SIGN_IN_COLUMNS)
    assert set(RETIRED_SIGN_IN_COLUMNS) <= set(GarminCredential.__table__.c.keys())  # still the table's (alembic)


def test_a_key_is_athlete_scoped():
    alice = provision_user("alice@example.com")
    bob = provision_user("bob@example.com")
    with use_athlete(alice), open_session() as s:
        store.put_api_key(s, key="pk-alice", expires_on=None)
    with use_athlete(bob), open_session() as s:
        assert store.get_api_key(s) is None
    with use_athlete(alice), open_session() as s:
        assert store.get_api_key(s) == "pk-alice"


def test_an_empty_key_is_refused():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s, pytest.raises(ValueError):
        store.put_api_key(s, key="   ", expires_on=None)


def test_vault_refuses_without_a_key(monkeypatch):
    monkeypatch.delenv("GARMIN_VAULT_KEY", raising=False)
    with pytest.raises(vault.VaultError):
        vault.encrypt("secret")
