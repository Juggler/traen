"""The athlete's own limits, preferences and equipment on their Profile, and an injury with its rules
(``traen.pages.dashboard.profile_entries``, ``profile``): what the page shows of them, and for how long what was taken
off can be brought back. Made-up entries, on the made-up clock (25 November)."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import update

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.item_writes import create, item_row, put
from tests.traen.plan_items.seed import seed_item, seed_stored
from traen.db.plan_item_models import PlanItemRevision
from traen.db.session import session_scope
from traen.pages.dashboard.cited import ID_TOKEN
from traen.pages.dashboard.profile import build_profile_payload
from traen.pages.dashboard.profile_entries import build_profile_entries
from traen.plan.revision import item_token

TODAY = dt.date(2026, 11, 25)
LIMIT = MINIMAL["profile"]


def _entries(engine, *, as_of: dt.date = TODAY):
    with session_scope(engine) as s:
        return build_profile_entries(s, as_of=as_of)


def _rewrite(engine, entry_id: str, **fields) -> None:
    row = item_row(engine, entry_id)
    content = {name: value for name, value in row.content.items() if value is not None}
    put(engine, ({**content, "id": entry_id, **fields}, item_token(entry_id, row.revision)))


def test_what_a_coach_recorded_is_shown_as_its_own_write_and_can_be_taken_back(engine):
    entry_id, _ = create(engine, LIMIT)
    (added,) = _entries(engine).standing
    assert (added.touched.by, added.touched.added, added.touched.undo) == ("Your Claude", True, False)
    _rewrite(engine, entry_id, note="A buddy will do.")
    (changed,) = _entries(engine).standing
    assert ([(w.label, w.text) for w in changed.touched.was], changed.touched.undo) == ([("Note", None)], True)


def test_an_id_a_coach_cited_reads_as_what_it_names(engine):
    goal, _ = create(engine, MINIMAL["goal"])
    fact, _ = create(engine, MINIMAL["fact"])
    create(engine, {**LIMIT, "title": f"Nothing new before {goal}", "note": f"See fact {fact}."})
    (entry,) = _entries(engine).standing
    assert (entry.title, entry.note) == ("Nothing new before “Autumn 10k”", "See a fact.")
    assert not ID_TOKEN.search(entry.model_dump_json().replace(entry.id, ""))


@pytest.mark.parametrize("days_ago, shown", [(0, True), (30, True), (31, False)])
def test_an_entry_taken_off_can_be_brought_back_for_thirty_days(engine, days_ago, shown):
    """After that it is in Memory. A revision's time is the database's clock, so the test sets it."""
    entry_id, _ = create(engine, LIMIT)
    _rewrite(engine, entry_id, status="ended")
    with session_scope(engine) as s:
        ended_on = dt.datetime.combine(TODAY, dt.time(12), dt.UTC) - dt.timedelta(days=days_ago)
        s.execute(update(PlanItemRevision).where(PlanItemRevision.revision == 2).values(ts=ended_on))
    read = _entries(engine)
    assert read.standing == []
    assert [(e.title, e.by) for e in read.removed] == ([("No open water alone", "Your Claude")] if shown else [])


def test_an_entry_withdrawn_as_written_in_error_is_not_offered_back(engine):
    entry_id, _ = create(engine, LIMIT)
    _rewrite(engine, entry_id, status="withdrawn")
    assert (_entries(engine).standing, _entries(engine).removed) == ([], [])


def test_an_entry_that_no_longer_reads_is_counted_where_it_is_left_out(engine):
    """One of the profile's alone: the week beside it, whose entries stand too, counts its own."""
    with session_scope(engine) as s:
        seed_stored(s, "i_profileold01", {"kind": "profile", "status": "standing"}, is_open=True)
        seed_stored(s, "i_schedold0001", {"kind": "schedule", "status": "standing"}, is_open=True)
    assert _entries(engine).unreadable == 1


def test_an_injury_stands_with_the_rules_in_force_it_set(engine):
    """A rule that was lifted, and one of no injury, are not its rules."""
    with session_scope(engine) as s:
        seed_item(s, "i_calffact0001", MINIMAL["fact"])
        seed_item(s, "i_calf00000001", {**MINIMAL["episode"], "rests_on": "i_calffact0001"})
        rule = {**MINIMAL["rule"], "episode": "i_calf00000001"}
        seed_item(s, "i_rule00000001", rule)
        seed_item(s, "i_rule00000002", {**rule, "status": "lifted", "title": "No strides"})
        seed_item(s, "i_rule00000003", {**MINIMAL["rule"], "title": "Never in the dark"})
        (injury,) = build_profile_payload(s, as_of=TODAY, figures={}).injuries
    assert [(r.id, r.title, r.limit) for r in injury.rules] == [("i_rule00000001", "No hills", "flat routes")]
