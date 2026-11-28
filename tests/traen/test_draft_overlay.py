"""The draft overlay (``traen.coach.draft``): ``put_sessions``' payload without its tokens,
laid over the stored sessions as that write would leave them, writing nothing.

``plan_audit`` and ``training_forecast`` read the plan through it, so the placement rules
are the write's own: a session that keeps its date keeps its stored ``(iso_week, day)``
byte for byte, a new date is a move to that date's week and weekday, a session new to a
week lands after the stored ones, and nothing is left out unless the draft names it.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.analytics.prescription.builders import seg, session_dict
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week, store_legacy_day
from traen.analytics.executed_sessions import executed_session_ids
from traen.analytics.zones_view import resolver_inputs
from traen.coach.draft import DraftRefused, overlay
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.schemas.plan_sessions import PlanDraft

SUBJECT = "github|draft-overlay"
#: Wednesday 2026-10-14 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)
WEEK = "2026-W43"  # Monday 2026-10-19
EASY, RIDE, LEGACY = "s_overlay001", "s_overlay002", "s_overlay003"
MON, SUN = dt.date(2026, 10, 19), dt.date(2026, 10, 25)


@pytest.fixture(autouse=True)
def athlete():
    aid = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=EASY, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance", sid=RIDE,
                              title="Endurance ride"),
            # An older row whose stored day is an ISO date (the schema has always allowed it).
            endurance_session(sport="run", day="'2026-10-23'", minutes=30, workout_type="easy", sid=LEGACY,
                              title="Shakeout"),
        ]))
        store_legacy_day(LEGACY)
    return aid


def _item(sid: str | None, day: str, *, minutes: float = 40, title: str = "Run", authored: float | None = None) -> str:
    session = session_dict("run", "easy", seg(min_=minutes, pct=70), sid=sid or "s_x", day=day, title=title,
                           minutes=authored)
    if sid is None:
        del session["id"]
    return json.dumps(session)


def _overlay(athlete, draft: PlanDraft | None, *, first=MON, last=SUN, anchors=None):
    with use_athlete(athlete), open_session() as s:
        return overlay(s, draft, first=first, last=last, anchors=anchors,
                       read_executed=lambda candidates: executed_session_ids(s, candidates))


def _stored_rows(athlete) -> dict:
    with use_athlete(athlete), open_session() as s:
        return {r.id: (r.iso_week, r.day, r.ordinal, r.revision) for r in s.execute(select(PlanSession)).scalars()}


def test_with_no_draft_it_is_the_stored_sessions_in_date_order(athlete):
    plan = _overlay(athlete, None)
    assert [(o.session.id, o.date.isoformat(), o.drafted) for o in plan.sessions] == [
        (EASY, "2026-10-20", False), (RIDE, "2026-10-22", False), (LEGACY, "2026-10-23", False),
    ]
    assert plan.drafted == [] and plan.removed == {} and plan.touched_dates() == []
    assert [s.id for s in plan.week(WEEK).sessions] == [EASY, RIDE, LEGACY]


def test_a_session_that_keeps_its_date_keeps_its_stored_day_and_place(athlete):
    plan = _overlay(athlete, PlanDraft(items=[_item(LEGACY, "2026-10-23", title="Shakeout")]))
    (placed,) = plan.drafted
    # The stored ISO-date `day` stays one: it is part of the activity-link id.
    assert (placed.iso_week, placed.session.day, placed.ordinal) == (WEEK, "2026-10-23", 2)
    assert [s.id for s in plan.week(WEEK).sessions] == [EASY, RIDE, LEGACY]
    assert plan.touched_dates() == [dt.date(2026, 10, 23)]


def test_a_new_date_is_a_move_to_that_dates_week_and_weekday(athlete):
    plan = _overlay(athlete, PlanDraft(items=[_item(EASY, "2026-10-27")]), last=dt.date(2026, 11, 1))
    (placed,) = plan.drafted
    assert (placed.iso_week, placed.session.day, placed.date) == ("2026-W44", "tue", dt.date(2026, 10, 27))
    assert placed.ordinal >= 10_000  # after every session stored in its new week
    assert plan.moved_from == {EASY: dt.date(2026, 10, 20)}
    assert [s.id for s in plan.week(WEEK).sessions] == [RIDE, LEGACY]
    assert [s.id for s in plan.week("2026-W44").sessions] == [EASY]
    assert plan.touched_dates() == [dt.date(2026, 10, 20), dt.date(2026, 10, 27)]


def test_a_new_session_lands_after_the_stored_ones_and_a_removal_leaves_one_out(athlete):
    plan = _overlay(athlete, PlanDraft(items=[_item(None, "2026-10-20", title="Strides")], remove=[RIDE]))
    (placed,) = plan.drafted
    assert (placed.session.id, placed.item, placed.drafted, placed.session.day) == (None, 0, True, "tue")
    assert [s.title for s in plan.week(WEEK).sessions] == ["Easy run", "Shakeout", "Strides"]
    assert plan.removed == {RIDE: dt.date(2026, 10, 22)}


def test_a_drafted_session_outside_the_span_is_placed_but_not_in_it(athlete):
    plan = _overlay(athlete, PlanDraft(items=[_item(None, "2026-11-03")]))
    assert [o.date for o in plan.drafted] == [dt.date(2026, 11, 3)]
    assert all(o.date <= SUN for o in plan.sessions)
    # Open-ended (the forecast): everything after `first`.
    assert [o.date for o in _overlay(athlete, PlanDraft(items=[_item(None, "2026-11-03")]), last=None).sessions][-1] \
        == dt.date(2026, 11, 3)


def test_a_drafted_session_has_its_minutes_derived_as_the_write_derives_them(athlete):
    with use_athlete(athlete), open_session() as s:
        anchors = resolver_inputs(s)
    plan = _overlay(athlete, PlanDraft(items=[_item(None, "2026-10-24", minutes=30, authored=99)]), anchors=anchors)
    assert plan.drafted[0].session.prescription.general_info.estimated_duration_minutes == 30.0


def test_nothing_is_written(athlete):
    before = _stored_rows(athlete)
    _overlay(athlete, PlanDraft(items=[_item(EASY, "2026-10-27"), _item(None, "2026-10-21")], remove=[RIDE]),
             last=None)
    assert _stored_rows(athlete) == before


@pytest.mark.parametrize(
    ("draft", "message"),
    [
        (PlanDraft(remove=["s_nosuchxxxx"]), "not on record"),
        (PlanDraft(remove=["ride"]), "not a session id"),
        (PlanDraft(items=[_item(EASY, "2026-10-21")], remove=[EASY]), "more than once"),
        (PlanDraft(items=[json.dumps({**json.loads(_item(None, "2026-10-21")), "day": "wed"})]),
         "weekday names no day"),
        (PlanDraft(items=["day: [unclosed"]), "draft items[0]"),
    ],
)
def test_a_draft_that_cannot_be_laid_over_the_plan_is_refused(athlete, draft, message):
    with pytest.raises(DraftRefused) as refused:
        _overlay(athlete, draft)
    assert message in str(refused.value)


