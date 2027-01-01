"""The Profile's My week (``traen.pages.dashboard.schedule``): which entries, in what order, what each says and who
changed it last, and which can be brought back. Made-up entries only."""

from __future__ import annotations

import datetime as dt

import time_machine
from sqlalchemy import event, update
from sqlalchemy.engine import Engine

from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL, WEEK_TIME
from tests.traen.plan_items.item_writes import CLOCK, create, item_row, put
from tests.traen.plan_items.seed import seed_item, seed_stored
from traen.coach.items.entry_edit import change_entry
from traen.coach.items.schedule_edit import SCHEDULE
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.interactions.input_log import APP
from traen.pages.dashboard.cited import ID_TOKEN
from traen.pages.dashboard.schedule import build_my_week
from traen.schemas.entry_edits import EntryChange
from traen.schemas.schedule_edits import ScheduleEntry

TODAY = dt.date(2026, 11, 25)
TRIP = MINIMAL["schedule"]
LOOSE = {**{k: v for k, v in TRIP.items() if not k.endswith("_on")},
         "title": "Moving house", "when": "some time in May"}


def _week(engine, *, as_of: dt.date = TODAY):
    with session_scope(engine) as s:
        return build_my_week(s, as_of=as_of)


def _athlete(engine, entry_id: str, **change) -> None:
    with time_machine.travel(CLOCK, tick=False):
        change_entry(engine, SCHEDULE, entry_id, EntryChange[ScheduleEntry](
            revision=item_row(engine, entry_id).revision, **change), author=APP)


def _dated(engine, entry_id: str, *days: dt.date) -> None:
    """The entry's revisions as written on ``days``, the first's first: a revision's time is the database's clock."""
    with session_scope(engine) as s:
        for revision, day in enumerate(days, start=1):
            s.execute(update(PlanItemRevision)
                      .where(PlanItemRevision.item_id == entry_id, PlanItemRevision.revision == revision)
                      .values(ts=dt.datetime.combine(day, dt.time(12), tzinfo=dt.UTC)))


def test_the_week_in_the_athletes_order_with_nothing_that_is_over(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_schedloose01", LOOSE)
        seed_item(s, "i_schedtrip001", {**TRIP, "sports_closed": ["swim"], "minutes": 30, "note": "No bike there."})
        seed_item(s, "i_schednow0001", {**TRIP, "title": "Moving", "starts_on": "2026-11-20", "ends_on": "2026-11-25"})
        seed_item(s, "i_schedover001", {**TRIP, "title": "Over", "starts_on": "2026-11-20", "ends_on": "2026-11-24"})
        seed_item(s, "i_schedfri0001", {**FIXED_SESSION, "weekday": "fri"})
        seed_item(s, "i_schedmon0001", {**FIXED_SESSION, "weekday": "mon", "coached": False})
        seed_item(s, "i_schederror01", {**FIXED_SESSION, "status": "withdrawn"})
        seed_item(s, "i_schedtime001", WEEK_TIME)
    week = _week(engine)
    assert (week.time.id, week.time.day_minutes) == ("i_schedtime001", WEEK_TIME["day_minutes"])
    assert [(e.id, e.weekday, e.minutes, e.coached) for e in week.fixed] == [
        ("i_schedmon0001", "mon", 75, False), ("i_schedfri0001", "fri", 75, True)]
    assert [(e.id, e.starts_on, e.when) for e in week.dates] == [
        ("i_schednow0001", dt.date(2026, 11, 20), None), ("i_schedtrip001", dt.date(2027, 2, 6), None),
        ("i_schedloose01", None, "some time in May")]
    trip = week.dates[1]
    assert (trip.title, trip.ends_on, trip.sports_closed, trip.minutes, trip.note) == (
        "Cabin week", dt.date(2027, 2, 14), ["swim"], 30, "No bike there.")
    assert (week.removed, week.unreadable) == ([], 0)


def test_an_athlete_who_has_said_nothing_has_an_empty_week(engine):
    week = _week(engine)
    assert (week.time, week.fixed, week.dates, week.removed, week.unreadable) == (None, [], [], [], 0)


def test_an_entry_says_who_changed_it_last_what_it_was_and_whether_that_can_be_undone(engine):
    days = [dt.date(2026, 11, 2), dt.date(2026, 11, 9)]
    entry_id, _ = create(engine, WEEK_TIME)
    _dated(engine, entry_id, *days[:1])
    assert _week(engine).time.touched.model_dump() == {
        "by": "Your Claude", "on": days[0], "added": True, "was": [], "undo": False}
    _athlete(engine, entry_id, entry=ScheduleEntry(
        schedule_type="time", day_minutes={**WEEK_TIME["day_minutes"], "sat": 120, "sun": 60}))
    _dated(engine, entry_id, *days)
    touched = _week(engine).time.touched
    assert (touched.by, touched.on, touched.undo) == ("You", days[1], True)
    assert [(was.label, was.text) for was in touched.was] == [("Time per day", "Sat 2:30 h, Sun not set")]


def test_a_longer_trip_is_not_offered_for_undo_once_its_first_last_day_has_passed(engine):
    entry_id, _ = create(engine, TRIP)
    _athlete(engine, entry_id, entry=ScheduleEntry(
        schedule_type="dates", title="Cabin week", starts_on="2027-02-06", ends_on="2027-02-21"))
    assert _week(engine, as_of=dt.date(2027, 2, 14)).dates[0].touched.undo
    assert not _week(engine, as_of=dt.date(2027, 2, 15)).dates[0].touched.undo


def test_what_was_taken_out_can_be_brought_back_for_a_month_unless_it_is_over(engine):
    trip, token = create(engine, TRIP)
    club, _ = create(engine, FIXED_SESSION)
    put(engine, ({**TRIP, "id": trip, "status": "ended"}, token))
    _athlete(engine, club, removed=True)
    _dated(engine, trip, dt.date(2026, 11, 1), dt.date(2026, 11, 20))
    _dated(engine, club, dt.date(2026, 11, 1), dt.date(2026, 11, 10))
    week = _week(engine)
    assert (week.fixed, week.dates) == ([], [])
    assert [(e.id, e.title, e.revision, e.by, e.removed_on) for e in week.removed] == [
        (club, "Rowing club", 2, "You", dt.date(2026, 11, 10)),
        (trip, "Cabin week", 2, "Your Claude", dt.date(2026, 11, 20))]
    assert [e.id for e in _week(engine, as_of=dt.date(2026, 12, 10)).removed] == [club, trip]
    assert [e.id for e in _week(engine, as_of=dt.date(2026, 12, 11)).removed] == [trip]
    _dated(engine, trip, dt.date(2026, 11, 1), dt.date(2027, 2, 13))
    assert [e.id for e in _week(engine, as_of=dt.date(2027, 2, 14)).removed] == [trip]
    assert _week(engine, as_of=dt.date(2027, 2, 15)).removed == []


def test_an_old_time_per_day_is_not_offered_while_another_stands(engine):
    """Bringing it back would be refused: one stands."""
    old, token = create(engine, WEEK_TIME)
    put(engine, ({**WEEK_TIME, "id": old, "status": "ended"}, token))
    assert [e.id for e in _week(engine).removed] == [old]
    create(engine, {**WEEK_TIME, "day_minutes": {"mon": 30}})
    assert _week(engine).removed == []


def test_an_entrys_texts_read_what_they_cite_in_words(engine):
    """A shown item by its title, a kind no page reads by its kind's word alone, never an id."""
    with session_scope(engine) as s:
        seed_item(s, "i_goalrace0001", {**MINIMAL["goal"], "title": "Lakeside half"})
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "made-up private words"})
        seed_item(s, "i_schedtrip001", {**TRIP, "title": "Camp for i_goalrace0001", "note": "As i_fact00000001 says."})
    week = _week(engine)
    (trip,) = week.dates
    assert (trip.title, trip.note) == ("Camp for “Lakeside half”", "As a fact says.")
    assert not ID_TOKEN.search(trip.title + trip.note) and "private" not in week.model_dump_json()


def test_a_standing_entry_that_no_longer_parses_is_left_out_and_counted_an_ended_one_is_not(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_schedfri0001", FIXED_SESSION)
        for entry_id, status in (("i_schedbroke01", "standing"), ("i_schedbroke02", "ended")):
            seed_stored(s, entry_id, {**FIXED_SESSION, "status": status, "retired_field": "x"},
                        is_open=status == "standing")
        seed_stored(s, "i_goalbroken01", {**MINIMAL["goal"], "retired_field": "x"}, is_open=True)
    week = _week(engine)
    assert ([e.id for e in week.fixed], week.removed, week.unreadable) == (["i_schedfri0001"], [], 1)


def test_an_entry_with_no_revision_shows_without_its_last_change_and_takes_nothing_down(engine):
    """The write always cuts one; a row without any must not take the whole page with it."""
    with session_scope(engine) as s:
        for entry_id, status in (("i_schednorev01", "standing"), ("i_schednorev02", "ended")):
            s.add(PlanItem(id=entry_id, kind="schedule", status=status, is_open=status == "standing", due_on=None,
                           week_key=None, revision=1, content={**FIXED_SESSION, "status": status}))
    week = _week(engine)
    assert ([(e.id, e.touched) for e in week.fixed], week.removed) == ([("i_schednorev01", None)], [])


def test_the_reads_do_not_grow_with_the_entries(engine):
    def statements() -> int:
        seen: list[str] = []

        def note(_conn, _cursor, statement, *_rest) -> None:
            seen.append(statement)

        event.listen(Engine, "before_cursor_execute", note)
        try:
            assert _week(engine).fixed
        finally:
            event.remove(Engine, "before_cursor_execute", note)
        return len(seen)

    def add(number: int) -> None:
        with session_scope(engine) as s:
            seed_item(s, f"i_schedmany{number:03d}", {**FIXED_SESSION, "note": "After i_phasebase002."})
            seed_item(s, f"i_schedout0{number:03d}", {**TRIP, "status": "ended"})

    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", MINIMAL["phase"])
    add(1)
    one = statements()
    for number in (2, 3, 4):
        add(number)
    assert statements() == one
