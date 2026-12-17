"""The athlete's Garmin Personal API key, token relay and kept token at rest (WORKLOG D219, D272,
D290): Fernet-encrypted and athlete-scoped (RLS)."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from traen.db.context import use_athlete
from traen.db.garmin_models import GarminCredential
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
        s.execute(text("INSERT INTO garmin_credentials (updated_at) VALUES ('x')"))
    with use_athlete(aid), open_session() as s:
        assert store.get_api_key(s) is None and store.key_status(s) is None


def test_a_replacement_key_replaces_the_stored_one():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_api_key(s, key="pk-1", expires_on=None)
        store.put_api_key(s, key="pk-2", expires_on=dt.date(2027, 12, 9))
    with use_athlete(aid), open_session() as s:
        assert store.get_api_key(s) == "pk-2"
        assert store.key_status(s)["expires_on"] == dt.date(2027, 12, 9)
        assert s.execute(text("SELECT count(*) FROM garmin_credentials")).scalar_one() == 1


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


_RELAY = "https://script.google.com/macros/s/AKfycbInventedDeployment123/exec"
_NOW = dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.UTC)


def test_a_relay_is_stored_as_ciphertext_and_removed():
    """The relay's address (D290) is a capability: whoever holds it can ask Garmin through it."""
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        assert store.get_relay_url(s) is None and store.relay_status(s) is None
        store.put_relay_url(s, url=_RELAY)
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(GarminCredential)).scalar_one()
        assert "AKfycb" not in row.relay_url_enc and store.get_relay_url(s) == _RELAY
        assert store.relay_status(s) == {"saved_at": row.relay_saved_at}
        store.put_relay_url(s, url=None)
    with use_athlete(aid), open_session() as s:
        assert store.get_relay_url(s) is None and store.relay_status(s) is None


def test_a_token_is_kept_until_its_margin_and_a_new_key_drops_it():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_api_key(s, key="pk-1", expires_on=None)
        store.put_token(s, key="pk-1", token="aaa.bbb.ccc", expires_at=_NOW + dt.timedelta(hours=1))
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(GarminCredential)).scalar_one()
        assert "aaa.bbb.ccc" not in row.api_token_enc
        assert store.get_token(s, now=_NOW) == "aaa.bbb.ccc"
        assert store.get_token(s, now=_NOW + dt.timedelta(minutes=31)) is None  # inside the margin
        store.put_api_key(s, key="pk-2", expires_on=None)
    with use_athlete(aid), open_session() as s:
        assert store.get_token(s, now=_NOW) is None


def test_a_token_needs_its_own_key_and_a_known_end():
    aid = provision_user("athlete@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_token(s, key="pk-1", token="aaa.bbb.ccc", expires_at=_NOW + dt.timedelta(hours=1))
        assert s.execute(text("SELECT count(*) FROM garmin_credentials")).scalar_one() == 0
        store.put_api_key(s, key="pk-1", expires_on=None)
        store.put_token(s, key="pk-1", token="aaa.bbb.ccc", expires_at=None)
        assert store.get_token(s, now=_NOW) is None
        store.put_token(s, key="pk-0", token="aaa.bbb.ccc", expires_at=_NOW + dt.timedelta(hours=1))
        assert store.get_token(s, now=_NOW) is None  # a pull that overlapped a key replacement: the old key's
        store.put_token(s, key="pk-1", token="aaa.bbb.ccc", expires_at=_NOW + dt.timedelta(hours=1))
        store.drop_token(s)
        assert store.get_token(s, now=_NOW) is None
