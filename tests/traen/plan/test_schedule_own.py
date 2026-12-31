"""Whose change of an entry of the athlete's week was the last, what it replaced, and what taking it back leaves
(``traen.plan.schedule_own``). Pure, over made-up revisions."""

from __future__ import annotations

import datetime as dt

import pytest

from traen.plan import schedule_own
from traen.plan.own_changes import ItemVersion
from traen.schemas.plan_items import SCHEDULE_OWN_FIELDS, canonical, parse_item

TODAY = dt.date(2027, 3, 1)


def _content(schedule_type: str, **fields) -> dict:
    return canonical(parse_item({"kind": "schedule", "status": "standing", "schedule_type": schedule_type, **fields}))


TIME = _content("time", day_minutes={"mon": 60, "tue": 45, "wed": 45, "sat": 150})
CLUB = _content("fixed", title="Rowing club", weekday="tue", sport="other", minutes=75, coached=True)
CABIN = _content("dates", title="Cabin week", starts_on="2027-04-03", ends_on="2027-04-11", sports_closed=["swim"])


def _versions(first: dict, *changes: tuple[str, dict]) -> list[ItemVersion]:
    """The revisions of one entry, the newest first: ``first`` as a coach wrote it, then each change of it."""
    out = [ItemVersion(1, "mcp", dt.datetime(2027, 2, 1, 8), first)]
    for number, (author, change) in enumerate(changes, start=2):
        out.append(ItemVersion(number, author, dt.datetime(2027, 2, number, 8), {**out[-1].content, **change}))
    return out[::-1]


@pytest.mark.parametrize("first, change, was", [
    # Of a week's time, the days that moved alone: Monday and Saturday stand as they did.
    (TIME, {"day_minutes": {"mon": 60, "tue": 30, "wed": 30, "thu": 60, "sat": 150}},
     [("time per day", "Tue and Wed 45 min, Thu not set")]),
    (CLUB, {"weekday": "thu", "minutes": 60, "coached": False},
     [("day", "Tuesday"), ("length", "1:15 h"), ("with a coach", "yes")]),
    (CABIN, {"ends_on": None, "minutes": 30, "sports_closed": []},
     [("last day", "Sun 11 Apr 2027"), ("time per day", None), ("can't do", "swim")]),
    (CABIN, {"title": "Cabin", "note": "No bike there."}, [("name", "Cabin week"), ("note", None)]),
    (CABIN, {"status": "ended"}, []),
])
def test_a_change_says_what_it_replaced(first, change, was):
    versions = _versions(first, ("dashboard", change))
    last = schedule_own.last_change(versions)
    assert (last.author, last.before) == ("dashboard", first)
    assert schedule_own.was(last, versions[0].content) == was


def test_every_field_of_an_entry_has_a_name_a_change_calls_it_by():
    """A field the format gains and this module does not would change unseen, and could not be taken back."""
    assert set(schedule_own._NAMES) == set(SCHEDULE_OWN_FIELDS)


def test_the_last_change_is_the_last_that_changed_anything():
    """A coach that only confirms the entry made no change of it."""
    versions = _versions(CLUB, ("dashboard", {"minutes": 90}), ("mcp", {}))
    assert schedule_own.last_change(versions).author == "dashboard"
    assert schedule_own.before_change(versions, today=TODAY) == CLUB
    assert schedule_own.before_change(_versions(CLUB, ("mcp", {})), today=TODAY) is None  # only ever written


def test_taking_a_change_back_sets_the_whole_entry_back_and_keeps_what_came_before_it():
    versions = _versions(CABIN, ("dashboard", {"note": "No bike there."}), ("coach", {"status": "ended"}))
    assert schedule_own.before_change(versions, today=TODAY) == {**CABIN, "note": "No bike there."}


def test_an_entry_is_not_set_back_to_days_that_are_over():
    versions = _versions(CABIN, ("dashboard", {"starts_on": "2027-05-01", "ends_on": "2027-05-09"}))
    assert schedule_own.before_change(versions, today=dt.date(2027, 4, 11)) is not None
    assert schedule_own.before_change(versions, today=dt.date(2027, 4, 12)) is None


@pytest.mark.parametrize("first, change, undoing, said", [
    (TIME, {"day_minutes": {"mon": 60, "tue": 45, "wed": 45, "sat": 180}}, False,
     "Changed on the Profile: time per day (was Sat 2:30 h)."),
    (CABIN, {"minutes": 0, "note": "Family."}, True, "Undone on the Profile: time per day (was not set), note."),
    (CLUB, {"status": "ended"}, False, "Removed on the Profile."),
    ({**CLUB, "status": "ended"}, {"status": "standing"}, False, "Brought back on the Profile."),
])
def test_the_reason_a_write_keeps(first, change, undoing, said):
    assert schedule_own.reason(first, {**first, **change}, undoing=undoing) == said
