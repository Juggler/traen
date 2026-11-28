"""The push settings fail at construction, not at the first send."""

from __future__ import annotations

import pytest

from traen.config import TraenSettings
from traen.integrations.webpush import generate_vapid_private_key, is_configured


def test_push_is_off_when_both_settings_are_unset():
    s = TraenSettings(_env_file=None)
    assert s.vapid_private_key is None and s.vapid_subject is None
    assert is_configured(s) is False


def test_a_key_without_its_contact_is_refused_and_vice_versa():
    with pytest.raises(ValueError, match="set together"):
        TraenSettings(_env_file=None, vapid_private_key=generate_vapid_private_key())
    with pytest.raises(ValueError, match="set together"):
        TraenSettings(_env_file=None, vapid_subject="mailto:coach@traen.org")


def test_the_contact_must_be_a_mailto_address():
    with pytest.raises(ValueError, match="mailto"):
        TraenSettings(_env_file=None, vapid_private_key=generate_vapid_private_key(), vapid_subject="coach@traen.org")


def test_an_unparseable_key_is_refused_with_the_keygen_hint():
    with pytest.raises(ValueError, match="notify keygen"):
        TraenSettings(_env_file=None, vapid_private_key="not-a-key", vapid_subject="mailto:coach@traen.org")


def test_a_valid_pair_is_kept_stripped(monkeypatch):
    key = generate_vapid_private_key()
    monkeypatch.setenv("VAPID_PRIVATE_KEY", f"  {key}\n")
    monkeypatch.setenv("VAPID_SUBJECT", " mailto:coach@traen.org ")
    s = TraenSettings(_env_file=None)
    assert s.vapid_private_key == key and s.vapid_subject == "mailto:coach@traen.org"
    assert is_configured(s) is True
