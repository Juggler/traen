"""`traen athlete timezone` / `traen athlete set-timezone` (audit §2.14)."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

import traen.timezone as tz
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("cli_subject")  # without --athlete, the athlete TRAEN_SUBJECT names


def test_set_timezone_stores_a_validated_name_for_the_ambient_athlete(monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: tz.zone_from_name("UTC"))
    result = runner.invoke(app, ["athlete", "timezone"])
    assert result.exit_code == 0, result.output
    assert "(not set)" in result.output and "process" in result.output

    result = runner.invoke(app, ["athlete", "set-timezone", "Europe/Copenhagen", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["timezone"] == "Europe/Copenhagen"
    assert payload["source"] == "athlete"
    assert payload["effective_zone"] == "Europe/Copenhagen"
    assert "retransform" in payload["note"]

    with open_session() as s:
        from traen.db.context import DEFAULT_ATHLETE_ID

        assert s.get(Athlete, DEFAULT_ATHLETE_ID).timezone == "Europe/Copenhagen"

    result = runner.invoke(app, ["athlete", "timezone"])
    assert result.exit_code == 0, result.output
    assert "timezone: Europe/Copenhagen" in result.output


def test_set_timezone_refuses_a_name_tzdata_does_not_know():
    result = runner.invoke(app, ["athlete", "set-timezone", "Copenhagen"])
    assert result.exit_code == 1
    assert "not an IANA timezone name" in result.output
    result = runner.invoke(app, ["athlete", "timezone", "--json"])
    assert json.loads(result.output)["timezone"] is None  # nothing was written


def test_set_timezone_targets_the_named_subject():
    alice = provision_user("alice@example.com")
    bob = provision_user("bob@example.com")
    result = runner.invoke(app, ["athlete", "set-timezone", "America/New_York", "--athlete", "alice@example.com"])
    assert result.exit_code == 0, result.output
    with open_session() as s:
        assert s.get(Athlete, alice).timezone == "America/New_York"
        assert s.get(Athlete, bob).timezone is None
    # The stored zone is what a later scope for Alice reads.
    with use_athlete(alice):
        assert tz.athlete_zone().key == "America/New_York"
    with use_athlete(bob):
        assert getattr(tz.athlete_zone(), "key", None) != "America/New_York"

    result = runner.invoke(app, ["athlete", "set-timezone", "UTC", "--athlete", "nobody@example.com"])
    assert result.exit_code == 1
    assert "no user provisioned" in result.output


# ── the recorded sex (the MCP pivot's D2) ────────────────────────────────────
# `athletes.sex` is the one input of the HR load's weighting. The operator records it at
# onboarding; nothing else writes it.


def test_set_sex_records_either_value_in_either_case_for_the_ambient_athlete():
    from traen.db.context import DEFAULT_ATHLETE_ID

    result = runner.invoke(app, ["athlete", "sex"])
    assert result.exit_code == 0, result.output
    assert "sex: (not recorded)" in result.output and "men's" in result.output

    result = runner.invoke(app, ["athlete", "set-sex", "female", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["sex"] == "Female" and payload["athlete_id"] == str(DEFAULT_ATHLETE_ID)
    assert "retransform" in payload["note"]
    with open_session() as s:
        assert s.get(Athlete, DEFAULT_ATHLETE_ID).sex == "Female"

    result = runner.invoke(app, ["athlete", "set-sex", "MALE"])
    assert result.exit_code == 0, result.output
    assert "sex: Male" in result.output
    result = runner.invoke(app, ["athlete", "sex", "--json"])
    assert json.loads(result.output)["sex"] == "Male"


def test_set_sex_refuses_any_other_value_and_writes_nothing():
    result = runner.invoke(app, ["athlete", "set-sex", "other"])
    assert result.exit_code == 2  # the CLI's own usage error: not one of the choices
    assert "female" in result.output.lower() and "male" in result.output.lower()
    result = runner.invoke(app, ["athlete", "sex", "--json"])
    assert json.loads(result.output)["sex"] is None


def test_set_sex_targets_the_named_subject_and_the_weighting_reads_it():
    from traen.db.session import open_session as session_for
    from traen.sync.service import SyncService

    alice = provision_user("alice@example.com")
    bob = provision_user("bob@example.com")
    result = runner.invoke(app, ["athlete", "set-sex", "female", "--athlete", "alice@example.com"])
    assert result.exit_code == 0, result.output
    with open_session() as s:
        assert s.get(Athlete, alice).sex == "Female"
        assert s.get(Athlete, bob).sex is None
    # The transform's inputs read it in Alice's scope, and only there.
    import datetime as dt

    with use_athlete(alice), session_for() as s:
        assert SyncService(s)._get_athlete_metrics(as_of=dt.date(2026, 10, 1))["sex"] == "Female"
    with use_athlete(bob), session_for() as s:
        assert "sex" not in SyncService(s)._get_athlete_metrics(as_of=dt.date(2026, 10, 1))

    result = runner.invoke(app, ["athlete", "set-sex", "male", "--athlete", "nobody@example.com"])
    assert result.exit_code == 1
    assert "no user provisioned" in result.output


def test_set_sex_and_sex_act_on_the_traen_subject_as_set_timezone_does():
    """The production runner scopes a command with TRAEN_SUBJECT alone (the CLI's root
    callback); without --athlete, `set-sex` writes and `sex` reads that athlete's row, and
    the CLI's default tenant is left alone."""
    from traen.db.context import DEFAULT_ATHLETE_ID, SUBJECT_ENV

    alice = provision_user("alice@example.com")
    env = {SUBJECT_ENV: "alice@example.com"}
    result = runner.invoke(app, ["athlete", "set-sex", "female", "--json"], env=env)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["athlete_id"] == str(alice)
    result = runner.invoke(app, ["athlete", "sex", "--json"], env=env)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) | {"note": ""} == {"athlete_id": str(alice), "sex": "Female", "note": ""}
    with open_session() as s:
        assert s.get(Athlete, alice).sex == "Female"
        assert s.get(Athlete, DEFAULT_ATHLETE_ID).sex is None

    result = runner.invoke(app, ["athlete", "set-sex", "male"], env={SUBJECT_ENV: "nobody@example.com"})
    assert result.exit_code == 1
    assert SUBJECT_ENV in result.output and "no user provisioned" in result.output


def test_the_core_writer_accepts_only_the_two_recorded_values():
    import pytest

    from traen.coach.athlete import RecordedSex, set_athlete_sex

    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        assert set_athlete_sex(s, RecordedSex.MALE).sex == "Male"
        assert set_athlete_sex(s, "Female").sex == "Female"
        with pytest.raises(ValueError):
            set_athlete_sex(s, "unknown")
