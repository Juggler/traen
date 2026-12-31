"""What the athlete can do when has a kind of its own, so a plan rule that says it is refused, a restriction that does
is warned, and a fact takes no window (``checks.schedule_elsewhere``, ``checks.schedule_in_a_restriction``). The
sentences tried here are made up; the near misses are the limits the science review of the athlete's own week asked to
keep writable (2026-12-31): a gap between sessions, a session's cap, a test, a daily exercise, one sport's most."""

from __future__ import annotations

import pytest

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.item_writes import create, item_row, new, put, refused
from tests.traen.plan_items.seed import seed_item
from traen.coach.items.checks import schedule_elsewhere, schedule_in_a_restriction
from traen.db.session import session_scope
from traen.schemas.plan_items import NOT_STATED, parse_item

PLAN = {**MINIMAL["rule"], "sports": "all"}
RESTRICTION = {**PLAN, "rule_class": "restriction", "protects": "the evenings", "missing_report": NOT_STATED}

SCHEDULE = {
    "a most for some weekdays": "Mon-Thu at most 50 minutes, strength included.",
    "a dash of another width": "Mon–Thu 50 min, Sat 2:30 h.",
    "a session tied to a weekday": "Climbing every Friday, always an hour.",
    "weekdays by one word": "On weekdays there is only half an hour before work.",
    "the weekend": "Long sessions fit the weekend alone. Weekends hold 2.5 hours.",
    "a length written as a word's part": "A 45-minute swim on Wednesdays.",
    "no number": "One and a half hours on Sundays, never more.",
    "a second line": "Keep it simple\nTue 40 min",
    "a most for each day": "No more than 80 minutes a day in all.",
    "a daily cap": "Daily cap of 80 min.",
    "an hour and no amount": "Only an hour on Tuesdays.",
}
NOT_A_SCHEDULE = {
    "a gap before a day": "No hard run within 48 hours of Saturday's long ride.",
    "a gap after a day": "Easy only for 24 h after Sunday's long run.",
    "hours of rest": "At least 36 hours of rest around the Tuesday intervals.",
    "one session's cap": "No single run longer than 100 minutes.",
    "a test": "The Saturday test is ridden for 20 minutes, uncapped.",
    "a protocol": "The step protocol takes 30 minutes on Mondays.",
    "a daily exercise": "Calf raises every day, 10 minutes a day.",
    "a weekday with no length": "The left arm on Mondays, even pacing on Thursdays.",
    "a length with no day": "Written in full: 45, 60 or 75 minutes, in sets.",
    "words that spell a day": "He sat out 10 minutes in the sun.",
    "an amount an hour": "Take 60 g of carbohydrate an hour on Saturday's long ride.",
    "a rhythm": "One rep every 2 seconds, at the start of every block.",
}


def _said(rule: dict, before: dict | None = None):
    """What the check says of ``rule``: the refusal's code and the warnings' codes."""
    item = parse_item(rule)
    fault = schedule_elsewhere(item, before)
    return fault and fault.code, [w.code for w in schedule_in_a_restriction(item, before)]


@pytest.mark.parametrize("limit", SCHEDULE.values(), ids=SCHEDULE.keys())
def test_a_plan_rule_that_says_when_is_refused_and_a_restriction_warned(limit):
    assert _said({**PLAN, "limit": limit}) == ("SCHEDULE_ELSEWHERE", [])
    assert _said({**RESTRICTION, "limit": limit}) == (None, ["SCHEDULE_ELSEWHERE"])


@pytest.mark.parametrize("limit", NOT_A_SCHEDULE.values(), ids=NOT_A_SCHEDULE.keys())
def test_a_limit_on_training_itself_passes_in_either_class(limit):
    assert _said({**PLAN, "limit": limit}) == (None, [])
    assert _said({**RESTRICTION, "limit": limit}) == (None, [])


def test_the_title_is_read_and_the_reason_is_not():
    assert _said({**PLAN, "title": "Tue and Thu 50 min"})[0] == "SCHEDULE_ELSEWHERE"
    assert _said({**PLAN, "reason": "Weekdays hold 50 minutes."}) == (None, [])


@pytest.mark.parametrize("whose", [
    {"set_by": "clinician"}, {"set_by": NOT_STATED}, {"episode": "i_abcdefghij01"}, {"status": "lifted"},
], ids=["a clinician's", "nobody known's", "an injury's", "a lifted one"])
def test_another_setters_rule_an_injurys_and_a_lifted_one_are_not_read(whose):
    said = {"limit": SCHEDULE["a most for some weekdays"], **whose}
    assert _said({**PLAN, **said}) == (None, []) and _said({**RESTRICTION, **said}) == (None, [])


@pytest.mark.parametrize("sports, refused_for_it", [
    ("all", True), (NOT_STATED, True), (["run", "bike", "strength"], True), (["run"], False),
    (["run", "strength"], False),
], ids=str)
def test_a_most_for_each_day_is_the_weeks_only_when_it_holds_more_than_one_sport(sports, refused_for_it):
    limit = SCHEDULE["a most for each day"]
    assert (_said({**PLAN, "limit": limit, "sports": sports})[0] is not None) is refused_for_it


def test_a_stored_rule_is_read_only_where_its_words_change():
    rule = {**PLAN, "limit": SCHEDULE["a daily cap"]}
    assert _said({**rule, "review_on": "2027-02-01"}, before=rule) == (None, [])
    assert _said({**rule, "status": "lifted"}, before=rule) == (None, [])
    assert _said({**rule, "limit": "Daily cap of 85 min."}, before=rule)[0] == "SCHEDULE_ELSEWHERE"
    assert _said(rule, before={**rule, "status": "lifted"})[0] == "SCHEDULE_ELSEWHERE"


def test_the_write_refuses_with_the_way_out_and_quotes_no_more_than_a_few_words(engine):
    message = refused(engine, new({**PLAN, "limit": "Tue 40 minutes " + "and made-up words " * 20}),
                      code="SCHEDULE_ELSEWHERE")
    assert "Write it as a schedule item: time (" in message and "names its episode" in message
    assert "made-up words and made-up words" not in message


def test_the_write_lands_a_restriction_and_warns(engine):
    result = put(engine, new({**RESTRICTION, "limit": SCHEDULE["a daily cap"]}))
    assert [(w.code, w.path) for w in result.warnings] == [("SCHEDULE_ELSEWHERE", "limit")]
    assert item_row(engine, result.items[0].id).content["limit"] == SCHEDULE["a daily cap"]


def test_a_new_fact_takes_no_window_and_a_stored_one_keeps_its_own(engine):
    window = {"starts_on": "2026-11-24", "ends_on": "2026-11-30", "sports_closed": ["swim"]}
    message = refused(engine, new({**MINIMAL["fact"], "window": window}), code="SCHEDULE_ELSEWHERE")
    assert "dates (a trip, a closure)" in message
    with session_scope(engine) as s:
        seed_item(s, "i_oldwindow001", {**MINIMAL["fact"], "window": window})
    put(engine, ({**MINIMAL["fact"], "window": window, "id": "i_oldwindow001", "context": "said on the phone"},
                 "i:i_oldwindow001@1"))
    assert item_row(engine, "i_oldwindow001").content["window"]["sports_closed"] == ["swim"]


def test_the_same_week_as_a_schedule_item_is_written(engine):
    create(engine, {"kind": "schedule", "status": "standing", "schedule_type": "time",
                    "day_minutes": {"mon": 50, "tue": 50, "wed": 50, "thu": 50}})
