"""``week_review``'s efficiency block carries the easy runs' HR at pace to the week's end, and says what it is in
its definitions, when a side holds an easy run (WORKLOG D235; the rule: ``traen.analytics.hr_at_pace``): none for a
week not begun, and a read that raises costs that line alone. Made-up data only; the clock is pinned."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics import hr_at_pace
from traen.analytics.hr_at_pace import DEFINITION
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType

SUBJECT = "week-review-hr-at-pace@example.invalid"
CLOCK = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.UTC)  # Wednesday of 2026-W50
THRESHOLD = 4.0
LTHR = 160.0  # with a resting HR of 34 the HR standing is 60: k = (160 - 60) / 4 = 25 bpm per m/s
SECONDS = 2500


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _runs(athlete, runs, *, threshold: bool = True, sport: SportType = SportType.RUN) -> None:
    """``runs``: ``(day, ratio of the threshold speed, bpm above 60 + 25 per m/s)``, beside the LTHR and a resting HR
    of 34 on every night from 2026-10-01."""
    with use_athlete(athlete), open_session() as s:
        if threshold:
            add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, THRESHOLD, "m/s", dt.date(2026, 9, 1))
        add_candidate(s, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, LTHR, "bpm", dt.date(2026, 9, 1))
        for back in range((CLOCK.date() - dt.date(2026, 10, 1)).days + 1):
            add_garmin_day(s, CLOCK.date() - dt.timedelta(days=back), resting_hr=34)
        for n, (day, ratio, shift) in enumerate(runs):
            add_activity(s, dt.datetime.combine(day, dt.time(7)), sport=sport, minutes=40, key=f"easy-{n}",
                         raw_data={"activityType": {"typeKey": "running"}, "startLatitude": 55.7},
                         moving_duration_s=SECONDS, distance_km=ratio * THRESHOLD * SECONDS / 1000,
                         avg_hr=round(60 + 25 * ratio * THRESHOLD + shift))
        s.commit()


def _efficiency(iso_week: str) -> dict | None:
    return mcp_call(SUBJECT, "week_review", {"iso_week": iso_week}, clock=CLOCK)["efficiency"]


REFERENCE = [(dt.date(2026, 10, 1), 0.72, 0), (dt.date(2026, 10, 15), 0.8, 0), (dt.date(2026, 11, 1), 0.85, 0),
             (dt.date(2026, 11, 10), 0.87, 0)]


def test_a_past_week_reads_to_its_sunday_and_says_what_the_line_is(athlete):
    """2026-W49 ends on 2026-12-06: its 21 days start on 2026-11-16, and a run after the Sunday is not in them."""
    _runs(athlete, [*REFERENCE, (dt.date(2026, 11, 20), 0.75, 3), (dt.date(2026, 12, 1), 0.8, 3),
                    (dt.date(2026, 12, 5), 0.85, 3), (dt.date(2026, 12, 8), 0.8, 30)])
    efficiency = _efficiency("2026-W49")
    assert efficiency["hr_at_pace"].startswith("easy runs HR at pace +3 bpm, 21d (3) vs 56d before (4); ")
    assert efficiency["definitions"]["hr_at_pace"] == DEFINITION
    assert "efficiency_factor" in efficiency["definitions"]


def test_the_running_week_reads_to_today(athlete):
    _runs(athlete, [*REFERENCE, (dt.date(2026, 11, 20), 0.75, 3), (dt.date(2026, 12, 1), 0.8, 3),
                    (dt.date(2026, 12, 8), 0.8, 30)])
    assert _efficiency("2026-W50")["hr_at_pace"].startswith("easy runs HR at pace +3 bpm, 21d (3) vs 56d before (4)")


def test_no_easy_run_on_either_side_adds_nothing(athlete):
    _runs(athlete, [(day, 0.8, 0) for day, _, _ in REFERENCE], sport=SportType.BIKE)
    efficiency = _efficiency("2026-W49") or {}
    assert "hr_at_pace" not in efficiency
    assert "hr_at_pace" not in efficiency.get("definitions", {})


def test_no_threshold_speed_adds_nothing(athlete):
    _runs(athlete, REFERENCE, threshold=False)
    efficiency = _efficiency("2026-W49") or {}
    assert "hr_at_pace" not in efficiency


def test_a_week_not_begun_has_none(athlete):
    """2026-W51 starts on 2026-12-14, after today: read to today, the line would be the weeks before it (the code
    review's nit 3, 2026-12-10)."""
    _runs(athlete, [*REFERENCE, (dt.date(2026, 11, 20), 0.75, 3), (dt.date(2026, 12, 1), 0.8, 3),
                    (dt.date(2026, 12, 8), 0.8, 3)])
    assert _efficiency("2026-W50")["hr_at_pace"].startswith("easy runs HR at pace +3 bpm")
    assert "hr_at_pace" not in (_efficiency("2026-W51") or {})


def _broken(session, as_of, ill):
    raise ValueError("a stored title the log must not hold")


def _database_error(session, as_of, ill):
    session.execute(text("SELECT 1 / 0"))


@pytest.mark.parametrize(("read", "error_type"), [(_broken, "ValueError"), (_database_error, "DataError")],
                         ids=["error", "database-error"])
def test_a_read_that_raises_costs_that_line_alone(athlete, monkeypatch, read, error_type):
    """Its read reaches the pipeline, illness, the wellness band and 77 days of runs: one that raises, a database
    error too (read in a savepoint), says so on its own line, logged by type alone, and the review stands with its
    flags and totals (the code review's finding 1, 2026-12-10)."""
    _runs(athlete, [*REFERENCE, (dt.date(2026, 11, 20), 0.75, 3), (dt.date(2026, 12, 1), 0.8, 3),
                    (dt.date(2026, 12, 5), 0.85, 3)])
    monkeypatch.setattr(hr_at_pace, "_resting_hr_median", read)
    with capture_logs() as logs:
        review = mcp_call(SUBJECT, "week_review", {"iso_week": "2026-W49"}, clock=CLOCK)
    assert review["efficiency"]["hr_at_pace"] == hr_at_pace.UNREADABLE == "easy runs HR at pace could not be read"
    assert "hr_at_pace" not in review["efficiency"].get("definitions", {})
    assert review["execution_flags"] and review["totals"]["by_sport"]
    (event,) = [e for e in logs if e["event"] == "week_review hr at pace read failed"]
    assert event["error_type"] == error_type and "stored title" not in str(event)
