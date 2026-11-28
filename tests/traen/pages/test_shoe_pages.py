"""The shoe on the dashboard's pages (WP45 PR 2): Today, the session page, the activity page and Profile.

Each page carries what its screen shows, read through ``traen.shoes`` and never restated: a planned run's shoe
with who chose it and, for the job's pick, the line ``rules.rule_line`` names; a recorded run's derived shoe and
where it came from; every shoe with its distance for Profile's card. A warning is the API's own sentence. Read
through the real routes, under the dashboard's login and row-level security, on the clock of
``tests/traen/test_shoe_distance.py`` (Wednesday 14 October 2026, midday in Copenhagen).
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select
from sqlalchemy.engine import Engine

from tests.traen.activity_fixtures import add_activity, sync_listing
from tests.traen.plan_seed import seed_week
from tests.traen.shoe_fixtures import _kept_report, _listing, _log, _run_session
from tests.traen.test_shoe_distance import _shoe
from traen.app.server import build_app
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe
from traen.db.tenancy import provision_user
from traen.enums import ShoeType
from traen.shoes.store import session_content_hash, shoes_fingerprint

# tests the server (tests/traen/conftest.py, runs_fail_closed)
pytestmark = [pytest.mark.fail_closed, pytest.mark.usefixtures("copenhagen_midday")]

TODAY = dt.date(2026, 10, 14)
SUBJECT = "shoe-pages@example.com"

PAST_EASY, PAST_TEMPO = "s_easy000042", "s_tempo00042"
EASY, TEMPO, TEST = "s_easy100042", "s_tempo10042", "s_test000042"
RIDE = "s_ride000042"


def _test_session(session_id: str, day: str) -> str:
    return (
        f"  - id: {session_id}\n"
        f"    day: {day}\n"
        "    sport: run\n"
        '    title: "20-minute threshold test"\n'
        "    purpose: a test\n"
        "    prescription:\n"
        "      description: a test\n"
        "      general_info:\n"
        '        title: "20-minute threshold test"\n'
        "        purpose: a test\n"
        "        workout_type: test\n"
        "        test_protocol_id: threshold_pace_20min\n"
        "        estimated_duration_minutes: 45.0\n"
        "        difficulty: 8\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Run\n"
        "          intent: work\n"
        "          activity: run\n"
        "          prescription:\n"
        "            mode: time\n"
        "            time_minutes: 40.0\n"
    )


def _ride(session_id: str, day: str) -> str:
    return (
        f"  - id: {session_id}\n"
        f"    day: {day}\n"
        "    sport: bike\n"
        '    title: "Endurance ride"\n'
        "    purpose: a ride\n"
        "    prescription:\n"
        "      description: a ride\n"
        "      general_info:\n"
        '        title: "Endurance ride"\n'
        "        purpose: a ride\n"
        "        workout_type: endurance\n"
        "        estimated_duration_minutes: 60.0\n"
        "        difficulty: 4\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Ride\n"
        "          intent: work\n"
        "          activity: ride\n"
        "          prescription:\n"
        "            mode: time\n"
        "            time_minutes: 60.0\n"
    )


#: Week 42: Monday's easy run and Tuesday's tempo run (done or past), today's easy run, Thursday's tempo run,
#: Friday's test and Saturday's ride.
WEEK = (
    'iso_week: "2026-W42"\nsessions:\n'
    + _run_session(PAST_EASY, "mon", "Easy Run", "easy", 50.0)
    + _run_session(PAST_TEMPO, "tue", "Tempo Run", "tempo", 50.0)
    + _run_session(EASY, "wed", "Easy Run", "easy", 50.0)
    + _run_session(TEMPO, "thu", "Tempo Run", "tempo", 50.0)
    + _test_session(TEST, "fri")
    + _ride(RIDE, "sat")
)




@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user(SUBJECT)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with use_athlete(aid):
        seed_week(WEEK)
    return aid


@pytest.fixture
def client():
    with TestClient(build_app()) as c:
        yield c


def _pick(athlete_id, session_id: str, shoe_id, *, rule_row: str | None = "easy", chosen_by: str = "job") -> None:
    """A planned run's pick as the job (PR 3) leaves it, or the athlete's own: a job pick carries the hashes of
    the content and the shoes it was made from, or the pages do not show it (``store.shown_session_picks``)."""
    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
        s.add(SessionShoe(session_id=session_id, shoe_id=shoe_id, chosen_by=chosen_by,
                          rule_row=rule_row if chosen_by == "job" else None, content_hash=session_content_hash(row),
                          shoes_hash=shoes_fingerprint(s) if chosen_by == "job" else None))


def _limit(athlete_id, shoe_id, warn_at_km: int) -> None:
    with use_athlete(athlete_id), open_session() as s:
        s.get(Shoe, shoe_id).warn_at_km = warn_at_km


def _retire(athlete_id, shoe_id) -> None:
    with use_athlete(athlete_id), open_session() as s:
        s.get(Shoe, shoe_id).retired_at = dt.datetime(2026, 10, 13, 9, 0, tzinfo=dt.UTC)


def _today_sessions(client) -> dict[str, dict]:
    r = client.get("/api/today")
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    return {s["id"]: s for week in plan["weeks"] for s in week["sessions"]}


# ── Today and the session page: a planned run's shoe ────────────────────────


def test_today_carries_the_jobs_pick_with_its_rule_line_and_the_athletes_pick_without_one(client, athlete):
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, start_km=812.0)
    daily = _shoe(athlete, "Grey pair")
    _limit(athlete, cushion, 800)
    _pick(athlete, EASY, cushion, rule_row="easy")
    _pick(athlete, TEMPO, daily, chosen_by="athlete")

    sessions = _today_sessions(client)
    easy = sessions[EASY]["shoe"]
    assert easy["shoe"]["name"] == "Soft pair"
    assert easy["chosen_by"] == "job"  # the screen says "not confirmed"
    assert easy["rule_line"] == "Easy run → max-cushion shoe"
    assert easy["warning"] == "Soft pair has reached 800 km, the limit you set."
    assert easy["prompt"] is None
    assert [o["name"] for o in easy["options"]] == ["Soft pair", "Grey pair"]

    tempo = sessions[TEMPO]["shoe"]
    assert (tempo["shoe"]["name"], tempo["chosen_by"], tempo["rule_line"], tempo["warning"]) == (
        "Grey pair", "athlete", None, None)


def test_a_fallback_pick_names_the_shoe_type_it_picked(client, athlete):
    daily = _shoe(athlete, "Grey pair")
    _pick(athlete, EASY, daily, rule_row="easy")
    assert _today_sessions(client)[EASY]["shoe"]["rule_line"] == (
        "Easy run → max-cushion shoe; you have none, so: daily shoe (stand-in)")


def test_a_run_with_no_pick_has_no_shoe_and_a_test_asks_for_the_shoe_you_test_in(client, athlete):
    _shoe(athlete, "Grey pair")
    sessions = _today_sessions(client)
    assert (sessions[EASY]["shoe"]["shoe"], sessions[EASY]["shoe"]["prompt"]) == (None, None)
    assert sessions[TEST]["shoe"]["shoe"] is None
    assert sessions[TEST]["shoe"]["prompt"] == "Pick the shoe you test in."
    assert sessions[RIDE]["shoe"] is None  # a ride takes no shoe


def test_a_run_already_done_or_past_shows_no_planned_shoe(client, athlete):
    """A past run's shoe is its activity's (the activity page); the planned shoe is for runs still to come."""
    daily = _shoe(athlete, "Grey pair")
    _pick(athlete, PAST_TEMPO, daily, chosen_by="athlete")
    assert _today_sessions(client)[PAST_TEMPO]["shoe"] is None


def test_a_pick_of_a_shoe_since_retired_reads_as_no_shoe(client, athlete):
    """A run in the days after a shoe's retirement does not count on it (``store.run_shoes``), so the page
    says no shoe rather than name one the run would not take."""
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _shoe(athlete, "Grey pair")
    _pick(athlete, EASY, cushion, rule_row="easy")
    _retire(athlete, cushion)
    shoe = _today_sessions(client)[EASY]["shoe"]
    assert (shoe["shoe"], shoe["chosen_by"], shoe["rule_line"]) == (None, None, None)
    assert [o["name"] for o in shoe["options"]] == ["Grey pair"]  # a retired shoe is offered for no plan


def test_the_session_page_carries_the_shoe_and_a_confirmed_pick_is_the_athletes(client, athlete):
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, EASY, cushion, rule_row="easy")

    page = client.get(f"/api/plan/sessions/{EASY}").json()
    assert (page["shoe"]["chosen_by"], page["shoe"]["rule_line"]) == ("job", "Easy run → max-cushion shoe")

    r = client.put(f"/api/sessions/{EASY}/shoe", json={"shoe_id": str(cushion)})
    assert r.status_code == 200, r.text
    page = client.get(f"/api/plan/sessions/{EASY}").json()
    assert (page["shoe"]["shoe"]["name"], page["shoe"]["chosen_by"], page["shoe"]["rule_line"]) == (
        "Soft pair", "athlete", None)
    assert client.get(f"/api/plan/sessions/{RIDE}").json()["shoe"] is None


def test_an_athlete_with_no_shoes_sees_no_shoe_line_and_an_empty_card(client, athlete):
    """Nothing to pick from, so nothing to show: the screens read as they did before shoes, and no run is read."""
    key = sync_listing(athlete, _listing(31600000009, "2026-10-13 05:00:00"))
    assert _today_sessions(client)[EASY]["shoe"] is None
    assert client.get(f"/api/plan/sessions/{TEST}").json()["shoe"] is None
    assert _activity(client, key)["shoe"] is None
    card = client.get("/api/snapshot").json()["shoes"]
    assert (card["shoes"], card["unassigned_km"], card["unassigned_runs"]) == ([], 0.0, 0)
    assert len(card["types"]) == len(ShoeType)


# ── the activity page: a recorded run's shoe and where it came from ─────────


def _activity(client, key: str) -> dict:
    r = client.get(f"/api/activity/{key}")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_activity_page_says_where_the_runs_shoe_came_from(client, athlete):
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, start_km=812.0)
    daily = _shoe(athlete, "Grey pair")
    _limit(athlete, cushion, 800)
    _pick(athlete, PAST_EASY, cushion, rule_row="easy")
    key = sync_listing(athlete, _listing(31600000001, "2026-10-12 05:00:00"))

    shoe = _activity(client, key)["shoe"]
    assert (shoe["shoe"]["name"], shoe["source"]) == ("Soft pair", "session_job")  # "not confirmed"
    assert shoe["warning"] == "Soft pair has reached 800 km, the limit you set."
    assert shoe["adds_nothing"] is False

    client.put(f"/api/sessions/{PAST_EASY}/shoe", json={"shoe_id": str(cushion)})
    assert _activity(client, key)["shoe"]["source"] == "session_athlete"

    client.put(f"/api/activities/{key}/shoe", json={"shoe_id": str(daily)})
    shoe = _activity(client, key)["shoe"]
    assert (shoe["shoe"]["name"], shoe["source"], shoe["warning"]) == ("Grey pair", "athlete", None)

    client.put(f"/api/activities/{key}/shoe", json={"shoe_id": None})
    shoe = _activity(client, key)["shoe"]
    assert (shoe["shoe"], shoe["source"]) == (None, "athlete")  # the athlete's "no shoe"


def test_a_run_before_the_shoes_first_day_adds_nothing_to_it(client, athlete):
    """Post-review "Should change 4": a shoe put on a run dated before its ``counts_from`` adds nothing."""
    fresh = _shoe(athlete, "New pair", counts_from=TODAY)
    key = sync_listing(athlete, _listing(31600000002, "2026-10-12 05:00:00"))
    client.put(f"/api/activities/{key}/shoe", json={"shoe_id": str(fresh)})
    assert _activity(client, key)["shoe"]["adds_nothing"] is True


def test_the_activity_page_offers_every_shoe_and_a_ride_has_no_shoe_line(client, athlete):
    _shoe(athlete, "Grey pair")
    old = _shoe(athlete, "Old pair", ShoeType.RACE)
    _retire(athlete, old)
    run = sync_listing(athlete, _listing(31600000003, "2026-10-13 05:00:00"))
    ride = sync_listing(athlete, _listing(31600000004, "2026-10-13 15:00:00", type_key="cycling"))
    options = _activity(client, run)["shoe"]["options"]
    assert [(o["name"], o["retired"]) for o in options] == [("Grey pair", False), ("Old pair", True)]
    assert _activity(client, ride)["shoe"] is None


# ── Profile: the shoes, the types, and the runs with no shoe ────────────────


def test_the_snapshot_carries_every_shoe_and_each_types_line(client, athlete):
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, start_km=812.0)
    _limit(athlete, cushion, 800)
    old = _shoe(athlete, "Old pair", ShoeType.RACE)
    _retire(athlete, old)

    shoes = client.get("/api/snapshot").json()["shoes"]
    assert [(s["name"], s["retired"]) for s in shoes["shoes"]] == [("Soft pair", False), ("Old pair", True)]
    assert shoes["shoes"][0]["warning"] == "Soft pair has reached 800 km, the limit you set."
    lines = {t["shoe_type"]: t["line"] for t in shoes["types"]}
    assert list(lines) == [t.value for t in ShoeType]
    assert lines["max_cushion"] == "Easy and recovery runs."
    assert lines["other"] == "Picked for you only for a test you last ran in it."
    assert {t["shoe_type"]: t["word"] for t in shoes["types"]}["track_spikes"] == "track spikes"


def test_the_runs_with_no_shoe_add_up_to_the_kilometres_with_no_shoe(client, athlete):
    daily = _shoe(athlete, "Grey pair")
    lone = sync_listing(athlete, _listing(31600000005, "2026-10-13 05:00:00", distance_m=9000.0))
    _log(athlete, TODAY, minutes=40, km=None)  # no distance: 0 km, still listed (no recording that day)
    shod = sync_listing(athlete, _listing(31600000006, "2026-10-12 15:00:00", distance_m=5000.0))
    client.put(f"/api/activities/{shod}/shoe", json={"shoe_id": str(daily)})

    r = client.get("/api/shoes/unassigned")
    assert r.status_code == 200, r.text
    runs = r.json()["runs"]
    listed = client.get("/api/shoes").json()
    assert lone in [run["activity_key"] for run in runs] and shod not in [run["activity_key"] for run in runs]
    assert len(runs) == listed["unassigned_runs"] == 2
    assert sum(run["distance_km"] or 0 for run in runs) == pytest.approx(listed["unassigned_km"]) == 9.0
    assert [run["day"] for run in runs] == sorted((run["day"] for run in runs), reverse=True)  # newest first


def test_a_kept_self_report_is_not_listed_as_a_run_with_no_shoe(client, athlete):
    _shoe(athlete, "Grey pair")
    report = _kept_report(athlete)
    recording = sync_listing(athlete, _listing(31600000007, "2026-10-13 15:00:00", seconds=1200.0, distance_m=4000.0))
    keys = [run["activity_key"] for run in client.get("/api/shoes/unassigned").json()["runs"]]
    assert keys == [recording] and report not in keys


# ── a page reads only what it shows ─────────────────────────────────────────


def _old_runs(athlete_id, n: int, offset: int) -> None:
    """``n`` runs a year before the shoes' first day, linked to nothing and in no shoe."""
    with use_athlete(athlete_id), open_session() as s:
        for i in range(offset, offset + n):
            add_activity(s, dt.datetime(2025, 9, 1, 7, tzinfo=dt.UTC) + dt.timedelta(days=i), minutes=50,
                         key=f"g-old-{i}", distance_km=9.0)


def _reads(client, url: str) -> tuple[int, int]:
    """(statements, rows they returned) while serving ``url``."""
    n = {"statements": 0, "rows": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        n["statements"] += 1
        if statement.lstrip().upper().startswith("SELECT") and cursor.rowcount and cursor.rowcount > 0:
            n["rows"] += cursor.rowcount

    event.listen(Engine, "after_cursor_execute", _count)
    try:
        response = client.get(url)
        assert response.status_code == 200, response.text
    finally:
        event.remove(Engine, "after_cursor_execute", _count)
    return n["statements"], n["rows"]


def test_a_page_naming_a_shoe_does_not_read_the_older_runs(client, athlete):
    """Today and the session page read their sessions' picks and a shown shoe's distance from the runs since that
    shoe's first day; the activity page derives its one run's shoe. So the statements, and the rows they return,
    are the same with five older runs as with sixty (counted as ``test_read_round_trips`` counts)."""
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, start_km=812.0)
    _limit(athlete, cushion, 800)  # a limit, so the pages compute its warning
    _pick(athlete, EASY, cushion, rule_row="easy")
    run = sync_listing(athlete, _listing(31700000001, "2026-10-13 05:00:00"))
    client.put(f"/api/activities/{run}/shoe", json={"shoe_id": str(cushion)})
    pages = ("/api/today", f"/api/plan/sessions/{EASY}", f"/api/activity/{run}")

    _old_runs(athlete, 5, 0)
    few = {page: _reads(client, page) for page in pages}
    _old_runs(athlete, 55, 5)
    many = {page: _reads(client, page) for page in pages}
    assert many == few, f"a page's reads grow with the older runs: {few} -> {many}"
    # The warning still shows: the shoe's distance is read, from its own first day.
    assert client.get(f"/api/plan/sessions/{EASY}").json()["shoe"]["warning"] == (
        "Soft pair has reached 800 km, the limit you set.")


@pytest.mark.parametrize("page", ["today", "session"])
def test_a_pick_gone_between_two_loads_reads_as_no_shoe(client, athlete, page):
    """PR 3's store drops a job pick whose session changed since; this page simply carries what it is given:
    the pick there, then not, and the run says no shoe (here the job's row is removed, as a test fixture)."""
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, EASY, cushion, rule_row="easy")

    def shoe():
        if page == "today":
            plan = client.get("/api/today").json()["plan"]
            return next(s for w in plan["weeks"] for s in w["sessions"] if s["id"] == EASY)["shoe"]
        return client.get(f"/api/plan/sessions/{EASY}").json()["shoe"]

    assert shoe()["chosen_by"] == "job"
    with use_athlete(athlete), open_session() as s:
        s.execute(delete(SessionShoe).where(SessionShoe.session_id == EASY))
    gone = shoe()
    assert (gone["shoe"], gone["chosen_by"], gone["rule_line"]) == (None, None, None)
