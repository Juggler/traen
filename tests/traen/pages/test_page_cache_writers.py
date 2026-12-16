"""A write of the data a page reads moves the athlete's data version; a write no page reads does not.

A write that moves the version makes every stored page of that athlete stale (``traen.pages.cache``);
a write that does not leaves them current, which is what lets the cache hit at all. The version moves
by a deferred trigger on every athlete table outside ``UNREAD_TABLES``, whoever writes
(``test_page_cache_schema.py`` holds the tables and the trigger), so one writer per kind is tried
here, through the surface that writes in production: the dashboard's tick, raw SQL, the CLI's zone
and sex (the athletes table bumps on those two columns only), and two writes no page reads.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from typer.testing import CliRunner

from tests.traen.pages.conftest import data_version
from tests.traen.plan_seed import seed_week
from traen.app.mcp.toolspec import build_specs
from traen.app.server import build_app
from traen.cli import app as cli
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

EMAIL = "writer@example.com"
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


def _seed_week(athlete_id) -> None:
    with use_athlete(athlete_id):
        seed_week(WEEK_YAML, author="test", reason="seed")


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


def _last_seen(client):
    with open_session() as s:  # an old stamp, so the beacon writes a new one
        s.execute(text("UPDATE users SET last_seen_at = now() - interval '1 day' WHERE subject = :s"), {"s": EMAIL})
    assert client.post("/api/seen").status_code == 204


def _check_in_and_answer(client):
    (spec,) = build_specs(EMAIL, caller="mcp", allow={"create_check_in"})
    result = anyio.run(spec.handler, {"prompt": "Left knee pain 0-10?", "kind": "scale_0_10",
                                      "active_to": (dt.date.today() + dt.timedelta(days=7)).isoformat()})
    assert not result.is_error, result.output
    qid = json.loads(result.output)["id"]
    _post(client, f"/api/questions/{qid}/answers", {"value": "3"}, 201)


#: The beacon, which every app load sends, and a check-in asked by a tool and answered on the dashboard.
UNREAD_WRITES = {
    "last-seen": _last_seen,
    "check-in-and-answer": _check_in_and_answer,
}


@pytest.mark.parametrize("write", UNREAD_WRITES.values(), ids=UNREAD_WRITES.keys())
def test_a_write_no_page_reads_leaves_the_version(athlete, client, write):
    _seed_week(athlete)
    assert _moves(athlete, lambda: write(client)) == 0
