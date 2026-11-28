"""`traen notify keygen` mints a usable pair; `traen notify test` reports honestly."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from traen.cli import app
from traen.config import TraenSettings
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.integrations.webpush import vapid_public_key
from traen.notifications import store

runner = CliRunner()


def test_keygen_prints_a_key_settings_accept_and_the_derived_public_key():
    out = runner.invoke(app, ["notify", "keygen", "--json"])
    assert out.exit_code == 0, out.output
    pair = json.loads(out.output)
    settings = TraenSettings(_env_file=None, vapid_private_key=pair["vapid_private_key"],
                             vapid_subject="mailto:coach@traen.org")
    assert vapid_public_key(settings) == pair["vapid_public_key"]

    human = runner.invoke(app, ["notify", "keygen"])
    assert human.exit_code == 0 and "VAPID_PRIVATE_KEY=" in human.output and "VAPID_SUBJECT=" in human.output


def test_test_send_reports_skips_as_failure_and_sends_as_success(monkeypatch):
    aid = provision_user("luka@example.com")
    out = runner.invoke(app, ["notify", "test", "luka@example.com"])
    assert out.exit_code == 1 and "unconfigured" in out.output

    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    out = runner.invoke(app, ["notify", "test", "luka@example.com"])
    assert out.exit_code == 1 and "no_devices" in out.output

    with use_athlete(aid), open_session() as s:
        store.upsert_subscription(s, endpoint="https://web.push.apple.com/p", **device_keys())
    out = runner.invoke(app, ["notify", "test", "luka@example.com", "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["delivered"] == 1 and len(cap.sent) == 1

    out = runner.invoke(app, ["notify", "test", "nobody@example.com"])
    assert out.exit_code == 1 and "unknown subject" in out.output
