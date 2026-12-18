"""Which activity completes each planned session: one rule (``traen.plan.completion``, WORKLOG D263), and every
reader that answers it agrees.

An outside review found the week summary and the check-in schedule deciding it apart: the schedule took the
earliest linked activity and never inferred one, so a session claimed by two runs, or done by a run the plan
was written after, read one way on the week and another on the check-in. One synthetic week holds each case,
and the week summary, the check-in schedule (``schedule`` and ``asked_today``), the executed reads (the
views' and the past/done guard's), the sync-health "planned, not recorded" finding and the rule's own
windowed read must name the same activity for each session. Every value is invented.

The athlete's calendar is Copenhagen; the clock is frozen at noon UTC on Saturday 12 September 2026, in ISO
week 37 (Monday 7 to Sunday 13 September).
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics.executed_sessions import executed_days, executed_session_ids_in
from traen.analytics.sync_health import check_sync_health
from traen.analytics.week import get_week_summary
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.interactions import schedule, store
from traen.timezone import athlete_day, use_athlete_zone

WEEK = "2026-W37"
MONDAY = dt.date(2026, 9, 7)
TODAY = dt.date(2026, 9, 12)  # Saturday
NOON = dt.datetime(2026, 9, 12, 12, 0, tzinfo=dt.UTC)


def _day(offset: int) -> dt.date:
    return MONDAY + dt.timedelta(days=offset)


#: Each planned session: (id, day, sport, planned minutes), and the activity key that completes it, if any.
SESSIONS = {
    # Claimed by two linked runs, Monday's (a day early) and Tuesday's: the planned day wins.
    "s_runtue0001": (_day(1), "run", 50.0, "g-tue"),
    # No link names it (the plan was written after the run synced): inferred from the same-day run.
    "s_runwed0001": (_day(2), "run", 60.0, "g-wed"),
    # A same-day ride of commute shape is a commitment's leg, never the planned ride.
    "s_bikthu0001": (_day(3), "bike", 90.0, None),
    # Today's run, claimed by Friday's run and today's: today's, so the check-in is asked today.
    "s_runsat0001": (_day(5), "run", 45.0, "g-sat"),
}

#: Each activity: (key, day, sport, minutes, the session its stored link names).
ACTIVITIES = [
    ("g-mon", _day(0), SportType.RUN, 50, "s_runtue0001"),
    ("g-tue", _day(1), SportType.RUN, 48, "s_runtue0001"),
    ("g-wed", _day(2), SportType.RUN, 58, None),
    ("g-thu", _day(3), SportType.BIKE, 31, None),
    ("g-fri", _day(4), SportType.RUN, 45, "s_runsat0001"),
    ("g-sat", _day(5), SportType.RUN, 44, "s_runsat0001"),
]


@pytest.fixture(autouse=True)
def _frozen():
    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(NOON, tick=False):
        yield


def _prescription(sport: str, minutes: float) -> dict:
    """A minimal prescription the plan's schema accepts, so the week summary loads the week."""
    activity, of = ("run", "threshold_pace") if sport == "run" else ("ride", "ftp")
    return {
        "description": "Steady aerobic work.",
        "general_info": {"title": "Steady", "purpose": "aerobic base", "difficulty": 3,
                         "workout_type": "easy" if sport == "run" else "endurance",
                         "estimated_duration_minutes": minutes},
        "session_structure": [{"type": "segment", "name": "Steady", "intent": "work", "activity": activity,
                               "prescription": {"mode": "time", "time_minutes": minutes},
                               "targets": {"intensity": {"percent": 70.0, "of": of}}}],
    }


@pytest.fixture
def aid():
    """The athlete, their week, the activities and a bike commute; two check-ins, on run and on bike days."""
    athlete = provision_user("completion@example.com")
    with use_athlete(athlete), open_session() as s:
        from traen.coach.commitments import put_commitment
        from traen.plan.commitments import StandingCommitment

        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 30.0, "estimated_load": 18.0}, "load_basis": "device",
            "consumes_availability": False, "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
        }))
        s.add(PlanWeek(iso_week=WEEK, revision=1))
        s.flush()
        for ordinal, (sid, (day, sport, minutes, _key)) in enumerate(SESSIONS.items()):
            s.add(PlanSession(id=sid, iso_week=WEEK, ordinal=ordinal, day=day.isoformat(), sport=sport,
                              title=f"{sport} steady", purpose="aerobic base", export_to_garmin=False,
                              export_zwo=False, revision=1, prescription=_prescription(sport, minutes)))
        s.flush()
        for key, day, sport, minutes, link in ACTIVITIES:
            add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), sport=sport, minutes=minutes,
                         key=key, planned_session_id=link)
        for sport in ("run", "bike"):
            store.create_question(s, f"Legs after the {sport}, 0-10?", "scale_0_10", MONDAY.isoformat(),
                                  _day(13).isoformat(), "sessions", on_session=(sport, None))
    return athlete


def _keys(s) -> dict[str, str]:
    """``{ActivityResult id -> the activity's key}``."""
    from sqlalchemy import select

    from traen.db.models import ActivityResult, RawActivity

    rows = s.execute(select(ActivityResult.id, RawActivity.provider_activity_id)
                     .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)).all()
    return {str(activity_id): key for activity_id, key in rows}


def _check_ins(s) -> dict[str, object]:
    """The two check-ins, by the sport they are asked on."""
    from sqlalchemy import select

    from traen.db.interactions_models import Question

    return {q.on_sport: q for q in s.execute(select(Question)).scalars()}


def test_every_reader_names_the_same_activity_for_each_session(aid):
    expected = {sid: key for sid, (_day_, _sport, _minutes, key) in SESSIONS.items()}
    day_of_key = {key: day for key, day, *_rest in ACTIVITIES}
    with use_athlete(aid), open_session() as s:
        keys = _keys(s)

        # The week summary: the rule's first reader, unchanged by it.
        planned = get_week_summary(s, WEEK).planned
        week = {p.id: keys.get(p.matched_activity_id) for p in planned.sessions}
        assert week == expected
        assert {p.id for p in planned.sessions if p.match_inferred} == {"s_runwed0001"}

        # The check-in schedule: each past session day's state, and the day it was done on when not its own.
        check_ins = _check_ins(s)
        past = {d.day: d for sport in ("run", "bike")
                for d in schedule.schedule(s, check_ins[sport], None, today=TODAY).past}
        for sid, (day, _sport, _minutes, key) in SESSIONS.items():
            if day >= TODAY:
                continue
            done_on = day_of_key[key] if key is not None else None
            assert (past[day].state != "not_done") is (key is not None), sid
            assert past[day].done_on == (done_on if done_on != day else None), sid
        # Today's session is done today by the claim the week gives it, so Today asks the run check-in.
        assert schedule.asked_today(s, check_ins["run"], today=TODAY)
        assert not schedule.asked_today(s, check_ins["bike"], today=TODAY)
        assert {q.on_sport for q, _answer in store.due_check_ins(s, TODAY)} == {"run"}

        # The views' executed read, and the activity day it names; and the past/done guard's, which loads each
        # week strictly in the caller's session and names the same sessions.
        dates = {sid: day for sid, (day, *_rest) in SESSIONS.items()}
        assert executed_days(s, dates) == {sid: day_of_key[key] for sid, key in expected.items() if key is not None}
        assert executed_session_ids_in(s, dates) == set(executed_days(s, dates))

        # Sync health lists the planned sessions past the upload lag that nothing completed: the ride alone.
        [finding] = [f for f in check_sync_health(s, as_of=TODAY).findings if f.code == "PLANNED_NOT_RECORDED"]
        assert finding.dates == [_day(3)]

        # The rule's own windowed read, which the schedule calls.
        from traen.plan.completion import completions_between

        done = completions_between(s, MONDAY, _day(6))
        assert {sid: keys[str(c.activity.id)] for sid, c in done.items()} == {
            sid: key for sid, key in expected.items() if key is not None
        }
        assert {sid for sid, c in done.items() if c.inferred} == {"s_runwed0001"}
        assert all(athlete_day(c.activity.started_at) == day_of_key[keys[str(c.activity.id)]] for c in done.values())
