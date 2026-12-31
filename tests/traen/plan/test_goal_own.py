"""Whose change of a goal was the last, what it replaced, and what taking it back leaves (``traen.plan.goal_own``).
Pure, over made-up revisions."""

from __future__ import annotations

import datetime as dt

import pytest

from traen.plan import goal_own
from traen.plan.own_changes import ItemVersion, left_by

TODAY = dt.date(2026, 11, 25)
RACE = {"status": "planned", "goal_type": "event", "title": "Lakeside half", "on": "2027-06-12", "priority": "A",
        "target": "not stated", "target_time_s": None, "role": "not stated"}


def _versions(*changes: tuple[str, dict]) -> list[ItemVersion]:
    """The revisions of one goal, the newest first: ``RACE`` as a coach wrote it, then each change laid on the last."""
    out = [ItemVersion(1, "mcp", dt.datetime(2026, 11, 1, 8), RACE)]
    for number, (author, change) in enumerate(changes, start=2):
        out.append(ItemVersion(number, author, dt.datetime(2026, 11, number, 8), {**out[-1].content, **change}))
    return out[::-1]


def test_the_last_change_is_the_last_of_the_athletes_part_whoever_made_it():
    """A coach's own part moving after it (the role), or a revision that changes nothing, hides no change."""
    change = goal_own.last_change(_versions(
        ("coach", {"on": "2027-06-13", "target_time_s": 18_600}), ("mcp", {"role": "The main race."}), ("mcp", {})))
    assert (change.author, change.ts, change.fields) == (
        "coach", dt.datetime(2026, 11, 2, 8), ("on", "target_time_s"))
    assert goal_own.was(change) == [("day", "Sat 12 Jun 2027"), ("target time", None)]


def test_a_goal_nobody_changed_says_who_wrote_it_and_has_nothing_to_take_back():
    versions = _versions(("mcp", {"role": "The main race."}))
    change = goal_own.last_change(versions)
    assert (change.author, change.ts, change.fields, change.before) == ("mcp", dt.datetime(2026, 11, 1, 8), (), None)
    assert goal_own.before_change(versions, today=TODAY) is None


def test_taking_a_change_back_leaves_the_coachs_part_as_it_is_now():
    back = goal_own.before_change(_versions(
        ("dashboard", {"on": "2027-06-13", "title": "Lakeside"}), ("mcp", {"role": "The main race."})), today=TODAY)
    assert back == {**RACE, "role": "The main race."}


@pytest.mark.parametrize("changes, today", [
    ([("dashboard", {"on": "2027-06-13"})], dt.date(2027, 6, 13)),  # back on the day before
    ([("dashboard", {"status": "dropped"})], dt.date(2027, 6, 13)),  # standing again after its day
    ([("dashboard", {"status": "dropped"}), ("dashboard", {"status": "planned"})], dt.date(2027, 6, 13)),  # dropped
    ([("mcp", {"goal_type": "habit", "on": None, "priority": None})], TODAY),  # an event no longer
], ids=["the-day-is-past", "the-race-is-past", "dropped-after-its-day", "another-type"])
def test_what_cannot_be_taken_back(changes, today):
    assert goal_own.before_change(_versions(*changes), today=today) is None


def test_a_goal_whose_day_is_past_can_still_be_corrected_but_neither_stand_on_it_nor_be_dropped():
    """Dropped, it could not be brought back: how it went is the coach's to record."""
    past = {**RACE, "on": "2026-11-20"}
    assert not goal_own.day_is_over(("title",), past, TODAY)
    assert goal_own.day_is_over(("status",), {**past, "status": "dropped"}, TODAY)
    assert not goal_own.day_is_over(("status",), {**RACE, "status": "dropped"}, TODAY)
    assert goal_own.day_is_over(("on",), past, TODAY)
    assert goal_own.day_is_over(("status",), past, TODAY)
    assert not goal_own.day_is_over(("on",), {**past, "on": TODAY.isoformat()}, TODAY)


def test_how_a_race_ended_is_no_change_of_the_athletes_part():
    """``done`` is the coach's to record; only a goal dropped or brought back is a change of whether it stands."""
    assert goal_own.changed_fields(RACE, {**RACE, "status": "done"}) == ()
    assert goal_own.changed_fields(RACE, {**RACE, "status": "dropped"}) == ("status",)
    assert goal_own.changed_fields({**RACE, "status": "dropped"}, RACE) == ("status",)


def test_a_content_stored_before_a_field_existed_reads_as_not_stating_it():
    old = {name: value for name, value in RACE.items() if name not in ("target_time_s", "goal_type")}
    assert goal_own.changed_fields(old, RACE) == ()
    versions = [ItemVersion(2, "dashboard", dt.datetime(2026, 11, 2, 8), {**RACE, "target_time_s": 18_600}),
                ItemVersion(1, "mcp", dt.datetime(2026, 11, 1, 8), old)]
    assert goal_own.before_change(versions, today=TODAY) == RACE


def test_the_version_that_dropped_a_goal_is_not_the_one_that_last_wrote_it():
    versions = _versions(("dashboard", {"status": "dropped"}), ("mcp", {}), ("coach", {"status": "dropped"}),
                         ("mcp", {"role": "Kept for the record."}))
    assert left_by(versions, "dropped").revision == 2
    again = _versions(("mcp", {"status": "dropped"}), ("mcp", {"status": "planned"}), ("coach", {"status": "dropped"}))
    assert left_by(again, "dropped").revision == 4


@pytest.mark.parametrize("change, undoing, said", [
    ({"on": "2027-06-13"}, False, "Changed on the Profile: day (was Sat 12 Jun 2027)."),
    ({"target": "Finish strong.", "title": "Lakeside", "target_time_s": 5_700, "priority": "B"}, False,
     "Changed on the Profile: priority (was A), target time (was none), name, target."),
    ({"on": "2027-06-13"}, True, "Undone on the Profile: day (was Sat 12 Jun 2027)."),
    ({"status": "dropped"}, False, "Dropped on the Profile."),
    ({"status": "dropped"}, True, "Dropped on the Profile."),
])
def test_the_reason_says_what_was_there_and_names_a_text_alone(change, undoing, said):
    """A coach reads the goal as it is beside it, so the reason carries what it was; a text's words are the
    revision's."""
    assert goal_own.reason(RACE, {**RACE, **change}, undoing=undoing) == said


def test_a_goal_brought_back_on_another_day_says_both():
    dropped = {**RACE, "status": "dropped", "target_time_s": 5_700}
    after = {**dropped, "status": "planned", "on": "2027-09-05", "target_time_s": None}
    assert goal_own.reason(dropped, after) == (
        "Brought back on the Profile: day (was Sat 12 Jun 2027), target time (was 1:35:00).")
