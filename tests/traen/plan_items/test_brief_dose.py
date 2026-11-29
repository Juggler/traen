"""The brief's dose part (review item 2, WORKLOG D199): second, never cut, the write answer's facts.

Part 2 prints the state and this ISO week's and the next's dose, as ``put_sessions`` answers them
(``traen.coach.dose.brief_dose``), in the never-cut part, at any budget; part 7 keeps the week items'
role, hours and intent and prints no minutes; a dose read that raises leaves the brief whole with one
line in its place, logged by the exception's type alone, and a fallback then says the week items'
role and hours went too. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text
from structlog.testing import capture_logs

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.analytics import plan_measures as pm
from traen.coach.dose import brief_dose
from traen.coach.items.brief import DEFAULT_CHARS, DOSE_UNREAD, LEFT_OUT, LEFT_OUT_NO_DOSE, MIN_CHARS, build_brief
from traen.db.session import session_scope

#: Wednesday of 2026-W48; the next ISO week is 2026-W49.
TODAY = dt.date(2026, 11, 25)
SECRET = "Quokka-Zebra-5518-in-an-error"


def _weeks() -> None:
    """A run and a ride this week, two runs next week, and a week item for this one."""
    seed_week(week_yaml("2026-W48", [
        endurance_session(sport="run", day="mon", minutes=45, workout_type="easy", sid="s_dosebrief1", title="Easy"),
        endurance_session(sport="bike", day="sat", minutes=90, workout_type="endurance", sid="s_dosebrief2"),
    ]))
    seed_week(week_yaml("2026-W49", [
        endurance_session(sport="run", day="tue", minutes=50, workout_type="easy", sid="s_dosebrief3"),
        endurance_session(sport="run", day="sun", minutes=80, workout_type="long", sid="s_dosebrief4"),
    ]))


def _brief(engine, *, max_chars: int = DEFAULT_CHARS, dose_reader=brief_dose):
    with session_scope(engine) as s:
        return build_brief(s, max_chars=max_chars, today=TODAY, measure_reader=pm.print_measure,
                           dose_reader=dose_reader)


def _section(brief, title: str) -> str:
    return brief.text.split(f"== {title} ==\n", 1)[1].split("\n\n== ", 1)[0]


def _big_plan(engine) -> None:
    with session_scope(engine) as s:
        seed_item(s, "i_dosephase001", {**MINIMAL["phase"], "method": {"run": "made up method words " * 200}})
        seed_item(s, "i_doseweek0001", {**MINIMAL["week"], "week": "2026-W48", "intent": "made up intent " * 30})
        for n in range(30):
            seed_item(s, f"i_dosenote{n:04d}", {**MINIMAL["note"], "title": f"Note {n} " + "made up " * 10})


@pytest.mark.parametrize("max_chars", [MIN_CHARS, DEFAULT_CHARS])
def test_the_dose_part_comes_second_and_is_never_cut(engine, max_chars):
    _weeks()
    _big_plan(engine)
    brief = _brief(engine, max_chars=max_chars)
    headings = [line for line in brief.text.splitlines() if line.startswith("== ")]
    assert headings[:3] == ["== training dose ==", "== due and waiting ==", "== rules in force and open episodes =="]
    with session_scope(engine) as s:
        expected = "\n".join(brief_dose(s, today=TODAY))
    # Whole, as the write answer's renderer prints it, inside the never-cut part.
    assert _section(brief, "training dose") == expected
    assert brief.text.index("== training dose ==") + len(expected) < brief.fixed_chars
    assert "2026-W48 this week: " in expected and "2026-W49 next week: " in expected
    assert "\nsports:\nsport\tsessions\tplanned_min\tplanned_load" in expected
    assert expected.startswith("goal: ") and "\nabsorbed_28d:" in expected
    if max_chars == MIN_CHARS:
        assert brief.cut, "the budget made cuts, and none reached the dose part"


def test_this_week_and_next_keeps_role_hours_and_intent_and_prints_no_minutes(engine):
    _weeks()
    with session_scope(engine) as s:
        seed_item(s, "i_doseweek0001", {**MINIMAL["week"], "week": "2026-W48", "intent": "made up intent"})
        seed_item(s, "i_dosefact0001", {**MINIMAL["fact"], "quote": "made up window words",
                                        "window": {"starts_on": "2026-11-30", "ends_on": "2026-12-02",
                                                   "sports_closed": ["run"]}})
    brief = _brief(engine, max_chars=24_000)
    weeks = _section(brief, "this week and next")
    assert weeks.startswith("2026-W48 this week: i_doseweek0001 hold")
    assert "intent: made up intent" in weeks and "2026-W49 next week: no week item" in weeks
    assert "window 2026-11-30 to 2026-12-02, closed: run · i_dosefact0001 fact" in weeks
    for number_word in (" min", "planned load", "sessions ", "done so far"):
        assert number_word not in weeks, number_word
    # The numbers are the dose part's, once.
    assert "\nrun\t2\t130\t" in _section(brief, "training dose")


def _raises_a_value_error(session, *, today):
    raise ValueError(f"a stored title {SECRET}")


def _raises_in_the_database(session, *, today):
    session.execute(text("SELECT no_such_column FROM plan_items"))


@pytest.mark.parametrize("reader", [_raises_a_value_error, _raises_in_the_database], ids=["python", "database"])
def test_a_dose_read_that_raises_leaves_the_brief_with_one_line_logged_by_type(engine, reader):
    _weeks()
    with session_scope(engine) as s:
        seed_item(s, "i_doserule0001", {**MINIMAL["rule"], "title": "Made up rule"})
    whole = _brief(engine)
    with capture_logs() as logs:
        brief = _brief(engine, dose_reader=reader)
    assert _section(brief, "training dose") == DOSE_UNREAD
    # The rest of the brief stands: the same parts, read on after the failure.
    assert [line for line in brief.text.splitlines() if line.startswith("== ")] == [
        line for line in whole.text.splitlines() if line.startswith("== ")]
    assert "i_doserule0001" in _section(brief, "rules in force and open episodes")
    assert _section(brief, "index") == _section(whole, "index")
    (logged,) = [entry for entry in logs if entry["event"] == "plan_brief dose read failed"]
    assert logged["error_type"] in ("ValueError", "ProgrammingError")
    assert set(logged) == {"event", "log_level", "error_type"}
    assert SECRET not in repr(logs)


def test_a_fallback_after_a_dose_read_that_raised_says_the_week_items_roles_went_too(engine):
    _weeks()
    _big_plan(engine)
    with session_scope(engine) as s:  # rules in force enough to take the never-cut part past the least budget
        for n in range(5):
            seed_item(s, f"i_doserule{n:04d}", {**MINIMAL["rule"], "title": f"Made up rule {n}",
                                                "review_on": "standing", "limit": "made up limit words " * 25,
                                                "reason": "made up why " * 40})
    read = _brief(engine, max_chars=MIN_CHARS)
    unread = _brief(engine, max_chars=MIN_CHARS, dose_reader=_raises_a_value_error)
    assert "the rest to the index counts" in read.cut and "the rest to the index counts" in unread.cut
    # Read, the roles and hours stand in the dose part; unread, nothing in the brief prints them.
    assert LEFT_OUT in read.text.split("\n\n")[0] and "2026-W48 this week: i_doseweek0001 hold" in read.text
    assert LEFT_OUT_NO_DOSE in unread.text.split("\n\n")[0] and LEFT_OUT not in unread.text
    assert "the week items (role, hours, intent)" in LEFT_OUT_NO_DOSE
    assert "i_doseweek0001 hold" not in unread.text
