"""Step 6a: per-user Garmin credentials — Fernet-at-rest + athlete scoping (RLS)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from cryptography.fernet import Fernet
from sqlalchemy import select

from traen.db.context import use_athlete
from traen.db.garmin_models import GarminCredential
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import store, vault

_KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _vault_key(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)


def test_put_get_roundtrip_and_token_update():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="s3cret-pw")
        creds = store.get_credentials(s)
        assert creds["email"] == "luka@garmin.test"
        assert creds["password"] == "s3cret-pw"
        assert creds["token"] is None  # not minted yet

        store.update_token(s, '{"oauth2":{"refresh_token":"rt-123"}}')
        creds = store.get_credentials(s)
        assert '"refresh_token":"rt-123"' in creds["token"]
        assert creds["token_updated_at"] is not None


def test_secrets_are_ciphertext_at_rest():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="s3cret-pw")
        store.update_token(s, "raw-token-blob")
    # Read the raw row: the stored columns must NOT contain the plaintext.
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(GarminCredential)).scalar_one()
        assert "luka@garmin.test" not in row.email_enc
        assert "s3cret-pw" not in row.password_enc
        assert "raw-token-blob" not in row.token_enc
        # ...but the vault decrypts them back.
        assert vault.decrypt(row.email_enc) == "luka@garmin.test"


def test_credentials_are_athlete_scoped():
    a_alice = provision_user("alice@example.com")
    a_bob = provision_user("bob@example.com")
    with use_athlete(a_alice), open_session() as s:
        store.put_credentials(s, email="alice@garmin.test", password="pw")
    with use_athlete(a_bob), open_session() as s:
        assert store.get_credentials(s) is None
        assert store.has_credentials(s) is False
    with use_athlete(a_alice), open_session() as s:
        assert store.get_credentials(s)["email"] == "alice@garmin.test"


def test_update_token_requires_credentials():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        with pytest.raises(ValueError):
            store.update_token(s, "token")


def test_put_requires_email_and_password():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        with pytest.raises(ValueError):
            store.put_credentials(s, email="  ", password="pw")
        with pytest.raises(ValueError):
            store.put_credentials(s, email="a@b.c", password="")


def test_vault_refuses_without_a_key(monkeypatch):
    monkeypatch.delenv("GARMIN_VAULT_KEY", raising=False)
    with pytest.raises(vault.VaultError):
        vault.encrypt("secret")


def test_update_token_if_current_writes_on_matching_baseline():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="pw")
        store.update_token(s, "blob-v1")
        baseline = store.get_credentials(s)["token_version"]

    with use_athlete(aid), open_session() as s:
        written = store.update_token_if_current(s, "blob-v2", expected_version=baseline)
        assert written is not None
        assert written["token_version"] == baseline + 1
    with use_athlete(aid), open_session() as s:
        assert store.get_credentials(s)["token"] == "blob-v2"


def test_update_token_if_current_skips_after_concurrent_rotation():
    """A stale-lineage write-back (slow sync) must never clobber a rotation the
    freshener landed in between — Garmin rotates refresh tokens per grant, so
    the concurrent lineage is the only live one.

    The guard counts writes rather than comparing ``token_updated_at``, so this
    holds however close together the two writes land. Back when the baseline was
    a timestamp, both writes falling in one clock tick (15.6 ms on Windows/py3.12)
    read as "unchanged" and the stale blob won."""
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="pw")
        store.update_token(s, "blob-v1")
        baseline = store.get_credentials(s)["token_version"]

    with use_athlete(aid), open_session() as s:
        store.update_token(s, "freshener-rotation")  # concurrent grant lands first

    with use_athlete(aid), open_session() as s:
        assert store.update_token_if_current(s, "stale-lineage", expected_version=baseline) is None
    with use_athlete(aid), open_session() as s:
        assert store.get_credentials(s)["token"] == "freshener-rotation"


def test_update_token_if_current_skips_when_writes_share_a_clock_tick():
    """The regression the timestamp baseline could not catch: two rotations so
    close together they carry the same ``token_updated_at``. The stale write must
    still be refused."""
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="pw")
        store.update_token(s, "blob-v1")
        creds = store.get_credentials(s)
        baseline, stamp = creds["token_version"], creds["token_updated_at"]

    # Freeze the clock so the concurrent rotation reuses the baseline's timestamp
    # exactly — the coarse-tick collision, made deterministic.
    with time_machine.travel(dt.datetime.fromisoformat(stamp), tick=False):
        with use_athlete(aid), open_session() as s:
            store.update_token(s, "freshener-rotation")
        with use_athlete(aid), open_session() as s:
            assert store.get_credentials(s)["token_updated_at"] == stamp  # collision reproduced

        with use_athlete(aid), open_session() as s:
            assert store.update_token_if_current(s, "stale-lineage", expected_version=baseline) is None
    with use_athlete(aid), open_session() as s:
        assert store.get_credentials(s)["token"] == "freshener-rotation"


def test_update_token_if_current_writes_first_token_from_zero_baseline():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="pw")
        assert store.get_credentials(s)["token_version"] == 0  # no mint yet
        assert store.update_token_if_current(s, "first-mint", expected_version=0) is not None
        assert store.get_credentials(s)["token"] == "first-mint"


# ── the Personal API key (WORKLOG D219) ─────────────────────────────────────


def test_a_key_alone_makes_a_row_with_no_password():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_api_key(s, key="  pk-secret-123  ", expires_on=dt.date(2027, 12, 9))
    with use_athlete(aid), open_session() as s:
        creds = store.get_credentials(s)
        row = s.execute(select(GarminCredential)).scalar_one()
        status = store.key_status(s)
    assert creds["api_key"] == "pk-secret-123"  # stripped
    assert creds["email"] is None and creds["password"] is None and creds["token"] is None
    assert "pk-secret-123" not in row.api_key_enc  # ciphertext at rest
    assert status == {
        "has_sign_in": False,
        "api_key": {"saved_at": row.api_key_saved_at, "expires_on": dt.date(2027, 12, 9)},
    }


def test_a_key_beside_the_sign_in_leaves_the_sign_in_as_it_was():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s:
        store.put_credentials(s, email="luka@garmin.test", password="s3cret-pw")
        store.update_token(s, "token-blob")
        store.put_api_key(s, key="pk-1", expires_on=None)
        store.put_api_key(s, key="pk-2", expires_on=None)  # a replacement
        creds = store.get_credentials(s)
        assert store.key_status(s)["has_sign_in"] is True
    assert creds["password"] == "s3cret-pw" and creds["token"] == "token-blob"
    assert creds["api_key"] == "pk-2" and creds["api_key_expires_on"] is None


def test_an_empty_key_is_refused():
    aid = provision_user("luka@example.com")
    with use_athlete(aid), open_session() as s, pytest.raises(ValueError):
        store.put_api_key(s, key="   ", expires_on=None)
