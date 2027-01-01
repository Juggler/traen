"""The athlete's own write of their week (``traen.coach.items.entry_edit`` with ``schedule_edit``'s own rules): what an
entry reads after it, when it is refused, what is taken back, and what the coach reads of it. Made-up entries, on the
made-up clock (25 November)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL, WEEK_TIME
from tests.traen.plan_items.item_writes import CLOCK, item_row, put, revisions, state
from tests.traen.plan_items.seed import seed_item, seed_stored
from traen.coach.items.entry_edit import add_entry, change_entry, undo_entry_change
from traen.coach.items.own_edit import OwnEditRefused
from traen.coach.items.schedule_edit import SCHEDULE
from traen.db.session import session_scope
from traen.interactions.input_log import APP
from traen.plan.items_read import revision_count
from traen.plan.revision import item_token
from traen.schemas.entry_edits import EntryChange
from traen.schemas.schedule_edits import ScheduleEntry

CABIN = {**MINIMAL["schedule"], "sports_closed": ["swim"], "note": "No bike there."}


def _entry(content: dict, **fields) -> ScheduleEntry:
    """An entry as the form sends it: ``content`` with ``fields`` as the athlete left them."""
    return ScheduleEntry(**{name: value for name, value in {**content, **fields}.items()
                            if name not in ("kind", "status")})


def _add(engine, content: dict, *, clock=CLOCK, **fields) -> str:
    with time_machine.travel(clock, tick=False):
        return add_entry(engine, SCHEDULE, _entry(content, **fields), author=APP)


def _send(engine, entry_id: str, *, revision: int | None = None, clock=CLOCK, **change) -> None:
    """The athlete's change, made on the entry as it now stands unless ``revision`` says which one they saw."""
    shown = item_row(engine, entry_id).revision if revision is None else revision
    with time_machine.travel(clock, tick=False):
        change_entry(engine, SCHEDULE, entry_id, EntryChange[ScheduleEntry](revision=shown, **change), author=APP)


def _undo(engine, entry_id: str, *, revision: int | None = None, clock=CLOCK) -> None:
    shown = item_row(engine, entry_id).revision if revision is None else revision
    with time_machine.travel(clock, tick=False):
        undo_entry_change(engine, SCHEDULE, entry_id, shown, author=APP)


def _coach_writes(engine, entry_id: str, **fields) -> None:
    row = item_row(engine, entry_id)
    content = {name: value for name, value in row.content.items() if value is not None}
    put(engine, ({**content, "id": entry_id, **fields}, item_token(entry_id, row.revision)))


def _refused(engine, code: str, call) -> str:
    """``call`` is refused with ``code`` and wrote nothing; the sentence."""
    before = state(engine)
    with pytest.raises(OwnEditRefused) as caught:
        call()
    assert caught.value.code == code, str(caught.value)
    assert state(engine) == before
    return str(caught.value)


def _stated(engine, entry_id: str) -> dict:
    """What a stored entry states, the fields it leaves out aside."""
    return {name: value for name, value in item_row(engine, entry_id).content.items() if value not in (None, [], False)}


# ── one added ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("content", [WEEK_TIME, FIXED_SESSION, CABIN], ids=["time", "fixed", "dates"])
def test_an_added_entry_states_what_the_athlete_said_and_no_more(engine, content):
    entry_id = _add(engine, content)
    assert _stated(engine, entry_id) == content
    (only,) = revisions(engine, entry_id)
    assert (only.author, only.reason, only.measures) == (APP, "Added on the Profile.", None)


def test_the_same_entry_is_not_added_twice_and_another_one_is(engine):
    first = _add(engine, FIXED_SESSION)
    assert _add(engine, FIXED_SESSION, title=" Rowing club ") == first and len(revisions(engine, first)) == 1
    assert _add(engine, FIXED_SESSION, weekday="thu") != first
    _send(engine, first, removed=True)
    assert _add(engine, FIXED_SESSION) != first  # one taken out does not stand in for the one being added


def test_a_time_per_day_is_not_added_beside_the_one_that_stands(engine):
    """Two tabs, or a coach that recorded it while the form was open: the screen shows the one there is."""
    held = _add(engine, WEEK_TIME)
    assert "changed while you had it open" in _refused(
        engine, "ENTRY_CHANGED", lambda: _add(engine, WEEK_TIME, day_minutes={"mon": 30}))
    _send(engine, held, removed=True)
    assert _add(engine, WEEK_TIME, day_minutes={"mon": 30}) != held


@pytest.mark.parametrize("content, fields, code", [
    (CABIN, {"starts_on": "2026-11-14", "ends_on": "2026-11-24"}, "SCHEDULE_DAY_PAST"),
    (CABIN, {"ends_on": "2027-02-05"}, "ENTRY_INVALID"),
    (CABIN, {"when": "early in February"}, "ENTRY_INVALID"),
    (CABIN, {"starts_on": None, "ends_on": None}, "ENTRY_INVALID"),
    (FIXED_SESSION, {"weekday": None}, "ENTRY_INVALID"),
    (FIXED_SESSION, {"minutes": 0}, "ENTRY_INVALID"),
    (FIXED_SESSION, {"starts_on": "2027-02-06"}, "ENTRY_INVALID"),
    (WEEK_TIME, {"day_minutes": {}}, "ENTRY_INVALID"),
])
def test_an_entry_that_cannot_stand_is_not_added(engine, content, fields, code):
    _refused(engine, code, lambda: _add(engine, content, **fields))


# ── a change ─────────────────────────────────────────────────────────────────


def test_a_change_is_the_entry_as_it_should_read_from_now_on(engine):
    """Sent whole, so what the athlete emptied is no longer stated."""
    entry_id = _add(engine, CABIN)
    kept = {name: value for name, value in CABIN.items() if name != "note"}
    changed = {**kept, "ends_on": "2027-02-16", "minutes": 30}
    _send(engine, entry_id, entry=_entry(changed))
    assert _stated(engine, entry_id) == changed
    last = revisions(engine, entry_id)[-1]
    assert (last.author, last.reason) == (
        APP, "Changed on the Profile: last day (was Sun 14 Feb 2027), time per day (was not set), note.")


def test_a_day_the_athlete_leaves_empty_is_not_stated_and_none_is_kept_for_it(engine):
    entry_id = _add(engine, WEEK_TIME)
    _send(engine, entry_id, entry=_entry(WEEK_TIME, day_minutes={"mon": 45, "sat": 0}))
    assert item_row(engine, entry_id).content["day_minutes"] == {"mon": 45, "sat": 0}
    assert revisions(engine, entry_id)[-1].reason == (
        "Changed on the Profile: time per day (was Tue 1 h, Wed 45 min, Fri 0 min, Sat 2:30 h).")


def test_the_same_request_again_writes_nothing_and_is_no_refusal(engine):
    """The answer was lost and the browser sent it again, naming the revision it still has."""
    entry_id = _add(engine, FIXED_SESSION)
    _send(engine, entry_id, revision=1, entry=_entry(FIXED_SESSION, minutes=90))
    before = state(engine)
    _send(engine, entry_id, revision=1, entry=_entry(FIXED_SESSION, minutes=90))
    assert state(engine) == before


def test_a_change_made_on_an_entry_the_coach_has_moved_since_is_refused(engine):
    entry_id = _add(engine, FIXED_SESSION)
    _coach_writes(engine, entry_id, weekday="thu")
    late = _entry(FIXED_SESSION, minutes=90)
    assert "changed while you had it open" in _refused(
        engine, "ENTRY_CHANGED", lambda: _send(engine, entry_id, revision=1, entry=late))
    _refused(engine, "ENTRY_CHANGED", lambda: _send(engine, entry_id, revision=1, removed=True))
    _refused(engine, "ENTRY_CHANGED", lambda: _send(engine, entry_id, revision=9, entry=late))
    _send(engine, entry_id, entry=_entry(FIXED_SESSION, weekday="thu", minutes=90))
    assert (item_row(engine, entry_id).content["weekday"], item_row(engine, entry_id).revision) == ("thu", 3)


def test_a_coach_that_only_confirmed_the_entry_refuses_nothing(engine):
    entry_id = _add(engine, FIXED_SESSION)
    put(engine, confirm=[entry_id])
    _send(engine, entry_id, revision=1, entry=_entry(FIXED_SESSION, minutes=90))
    assert item_row(engine, entry_id).content["minutes"] == 90


def test_an_entry_never_becomes_one_of_another_type(engine):
    entry_id = _add(engine, FIXED_SESSION)
    _refused(engine, "ENTRY_INVALID", lambda: _send(engine, entry_id, entry=_entry(CABIN)))


def test_days_that_are_over_are_history_and_a_last_day_is_never_set_before_today(engine):
    entry_id = _add(engine, CABIN)
    under_way = dt.datetime(2027, 2, 9, 12, tzinfo=dt.UTC)
    assert "Choose today or a later day" in _refused(engine, "SCHEDULE_DAY_PAST", lambda: _send(
        engine, entry_id, entry=_entry(CABIN, ends_on="2027-02-08"), clock=under_way))
    _send(engine, entry_id, entry=_entry(CABIN, ends_on="2027-02-09"), clock=under_way)  # home early
    the_day_after = under_way + dt.timedelta(days=1)
    for change in ({"entry": _entry(CABIN, ends_on="2027-02-20")}, {"removed": True}):
        assert "These days are over" in _refused(
            engine, "SCHEDULE_CLOSED", lambda change=change: _send(engine, entry_id, clock=the_day_after, **change))


# ── taken out, and back ──────────────────────────────────────────────────────


def test_an_entry_taken_out_keeps_everything_and_comes_back_as_it_was(engine):
    entry_id = _add(engine, CABIN)
    before = item_row(engine, entry_id).content
    _send(engine, entry_id, removed=True)
    assert (item_row(engine, entry_id).status, item_row(engine, entry_id).is_open) == ("ended", False)
    _send(engine, entry_id, removed=False)
    assert (item_row(engine, entry_id).content, item_row(engine, entry_id).is_open) == (before, True)
    assert [r.reason for r in revisions(engine, entry_id)[1:]] == [
        "Removed on the Profile.", "Brought back on the Profile."]


def test_an_old_time_per_day_does_not_come_back_beside_a_new_one(engine):
    old = _add(engine, WEEK_TIME)
    _send(engine, old, removed=True)
    _add(engine, WEEK_TIME, day_minutes={"mon": 30})
    _refused(engine, "ENTRY_CHANGED", lambda: _send(engine, old, removed=False))


@pytest.mark.parametrize("entry_id", ["i_absent000001", "i_fact00000001", "i_schedgone001", "not an id", "i_\x00"])
def test_what_is_no_entry_of_the_athletes_week_is_not_found(engine, entry_id):
    """Another kind of item, and an entry withdrawn as written in error, are none."""
    with session_scope(engine) as s:
        seed_item(s, "i_fact00000001", MINIMAL["fact"])
        seed_item(s, "i_schedgone001", {**FIXED_SESSION, "status": "withdrawn"})
    _refused(engine, "NO_SUCH_ENTRY", lambda: _send(engine, entry_id, revision=1, removed=True))
    _refused(engine, "NO_SUCH_ENTRY", lambda: _undo(engine, entry_id, revision=1))


def test_an_entry_that_no_longer_reads_is_refused_and_no_crash(engine):
    """Stored before its format changed, so the Profile leaves it out; a page read before the deploy still shows it."""
    with session_scope(engine) as s:
        seed_stored(s, "i_schedold0001", {"kind": "schedule", "status": "standing", "schedule_type": "fixed"},
                    is_open=True)
    _refused(engine, "ENTRY_INVALID", lambda: _send(engine, "i_schedold0001", removed=True))
    _refused(engine, "ENTRY_NOT_UNDONE", lambda: _undo(engine, "i_schedold0001"))


# ── taken back ───────────────────────────────────────────────────────────────


def test_undo_takes_back_the_last_change_and_can_itself_be_taken_back(engine):
    entry_id = _add(engine, FIXED_SESSION)
    _send(engine, entry_id, entry=_entry(FIXED_SESSION, weekday="thu", note="Bring a towel."))
    _undo(engine, entry_id)
    assert _stated(engine, entry_id) == FIXED_SESSION
    assert revisions(engine, entry_id)[-1].reason == "Undone on the Profile: day (was Thursday), note."
    _undo(engine, entry_id)
    assert item_row(engine, entry_id).content["weekday"] == "thu"


def test_undo_takes_back_what_the_coach_recorded(engine):
    entry_id = _add(engine, WEEK_TIME)
    _coach_writes(engine, entry_id, day_minutes={"mon": 15})
    _undo(engine, entry_id)
    assert _stated(engine, entry_id) == WEEK_TIME
    _coach_writes(engine, entry_id, status="ended")
    _undo(engine, entry_id)
    assert (item_row(engine, entry_id).status, revisions(engine, entry_id)[-1].reason) == (
        "standing", "Brought back on the Profile.")


def test_undo_sent_again_undoes_nothing_more_and_one_made_too_late_is_refused(engine):
    entry_id = _add(engine, FIXED_SESSION)
    _refused(engine, "ENTRY_NOT_UNDONE", lambda: _undo(engine, entry_id))  # only ever written once
    _send(engine, entry_id, entry=_entry(FIXED_SESSION, weekday="thu"))
    _undo(engine, entry_id, revision=2)
    before = state(engine)
    _undo(engine, entry_id, revision=2)
    assert state(engine) == before
    _coach_writes(engine, entry_id, minutes=60)
    _refused(engine, "ENTRY_CHANGED", lambda: _undo(engine, entry_id, revision=2))


def test_undo_never_gives_back_days_that_have_passed(engine):
    """The trip was lengthened; once the first last day has passed there is nothing to go back to."""
    entry_id = _add(engine, CABIN)
    _send(engine, entry_id, entry=_entry(CABIN, ends_on="2027-02-21"))
    _refused(engine, "ENTRY_NOT_UNDONE",
             lambda: _undo(engine, entry_id, clock=dt.datetime(2027, 2, 15, 12, tzinfo=dt.UTC)))
    _undo(engine, entry_id, clock=dt.datetime(2027, 2, 14, 12, tzinfo=dt.UTC))
    assert item_row(engine, entry_id).content["ends_on"] == "2027-02-14"


# ── what the coach reads of it ───────────────────────────────────────────────


def test_a_change_moves_the_brief_token_and_a_refused_or_repeated_one_does_not(engine):
    """The token's stamp is the athlete's count of item revisions: a coach that read the plan before reads it again."""
    def stamp() -> int:
        with session_scope(engine) as s:
            return revision_count(s)

    entry_id = _add(engine, FIXED_SESSION)
    first = stamp()
    longer = _entry(FIXED_SESSION, minutes=90)
    _send(engine, entry_id, revision=1, entry=longer)
    assert stamp() == first + 1
    _send(engine, entry_id, revision=1, entry=longer)
    _refused(engine, "ENTRY_INVALID", lambda: _send(engine, entry_id, entry=_entry(CABIN)))
    assert stamp() == first + 1
