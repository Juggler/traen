"""What the scheduled slots print names each athlete by id, never by subject (``cron/run.sh``).

A subject is the login, an email in production, and what ``sync --all``, ``doctor --all``,
``garmin compare --all`` and ``notify remind --all`` print is the Job run's log. Each test runs one
command's ``--all`` over two invented athletes, one of them failing, and holds its output (stdout and
stderr) to no email and to each athlete's id (``traen.commands.subject.athlete_targets``).
"""

from __future__ import annotations

import datetime as dt
import json

from typer.testing import CliRunner

from tests.traen.notifications.helpers import capture_sends, configure_push
from traen.cli import app
from traen.db.context import current_athlete_id
from traen.db.tenancy import provision_user

ONE = "athlete-one@example.test"
TWO = "athlete-two@example.test"


def _two_athletes():
    return provision_user(ONE, email=ONE), provision_user(TWO, email=TWO)


def _named_by_id(output: str, *athletes) -> None:
    assert "@example.test" not in output, output
    for athlete_id in athletes:
        assert f"athlete {athlete_id}" in output, output


def test_sync_all_names_each_athlete_by_id(monkeypatch):
    from traen.sync.garmin_client import GarminAuthError

    one, two = _two_athletes()

    def pull(days=None):
        if current_athlete_id() == one:
            raise GarminAuthError("Garmin rejected authentication: 401 Unauthorized")
        return {"new_activities": 1, "transformed": 1, "transform_failed": 0, "wellness_days": 1}

    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", pull)
    runner = CliRunner()

    result = runner.invoke(app, ["sync", "--all"])
    assert result.exit_code == 0, result.output
    _named_by_id(result.output, one, two)
    assert f"athlete {one}: Garmin rejected authentication" in result.output

    as_json = runner.invoke(app, ["sync", "--all", "--json"])
    assert "@example.test" not in as_json.output, as_json.output
    assert [r["athlete"] for r in json.loads(as_json.stdout.strip().splitlines()[-1])] == [str(two)]


def test_doctor_all_names_each_athlete_by_id(monkeypatch):
    from traen.analytics import sync_health

    one, two = _two_athletes()
    healthy = sync_health.SyncHealth(checked_on=dt.date(2026, 10, 13), findings=[])

    def check(session):
        if current_athlete_id() == one:
            raise RuntimeError("the read failed")
        return healthy

    monkeypatch.setattr(sync_health, "check_sync_health", check)
    runner = CliRunner()

    result = runner.invoke(app, ["doctor", "--all"])
    assert result.exit_code == 2, result.output
    _named_by_id(result.output, one, two)
    assert f"athlete {one}: [FAILED  ] the check raised RuntimeError" in result.output

    as_json = runner.invoke(app, ["doctor", "--all", "--json"])
    assert "@example.test" not in as_json.output, as_json.output
    assert {r["athlete"] for r in json.loads(as_json.stdout)} == {str(one), str(two)}


def test_doctor_all_prints_an_adherence_finding_by_its_days_never_its_sessions_titles(monkeypatch):
    """The adherence detail names the athlete's sessions; the Job's log carries the code and days only."""
    from traen.analytics import sync_health

    one, two = _two_athletes()
    title = "Tempo run with a friend (sore calf)"
    skipped = sync_health.SyncFinding(
        code="PLANNED_NOT_RECORDED", severity="warn",
        detail=f"1 planned session(s) have no activity matched to them: 2026-10-12 {title}.",
        dates=[dt.date(2026, 10, 12)],
    )
    monkeypatch.setattr(
        sync_health, "check_sync_health",
        lambda session: sync_health.SyncHealth(checked_on=dt.date(2026, 10, 15), findings=[skipped]),
    )
    runner = CliRunner()

    result = runner.invoke(app, ["doctor", "--all"])
    assert result.exit_code == 0, result.output
    assert title not in result.output and "sore calf" not in result.output, result.output
    assert "PLANNED_NOT_RECORDED: 1 day(s): 2026-10-12" in result.output

    as_json = runner.invoke(app, ["doctor", "--all", "--json"])
    assert "sore calf" not in as_json.output, as_json.output
    reports = json.loads(as_json.stdout)
    assert [f["dates"] for r in reports for f in r["adherence"]] == [["2026-10-12"], ["2026-10-12"]]


def test_notify_remind_all_names_each_athlete_by_id(monkeypatch):
    from traen.notifications import evening

    configure_push(monkeypatch)
    capture_sends(monkeypatch)
    one, two = _two_athletes()
    real = evening.remind_open_check_ins

    def remind(*, dry_run=False):
        if current_athlete_id() == one:
            raise RuntimeError("the read failed")
        return real(dry_run=dry_run)

    monkeypatch.setattr(evening, "remind_open_check_ins", remind)

    result = CliRunner().invoke(app, ["notify", "remind", "--all"])
    assert result.exit_code == 2, result.output
    _named_by_id(result.output, one, two)
    assert f"athlete {one}: [FAILED] the read raised RuntimeError" in result.output


def test_garmin_compare_all_names_each_athlete_by_id(monkeypatch):
    from traen.garmin import compare

    one, two = _two_athletes()

    def fake(days):
        if current_athlete_id() == one:
            raise RuntimeError("the exchange failed")
        return {"clean": True}

    monkeypatch.setattr(compare, "compare_recent", fake)

    result = CliRunner().invoke(app, ["garmin", "compare", "--all"])
    assert result.exit_code == 0, result.output
    assert "@example.test" not in result.output, result.output
    lines = {line["athlete"]: line for line in map(json.loads, result.stdout.splitlines())}
    assert set(lines) == {str(one), str(two)} and lines[str(one)]["failed"] == "the exchange failed"
