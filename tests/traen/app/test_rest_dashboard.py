"""Step 4a: the dashboard REST layer — compute-on-read, authed, athlete-scoped.

Drives the FastAPI app with a TestClient in dev auth mode (DEV_SUBJECT stands in
for the browser session until 4c). Proves the snapshot/activities endpoints return
the dashboard.json shape, that auth is fail-closed, and that two athletes are
isolated (compute-on-read from their own Postgres rows).
"""

from __future__ import annotations

import pytest

from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.tenancy import provision_user

WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_aaaaaaaaaa
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    prescription:
      description: easy
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""


def test_snapshot_shape_compute_on_read(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    r = client.get("/api/snapshot")
    assert r.status_code == 200, r.text
    assert "snapshot_build;dur=" in r.headers["server-timing"]
    body = r.json()
    # No headline tiles (WP24); Profile's Shoes card beside the profile (WP45).
    assert set(body) == {"schema_version", "generated_at", "views", "profile", "shoes"}
    assert isinstance(body["views"], dict) and len(body["views"]) == 21  # every computed view, the coach's cost
    (card,) = body["views"]["load.weekly"]["options"]  # nothing yet: one option, and it says why
    assert card["plot"] is None and card["takeaway"]
    (cost,) = body["views"]["coach.cost"]["options"]  # read as it is served, beside the stored page
    assert cost["takeaway"] == "Nothing spent on the coach yet."


def test_a_failed_coach_cost_read_leaves_its_card_out_and_stats_standing(client, monkeypatch):
    """The cost card is read beside the stored page (``traen.app.coach_cost``): its failure is its own."""
    from traen.app import rest

    def fails(_s, *, now):
        raise RuntimeError("the ledger read failed")

    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    monkeypatch.setattr(rest, "build_cost_view", fails)
    r = client.get("/api/snapshot")
    assert r.status_code == 200, r.text
    assert "coach.cost" not in r.json()["views"] and "load.weekly" in r.json()["views"]


def test_activities_empty_index(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    r = client.get("/api/activities")
    assert r.status_code == 200
    assert r.json() == {"activities": []}


def test_unauthenticated_is_refused(client, monkeypatch):
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/snapshot").status_code == 401


def test_unprovisioned_subject_is_forbidden(client, monkeypatch):
    monkeypatch.setenv("DEV_SUBJECT", "stranger@example.com")
    assert client.get("/api/snapshot").status_code == 403


def test_today_is_athlete_scoped(client, monkeypatch):
    provision_user("alice@example.com")
    provision_user("bob@example.com")
    alice = provision_user("alice@example.com")
    with use_athlete(alice):
        seed_week(WEEK_YAML, author="test", reason="seed")

    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    assert client.get("/api/today").json()["plan"] is not None  # Alice has a plan

    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert client.get("/api/today").json()["plan"] is None  # Bob's plan is invisible


def test_a_recording_names_its_session_and_the_session_carries_the_recording(client, monkeypatch):
    """A done session is one screen (WORKLOG D305): its page carries its activity's recording whole, and
    the activity's own page and list row name the session, which is where they lead."""
    from datetime import UTC, datetime

    from traen.db.models import ActivityResult, RawActivity
    from traen.db.session import open_session
    from traen.enums import SportType

    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with use_athlete(aid):
        seed_week(WEEK_YAML, author="test", reason="seed")
    # A run on Tuesday of 2026-W28 (2026-07-07) — matches the planned Easy Run.
    with use_athlete(aid), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="777", raw_data={}, generated_by="t")
        s.add(raw)
        s.flush()
        s.add(ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.RUN,
            started_at=datetime(2026, 7, 7, 7, 0, tzinfo=UTC),
            duration_minutes=40, generated_by="t",
        ))

    body = client.get("/api/activity/777").json()
    session = client.get(f"/api/plan/sessions/{body['session_id']}").json()
    assert (session["title"], session["status"], session["activity_key"]) == ("Easy Run", "completed", "777")
    assert session["recording"] == body
    (row,) = client.get("/api/activities").json()["activities"]
    assert (row["key"], row["session_id"]) == ("777", body["session_id"])


def _week_yaml(iso_week: str, session_id: str) -> str:
    return WEEK_YAML.replace('"2026-W28"', f'"{iso_week}"').replace("s_aaaaaaaaaa", session_id)


def _iso(day) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def test_today_summarizes_current_week_and_calendar_loads_requested_weeks(client, monkeypatch):
    """The first read contains summaries; Calendar and detail fetch full sessions."""
    import datetime as dt

    from traen.timezone import athlete_today

    alice = provision_user("alice@example.com")
    today = athlete_today()
    old, current, future = _iso(today - dt.timedelta(weeks=10)), _iso(today), _iso(today + dt.timedelta(weeks=8))
    with use_athlete(alice):
        seed_week(_week_yaml(old, "s_bbbbbbbbbb"), author="test", reason="seed")
        seed_week(_week_yaml(current, "s_cccccccccc"), author="test", reason="seed")
        seed_week(_week_yaml(future, "s_eeeeeeeeee"), author="test", reason="seed")
    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")

    today_response = client.get("/api/today")
    assert "today_build;dur=" in today_response.headers["server-timing"]
    plan = today_response.json()["plan"]
    assert [w["iso_week"] for w in plan["weeks"]] == [current]
    assert plan["available_weeks"] == [old, current, future]
    summary = plan["weeks"][0]["sessions"][0]
    assert "structure" not in summary
    assert "preview" in summary

    calendar_response = client.get("/api/plan/weeks", params=[("weeks", old), ("weeks", future)])
    assert "calendar_build;dur=" in calendar_response.headers["server-timing"]
    calendar = calendar_response.json()
    assert [w["iso_week"] for w in calendar["weeks"]] == [old, future]
    assert calendar["available_weeks"] == [old, current, future]
    assert calendar["weeks"][0]["sessions"][0]["id"] == "s_bbbbbbbbbb"
    assert calendar["weeks"][0]["sessions"][0]["structure"] is not None
    default = client.get("/api/plan/weeks").json()
    assert [w["iso_week"] for w in default["weeks"]] == [current]
    session_response = client.get("/api/plan/sessions/s_bbbbbbbbbb")
    assert "session_build;dur=" in session_response.headers["server-timing"]
    assert "s_bbbbbbbbbb" not in session_response.headers["server-timing"]
    session = session_response.json()
    assert session["id"] == "s_bbbbbbbbbb"
    assert session["structure"] is not None


def test_plan_reads_are_authed_and_athlete_scoped(client, monkeypatch):
    import datetime as dt

    from traen.timezone import athlete_today

    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/plan/weeks").status_code == 401
    assert client.get("/api/plan/sessions/s_dddddddddd").status_code == 401

    alice = provision_user("alice@example.com")
    provision_user("bob@example.com")
    old = _iso(athlete_today() - dt.timedelta(weeks=10))
    with use_athlete(alice):
        seed_week(_week_yaml(old, "s_dddddddddd"), author="test", reason="seed")
    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert client.get("/api/plan/weeks", params={"weeks": old}).json()["weeks"] == []
    assert client.get("/api/plan/sessions/s_dddddddddd").status_code == 404


def test_today_shape_and_auth(client, monkeypatch):
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/today").status_code == 401

    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    r = client.get("/api/today")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"identity", "generated_at", "plan", "readiness", "has_plan"}
    assert r.json()["has_plan"] is False  # no goal, phase, week, gate or rule: no Plan tab
    assert r.json()["identity"] == {"email": "dev@example.com"}

    monkeypatch.setenv("DEV_SUBJECT", "stranger@example.com")
    assert client.get("/api/today").status_code == 403


def test_today_failure_keeps_identity_and_other_plan_reads_available(client, monkeypatch):
    from traen.pages import dashboard

    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    def fail(*args, **kwargs):
        raise RuntimeError("private database details")

    monkeypatch.setattr(dashboard, "build_today_payload", fail)
    response = client.get("/api/today")
    assert response.status_code == 500
    assert response.json() == {
        "identity": {"email": "dev@example.com"},
        "error": "Today could not be loaded. Please try again.",
    }
    assert client.get("/api/plan/weeks").status_code == 200


@pytest.mark.parametrize(("path", "module", "builder", "event"), [
    ("/api/today", "traen.pages.dashboard", "build_today_payload", "today_build_failed"),
    ("/api/plan", "traen.pages.dashboard.plan_page", "build_plan_page", "plan_build_failed"),
    ("/api/memory", "traen.app.rest", "build_memory", "memory_build_failed"),
])
@pytest.mark.parametrize("raised", ["database error", "bug while handling one"])
def test_a_failed_page_build_logs_its_type_and_the_database_errors_type_and_sqlstate_alone(
    client, monkeypatch, path, module, builder, event, raised,
):
    """A 500 on Today, Plan or Memory names the error's own type, and the database error on its chain by the
    driver's type and SQLSTATE in their own fields: a bug raised while handling a database error is
    not filed under it. Nothing of either text (the row the database error quotes)."""
    import importlib

    import psycopg
    from sqlalchemy.exc import IntegrityError
    from structlog.testing import capture_logs

    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    def fail(*args, **kwargs):
        database = IntegrityError("INSERT …", {"note": "private words"},
                                  psycopg.errors.UniqueViolation("duplicate key (private words)"))
        if raised == "database error":
            raise database
        try:
            raise database
        except IntegrityError:
            raise KeyError("private words") from None

    monkeypatch.setattr(importlib.import_module(module), builder, fail)
    with capture_logs() as logs:
        assert client.get(path).status_code == 500
    (failed,) = [e for e in logs if e["event"] == event]
    own = "IntegrityError" if raised == "database error" else "KeyError"
    assert (failed["error_type"], failed["db_error_type"], failed["sqlstate"]) == (own, "UniqueViolation", "23505")
    assert "private" not in repr(logs)


@pytest.mark.parametrize("weeks", [
    ["2025-W53"], ["2026-W00"], ["2026-W54"], ["2026-W1"], ["not-a-week"], ["0000-W01"],
    ["2026-W01"] * 9,
])
def test_calendar_rejects_invalid_or_excessive_week_requests(client, monkeypatch, weeks):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    response = client.get("/api/plan/weeks", params=[("weeks", week) for week in weeks])
    assert response.status_code == 422


def test_calendar_accepts_real_iso_week_53(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    assert client.get("/api/plan/weeks", params={"weeks": "2026-W53"}).status_code == 200


@pytest.mark.parametrize("week", [
    "2025-W53", "2026-W00", "2026-W54", "2026-W1", "not-a-week", "0000-W01",
    "0001-W01", "9999-W52",  # real weeks whose rows would run off the calendar: a 422, never a 500
])
def test_the_grid_rejects_a_week_that_is_not_one_or_whose_rows_leave_the_calendar(client, monkeypatch, week):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    assert client.get("/api/plan/grid", params={"week": week}).status_code == 422


def test_the_grid_serves_four_weeks_from_the_one_before_the_focus_and_is_athlete_scoped(client, monkeypatch):
    import datetime as dt

    from traen.timezone import athlete_today

    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/plan/grid").status_code == 401
    alice = provision_user("alice@example.com")
    provision_user("bob@example.com")
    current = _iso(athlete_today())
    with use_athlete(alice):
        seed_week(_week_yaml(current, "s_gggggggggg"), author="test", reason="seed")
    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    response = client.get("/api/plan/grid")
    assert response.status_code == 200, response.text
    assert "grid_build;dur=" in response.headers["server-timing"]
    grid = response.json()
    assert grid["focus_week"] == grid["current_week"] == current
    assert [w["iso_week"] for w in grid["weeks"]] == [
        _iso(athlete_today() + dt.timedelta(weeks=offset)) for offset in (-1, 0, 1, 2)]
    assert [s["id"] for s in grid["weeks"][1]["sessions"]] == ["s_gggggggggg"]
    assert set(grid["weeks"][1]["figures"]) == {
        "state", "trained_minutes", "trained_tss", "planned_minutes", "planned_tss", "load"}
    assert grid["weeks"][1]["figures"]["state"] == "current"
    assert set(grid["weeks"][1]["session_loads"]) == {"s_gggggggggg"}
    focused = client.get("/api/plan/grid", params={"week": "2026-W53"}).json()
    assert [w["iso_week"] for w in focused["weeks"]] == ["2026-W52", "2026-W53", "2027-W01", "2027-W02"]
    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert all(w["sessions"] == [] for w in client.get("/api/plan/grid").json()["weeks"])
