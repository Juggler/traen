"""Every writer of the data a page reads moves the athlete's data version; the others do not.

One test per writer, each through the surface that writes in production: the dashboard's REST
routes, the tools as ``/mcp`` runs them, the CLI, the sync, and raw SQL. A write that moves the
version makes every stored page of that athlete stale (``traen.pages.cache``); a write that does
not leaves them current, which is what lets the cache hit at all.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from zoneinfo import ZoneInfo

import anyio
import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import text
from typer.testing import CliRunner

from tests.traen.notifications.helpers import configure_push, device_keys
from tests.traen.pages.conftest import data_version
from tests.traen.plan_brief_token import with_brief
from tests.traen.plan_seed import seed_week
from tests.traen.swim_report_fixtures import SESSION as SWIM_SESSION
from tests.traen.swim_report_fixtures import SWIM_WEEK_YAML, _canned_report
from tests.traen.test_activity_flag import GLITCH, OLD_DAYS, _Garmin, _listing
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.app.mcp.toolspec import build_specs
from traen.app.server import build_app
from traen.cli import app as cli
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.sync.service import SyncService

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

EMAIL = "writer@example.com"
#: Tuesday 2026-10-13 is the logged day; the clock is the day after, in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))
TICKED = "s_0123abcd45"
runner = CliRunner()

WEEK_YAML = f"""\
iso_week: "2026-W28"
sessions:
  - id: {TICKED}
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription: {{mode: time, time_minutes: 32.0}}
"""


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user(EMAIL)
    monkeypatch.setenv("DEV_SUBJECT", EMAIL)
    return aid


@pytest.fixture
def client(athlete):
    with TestClient(build_app()) as c:
        yield c


def _seed_week(athlete_id, yaml_text: str = WEEK_YAML) -> None:
    with use_athlete(athlete_id):
        seed_week(yaml_text, author="test", reason="seed")


def _tool(name: str, **args) -> dict:
    """One call through the handler ``/mcp`` runs, the published contract, the mcp caller."""
    (spec,) = build_specs(EMAIL, caller="mcp", allow={name})
    with time_machine.travel(CLOCK, tick=False):
        result = anyio.run(spec.handler, with_brief(name, args, EMAIL))
    assert not result.is_error, result.output
    return json.loads(result.output)


def _moves(athlete_id, write: Callable[[], object]) -> int:
    """How far ``write`` moved the athlete's data version."""
    before = data_version(athlete_id)
    write()
    return data_version(athlete_id) - before


# ── the writes a page reads: each moves the version ─────────────────────────


def test_a_tick_and_an_untick_each_move_the_version(athlete, client):
    _seed_week(athlete)
    tick = lambda done: client.put(f"/api/sessions/{TICKED}/completion", json={"completed": done})  # noqa: E731
    assert _moves(athlete, lambda: tick(True)) == 1
    assert _moves(athlete, lambda: tick(False)) == 1


def test_log_activity_moves_the_version(athlete):
    assert _moves(athlete, lambda: _tool("log_activity", sport="run", title="Treadmill run",
                                         date="2026-10-13", duration_minutes=40, rpe=5)) >= 1


def _session_yaml(day: str, title: str) -> str:
    return (
        f"day: {day}\nsport: run\ntitle: {title}\npurpose: aerobic\nprescription:\n  description: {title}\n"
        f"  general_info:\n    title: {title}\n    workout_type: easy\n    estimated_duration_minutes: 45\n"
        "    purpose: aerobic\n    difficulty: 3\n  session_structure:\n    - type: segment\n      intent: work\n"
        "      name: main\n      prescription: {mode: time, time_minutes: 45}\n"
    )


def _put(title: str, base: str = "new", sid: str | None = None) -> dict:
    head = f"id: {sid}\n" if sid else ""
    return _tool("put_sessions", reason="plan it",
                 items=[{"session_yaml": head + _session_yaml("2026-10-20", title), "base_revision": base}])


def test_put_sessions_moves_the_version(athlete):
    assert _moves(athlete, lambda: _put("Easy run")) == 1


def test_plan_revert_moves_the_version(athlete):
    (created,) = _put("Easy run")["sessions"]
    sid = created["session_id"]
    _put("Tempo run", base=created["base_revision"], sid=sid)
    assert _moves(athlete, lambda: _tool("plan_revert", session_id=sid, to_revision=1, reason="undo")) == 1


def test_declare_threshold_moves_the_version(athlete):
    assert _moves(athlete, lambda: _tool("declare_threshold", sport="bike", anchor="ftp", value=250,
                                         protocol="ftp_20min")) >= 1


def test_record_session_report_moves_the_version(athlete):
    key = _tool("log_activity", sport="run", title="Treadmill run", date="2026-10-13",
                duration_minutes=40)["activity_key"]
    assert _moves(athlete, lambda: _tool("record_session_report", activity_key=key,
                                         report={"session_rpe": 6, "notes": "heavy legs"})) >= 1


def test_a_swim_report_moves_the_version(athlete, client):
    _seed_week(athlete, SWIM_WEEK_YAML)

    def confirm():
        response = client.post(f"/api/sessions/{SWIM_SESSION}/swim-report/confirm",
                               json={"report": _canned_report().model_dump(mode="json")})
        assert response.status_code == 200 and response.json()["written"] is True, response.text

    assert _moves(athlete, confirm) >= 1


@pytest.fixture
def synced(monkeypatch):
    """One Garmin run for the CLI's athlete, stored and transformed by a sync; returns the sync."""
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: make_run_fit_data(
        duration_s=1500, distance_m=6900.0, speeds=[4.6]))
    athlete = provision_user(EMAIL)
    monkeypatch.setenv("TRAEN_SUBJECT", EMAIL)

    def sync():
        with use_athlete(athlete), open_session() as s:
            stats = SyncService(s, match_plan=True).sync(_Garmin([_listing(GLITCH, OLD_DAYS[GLITCH])]), days=2)
        assert stats["transformed"] == 1, stats

    return athlete, sync


def test_a_sync_moves_the_version(synced):
    athlete, sync = synced
    assert _moves(athlete, sync) >= 1


def test_a_retransform_moves_the_version(synced):
    athlete, sync = synced
    sync()

    def retransform():
        result = runner.invoke(cli, ["db", "retransform", "--all-history", "--athlete", EMAIL])
        assert result.exit_code == 0, result.output

    assert _moves(athlete, retransform) >= 1


def test_a_flag_and_an_unflag_each_move_the_version(synced):
    athlete, sync = synced
    sync()

    def run(*argv):
        result = runner.invoke(cli, list(argv))
        assert result.exit_code == 0, result.output

    assert _moves(athlete, lambda: run("flag", GLITCH, "--reason", "no GPS: the wrist's estimate")) >= 1
    assert _moves(athlete, lambda: run("unflag", GLITCH)) >= 1


def test_a_commitment_moves_the_version(athlete, monkeypatch, tmp_path):
    monkeypatch.setenv("TRAEN_SUBJECT", EMAIL)
    path = tmp_path / "commute.yaml"
    path.write_text(
        "label: Bike commute\nsport: bike\nactive_from: 2026-08-10\n"
        "recurrence: {days: [mon, tue, wed, thu, fri], times_per_day: 2}\n"
        "expected: {duration_minutes: 30, distance_km: 13, intensity_zone: 1, estimated_load: 17}\n"
        "load_basis: device\nconsumes_availability: false\n"
        "match_rule: {duration_minutes_min: 20, duration_minutes_max: 45}\n",
        encoding="utf-8",
    )

    def add():
        result = runner.invoke(cli, ["commitments", "add", "--file", str(path)])
        assert result.exit_code == 0, result.output

    assert _moves(athlete, add) == 1


@pytest.mark.parametrize("argv", [["athlete", "set-timezone", "America/New_York"], ["athlete", "set-sex", "female"]],
                         ids=["set-timezone", "set-sex"])
def test_the_zone_and_the_sex_move_the_version(athlete, monkeypatch, argv):
    monkeypatch.setenv("TRAEN_SUBJECT", EMAIL)

    def run():
        result = runner.invoke(cli, argv)
        assert result.exit_code == 0, result.output

    assert _moves(athlete, run) == 1


def test_a_raw_sql_write_moves_the_version(athlete):
    _seed_week(athlete)

    def raw():
        with use_athlete(athlete), open_session() as s:
            s.execute(text("UPDATE plan_sessions SET title = 'Renamed by hand'"))

    assert _moves(athlete, raw) == 1


# ── the writes no page reads: none moves the version ────────────────────────


def _post(client, url: str, body: dict | None = None, status: int = 200) -> dict:
    response = client.post(url, json=body)
    assert response.status_code == status, response.text
    return response.json() if response.content else {}


def _push_subscription(client, monkeypatch):
    configure_push(monkeypatch)
    _post(client, "/api/notifications/subscriptions",
          {"endpoint": "https://web.push.apple.com/QAbc", "keys": device_keys(), "user_agent": "Safari"}, 201)


def _swim_parse_heartbeat(client, monkeypatch):
    from traen.interactions import swim_jobs

    with use_athlete(provision_user(EMAIL)), open_session() as s:
        job = swim_jobs.create_job(s, session_id=TICKED, text="400 easy", css_seconds_per_100m=None)
        s.flush()
        attempt = swim_jobs.claim(s, job.id)
        assert attempt is not None
        assert swim_jobs.beat(s, job.id, attempt, done=1, total=2)


def _garmin_token(client, monkeypatch):
    from cryptography.fernet import Fernet

    from traen.garmin import store as garmin_store

    monkeypatch.setenv("GARMIN_VAULT_KEY", Fernet.generate_key().decode())
    with use_athlete(provision_user(EMAIL)), open_session() as s:
        garmin_store.put_credentials(s, email="a@example.com", password="pw")
        garmin_store.update_token(s, '{"oauth": "token"}')


def _last_seen(client, monkeypatch):
    with open_session() as s:  # an old stamp, so the beacon writes a new one
        s.execute(text("UPDATE users SET last_seen_at = now() - interval '1 day' WHERE subject = :s"), {"s": EMAIL})
    assert client.post("/api/seen").status_code == 204


def _timers(client, monkeypatch):
    _post(client, f"/api/sessions/{TICKED}/timer/start")
    _post(client, f"/api/sessions/{TICKED}/timer/stop")


def _comment(client, monkeypatch):
    _post(client, f"/api/sessions/{TICKED}/comments", {"body": "felt strong"}, 201)


def _check_in_and_answer(client, monkeypatch):
    (spec,) = build_specs(EMAIL, caller="mcp", allow={"create_check_in"})
    result = anyio.run(spec.handler, {"prompt": "Left knee pain 0-10?", "kind": "scale_0_10",
                                      "active_to": (dt.date.today() + dt.timedelta(days=7)).isoformat()})
    assert not result.is_error, result.output
    qid = json.loads(result.output)["id"]
    _post(client, f"/api/questions/{qid}/answers", {"value": "3"}, 201)


def _notification_log(client, monkeypatch):
    from traen.notifications import store as notification_store
    from traen.notifications.kinds import NotificationKind

    with use_athlete(provision_user(EMAIL)), open_session() as s:
        notification_store.record_log(
            s, kind=list(NotificationKind)[0], title="Plan changed", body=None, navigate="/", tag=None,
            source_id=None, devices=0, delivered=0, failed=0, error=None,
        )


def _cost_log(client, monkeypatch):
    from traen.llm.accounting import CostEvent, record_cost_events

    record_cost_events(subject=EMAIL, events=[CostEvent(consumer="swim:parse", provider="meta", model="m")])


def _suggestion(client, monkeypatch):
    _post(client, "/api/suggestions", {"body": "the calendar should show week totals", "kind": "idea"}, 201)


UNREAD_WRITES = {
    "push-subscription": _push_subscription,
    "swim-parse-heartbeat": _swim_parse_heartbeat,
    "garmin-token": _garmin_token,
    "last-seen": _last_seen,
    "timers": _timers,
    "comment": _comment,
    "check-in-and-answer": _check_in_and_answer,
    "notification-log": _notification_log,
    "cost-log": _cost_log,
    "suggestion": _suggestion,
}


@pytest.mark.parametrize("write", UNREAD_WRITES.values(), ids=UNREAD_WRITES.keys())
def test_a_write_no_page_reads_leaves_the_version(athlete, client, monkeypatch, write):
    _seed_week(athlete)
    assert _moves(athlete, lambda: write(client, monkeypatch)) == 0
