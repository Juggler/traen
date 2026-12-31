"""The athlete's own write of a goal (``traen.coach.items.goal_edit``): what of it moves and what never does, when it is
refused, what is taken back, and what the coach reads of it. Made-up goals, on the made-up clock."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL
from tests.traen.plan_items.item_writes import CLOCK, create, item_row, new, put, revisions, state
from tests.traen.plan_items.seed import seed_item, seed_stored
from traen.coach.items.goal_edit import add_goal, change_goal, undo_goal_change
from traen.coach.items.own_edit import OwnEditRefused
from traen.db.session import session_scope
from traen.interactions.input_log import APP
from traen.plan.items_read import goal_stamps, revision_count
from traen.plan.revision import item_token
from traen.schemas.goal_edits import GoalChanges, NewGoal

#: A coach's goal: the athlete's part, and everything a coach may keep beside it.
RACE = {**MINIMAL["goal"], "title": "Lakeside half", "on": "2027-06-12", "priority": "A", "target": "Finish strong.",
        "role": "The season's main race.", "course": "Two flat laps.", "sources": "The race's own page.",
        "measures": [{"measure": "longest_session", "sport": "bike"}],
        "supports": [{"capability": "Long rides", "why": "The bike is the longest part."}]}
COACHS = ("role", "course", "sources", "measures", "supports", "review_on", "goal_type", "after_the_fact")


@pytest.fixture
def race(engine) -> str:
    return create(engine, RACE)[0]


def _change(engine, goal_id: str, *, revision: int | None = None, clock=CLOCK, **fields) -> None:
    """The athlete's change, made on the goal as it now stands unless ``revision`` says which one they saw."""
    shown = item_row(engine, goal_id).revision if revision is None else revision
    with time_machine.travel(clock, tick=False):
        change_goal(engine, goal_id, GoalChanges(revision=shown, **fields), author=APP)


def _undo(engine, goal_id: str, *, revision: int | None = None, clock=CLOCK) -> None:
    shown = item_row(engine, goal_id).revision if revision is None else revision
    with time_machine.travel(clock, tick=False):
        undo_goal_change(engine, goal_id, shown, author=APP)


def _add(engine, **fields) -> str:
    with time_machine.travel(CLOCK, tick=False):
        return add_goal(engine, NewGoal(**fields), author=APP)


def _coach_writes(engine, goal_id: str, **fields) -> None:
    """The coach's own update of the goal, the whole item sent back as its tools have it."""
    row = item_row(engine, goal_id)
    content = {name: value for name, value in row.content.items() if value is not None}
    put(engine, ({**content, "id": goal_id, **fields}, item_token(goal_id, row.revision)))


def _refused(engine, code: str, call) -> str:
    """``call`` is refused with ``code`` and wrote nothing; the sentence."""
    before = state(engine)
    with pytest.raises(OwnEditRefused) as caught:
        call()
    assert caught.value.code == code, str(caught.value)
    assert state(engine) == before
    return str(caught.value)


# ── a change ─────────────────────────────────────────────────────────────────


def test_a_change_moves_the_athletes_part_and_keeps_the_coachs_whole(engine, race):
    before = item_row(engine, race).content
    _change(engine, race, on="2027-06-13", target_time_s=18_600)
    row = item_row(engine, race)
    assert (row.revision, row.due_on, row.is_open) == (2, dt.date(2027, 6, 13), True)
    assert row.content == {**before, "on": "2027-06-13", "target_time_s": 18_600}
    assert {name: row.content[name] for name in COACHS} == {name: before[name] for name in COACHS}
    first, second = revisions(engine, race)
    assert (second.author, second.reason, second.reverts_write_id) == (
        APP, "Changed on the Profile: day (was Sat 12 Jun 2027), target time (was none).", None)


def test_the_coachs_last_reading_of_the_measures_stays(engine, race):
    """The brief's "then" is what the coach saw when it last wrote, not what stood when the athlete moved the day."""
    first = revisions(engine, race)[0]
    assert first.measures is not None
    _change(engine, race, on="2027-06-13")
    assert revisions(engine, race)[1].measures is None
    with session_scope(engine) as s:
        assert goal_stamps(s, [race]) == {race: [first.measures]}


def test_an_emptied_target_is_not_stated_and_an_emptied_time_is_none(engine, race):
    _change(engine, race, target_time_s=18_600)
    _change(engine, race, target=None, target_time_s=None)
    assert (item_row(engine, race).content["target"], item_row(engine, race).content["target_time_s"]) == (
        "not stated", None)


def test_the_same_request_again_writes_nothing_and_is_no_refusal(engine, race):
    """The answer was lost and the browser sent it again, naming the revision it still has."""
    _change(engine, race, revision=1, on="2027-06-13")
    before = state(engine)
    _change(engine, race, revision=1, on="2027-06-13")
    assert state(engine) == before


def test_a_change_made_on_a_goal_the_coach_has_moved_since_is_refused(engine, race):
    _coach_writes(engine, race, on="2027-06-20")
    assert "changed while you had it open" in _refused(
        engine, "GOAL_CHANGED", lambda: _change(engine, race, revision=1, priority="B"))
    _change(engine, race, priority="B")
    assert (item_row(engine, race).content["on"], item_row(engine, race).content["priority"]) == ("2027-06-20", "B")


def test_a_coachs_write_of_its_own_part_refuses_nothing_and_is_not_lost(engine, race):
    _coach_writes(engine, race, role="A day to enjoy.")
    put(engine, confirm=[race])
    _change(engine, race, revision=1, priority="B")
    content = item_row(engine, race).content
    assert (content["priority"], content["role"]) == ("B", "A day to enjoy.")


def test_a_revision_the_goal_never_had_is_refused(engine, race):
    _refused(engine, "GOAL_CHANGED", lambda: _change(engine, race, revision=9, priority="B"))


def test_a_race_moves_to_today_or_later_and_never_to_a_day_that_has_passed(engine, race):
    assert "Choose today or a later day" in _refused(
        engine, "GOAL_DAY_PAST", lambda: _change(engine, race, on="2026-11-24"))
    _change(engine, race, on="2026-11-25")
    tomorrow = CLOCK + dt.timedelta(days=1)
    _change(engine, race, title="Lakeside", clock=tomorrow)  # raced yesterday: its name can still be put right


def test_a_race_whose_day_has_passed_is_not_dropped_since_it_could_not_come_back(engine, race):
    on_the_day = dt.datetime(2027, 6, 12, 12, tzinfo=dt.UTC)
    before = state(engine)
    assert "Tell your coach how it went" in _refused(
        engine, "GOAL_DAY_PAST", lambda: _change(engine, race, dropped=True, clock=on_the_day + dt.timedelta(days=1)))
    assert state(engine) == before
    _change(engine, race, dropped=True, clock=on_the_day)
    assert item_row(engine, race).status == "dropped"


def test_what_belongs_to_a_race_is_refused_on_an_ongoing_goal(engine):
    habit, _ = create(engine, ONGOING_GOAL)
    for fields in ({"on": "2027-06-13"}, {"priority": "A"}, {"target_time_s": 3_600}):
        _refused(engine, "GOAL_INVALID", lambda fields=fields: _change(engine, habit, **fields))
    _change(engine, habit, title="Train four days a week")
    assert item_row(engine, habit).content["title"] == "Train four days a week"


@pytest.mark.parametrize("status", ["done", "did_not_finish", "did_not_start", "withdrawn"])
def test_a_goal_that_is_over_is_the_coachs_record(engine, status):
    with session_scope(engine) as s:
        seed_item(s, "i_goalover0001", {**RACE, "on": "2026-11-20", "status": status})
    _refused(engine, "GOAL_CLOSED", lambda: _change(engine, "i_goalover0001", title="Another name"))
    _refused(engine, "GOAL_CLOSED", lambda: _undo(engine, "i_goalover0001"))


def test_a_goal_recorded_afterwards_and_dropped_is_not_brought_back(engine):
    """The frozen guard's own rule (``frozen.refusal``), in the athlete's words."""
    with session_scope(engine) as s:
        seed_item(s, "i_goalafter001", {**RACE, "status": "dropped", "after_the_fact": True})
    _refused(engine, "GOAL_CLOSED", lambda: _change(engine, "i_goalafter001", dropped=False))


def test_a_goal_that_no_longer_reads_is_refused_and_no_crash(engine):
    """Stored before its format changed, so the Profile leaves it out; a page read before the deploy still shows it."""
    with session_scope(engine) as s:
        seed_stored(s, "i_goalold00001", {"kind": "goal", "status": "planned", "title": "Lakeside half"}, is_open=True)
    _refused(engine, "GOAL_INVALID", lambda: _change(engine, "i_goalold00001", title="Another name"))
    _refused(engine, "GOAL_NOT_UNDONE", lambda: _undo(engine, "i_goalold00001"))


@pytest.mark.parametrize("goal_id", ["i_goalabsent01", "i_note00000001", "not an id", "i_\x00"])
def test_what_is_no_goal_of_the_athletes_is_not_found(engine, goal_id):
    with session_scope(engine) as s:
        seed_item(s, "i_note00000001", MINIMAL["note"])
    _refused(engine, "NO_SUCH_GOAL", lambda: _change(engine, goal_id, revision=1, title="Another name"))


# ── dropped, and back ────────────────────────────────────────────────────────


def test_a_dropped_goal_keeps_everything_and_comes_back_as_it_was(engine, race):
    before = item_row(engine, race).content
    _change(engine, race, dropped=True)
    assert (item_row(engine, race).status, item_row(engine, race).is_open) == ("dropped", False)
    _change(engine, race, dropped=False)
    assert (item_row(engine, race).content, item_row(engine, race).is_open) == (before, True)
    assert [r.reason for r in revisions(engine, race)[1:]] == [
        "Dropped on the Profile.", "Brought back on the Profile."]


def test_a_race_whose_day_has_passed_comes_back_only_on_a_new_day(engine, race):
    _change(engine, race, dropped=True)
    after = dt.datetime(2027, 6, 20, 12, tzinfo=dt.UTC)
    _refused(engine, "GOAL_DAY_PAST", lambda: _change(engine, race, dropped=False, clock=after))
    _change(engine, race, dropped=False, on="2027-09-05", clock=after)
    assert (item_row(engine, race).status, item_row(engine, race).content["on"]) == ("planned", "2027-09-05")


def test_an_ongoing_goal_dropped_without_a_review_day_is_given_one_when_it_comes_back(engine):
    dropped = {name: value for name, value in ONGOING_GOAL.items() if name != "review_on"}
    with session_scope(engine) as s:
        seed_item(s, "i_goalhabit001", {**dropped, "status": "dropped"})
    _change(engine, "i_goalhabit001", dropped=False)
    row = item_row(engine, "i_goalhabit001")
    assert (row.status, row.content["review_on"], row.due_on) == ("planned", "2026-12-02", dt.date(2026, 12, 2))


# ── one added ────────────────────────────────────────────────────────────────


def test_an_added_race_states_what_the_athlete_said_and_nothing_for_the_coach(engine):
    goal_id = _add(engine, title="  Harbour 10 km ", on="2027-04-18", priority="B", target_time_s=2_700)
    row = item_row(engine, goal_id)
    stated = {name: value for name, value in row.content.items() if value not in (None, [], False)}
    assert stated == {"kind": "goal", "status": "planned", "goal_type": "event", "title": "Harbour 10 km",
                      "on": "2027-04-18", "priority": "B", "target_time_s": 2_700, "target": "not stated",
                      "role": "not stated"}
    (only,) = revisions(engine, goal_id)
    assert (only.author, only.reason, only.measures) == (APP, "Added on the Profile.", None)


def test_an_added_ongoing_goal_is_due_a_look_a_week_on(engine):
    row = item_row(engine, _add(engine, goal_type="performance", title="Ten pull-ups", target="From a full hang."))
    assert (row.content["goal_type"], row.content["on"], row.content["priority"], row.content["review_on"]) == (
        "performance", None, None, "2026-12-02")


def test_the_same_goal_is_not_added_twice_and_another_one_is(engine):
    fields = {"title": "Harbour 10 km", "on": "2027-04-18", "priority": "B"}
    first = _add(engine, **fields)
    assert _add(engine, **fields) == first and len(revisions(engine, first)) == 1
    assert _add(engine, **{**fields, "on": "2028-04-16"}) != first
    _change(engine, first, dropped=True)
    assert _add(engine, **fields) != first  # a dropped goal does not stand in for the one being added


@pytest.mark.parametrize("fields, code", [
    ({"title": "Yesterday's race", "on": "2026-11-24", "priority": "A"}, "GOAL_DAY_PAST"),
    ({"title": "A race with no day", "priority": "A"}, "GOAL_INVALID"),
    ({"title": "A race with no priority", "on": "2027-04-18"}, "GOAL_INVALID"),
    ({"title": "A habit on a day", "goal_type": "habit", "on": "2027-04-18"}, "GOAL_INVALID"),
])
def test_a_goal_that_cannot_stand_is_not_added(engine, fields, code):
    _refused(engine, code, lambda: _add(engine, **fields))


# ── taken back ───────────────────────────────────────────────────────────────


def test_undo_takes_back_the_athletes_own_change_and_can_itself_be_taken_back(engine, race):
    _change(engine, race, on="2027-06-13", target_time_s=18_600)
    _undo(engine, race)
    back = item_row(engine, race).content
    assert (back["on"], back["target_time_s"]) == ("2027-06-12", None)
    assert revisions(engine, race)[-1].reason == (
        "Undone on the Profile: day (was Sun 13 Jun 2027), target time (was 5:10:00).")
    _undo(engine, race)
    assert item_row(engine, race).content["on"] == "2027-06-13"


def test_undo_takes_back_a_coachs_change_of_the_athletes_part_and_keeps_its_own(engine, race):
    _coach_writes(engine, race, on="2027-06-20", role="A day to enjoy.")
    _undo(engine, race)
    content = item_row(engine, race).content
    assert (content["on"], content["role"]) == ("2027-06-12", "A day to enjoy.")


def test_undo_brings_back_a_goal_the_coach_dropped(engine, race):
    _coach_writes(engine, race, status="dropped")
    _undo(engine, race)
    assert (item_row(engine, race).status, revisions(engine, race)[-1].reason) == (
        "planned", "Brought back on the Profile.")


def test_undo_sent_again_undoes_nothing_more(engine, race):
    """The second request names the same revision: it is answered, and the undo is not undone."""
    _change(engine, race, on="2027-06-13")
    _undo(engine, race, revision=2)
    before = state(engine)
    _undo(engine, race, revision=2)
    assert state(engine) == before


def test_undo_of_what_was_changed_again_since_is_refused(engine, race):
    _change(engine, race, on="2027-06-13")
    _coach_writes(engine, race, on="2027-06-20")
    _refused(engine, "GOAL_CHANGED", lambda: _undo(engine, race, revision=2))


def test_a_goal_only_ever_written_once_has_nothing_to_undo(engine, race):
    _refused(engine, "GOAL_NOT_UNDONE", lambda: _undo(engine, race))
    _refused(engine, "GOAL_NOT_UNDONE", lambda: _undo(engine, race, revision=0))


# ── what the coach reads of it ───────────────────────────────────────────────


def test_a_change_moves_the_brief_token_and_a_refused_or_repeated_one_does_not(engine, race):
    """The token's stamp is the athlete's count of item revisions: a coach that read the plan before reads it again."""
    def stamp() -> int:
        with session_scope(engine) as s:
            return revision_count(s)

    first = stamp()
    _change(engine, race, revision=1, on="2027-06-13")
    assert stamp() == first + 1
    _change(engine, race, revision=1, on="2027-06-13")
    _refused(engine, "GOAL_DAY_PAST", lambda: _change(engine, race, on="2026-01-01"))
    assert stamp() == first + 1


def test_the_coach_can_write_the_goal_the_athlete_added_and_changed(engine):
    """What the athlete's write stores is an item like any other: the coach adds its own part to it."""
    goal_id = _add(engine, title="Harbour 10 km", on="2027-04-18", priority="B")
    _change(engine, goal_id, target_time_s=2_700)
    _coach_writes(engine, goal_id, role="Sharpens the run.", measures=[{"measure": "threshold", "anchor": "css"}])
    content = item_row(engine, goal_id).content
    assert (content["role"], content["target_time_s"]) == ("Sharpens the run.", 2_700)
    assert put(engine, new({**MINIMAL["goal"], "title": "One more"})).items[0].status == "created"
