"""What the last change of a limit, a preference or equipment replaced, what taking it back leaves, and the order they
are listed in (``traen.plan.profile_own``). Pure, over made-up revisions: which change is the last is
``test_schedule_own``'s."""

from __future__ import annotations

import datetime as dt

from traen.plan import profile_own
from traen.plan.own_changes import ItemVersion
from traen.schemas.plan_items import PROFILE_OWN_FIELDS, canonical, parse_item


def _content(**fields) -> dict:
    return canonical(parse_item({"kind": "profile", "status": "standing", **fields}))


DARK = _content(profile_type="limit", title="No open water alone", note="Any season.")


def _versions(*contents: dict) -> list[ItemVersion]:
    """The revisions of one entry, the newest first: a coach's, then the athlete's."""
    return [ItemVersion(n, "dashboard" if n > 1 else "mcp", dt.datetime(2027, 2, n, 8), content)
            for n, content in enumerate(contents, start=1)][::-1]


def test_a_change_says_what_it_replaced_and_taking_it_back_sets_all_of_it_back():
    moved = {**DARK, "profile_type": "preference", "title": "Open water in company", "note": None}
    versions = _versions(DARK, moved)
    last = profile_own.last_change(versions)
    assert profile_own.was(last) == [("type", "limit"), ("name", "No open water alone"), ("note", "Any season.")]
    assert profile_own.before_change(versions) == DARK
    assert profile_own.before_change(_versions(DARK)) is None  # only ever written


def test_why_a_change_was_made_names_each_text_and_says_what_the_type_was():
    moved = {**DARK, "profile_type": "preference", "note": None}
    assert profile_own.reason(DARK, moved) == "Changed on the Profile: type (was limit), note."
    assert profile_own.reason(moved, DARK, undoing=True) == "Undone on the Profile: type (was preference), note."
    ended = {**DARK, "status": "ended"}
    assert profile_own.reason(DARK, ended) == "Removed on the Profile."
    assert profile_own.reason(ended, DARK, undoing=True) == "Brought back on the Profile."


def test_an_entry_was_written_when_it_first_said_what_it_says_now():
    """Never its last write: a limit of two years ago taken out, brought back or confirmed is as old as it was."""
    ended, other = {**DARK, "status": "ended"}, {**DARK, "title": "No open water after dark"}

    def day(*contents: dict) -> int:
        return profile_own.written(_versions(*contents)).day

    assert day(DARK) == day(DARK, ended, DARK) == day(DARK, DARK) == 1
    assert day(DARK, other) == 2 and day(DARK, other, {**other, "note": None}) == 3
    assert day(DARK, other, DARK) == 1  # the change was taken back


def test_every_field_of_an_entry_has_a_name_a_change_calls_it_by():
    assert set(profile_own._NAMES) == set(PROFILE_OWN_FIELDS)


def test_the_limits_come_first_then_the_preferences_then_the_equipment_each_the_oldest_first():
    def entry(profile_type: str, title: str, day: int):
        return parse_item(_content(profile_type=profile_type, title=title)), dt.datetime(2027, 2, day, 8)

    entries = [entry("equipment", "Turbo trainer", 1), entry("limit", "Newer limit", 9),
               entry("preference", "Trails", 3), entry("limit", "Older limit", 4)]
    assert [item.title for item, _ in sorted(entries, key=lambda e: profile_own.in_order(*e))] == [
        "Older limit", "Newer limit", "Trails", "Turbo trainer"]
