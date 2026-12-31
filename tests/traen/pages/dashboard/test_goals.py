"""The Profile's goals (``traen.pages.dashboard.goals``): which goals, in what order, what each says and who changed it
last. How a measure prints is ``test_item_measures``'s. Made-up items only."""

from __future__ import annotations

import datetime as dt

import time_machine
from sqlalchemy import event, update
from sqlalchemy.engine import Engine

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL
from tests.traen.plan_items.item_writes import CLOCK, create, item_row, put
from tests.traen.plan_items.seed import seed_item
from traen.coach.items.goal_edit import change_goal
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.interactions.input_log import APP
from traen.pages.dashboard.cited import ID_TOKEN
from traen.pages.dashboard.goals import build_goals
from traen.plan.revision import item_token
from traen.schemas.goal_edits import GoalChanges

TODAY = dt.date(2026, 11, 25)
G_B, G_A, G_HABIT = "i_goal10k00001", "i_goalhalf0001", "i_goalhabit001"


def _goals(engine, *, as_of: dt.date = TODAY):
    with session_scope(engine) as s:
        return build_goals(s, as_of=as_of)


def _race(title: str, on: str, priority: str, **fields) -> dict:
    return {**MINIMAL["goal"], "title": title, "on": on, "priority": priority, **fields}


def _athlete_changes(engine, goal_id: str, **fields) -> None:
    with time_machine.travel(CLOCK, tick=False):
        change_goal(engine, goal_id, GoalChanges(revision=item_row(engine, goal_id).revision, **fields), author=APP)


def _dated(engine, goal_id: str, *days: dt.date) -> None:
    """The goal's revisions as written on ``days``, the first one's first: a revision's time is the database's clock
    (WORKLOG D136), which no test can set."""
    with session_scope(engine) as s:
        for revision, day in enumerate(days, start=1):
            s.execute(update(PlanItemRevision)
                      .where(PlanItemRevision.item_id == goal_id, PlanItemRevision.revision == revision)
                      .values(ts=dt.datetime.combine(day, dt.time(12), tzinfo=dt.UTC)))


def test_the_open_goals_in_order_each_with_what_it_aims_at_and_is_for(engine):
    """A race stands under the A race it leads to, though it comes first; the ongoing goals follow by review. A goal
    that is done is Memory's, and what the plan states nothing about is empty, never the store's "not stated"."""
    with session_scope(engine) as s:
        seed_item(s, G_A, {**MINIMAL["goal"], "title": "Half-distance triathlon", "on": "2027-06-13",
                           "target": "Bike at 78 to 80 % of FTP.", "role": "The season's main race."})
        seed_item(s, G_B, {**MINIMAL["goal"], "title": "10 km road race", "on": "2026-12-06", "priority": "B",
                           "target": "not stated", "role": "not stated"})
        seed_item(s, G_HABIT, {**ONGOING_GOAL, "review_on": "2026-12-01"})
        seed_item(s, "i_goaldone0001", {**MINIMAL["goal"], "status": "done", "title": "A race that was run"})
        seed_item(s, "i_phasebase002", MINIMAL["phase"])
    goals = _goals(engine)
    assert [(g.id, g.goal_type, g.on, g.priority, g.review_on, g.leads_to) for g in goals.goals] == [
        (G_A, "event", dt.date(2027, 6, 13), "A", None, None), (G_B, "event", dt.date(2026, 12, 6), "B", None, G_A),
        (G_HABIT, "habit", None, None, dt.date(2026, 12, 1), None)]
    assert [(g.target, g.role) for g in goals.goals[:2]] == [
        ("Bike at 78 to 80 % of FTP.", "The season's main race."), (None, None)]
    assert (goals.dropped, goals.goals_unreadable, goals.thresholds_note) == ([], 0, None)


def test_each_race_stands_under_the_first_a_race_on_or_after_its_day(engine):
    """Read off the days alone: a race on the A race's own day leads to it, one after the last A race to none."""
    races = {"i_racemarch001": ("2027-03-07", "C"), "i_racespring01": ("2027-04-18", "A"),
             "i_racesameday1": ("2027-04-18", "B"), "i_racemay00001": ("2027-05-23", "B"),
             "i_racesummer01": ("2027-08-15", "A"), "i_raceautumn01": ("2027-10-03", "B")}
    with session_scope(engine) as s:
        for goal_id, (on, priority) in reversed(races.items()):
            seed_item(s, goal_id, _race(goal_id, on, priority))
        seed_item(s, G_HABIT, ONGOING_GOAL)
    assert [(g.id, g.leads_to) for g in _goals(engine).goals] == [
        ("i_racespring01", None), ("i_racemarch001", "i_racespring01"), ("i_racesameday1", "i_racespring01"),
        ("i_racesummer01", None), ("i_racemay00001", "i_racesummer01"), ("i_raceautumn01", None), (G_HABIT, None)]


def test_a_season_without_an_a_race_is_its_races_by_day(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_racelater001", _race("Later", "2027-05-23", "B"))
        seed_item(s, "i_raceearly001", _race("Early", "2027-03-07", "C"))
    assert [(g.id, g.leads_to) for g in _goals(engine).goals] == [("i_raceearly001", None), ("i_racelater001", None)]


def test_a_goal_says_who_changed_it_last_what_it_was_and_whether_that_can_be_undone(engine):
    """Whoever made it: a coach that recorded what the athlete said, or the athlete here. A coach's change of its own
    part alone is no such change."""
    days = [dt.date(2026, 11, 2), dt.date(2026, 11, 9), dt.date(2026, 11, 16), dt.date(2026, 11, 23)]
    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", {**MINIMAL["phase"], "title": "Base two"})
    goal_id, token = create(engine, _race("Lakeside half", "2027-06-12", "A", target="Built on i_phasebase002."))
    _dated(engine, goal_id, *days[:1])
    added = _goals(engine).goals[0]
    assert added.revision == 1
    assert added.touched.model_dump() == {"by": "Your Claude", "on": days[0], "added": True, "was": [], "undo": False}

    content = _race("Lakeside half", "2027-06-13", "A", target="Finish strong.")
    put(engine, ({**content, "id": goal_id}, token))
    put(engine, ({**content, "id": goal_id, "role": "The main race."}, item_token(goal_id, 2)))
    _dated(engine, goal_id, *days[:3])
    touched = _goals(engine).goals[0].touched
    assert (touched.by, touched.on, touched.added, touched.undo) == ("Your Claude", days[1], False, True)
    assert [(was.label, was.text) for was in touched.was] == [
        ("Day", "Sat 12 Jun 2027"), ("Target", "Built on “Base two”.")]

    _athlete_changes(engine, goal_id, target_time_s=18_600)
    _dated(engine, goal_id, *days)
    goal = _goals(engine).goals[0]
    assert (goal.revision, goal.target_time_s, goal.touched.by, goal.touched.on) == (4, 18_600, "You", days[3])
    assert [(was.label, was.text) for was in goal.touched.was] == [("Target time", None)]
    assert _goals(engine, as_of=dt.date(2027, 6, 13)).goals[0].touched.undo  # the time, whatever the day


def test_a_change_of_day_is_not_offered_for_undo_once_the_day_before_it_has_passed(engine):
    goal_id, _ = create(engine, _race("Lakeside half", "2027-06-12", "A"))
    _athlete_changes(engine, goal_id, on="2027-06-13")
    assert _goals(engine, as_of=dt.date(2027, 6, 12)).goals[0].touched.undo
    assert not _goals(engine, as_of=dt.date(2027, 6, 13)).goals[0].touched.undo


def test_the_dropped_goals_that_can_come_back_say_who_dropped_them(engine):
    """A race while its day has not passed, and an ongoing goal; a withdrawn one was written in error and is not."""
    race, token = create(engine, _race("Lakeside half", "2027-06-12", "A"))
    habit, _ = create(engine, ONGOING_GOAL)
    put(engine, ({**_race("Lakeside half", "2027-06-12", "A"), "id": race, "status": "dropped"}, token))
    put(engine, ({**_race("Lakeside half", "2027-06-12", "A"), "id": race, "status": "dropped", "role": "Kept."},
                 item_token(race, 2)))
    _athlete_changes(engine, habit, dropped=True)
    _dated(engine, race, dt.date(2026, 11, 2), dt.date(2026, 11, 9), dt.date(2026, 11, 16))
    _dated(engine, habit, dt.date(2026, 11, 2), dt.date(2026, 11, 23))
    with session_scope(engine) as s:
        seed_item(s, "i_goalwithdrw1", {**MINIMAL["goal"], "status": "withdrawn"})
    goals = _goals(engine)
    assert goals.goals == []
    assert [(g.id, g.title, g.revision, g.by, g.dropped_on) for g in goals.dropped] == [
        (race, "Lakeside half", 3, "Your Claude", dt.date(2026, 11, 9)),
        (habit, "Train three days a week", 2, "You", dt.date(2026, 11, 23))]
    assert [g.id for g in _goals(engine, as_of=dt.date(2027, 6, 12)).dropped] == [race, habit]
    assert [g.id for g in _goals(engine, as_of=dt.date(2027, 6, 13)).dropped] == [habit]


def test_a_goals_text_reads_what_it_cites_in_words(engine):
    """A shown item by its title, a kind no page reads by its kind's word alone, never an id."""
    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", {**MINIMAL["phase"], "title": "Base 2"})
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "made-up private words"})
        seed_item(s, G_A, {**MINIMAL["goal"], "target": "Built on i_phasebase002.", "role": "As i_fact00000001 says."})
    (goal,) = _goals(engine).goals
    assert (goal.target, goal.role) == ("Built on “Base 2”.", "As a fact says.")
    assert not ID_TOKEN.search(goal.target + goal.role) and "private" not in goal.model_dump_json()


def test_an_open_goal_that_no_longer_parses_is_left_out_and_counted_a_closed_one_is_not(engine):
    with session_scope(engine) as s:
        seed_item(s, G_A, MINIMAL["goal"])
        s.add(PlanItem(id="i_goalbroken01", kind="goal", status="planned", is_open=True, due_on=None, week_key=None,
                       revision=1, content={**MINIMAL["goal"], "retired_field": "x"}))
        s.add(PlanItem(id="i_goalbroken02", kind="goal", status="dropped", is_open=False, due_on=None, week_key=None,
                       revision=1, content={**MINIMAL["goal"], "status": "dropped", "retired_field": "x"}))
    goals = _goals(engine)
    assert ([g.id for g in goals.goals], goals.dropped, goals.goals_unreadable) == ([G_A], [], 1)


def test_a_goal_with_no_revision_shows_without_its_last_change_and_takes_nothing_down(engine):
    """The write always cuts one; a row without any must not take the whole page with it."""
    with session_scope(engine) as s:
        seed_item(s, G_A, MINIMAL["goal"])
        for goal_id, status in (("i_goalnorev001", "planned"), ("i_goalnorev002", "dropped")):
            s.add(PlanItem(id=goal_id, kind="goal", status=status, is_open=status == "planned", due_on=None,
                           week_key=None, revision=1, content={**MINIMAL["goal"], "status": status}))
    goals = _goals(engine)
    assert {g.id: g.touched is None for g in goals.goals} == {G_A: False, "i_goalnorev001": True}
    assert goals.dropped == []


def test_the_reads_do_not_grow_with_the_goals(engine):
    """Four goals, each with a measure and a text that cites an item, and four dropped ones cost the statements one of
    each does."""
    def statements() -> int:
        seen: list[str] = []

        def note(_conn, _cursor, statement, *_rest) -> None:
            seen.append(statement)

        event.listen(Engine, "before_cursor_execute", note)
        try:
            assert _goals(engine).goals
        finally:
            event.remove(Engine, "before_cursor_execute", note)
        return len(seen)

    def add(number: int) -> None:
        with session_scope(engine) as s:
            seed_item(s, f"i_goalmany{number:04d}", {
                **MINIMAL["goal"], "role": "Built on i_phasebase002.",
                "measures": [{"measure": "longest_session", "sport": "bike"}]})
            seed_item(s, f"i_goaldrop{number:04d}", {**MINIMAL["goal"], "status": "dropped"})

    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", MINIMAL["phase"])
    add(1)
    one = statements()
    for number in (2, 3, 4):
        add(number)
    assert statements() == one
