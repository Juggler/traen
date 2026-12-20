"""A session's changes on its page (plan-store package 1, PR D): every stored revision of the
session, newest first, with the day and clock time on the athlete's own zone, who made it as the
screen names them, its kind from the stored rows alone, and the reason as stored (a removal's
own " (removed)" tail aside).

Read through the real route under the dashboard's login and row-level security. The athlete's zone
is Copenhagen and the first write lands at 23:30 UTC, so its day and time are only right when they
are read in that zone (00:30 the next day), never in UTC.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from fastapi.testclient import TestClient

from tests.traen.plan_seed import seed_delete_session, seed_week
from traen.analytics import zones_view
from traen.analytics.executed_sessions import executed_session_ids_in
from traen.analytics.prediction.scoring import RevisionStamp
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.coach.write import revert, session_revisions
from traen.db.context import use_athlete
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import provision_user
from traen.pages.dashboard.session_changes import session_changes
from traen.timezone import use_athlete_zone

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

UTC = dt.timezone.utc
SUBJECT = "session-changes@example.com"
OTHER = "session-changes-other@example.com"
SID = "s_chg0000001"
WEEK = "2026-W49"  # Tue 1 Dec 2026: every write below is before it, so the past/done guard never binds

#: When each write lands, in UTC; Copenhagen is one hour ahead in November.
FIRST = dt.datetime(2026, 11, 16, 23, 30, tzinfo=UTC)   # Tue 17 Nov 00:30 in Copenhagen
SECOND = dt.datetime(2026, 11, 17, 8, 5, tzinfo=UTC)    # Tue 17 Nov 09:05
THIRD = dt.datetime(2026, 11, 18, 12, 0, tzinfo=UTC)    # Wed 18 Nov 13:00
FOURTH = dt.datetime(2026, 11, 19, 7, 45, tzinfo=UTC)   # Thu 19 Nov 08:45


def _week(title: str, minutes: float = 40.0) -> str:
    return f"""\
iso_week: "{WEEK}"
sessions:
  - id: {SID}
    day: tue
    sport: run
    title: "{title}"
    purpose: easy aerobic run
    prescription:
      description: easy
      general_info:
        title: "{title}"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: {minutes}
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: {minutes - 8}
"""


def _write(athlete_id, at: dt.datetime, title: str, reason: str, *, author: str = "mcp", minutes: float = 40.0) -> None:
    with time_machine.travel(at, tick=False), use_athlete(athlete_id):
        seed_week(_week(title, minutes), author=author, reason=reason)


def _revert(athlete_id, at: dt.datetime, to: int, reason: str) -> None:
    with time_machine.travel(at, tick=False), use_athlete(athlete_id):
        engine = get_engine()
        revert(engine, SID, to_revision=to, author="mcp", reason=reason,
               read_anchors=zones_view.anchor_reader(engine), read_executed=executed_session_ids_in)


@pytest.fixture
def stored_zone():
    """Asked for by a test that reads the athlete's STORED zone: the Copenhagen override stays off."""


@pytest.fixture(autouse=True)
def _copenhagen(request):
    if "stored_zone" in request.fixturenames:
        yield
        return
    with use_athlete_zone("Europe/Copenhagen"):
        yield


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user(SUBJECT)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    return aid


@pytest.fixture
def client():
    with TestClient(build_app()) as c:
        yield c


def _changes(client) -> list[dict]:
    with time_machine.travel(FOURTH + dt.timedelta(hours=1), tick=False):
        response = client.get(f"/api/plan/sessions/{SID}")
    assert response.status_code == 200, response.text
    return response.json()["changes"]


def test_the_page_lists_the_changes_newest_first_in_the_athletes_zone(client, athlete):
    _write(athlete, FIRST, "Easy run", "First plan for December")
    _write(athlete, SECOND, "Easy run", "Shorter: the week before was long", minutes=35.0)

    assert _changes(client) == [
        {"day": "2026-11-17", "time": "09:05", "author": "Your Claude", "kind": "changed",
         "reason": "Shorter: the week before was long"},
        {"day": "2026-11-17", "time": "00:30", "author": "Your Claude", "kind": "created",
         "reason": "First plan for December"},
    ]


def test_a_reason_names_the_sessions_it_cites_in_words(client, athlete):
    """Claude cites the store's ids in a reason (13 in one production session's changes, 2026-12-03): a
    session reads as its title and a citation in brackets goes (``cited``; the write path refuses an
    id the plan never held)."""
    _write(athlete, FIRST, "Easy  run", f"Kept easy (session {SID}). {SID} stays on Tuesday")

    assert _changes(client)[0]["reason"] == "Kept easy. “Easy run” stays on Tuesday"


def test_a_session_with_one_revision_lists_one_change_and_an_unknown_author_reads_neutral(client, athlete):
    _write(athlete, FIRST, "Easy run", "seed", author="test")

    assert _changes(client) == [
        {"day": "2026-11-17", "time": "00:30", "author": "Other source", "kind": "created", "reason": "seed"},
    ]


@pytest.mark.parametrize(("stored", "label"), [
    ("mcp", "Your Claude"),
    ("coach", "In-app coach"),
    ("chatgpt", "Another assistant"),
    ("codex", "Another assistant"),
    ("interactive", "Earlier in-app coach"),
    ("routine", "Earlier in-app coach"),
    ("routine:weekly", "Earlier in-app coach"),
    ("human", "By hand"),
    ("owner", "By hand"),
    ("operator", "By hand"),
    ("cli", "By hand"),
    ("test", "Other source"),
    ("someone-new", "Other source"),
    ("routines", "Other source"),  # only the exact name or the "routine:" prefix is the in-app coach
])
def test_each_stored_author_reads_its_label(client, athlete, stored, label):
    _write(athlete, FIRST, "Easy run", "First plan", author=stored)

    assert [c["author"] for c in _changes(client)] == [label]


def test_a_session_changed_twice_then_reverted_lists_all_four(client, athlete):
    _write(athlete, FIRST, "Easy run", "First plan")
    _write(athlete, SECOND, "Easy run", "Shorter", minutes=35.0)
    _write(athlete, THIRD, "Easy run", "Shorter still", minutes=30.0)
    _revert(athlete, FOURTH, 1, "Back to the first length")

    changes = _changes(client)
    # A revert of a session still in the plan is a change; its reason keeps the write's suffix, verbatim.
    assert [(c["kind"], c["reason"], c["day"], c["time"]) for c in changes] == [
        ("changed", "Back to the first length (revert to r1)", "2026-11-19", "08:45"),
        ("changed", "Shorter still", "2026-11-18", "13:00"),
        ("changed", "Shorter", "2026-11-17", "09:05"),
        ("created", "First plan", "2026-11-17", "00:30"),
    ]


def test_another_athletes_revisions_of_the_same_id_never_appear(client, athlete):
    other = provision_user(OTHER)
    _write(other, FIRST, "Their run", "Their first plan")
    _write(other, SECOND, "Their run", "Their change", minutes=35.0)
    _write(athlete, THIRD, "Easy run", "Mine")

    assert [(c["reason"], c["kind"]) for c in _changes(client)] == [("Mine", "created")]


def test_a_write_after_the_page_was_stored_rebuilds_it_with_the_new_change(client, athlete, cache_on):
    """The page cache stores the session page; the next write moves the athlete's data version, so the
    next read is rebuilt and lists the new change (``traen.pages.cache``). It proves only that some
    write invalidates the page: the write that cuts the revision also changes ``plan_sessions``, so it
    does not single out ``plan_revisions``' own trigger (``test_page_cache_schema.py`` holds that)."""
    _write(athlete, FIRST, "Easy run", "First plan")
    assert [c["reason"] for c in _changes(client)] == ["First plan"]
    assert [c["reason"] for c in _changes(client)] == ["First plan"]  # the stored page

    _write(athlete, SECOND, "Easy run", "Shorter", minutes=35.0)
    assert [c["reason"] for c in _changes(client)] == ["Shorter", "First plan"]


def test_a_session_removed_and_written_again_reads_removed_then_restored(client, athlete):
    _write(athlete, FIRST, "Easy run", "First plan")
    with time_machine.travel(SECOND, tick=False), use_athlete(athlete):
        seed_delete_session(SID, author="mcp", reason="Dropped for the trip")
    _write(athlete, THIRD, "Easy run", "Back in the plan")
    _write(athlete, FOURTH, "Easy run", "Shorter", minutes=35.0)

    # The removal's reason loses the " (removed)" the write appended: its kind already says it.
    assert [(c["kind"], c["reason"]) for c in _changes(client)] == [
        ("changed", "Shorter"), ("restored", "Back in the plan"), ("removed", "Dropped for the trip"),
        ("created", "First plan"),
    ]


def test_a_change_whose_own_reason_ends_in_removed_reads_changed(client, athlete):
    """The suffix alone is not a removal (``drift.is_removal``): a plain change the caller gave a
    reason ending in " (removed)" reads "changed", its reason verbatim, and plan_history's
    ``removed`` stays False for it."""
    _write(athlete, FIRST, "Easy run", "First plan")
    _write(athlete, SECOND, "Easy run", "Warm-up strides (removed)", minutes=35.0)
    assert [(c["kind"], c["reason"]) for c in _changes(client)] == [
        ("changed", "Warm-up strides (removed)"), ("created", "First plan"),
    ]
    with use_athlete(athlete):
        assert [r.removed for r in session_revisions(get_engine(), SID)] == [False, False]


def _stamp(revision: int, reason: str | None, *, tombstone: bool = False, at=FIRST) -> RevisionStamp:
    return RevisionStamp(session_id=SID, revision=revision, issued=at, tombstone=tombstone, reason=reason)


def test_only_a_removals_own_tail_is_dropped_and_an_empty_one_leaves_no_reason():
    changes = session_changes([
        _stamp(1, "Keep (removed)"),                       # not a removal: verbatim
        _stamp(2, " (removed)", tombstone=True),           # a removal with no reason of its own
        _stamp(3, "Back (revert to r1)"),                  # brought back by a revert: its suffix stays
        _stamp(4, "Twice (removed) (removed)", tombstone=True),  # only the one tail the write added goes
    ], {})
    assert [(c.kind, c.reason) for c in changes] == [
        ("removed", "Twice (removed)"), ("restored", "Back (revert to r1)"), ("removed", ""),
        ("created", "Keep (removed)"),
    ]


def test_a_time_in_the_repeated_dst_hour_reads_the_wall_clock():
    """25 October 2026, Copenhagen leaves summer time at 03:00: 00:30 and 01:30 UTC both read 02:30."""
    autumn = dt.datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    changes = session_changes([_stamp(2, "b", at=autumn), _stamp(3, None, at=autumn + dt.timedelta(hours=1))], {})
    assert [(c.day.isoformat(), c.time, c.reason) for c in changes] == [("2026-10-25", "02:30", ""),
                                                                      ("2026-10-25", "02:30", "b")]


def _set_zone(athlete_id, name: str) -> None:
    with use_athlete(athlete_id), session_scope(get_engine()) as s:
        set_athlete_timezone(s, name)


def test_the_stored_zone_is_read_and_a_new_zone_rebuilds_the_stored_page(client, athlete, cache_on, stored_zone):
    """No test override: the zone is the athlete's stored one. Changing it rebuilds the stored page
    (the zone is in the cache key, and the athletes trigger moves the data version: either alone
    rebuilds it, so the test goes red only when both are gone)."""
    _set_zone(athlete, "America/New_York")
    _write(athlete, FIRST, "Easy run", "First plan")  # 23:30 UTC: 18:30 the day before in New York
    assert [(c["day"], c["time"]) for c in _changes(client)] == [("2026-11-16", "18:30")]
    assert [(c["day"], c["time"]) for c in _changes(client)] == [("2026-11-16", "18:30")]  # the stored page

    _set_zone(athlete, "Asia/Tokyo")
    assert [(c["day"], c["time"]) for c in _changes(client)] == [("2026-11-17", "08:30")]


def test_a_removed_session_still_answers_404(client, athlete):
    _write(athlete, FIRST, "Easy run", "First plan")
    with time_machine.travel(SECOND, tick=False), use_athlete(athlete):
        seed_delete_session(SID, author="mcp", reason="Dropped")
    with time_machine.travel(THIRD, tick=False):
        assert client.get(f"/api/plan/sessions/{SID}").status_code == 404


def test_the_page_states_the_athletes_day_it_was_built_for(client, athlete):
    """The screen judges today, missed and planned by the day the page states, not by the browser's
    clock: at 23:30 UTC it is already the next day in Copenhagen."""
    _write(athlete, FIRST, "Easy run", "First plan")
    with time_machine.travel(FIRST, tick=False):
        page = client.get(f"/api/plan/sessions/{SID}").json()
    assert page["today"] == "2026-11-17"
