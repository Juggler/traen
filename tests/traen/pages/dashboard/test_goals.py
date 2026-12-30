"""The Profile's goals (``traen.pages.dashboard.goals``): which goals, in what order, and what each says. How a
measure prints is ``test_item_measures``'s. Made-up items only."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL
from tests.traen.plan_items.seed import seed_item
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.pages.dashboard.cited import ID_TOKEN
from traen.pages.dashboard.goals import build_goals

TODAY = dt.date(2026, 11, 25)
G_B, G_A, G_HABIT = "i_goal10k00001", "i_goalhalf0001", "i_goalhabit001"


def _goals(engine):
    with session_scope(engine) as s:
        return build_goals(s, as_of=TODAY)


def test_the_open_goals_in_order_each_with_what_it_aims_at_and_is_for(engine):
    """The events by day, then the ongoing ones by review: the Plan's own order. A goal that is done or
    dropped is Memory's, and what the plan states nothing about is empty, never the store's "not stated"."""
    with session_scope(engine) as s:
        seed_item(s, G_A, {**MINIMAL["goal"], "title": "Half-distance triathlon", "on": "2027-06-13",
                           "target": "Bike at 78 to 80 % of FTP.", "role": "The season's main race."})
        seed_item(s, G_B, {**MINIMAL["goal"], "title": "10 km road race", "on": "2026-12-06", "priority": "B",
                           "target": "not stated", "role": "not stated"})
        seed_item(s, G_HABIT, {**ONGOING_GOAL, "review_on": "2026-12-01"})
        seed_item(s, "i_goaldropped1", {**MINIMAL["goal"], "status": "dropped", "title": "A dropped goal"})
        seed_item(s, "i_phasebase002", MINIMAL["phase"])
    goals = _goals(engine)
    assert [(g.id, g.goal_type, g.on, g.priority, g.review_on) for g in goals.rows] == [
        (G_B, "event", dt.date(2026, 12, 6), "B", None), (G_A, "event", dt.date(2027, 6, 13), "A", None),
        (G_HABIT, "habit", None, None, dt.date(2026, 12, 1))]
    assert [(g.target, g.role) for g in goals.rows[:2]] == [
        (None, None), ("Bike at 78 to 80 % of FTP.", "The season's main race.")]
    assert (goals.unreadable, goals.thresholds_note) == (0, None)


def test_a_goals_text_reads_what_it_cites_in_words(engine):
    """A shown item by its title, a kind no page reads by its kind's word alone, never an id."""
    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", {**MINIMAL["phase"], "title": "Base 2"})
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "made-up private words"})
        seed_item(s, G_A, {**MINIMAL["goal"], "target": "Built on i_phasebase002.", "role": "As i_fact00000001 says."})
    (goal,) = _goals(engine).rows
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
    assert ([g.id for g in goals.rows], goals.unreadable) == ([G_A], 1)


def test_the_reads_do_not_grow_with_the_goals(engine):
    """Four goals, each with a measure and a text that cites an item, cost the statements one does."""
    def statements() -> int:
        seen: list[str] = []

        def note(_conn, _cursor, statement, *_rest) -> None:
            seen.append(statement)

        event.listen(Engine, "before_cursor_execute", note)
        try:
            assert _goals(engine).rows
        finally:
            event.remove(Engine, "before_cursor_execute", note)
        return len(seen)

    def add(number: int) -> None:
        with session_scope(engine) as s:
            seed_item(s, f"i_goalmany{number:04d}", {
                **MINIMAL["goal"], "role": "Built on i_phasebase002.",
                "measures": [{"measure": "longest_session", "sport": "bike"}]})

    with session_scope(engine) as s:
        seed_item(s, "i_phasebase002", MINIMAL["phase"])
    add(1)
    one = statements()
    for number in (2, 3, 4):
        add(number)
    assert statements() == one
