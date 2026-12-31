"""The athlete's own week as each reader of a planned day shows it, read against the database: the dated audit
(``plan_audit``), the training dose (the brief and a session write's answer) and the Calendar's two views. What a day
runs into is ``traen.plan.my_week``'s, tested there; this module holds the wiring, and what none of them ever says: a
week's time in all, or how much of a day's is left (E-S343).

One fixed week, 2026-W33 (Monday 10 August 2026), read on its Tuesday. Invented content only."""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
import time_machine
from sqlalchemy import text

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.coach import dose
from traen.coach.audit_read import build_dated_audit
from traen.db.session import get_engine, session_scope
from traen.pages.dashboard import build_calendar_payload
from traen.pages.dashboard.plan_view import build_plan_payload
from traen.plan.items_read import STORE_NOT_READ
from traen.schemas.own_week import DayOutside, FixedNotPlanned
from traen.timezone import use_athlete_zone

ISO = "2026-W33"
MON = dt.date(2026, 8, 10)
TUE, WED, THU, FRI = (MON + dt.timedelta(days=n) for n in range(1, 5))
SUN = MON + dt.timedelta(days=6)
#: Each day's time, 61 to 67 minutes, and what they come to: a number nothing else here makes.
TIMES = {"mon": 61, "tue": 62, "wed": 63, "thu": 64, "fri": 65, "sat": 66, "sun": 67}
IN_ALL = sum(TIMES.values())

_STANDING = {"kind": "schedule", "status": "standing"}
ENTRIES = {
    "i_weektime0001": {**_STANDING, "schedule_type": "time", "day_minutes": TIMES},
    "i_rowingclub01": {**_STANDING, "schedule_type": "fixed", "title": "Rowing club", "weekday": "wed",
                       "sport": "other", "minutes": 75},
    "i_poolworks001": {**_STANDING, "schedule_type": "dates", "title": "Pool works", "starts_on": "2026-08-13",
                       "ends_on": "2026-08-14", "sports_closed": ["swim"]},
}
#: Monday is past, Tuesday within its time, Wednesday over it with the club night, Thursday's swim in a closed pool.
OUTSIDE = [
    DayOutside(date=WED, counted_min=120, time_min=63, not_planned=[FixedNotPlanned(title="Rowing club", minutes=75)]),
    DayOutside(date=THU, closed=["swim"]),
]


@pytest.fixture(autouse=True)
def _the_week_as_planned():
    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(dt.datetime(2026, 8, 11, 10, tzinfo=dt.UTC),
                                                                    tick=False):
        seed_week(week_yaml(ISO, [
            endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, sid=f"s_own{day}0001")
            for day, sport, minutes, kind in (
                ("mon", "run", 90, "easy"), ("tue", "run", 50, "easy"), ("wed", "run", 45, "easy"),
                ("thu", "swim", 45, "aerobic_endurance"))]))
        yield


@pytest.fixture
def own_week():
    with session_scope(get_engine()) as s:
        for item_id, content in ENTRIES.items():
            seed_item(s, item_id, content)


def _audit(s):
    return build_dated_audit(s, start=MON, end=SUN, evidence_date=TUE)


def test_every_reader_says_the_same_of_the_same_days(own_week):
    with session_scope(get_engine()) as s:
        (audited,) = _audit(s).weeks
        (summary,) = build_calendar_payload(s, as_of=TUE, iso_weeks=[ISO]).weeks
        (shown,) = build_plan_payload(s, as_of=TUE, requested_weeks=[ISO]).weeks
    assert audited.outside_own_week == summary.outside_own_week == shown.outside_own_week == OUTSIDE
    lines = dose.render_week(audited, item=None, today=TUE).days
    assert [line.split()[0] for line in lines if " · counts " in line or " closed to the athlete" in line] == [
        "Wed", "Thu"]


def test_no_reader_adds_the_days_time_up_or_says_what_is_left_of_it(own_week):
    """A limit is not a target: only the days outside it are named, with their own two numbers."""
    with session_scope(get_engine()) as s:
        audit = _audit(s)
        texts = [audit.model_dump_json(), build_calendar_payload(s, as_of=TUE, iso_weeks=[ISO]).model_dump_json(),
                 build_plan_payload(s, as_of=TUE, requested_weeks=[ISO]).model_dump_json(),
                 "\n".join(dose.render_week(audit.weeks[0], item=None, today=TUE).days)]
    for said in texts:
        numbers = set(re.findall(r"\d+(?:\.\d+)?", said))
        assert not numbers & {str(IN_ALL), f"{IN_ALL}.0"}
        assert not numbers & {"62", "62.0"}, "Tuesday is within its time, so nothing says it"


def test_an_athlete_who_has_said_nothing_of_their_week_reads_nothing_of_it():
    with session_scope(get_engine()) as s:
        audit = _audit(s)
        (summary,) = build_calendar_payload(s, as_of=TUE, iso_weeks=[ISO]).weeks
    assert (audit.weeks[0].outside_own_week, audit.notes, summary.outside_own_week) == (None, [], [])


def test_a_role_that_cannot_read_the_plan_store_is_told_so_and_the_audit_stands(own_week, monkeypatch):
    """A refused read would take the whole audit down with it (``items_read.items_readable``)."""
    monkeypatch.setattr("traen.coach.audit_read.items_readable", lambda session: False)
    with session_scope(get_engine()) as s:
        s.execute(text("SET LOCAL lock_timeout = '1s'"))
        audit = _audit(s)
    assert audit.weeks[0].outside_own_week is None
    assert audit.notes == [f"outside_own_week {STORE_NOT_READ}"]
    assert json.loads(audit.model_dump_json(exclude_none=True))["weeks"][0].get("outside_own_week") is None
