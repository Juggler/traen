"""The athlete's own week as the plan store keeps it (``schemas.plan_items.ScheduleFormat``): what each type of entry
states, and what the write, the frozen guard and the reads make of it. Made-up content only."""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError
from sqlalchemy import update

from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL, WEEK_TIME
from tests.traen.plan_items.item_writes import create, new, put, refused
from tests.traen.plan_items.seed import seed_item
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.plan import items_read
from traen.schemas import plan_items as pi

DATES = MINIMAL["schedule"]
LOOSE = {**{k: v for k, v in DATES.items() if not k.endswith("_on")},
         "title": "Moving house", "when": "some time in May"}


def _faulty(content: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        pi.parse_item(content)
    return str(caught.value)


# ── the format ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("content", [WEEK_TIME, FIXED_SESSION, DATES, LOOSE, {**DATES, "ends_on": None}],
                         ids=["time", "fixed", "dates", "no-day-set", "runs-on"])
def test_an_entry_reads_back_as_it_was_written(content):
    item = pi.parse_item({**content, "note": "Made-up words."})
    assert pi.parse_item(pi.canonical(item)) == item
    assert pi.text_faults(item) == []


@pytest.mark.parametrize("content, wrong", [
    (WEEK_TIME, {"title": "My week"}), (WEEK_TIME, {"minutes": 60}), (WEEK_TIME, {"sports_closed": ["swim"]}),
    (FIXED_SESSION, {"day_minutes": {"mon": 60}}), (FIXED_SESSION, {"starts_on": "2027-02-06"}),
    (DATES, {"weekday": "mon"}), (DATES, {"coached": True}), (DATES, {"sport": "swim"}),
])
def test_an_entry_states_nothing_of_another_type(content, wrong):
    assert f"not {next(iter(wrong))}" in _faulty({**content, **wrong})


@pytest.mark.parametrize("content, name", [
    (WEEK_TIME, "day_minutes"), (FIXED_SESSION, "title"), (FIXED_SESSION, "weekday"), (FIXED_SESSION, "sport"),
    (FIXED_SESSION, "minutes"), (DATES, "title"),
])
def test_an_entry_states_what_its_type_is_about(content, name):
    assert f"states its {name}" in _faulty({k: v for k, v in content.items() if k != name})


def test_a_days_time_is_whole_minutes_of_that_day_and_nothing_is_a_time():
    """0 is a day with no time; a day left out is not stated, and a week that states no day says nothing."""
    assert pi.parse_item({**WEEK_TIME, "day_minutes": {"fri": 0, "sat": 1_440}}).day_minutes == {"fri": 0, "sat": 1_440}
    for wrong in ({}, {"fri": -1}, {"fri": 1_441}, {"fri": 60.0}, {"fri": "60"}, {"fri": True}, {"fri": None},
                  {"friday": 60}):
        _faulty({**WEEK_TIME, "day_minutes": wrong})
    assert pi.parse_item({**DATES, "minutes": 0}).minutes == 0


def test_a_stretch_of_days_may_hold_what_the_weekdays_usually_do_and_a_session_lasts_its_own_minutes():
    assert pi.parse_item({**DATES, "minutes": pi.USUAL_TIME}).minutes == "usual"
    _faulty({**DATES, "minutes": "as usual"})
    for wrong in (0, pi.USUAL_TIME):
        assert "states how many minutes" in _faulty({**FIXED_SESSION, "minutes": wrong})


def test_a_stretch_of_days_has_its_first_day_or_the_words_for_it():
    assert "either starts_on or" in _faulty({k: v for k, v in DATES.items() if not k.endswith("_on")})
    assert "either starts_on or" in _faulty({**DATES, "when": "early in February"})
    assert "needs a starts_on" in _faulty({**DATES, "ends_on": "2027-02-05"})
    assert "needs a starts_on" in _faulty({**LOOSE, "ends_on": "2027-02-05"})
    assert pi.parse_item({**DATES, "ends_on": DATES["starts_on"]}).ends_on == pi.parse_item(DATES).starts_on


# ── the write ────────────────────────────────────────────────────────────────


def test_one_time_per_day_stands_and_the_refusal_names_it(engine):
    """Two would leave a day with two answers; an ended one frees the place."""
    held, token = create(engine, WEEK_TIME)
    other = {**WEEK_TIME, "day_minutes": {"mon": 30}}
    assert held in refused(engine, new(other), code="STALE_ITEM", tool="plan_items")
    refused(engine, ({**WEEK_TIME, "id": held, "status": "ended"}, token), new(other), new({**other, "note": "Too."}),
            code="FORMAT")
    result = put(engine, ({**WEEK_TIME, "id": held, "status": "ended"}, token), new(other))
    assert [item.status for item in result.items] == ["updated", "created"]


def test_two_sessions_of_one_club_stand_beside_each_other(engine):
    """A club that meets twice a week is two entries, and their equal names are no repeated text."""
    result = put(engine, new(FIXED_SESSION), new({**FIXED_SESSION, "weekday": "thu"}))
    assert [item.status for item in result.items] == ["created", "created"]
    assert result.warnings == []


OVER = {**DATES, "title": "Autumn break", "starts_on": "2026-11-14", "ends_on": "2026-11-22"}


def test_a_stretch_of_days_that_is_over_is_history(engine):
    """Its days say what was, so it is recorded as history and then changes in nothing."""
    assert "ended on 2026-11-22" in refused(engine, new(OVER), code="FROZEN_PAST")
    past = put(engine, new({**OVER, "after_the_fact": True})).items[0]
    for change in ({"note": "It rained."}, {"ends_on": "2026-12-01"}, {"status": "withdrawn"}):
        refused(engine, ({**OVER, "after_the_fact": True, **change, "id": past.id}, past.base_revision),
                code="FROZEN_PAST")
    refused(engine, new({**DATES, "after_the_fact": True}), code="FORMAT")  # still ahead: no history


def test_a_stretch_that_has_begun_ends_when_it_ends(engine):
    """Today is 25 November: a break under way is lengthened, and one that ended early takes its real last day."""
    now = {**OVER, "ends_on": "2026-11-29"}
    entry, token = create(engine, now)
    longer = put(engine, ({**now, "ends_on": "2026-12-06", "id": entry}, token)).items[0]
    assert longer.status == "updated"
    early = put(engine, ({**now, "ends_on": "2026-11-23", "id": entry}, longer.base_revision)).items[0]
    assert early.status == "updated"


# ── the reads ────────────────────────────────────────────────────────────────


def test_what_stands_is_read_in_the_athletes_order_and_nothing_else(engine):
    put(engine, new(DATES), new(FIXED_SESSION), new(WEEK_TIME), new({**LOOSE, "status": "withdrawn"}),
        new({**FIXED_SESSION, "title": "Old club", "status": "ended"}))
    with session_scope(engine) as s:
        week = items_read.own_week(s, dt.date(2027, 2, 1), dt.date(2027, 2, 28))
        assert [(e.schedule_type, e.title) for e in week.entries] == [
            ("time", None), ("fixed", "Rowing club"), ("dates", "Cabin week")]


@pytest.mark.parametrize("status, added, closed", [
    ("ended", dt.datetime(2026, 11, 20, 9), [22, 23, 24]), ("withdrawn", dt.datetime(2026, 11, 20, 9), []),
    ("ended", dt.datetime(2026, 11, 25, 8), []),
])
def test_a_stretch_ended_while_it_was_under_way_still_held_until_then(engine, status, added, closed):
    """Today is 25 November: home early, the days away stay explained, and today is open. One taken back never was, nor
    one added this morning and removed again."""
    away = {**DATES, "title": "Away", "starts_on": "2026-11-22", "ends_on": "2026-11-29", "minutes": 0,
            "sports_closed": ["bike"]}
    entry, token = create(engine, away)
    put(engine, ({**away, "status": status, "id": entry}, token))
    with session_scope(engine) as s:  # a row's time is the database's clock, which the test does not move
        s.execute(update(PlanItem).values(created_at=added, updated_at=dt.datetime(2026, 11, 25, 9)))
    with session_scope(engine) as s:
        first, last = dt.date(2026, 11, 1), dt.date(2026, 11, 30)
        assert [day.day for day in items_read.closed_sports(s, first, last)] == closed
        assert sorted(day.day for day in items_read.days_without_time(s, first, last)) == closed
        assert items_read.own_week(s, first, last).entries == []


def test_a_sport_is_closed_by_the_athletes_dates_and_by_an_older_facts_window_alike(engine):
    """A fact's window held the closures before the schedule did: one stored then still closes its days."""
    put(engine, new({**DATES, "sports_closed": ["swim"]}), new({**DATES, "title": "Moving", "sports_closed": ["bike"],
                                                                "status": "ended"}))
    with session_scope(engine) as s:
        seed_item(s, "i_oldwindow001", {**MINIMAL["fact"], "window": {
            "starts_on": "2027-02-13", "ends_on": None, "sports_closed": ["run", "swim"]}})
    with session_scope(engine) as s:
        assert items_read.closed_sports(s, dt.date(2027, 2, 12), dt.date(2027, 2, 15)) == {
            dt.date(2027, 2, 12): ["swim"], dt.date(2027, 2, 13): ["run", "swim"],
            dt.date(2027, 2, 14): ["run", "swim"], dt.date(2027, 2, 15): ["run", "swim"]}
