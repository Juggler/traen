"""The athlete's own write of what they say of themselves (``traen.coach.items.profile_edit``): an entry of their
profile, where it differs from one of their week (``test_schedule_edit``, the same write), and the values they state.
Made-up entries and values, on the made-up clock (25 November)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.item_writes import CLOCK, item_row, put, revisions, state
from tests.traen.plan_items.seed import seed_item
from traen.coach.items.entry_edit import add_entry, change_entry, undo_entry_change
from traen.coach.items.own_edit import OwnEditRefused
from traen.coach.items.profile_edit import PROFILE, state_values
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.interactions.input_log import APP
from traen.plan.items_read import declared_values
from traen.schemas.entry_edits import EntryChange
from traen.schemas.profile_edits import ProfileEntryEdit, StatedValues

TRAILS = {"profile_type": "preference", "title": "Hill runs on trails", "note": "Gravel will do."}


def _add(engine, **fields) -> str:
    with time_machine.travel(CLOCK, tick=False):
        return add_entry(engine, PROFILE, ProfileEntryEdit(**{**TRAILS, **fields}), author=APP)


def _send(engine, entry_id: str, **change) -> None:
    with time_machine.travel(CLOCK, tick=False):
        change_entry(engine, PROFILE, entry_id, EntryChange[ProfileEntryEdit](
            revision=item_row(engine, entry_id).revision, **change), author=APP)


def _says(engine, entry_id: str) -> dict:
    content = item_row(engine, entry_id).content
    return {name: content[name] for name in TRAILS}


# ── an entry ─────────────────────────────────────────────────────────────────


def test_an_entry_is_the_athletes_whole_its_type_too_and_a_change_can_be_taken_back(engine):
    """What they first called a preference may be a limit: it is their word, and no second entry stands for it."""
    entry_id = _add(engine)
    assert (_says(engine, entry_id), revisions(engine, entry_id)[0].reason) == (TRAILS, "Added on the Profile.")
    limit = {"profile_type": "limit", "title": "No hill runs on tarmac", "note": None}
    _send(engine, entry_id, entry=limit)
    assert _says(engine, entry_id) == limit
    with time_machine.travel(CLOCK, tick=False):
        undo_entry_change(engine, PROFILE, entry_id, 2, author=APP)
    assert _says(engine, entry_id) == TRAILS
    assert [r.reason for r in revisions(engine, entry_id)[1:]] == [
        "Changed on the Profile: type (was preference), name, note.",
        "Undone on the Profile: type (was limit), name, note."]


def test_an_entry_taken_off_the_profile_is_ended_and_comes_back(engine):
    entry_id = _add(engine)
    _send(engine, entry_id, removed=True)
    assert (item_row(engine, entry_id).status, item_row(engine, entry_id).is_open) == ("ended", False)
    _send(engine, entry_id, removed=False)
    assert (item_row(engine, entry_id).status, _says(engine, entry_id)) == ("standing", TRAILS)


def test_an_entry_of_the_week_is_none_of_the_profile(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_trip00000001", MINIMAL["schedule"])
    with pytest.raises(OwnEditRefused) as refused:
        _send(engine, "i_trip00000001", removed=True)
    assert (refused.value.code, str(refused.value)) == ("NO_SUCH_ENTRY", "This is no longer on your profile.")


# ── a value ──────────────────────────────────────────────────────────────────


def _state(engine, *, clock: dt.datetime = CLOCK, **values) -> None:
    with time_machine.travel(clock, tick=False):
        state_values(engine, StatedValues(**values), author=APP)


def _facts(engine) -> list[tuple[str, str]]:
    """Every fact as its words and status, by its words."""
    with session_scope(engine) as s:
        return sorted((row.content["quote"], row.status) for row in s.query(PlanItem).filter_by(kind="fact"))


def _counts(engine) -> dict:
    with session_scope(engine) as s:
        return {name: value.value for name, value in declared_values(s).items()}


def test_a_stated_value_is_the_athletes_own_dated_word_in_the_apps_sentence(engine):
    _state(engine, born_on="1991-03-08", height_cm=171.5)
    assert _facts(engine) == [("Born on: 1991-03-08", "standing"), ("Height: 171.5 cm", "standing")]
    assert _counts(engine) == {"born_on": dt.date(1991, 3, 8), "height_cm": 171.5}
    with session_scope(engine) as s:
        fact = s.query(PlanItem).filter(PlanItem.content["quote"].astext == "Height: 171.5 cm").one()
        assert (fact.content["said_by"], fact.content["said_on"], fact.content["relayed"]) == (
            "athlete", "2026-11-25", True)
        (revision,) = revisions(engine, fact.id)
    assert (revision.author, revision.reason) == (APP, "Stated on the Profile: day of birth, height.")


def test_a_new_value_replaces_the_words_that_say_the_old_one_alone_and_leaves_others_as_they_were_said(engine):
    """A sentence the athlete said of more than their height is theirs still; the newest of the two counts."""
    with session_scope(engine) as s:
        height = {"name": "height_cm", "value": 181}
        seed_item(s, "i_height000001", {**MINIMAL["fact"], "quote": "Height: 181 cm", "declares": height})
        seed_item(s, "i_height000002", {**MINIMAL["fact"], "declares": height,
                                        "quote": "I am 181 cm and never race in the rain"})
    _state(engine, height_cm=180)
    new = item_row(engine, "i_height000001").content["superseded_by"]
    assert (item_row(engine, "i_height000001").status, item_row(engine, "i_height000002").status) == (
        "superseded", "standing")
    assert item_row(engine, new).content["declares"] == {"name": "height_cm", "value": 180.0}
    assert _counts(engine) == {"height_cm": 180.0}


def test_a_value_that_counts_already_is_not_stated_again_but_a_weight_is_one_of_its_day(engine):
    _state(engine, height_cm=180, weight_kg=71.4)
    before = state(engine)
    _state(engine, height_cm=180, weight_kg=71.4)
    assert state(engine) == before
    _state(engine, clock=CLOCK + dt.timedelta(days=9), height_cm=180, weight_kg=71.4)
    assert _facts(engine) == [("Height: 180 cm", "standing"), ("Weight: 71.4 kg", "standing"),
                              ("Weight: 71.4 kg", "superseded")]


def test_a_day_of_birth_still_to_come_is_refused_and_nothing_is_written(engine):
    before = state(engine)
    with pytest.raises(OwnEditRefused) as refused:
        _state(engine, born_on="2026-11-25", height_cm=180)
    assert refused.value.code == "VALUE_INVALID" and state(engine) == before


def test_a_coachs_later_statement_counts_over_the_athletes_typed_one(engine):
    """The newest counts, wherever it was said: a coach that records today what the athlete says now replaces it."""
    _state(engine, height_cm=180)
    with time_machine.travel(CLOCK + dt.timedelta(days=1), tick=False):
        put(engine, ({**MINIMAL["fact"], "said_on": "2026-11-26", "quote": "179 in fact",
                      "declares": {"name": "height_cm", "value": 179}}, "new"))
    assert _counts(engine) == {"height_cm": 179.0}
