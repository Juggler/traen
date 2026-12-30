"""Goals without a race (``schemas.plan_items.GoalType``): what each type states, how one is done, and what the
write, the frozen guard, the brief, the dose and the block make of it. Made-up content only."""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from tests.traen.activity_fixtures import lifted_set
from tests.traen.plan_items.examples import I1, MINIMAL, ONGOING_GOAL
from tests.traen.plan_items.item_writes import CLOCK, TODAY, create, item_row, new, put, refused, revisions
from tests.traen.plan_items.measure_rows import seed_activity
from traen.analytics import plan_measures as pm
from traen.coach.assessments import brief_key_sessions
from traen.coach.block import block_rows, brief_block
from traen.coach.dose import brief_dose, goal_line
from traen.coach.items import checks, frozen
from traen.coach.items.brief import build_brief
from traen.coach.items.write import envelope_for
from traen.db.session import session_scope
from traen.enums import SportType
from traen.plan.items_read import open_goals
from traen.schemas import plan_items as pi

DONE = {**ONGOING_GOAL, "status": "done", "on": "2026-11-20", "outcome": "nine of the last ten weeks held three days"}


def _goal(**fields) -> pi.GoalFormat:
    return pi.parse_item({**ONGOING_GOAL, **fields})


def _faulty(content: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        pi.parse_item(content)
    return str(caught.value)


# ── the format ───────────────────────────────────────────────────────────────


def test_a_goal_stored_before_the_types_is_an_event():
    item = pi.parse_item(MINIMAL["goal"])
    assert (item.goal_type, item.ongoing) == ("event", False)
    assert envelope_for(item).due_on == dt.date(2026, 12, 6)


def test_an_event_states_its_day_and_priority_and_nothing_of_an_ongoing_goal():
    for name in ("on", "priority"):
        said = _faulty({k: v for k, v in MINIMAL["goal"].items() if k != name})
        assert f"an event states its {name}" in said and "goal_type" in said
    for extra in ({"review_on": "2026-12-01"}, {"outcome": "ran it"}, {"rests_on": I1}):
        assert "belong to an ongoing goal" in _faulty({**MINIMAL["goal"], **extra})


@pytest.mark.parametrize("goal_type", ["performance", "skill", "habit", "maintenance"])
def test_an_ongoing_goal_has_a_review_day_and_no_race_field(goal_type):
    item = _goal(goal_type=goal_type)
    assert item.ongoing and envelope_for(item).due_on == dt.date(2027, 1, 6)
    for extra in ({"priority": "B"}, {"course": "flat"}, {"activity_key": "1"}):
        assert "belong to an event" in _faulty({**ONGOING_GOAL, "goal_type": goal_type, **extra})
    assert "belongs to an event" in _faulty({**ONGOING_GOAL, "goal_type": goal_type, "status": "did_not_start"})


def test_a_planned_ongoing_goal_waits_for_its_review_and_a_done_one_says_when():
    assert "states review_on" in _faulty({k: v for k, v in ONGOING_GOAL.items() if k != "review_on"})
    assert "stated once it is done" in _faulty({**ONGOING_GOAL, "on": "2027-01-06"})
    assert "states on" in _faulty({k: v for k, v in DONE.items() if k != "on"})
    assert envelope_for(pi.parse_item(DONE)).due_on is None
    assert _goal(status="dropped", review_on=None).on is None


def test_what_the_coach_develops_stands_apart_from_the_goal():
    item = _goal(supports=[{"capability": "an easy hour", "why": "made-up reason"}])
    assert [s.capability for s in item.supports] == ["an easy hour"]
    _faulty({**ONGOING_GOAL, "supports": [{"capability": "x"}]})
    _faulty({**ONGOING_GOAL, "supports": [{"capability": "x", "why": "y"}] * 7})
    long = _goal(supports=[{"capability": "x" * 121, "why": "y"}])
    assert [(f.path, f.fault) for f in pi.text_faults(long)] == [("supports.0.capability", "over_cap")]


# ── done on evidence ─────────────────────────────────────────────────────────


def test_an_ongoing_goal_is_done_on_an_outcome(engine):
    without = {k: v for k, v in DONE.items() if k != "outcome"}
    assert "states its outcome" in refused(engine, new(without), code="VERDICT_NO_EVIDENCE")
    assert checks.required_texts(pi.parse_item(MINIMAL["goal"] | {"status": "done"})) is None  # an event needs none
    create(engine, DONE)


def test_a_goal_is_not_reached_on_a_day_to_come(engine):
    refused(engine, new({**DONE, "on": "2026-11-26"}), code="FORMAT")
    create(engine, {**DONE, "on": TODAY.isoformat()})


def test_a_skill_is_done_on_the_athletes_own_word(engine):
    skill = {**DONE, "goal_type": "skill", "title": "Breathe to both sides", "measures": []}
    assert "rests_on names the fact" in refused(engine, new(skill), code="VERDICT_NO_EVIDENCE")
    clinician, _ = create(engine, {**MINIMAL["fact"], "said_by": "clinician"})
    assert "the athlete's own word" in refused(engine, new({**skill, "rests_on": clinician}),
                                               code="VERDICT_NO_EVIDENCE")
    note, _ = create(engine, MINIMAL["note"])
    assert "not a fact" in refused(engine, new({**skill, "rests_on": note}), code="VERDICT_NO_EVIDENCE")
    refused(engine, new({**skill, "rests_on": I1}), code="UNKNOWN_ID")
    said, _ = create(engine, {**MINIMAL["fact"], "quote": "both sides all of today's swim, no thinking"})
    create(engine, {**skill, "rests_on": said})


def test_a_goal_recorded_afterwards_never_reopens():
    before = pi.canonical(pi.parse_item({**DONE, "after_the_fact": True}))
    assert frozen.after_the_fact_refusal(before, kind="goal", today=TODAY) is None
    planned = {**before, "status": "planned", "on": None, "review_on": "2027-01-06"}
    assert "never reopens" in frozen.refusal(before, planned, kind="goal", today=TODAY)
    dropped = {**before, "status": "dropped", "on": None}
    assert frozen.refusal(before, dropped, kind="goal", today=TODAY) is None


def test_moving_a_review_day_marks_no_week(engine):
    """An ongoing goal puts no day on the plan, so no week was written for its day; an event does."""
    put(engine, new({**MINIMAL["week"], "week": "2026-W49"}))
    goal, token = create(engine, ONGOING_GOAL)
    assert put(engine, ({**ONGOING_GOAL, "id": goal, "review_on": "2026-12-02"}, token)).dependants == []
    token = f"i:{goal}@2"
    raced = {**MINIMAL["goal"], "id": goal, "on": "2026-12-05"}
    assert [d.kind for d in put(engine, (raced, token)).dependants] == ["week"]


# ── what the coach reads ─────────────────────────────────────────────────────


def _brief(engine, *, today: dt.date = TODAY) -> str:
    with session_scope(engine) as s:
        return build_brief(s, today=today, measure_reader=pm.print_measure, dose_reader=brief_dose,
                           block_reader=brief_block, key_reader=brief_key_sessions).text


def _goals_part(text: str) -> list[str]:
    return text.split("== goals ==\n")[1].split("\n\n==")[0].splitlines()


def test_the_brief_prints_the_events_first_and_names_no_phase_for_an_ongoing_goal(engine):
    ongoing, _ = create(engine, {**ONGOING_GOAL, "supports": [{"capability": "an easy hour", "why": "made up"}]})
    event, _ = create(engine, {**MINIMAL["goal"], "priority": "C"})
    lines = _goals_part(_brief(engine))
    assert lines[0].startswith(f"{event} goal C · 2026-12-06 · ")
    at = next(i for i, line in enumerate(lines) if line.startswith(ongoing))
    assert lines[at] == f"{ongoing} goal habit · review 2027-01-06 · Train three days a week"
    assert "supports: an easy hour: made up" in lines[at:]
    text = _brief(engine)
    assert f"{event} goal on 2026-12-06 lies in no phase" in text and f"{ongoing} goal on" not in text


def test_a_review_day_falls_due(engine):
    ongoing, _ = create(engine, {**ONGOING_GOAL, "review_on": "2026-11-25"})
    assert f"2026-11-25 {ongoing} goal review · Train three days a week" in _brief(engine)


def test_an_ongoing_goal_is_read_from_where_it_began(engine):
    """Three weeks of three days before the goal, set on Monday 2 November; two whole weeks of it since kept and
    one short. The count is the goal's, and a later write moves the last write and never the beginning."""
    with session_scope(engine) as s:
        for monday, days in ((dt.date(2026, 10, 12), 3), (dt.date(2026, 10, 19), 3), (dt.date(2026, 10, 26), 3),
                             (dt.date(2026, 11, 2), 3), (dt.date(2026, 11, 9), 2), (dt.date(2026, 11, 16), 4)):
            for n in range(days):
                seed_activity(s, day=monday + dt.timedelta(days=n))
    clock = dt.datetime(2026, 11, 2, 12, 0, tzinfo=dt.UTC)
    outcome = put(engine, new(ONGOING_GOAL), clock=clock).items[0]
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  weekly_sessions")]
    assert line.startswith("  weekly_sessions all, at least 3 days a week: "
                           "began 3 of 3 whole weeks held at least 3 days (2026-11-02) · now "
                           "2 of 3 whole weeks held at least 3 days; from 2026-W45 days 3 2 4, sessions 3 2 4")
    assert "2026-W46 short, no plan stored" in line
    later = dt.datetime(2026, 11, 16, 12, 0, tzinfo=dt.UTC)
    put(engine, ({**ONGOING_GOAL, "id": outcome.id, "review_on": "2027-02-01"}, outcome.base_revision), clock=later)
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  weekly_sessions")]
    assert "began 3 of 3 whole weeks held at least 3 days (2026-11-02) · last write 1 of 2 whole weeks" in line
    assert len(revisions(engine, outcome.id)) == 2


def test_a_best_from_before_the_goal_is_no_progress(engine):
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 10, 20), sport=SportType.STRENGTH,
                      strength_sets=[lifted_set(1, None, 9, title="Pull-up", exercise="pull_up")])
    goal = {**ONGOING_GOAL, "goal_type": "performance", "title": "Ten pull-ups",
            "measures": [{"measure": "exercise_best", "exercise": "pull_up"}]}
    put(engine, new(goal), clock=dt.datetime(2026, 10, 26, 12, 0, tzinfo=dt.UTC))
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  exercise_best")]
    assert line == ("  exercise_best pull_up: began best 9 reps (2026-10-20, 2 left); logged on 1 day (2026-10-26) · "
                    "now nothing newer than the beginning (its evidence is from 2026-10-20)")
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 11, 20), sport=SportType.STRENGTH,
                      strength_sets=[lifted_set(1, None, 7, title="Pull-up", exercise="pull_up", left=None)])
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  exercise_best")]
    assert line.endswith("now best 7 reps (2026-11-20); logged on 1 day")


def test_the_first_value_there_was_is_the_beginning_and_never_progress_too(engine):
    """Set on 1 October with nothing logged; nine pull-ups on the 10th; the goal written again on the 12th."""
    goal = {**ONGOING_GOAL, "goal_type": "performance", "title": "Ten pull-ups",
            "measures": [{"measure": "exercise_best", "exercise": "pull_up"}]}
    outcome = put(engine, new(goal), clock=dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.UTC)).items[0]
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 10, 10), sport=SportType.STRENGTH,
                      strength_sets=[lifted_set(1, None, 9, title="Pull-up", exercise="pull_up", left=None)])
    put(engine, ({**goal, "id": outcome.id, "review_on": "2027-02-01"}, outcome.base_revision),
        clock=dt.datetime(2026, 10, 12, 12, 0, tzinfo=dt.UTC))
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  exercise_best")]
    assert line == ("  exercise_best pull_up: began best 9 reps (2026-10-10); logged on 1 day (2026-10-12) · "
                    "now nothing newer than the beginning (its evidence is from 2026-10-10)")


@pytest.mark.parametrize(("set_on", "says"), [
    (dt.date(2026, 11, 10), "now none better since the beginning (the best is from 2026-11-05)"),
    # The longest of 30 days, 27 October on: the goal is older than what it reads.
    (dt.date(2026, 10, 1), "now the best from 2026-10-27, not of the whole time since: "),
])
def test_a_best_says_how_far_it_reaches(engine, set_on, says):
    """Two runs, the longer one first: the measure holds its best alone, so a later shorter run is not in it."""
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 9, 20), minutes=50)
        seed_activity(s, day=dt.date(2026, 11, 5), minutes=120)
        seed_activity(s, day=dt.date(2026, 11, 20), minutes=60)
    goal = {**ONGOING_GOAL, "goal_type": "performance", "title": "Run for two hours",
            "measures": [{"measure": "longest_session", "sport": "run"}]}
    put(engine, new(goal), clock=dt.datetime(set_on.year, set_on.month, set_on.day, 12, 0, tzinfo=dt.UTC))
    (line,) = [x for x in _goals_part(_brief(engine)) if x.startswith("  longest_session")]
    assert says in line


def test_an_ongoing_goal_with_no_measure_says_so(engine):
    create(engine, {**ONGOING_GOAL, "goal_type": "skill", "title": "Breathe to both sides", "measures": []})
    assert _goals_part(_brief(engine))[-1] == "  no measure named"


def test_the_dose_names_the_ongoing_goals_and_the_block_only_events(engine):
    ongoing, _ = create(engine, ONGOING_GOAL)
    with session_scope(engine) as s:
        goals = open_goals(s)
    assert goal_line(goals, TODAY) == f"no event ahead; ongoing: {ongoing} habit Train three days a week"
    event, _ = create(engine, MINIMAL["goal"])
    with session_scope(engine) as s:
        goals = open_goals(s)
    assert [g.id for g in goals] == [event, ongoing]
    assert goal_line(goals, TODAY) == f"{event} A 2026-12-06 Autumn 10k (1w 4d); ongoing: {ongoing} habit"
    many = [*goals, *(g.model_copy(update={"id": f"i_ongoing0000{n}"}) for n, g in enumerate([goals[1]] * 3))]
    assert goal_line(many, TODAY).endswith("i_ongoing00001 habit +1")
    rows = block_rows(["2026-W49", "2027-W01"], today=TODAY, items={}, goals=goals, planned={}, done={})
    assert [row["goal"] for row in rows] == [f"{event} A", "-"]


def test_the_write_lands_an_ongoing_goal_with_its_stamp(engine):
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 11, 16))
    outcome = put(engine, new(ONGOING_GOAL), clock=CLOCK).items[0]
    row = item_row(engine, outcome.id)
    assert (row.due_on, row.is_open) == (dt.date(2027, 1, 6), True)
    value = outcome.measures["values"][0]["value"]
    assert (value["available"], [w["iso_week"] for w in value["whole"]]) == (True, ["2026-W47"])
