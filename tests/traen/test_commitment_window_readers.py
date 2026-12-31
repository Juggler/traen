"""C3, a characterization test of the plan-store redesign: a sport closed on a day hides a
standing commitment's occurrences in each of the four readers that expand them, each read
against the database.

The four readers each call ``commitment_view.occurrences_for`` with the closures of the
athlete's own week, or of a standing fact stored before that week held them
(``traen.plan.items_read.closed_sports``; until plan-store package 5 the season row's
``availability_windows``): the Calendar's plan view
(``plan_view.build_plan_payload``),
the dated audit (``coach.audit_read.build_dated_audit``), the Stats context
(``dashboard.stats_context.build_stats_context``) and the forecast
(``coach.forecast_read.build_forecast``). The pure helper is covered in
``test_commitment_readers.py``; this module holds the wiring of each reader to the stored
closure. Pinned before package 5 with the window on the season row, kept green by package 5 with
the window moved to a standing fact (the season row, still holding a window, closes nothing), and
since for an entry of the athlete's own week too.

One fixed week, 2026-W33 (Monday 10 August 2026), on a pinned clock and zone: a Monday-to-Friday
bike commute, one leg a day, and a window closing the bike on Wednesday and Thursday. Every
reader therefore sees Monday, Tuesday and Friday, never five days and never none. Each reader
has its own anchor date, fixed here per reader.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_macro, seed_week
from traen.coach.commitments import put_commitment
from traen.db.session import get_engine, session_scope
from traen.plan.commitments import StandingCommitment
from traen.timezone import use_athlete_zone

ISO = "2026-W33"
MON = dt.date(2026, 8, 10)
TUE, WED, THU, FRI, SUN = (MON + dt.timedelta(days=n) for n in (1, 2, 3, 4, 6))
#: The commute's expected load per leg (``load_basis: device``).
LEG_LOAD = 17.0
#: The seeds' wall clock: the Sunday before the week, at noon UTC.
CLOCK = dt.datetime(2026, 8, 9, 12, 0, tzinfo=dt.timezone.utc)

#: The dormant season row closing the bike all week: no reader reads it since package 5.
_MACRO = (
    "availability_windows:\n"
    "  - {start_date: 2026-08-10, end_date: 2026-08-16, unavailable_sports: [bike], reason: old row}\n"
)
#: What closes the bike on Wednesday and Thursday: an entry of the athlete's own week, or an older fact's window.
_CLOSURES = {
    "schedule": {
        "kind": "schedule", "status": "standing", "schedule_type": "dates", "title": "Bike in the shop",
        "starts_on": "2026-08-12", "ends_on": "2026-08-13", "sports_closed": ["bike"],
    },
    "fact": {
        "kind": "fact", "status": "standing", "said_on": "2026-08-09", "said_by": "athlete",
        "quote": "The bike is in the shop Wednesday and Thursday.",
        "window": {"starts_on": "2026-08-12", "ends_on": "2026-08-13", "sports_closed": ["bike"]},
    },
}


@pytest.fixture(autouse=True, params=sorted(_CLOSURES))
def _week_commute_and_window(request):
    """The stored week (a Sunday run, so the Stats and forecast horizons reach the week's end),
    the commute, and the window closing the bike on Wednesday and Thursday."""
    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml(ISO, [endurance_session(sport="run", day="sun", minutes=60, workout_type="long",
                                                    sid="s_cwread0001", title="Long run")]))
        seed_macro(_MACRO, reason="the old season row")
        with session_scope(get_engine()) as s:
            seed_item(s, "i_c3window0001", _CLOSURES[request.param])
            put_commitment(s, StandingCommitment.model_validate({
                "id": "c_00000000c3",
                "label": "Bike commute",
                "sport": "bike",
                "active_from": "2026-01-01",
                "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
                "expected": {"duration_minutes": 30.0, "distance_km": 12.0, "estimated_load": LEG_LOAD},
                "load_basis": "device",
                "consumes_availability": False,
                "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
            }), today=CLOCK.date())
        yield


def test_the_calendar_shows_the_commute_only_on_the_days_the_window_leaves_open():
    """C3, the Calendar's plan view: the window hides the closed days' commute. The plan view
    expands from ``max(week start, as_of)``: anchored on the Monday, the whole week. The
    plan-store redesign's package 5 must keep this green."""
    from traen.pages.dashboard import build_calendar_payload

    with session_scope(get_engine()) as s:
        calendar = build_calendar_payload(s, as_of=MON, iso_weeks=[ISO])
    (week,) = calendar.weeks
    assert [c.date for c in week.commitments] == [MON, TUE, FRI]


def test_the_dated_audit_counts_the_commute_only_on_the_open_days():
    """C3, the dated audit: the week's bike ramp row counts the commute on the open days only.
    The plan-store redesign's package 5 must keep this green."""
    from traen.coach.audit_read import build_dated_audit

    with session_scope(get_engine()) as s:
        audit = build_dated_audit(s, start=MON, end=SUN, evidence_date=MON)
    (week,) = [w for w in audit.weeks if w.iso_week == ISO]
    (bike,) = [row for row in week.ramp.sports if row.sport == "bike"]
    assert bike.commitment_occurrence_count == 3
    assert bike.commitment_minutes == pytest.approx(90.0)


def test_the_stats_context_expands_the_commute_only_on_the_open_days():
    """C3, the Stats context: its occurrences skip the closed days. Its window is the current
    week from its Monday to the last drafted Sunday. The plan-store redesign's package 5 must
    keep this green."""
    from traen.pages.dashboard.stats_context import build_stats_context

    with session_scope(get_engine()) as s:
        ctx = build_stats_context(s, [], as_of=MON, plan=None)
    assert sorted(o.day for o in ctx.occurrences) == [MON, TUE, FRI]


def test_the_forecast_projects_the_commute_only_on_the_open_days():
    """C3, the forecast: the commute's projected load leaves out the closed days. Anchored on
    the Monday, which belongs to the executed arm (``d <= anchor_date``): of the open days,
    Tuesday and Friday are projected. The plan-store redesign's package 5 must keep this green."""
    from traen.coach.forecast_read import build_forecast

    with session_scope(get_engine()) as s:
        forecast = build_forecast(s, anchor_date=MON)
    (week,) = [w for w in forecast.weeks if w.iso_week == ISO]
    assert week.commitment_tss == pytest.approx(2 * LEG_LOAD)
