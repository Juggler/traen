"""What belongs to another kind (``checks.wrong_kind``): a rule the athlete set for themselves, and a fact's window. And
what is written and warned: a rule whose setter nobody stated (``checks.setter_not_stated``), and a limit or a
preference that may say what the athlete can do when (``checks.schedule_in_a_profile``). The sentences tried here are
made up; the near misses are the ones the science review of the
athlete's own week asked to keep writable (2026-12-31): a gap between sessions, a session's cap, a test, a daily
exercise, one sport's most."""

from __future__ import annotations

import pytest

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.item_writes import create, item_row, new, put, refused
from tests.traen.plan_items.seed import seed_item
from traen.coach.items.checks import schedule_in_a_profile, setter_not_stated, wrong_kind
from traen.db.session import session_scope
from traen.plan.revision import item_token
from traen.schemas.plan_items import NOT_STATED, parse_item

EPISODE = "i_abcdefghij01"
OWN_RULE = {**MINIMAL["rule"], "set_by": "athlete", "episode": None}
RESTRICTION = {**OWN_RULE, "rule_class": "restriction", "protects": "the calf", "missing_report": NOT_STATED}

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
    "one sport's most": "At most 60 minutes of running a day.",
    "a test": "The Saturday test is ridden for 20 minutes, uncapped.",
    "a protocol": "The step protocol takes 30 minutes on Mondays.",
    "a daily exercise": "Calf raises every day, 10 minutes a day.",
    "a weekday with no length": "The left arm on Mondays, even pacing on Thursdays.",
    "a length with no day": "Written in full: 45, 60 or 75 minutes, in sets.",
    "words that spell a day": "He sat out 10 minutes in the sun.",
    "an amount an hour": "Take 60 g of carbohydrate an hour on Saturday's long ride.",
    "a rhythm": "One rep every 2 seconds, at the start of every block.",
}


# ── a rule ───────────────────────────────────────────────────────────────────


def _code(content: dict, before: dict | None = None) -> str | None:
    fault = wrong_kind(parse_item(content), before)
    return fault and fault.code


@pytest.mark.parametrize("rule", [OWN_RULE, RESTRICTION], ids=["plan", "restriction"])
def test_a_rule_is_an_injurys_an_illnesss_or_a_clinicians(rule):
    """The athlete's own word they can read and change, and a rule is neither."""
    assert _code(rule) == "WRONG_KIND"
    assert _code({**rule, "episode": EPISODE}) is None
    assert _code({**rule, "set_by": "clinician"}) is None


def test_a_rule_stored_before_it_had_a_kind_is_reviewed_and_lifted_as_it_stands():
    assert _code({**OWN_RULE, "review_on": "2027-02-01", "reason": "asked again"}, before=OWN_RULE) is None
    assert _code({**OWN_RULE, "status": "lifted"}, before=OWN_RULE) is None
    for change in ({"limit": "flat routes only"}, {"title": "Hills"}):
        assert _code({**OWN_RULE, **change}, before=OWN_RULE) == "WRONG_KIND", change
    for was in ({"status": "lifted"}, {"episode": EPISODE}, {"set_by": "clinician"}):
        assert _code(OWN_RULE, before={**OWN_RULE, **was}) == "WRONG_KIND", was


def test_the_write_refuses_it_and_names_the_way_by_an_episode_before_the_athletes_own_kinds(engine):
    """A limit kept because something hurts belongs to the injury, which has the day it is looked at again (E-S23)."""
    message = refused(engine, new(OWN_RULE), code="WRONG_KIND")
    episode, own = message.index("write the fact, then the episode, then this rule"), message.index("a profile item")
    assert episode < own < message.index("a schedule item (time, fixed, dates)")


def _injury(engine, **episode) -> None:
    with session_scope(engine) as s:
        seed_item(s, "i_bbbbbbbbbbb2", MINIMAL["fact"])
        seed_item(s, EPISODE, {**MINIMAL["episode"], **episode})


def test_the_write_takes_a_rule_that_names_its_injury(engine):
    _injury(engine)
    rule_id, _ = create(engine, {**OWN_RULE, "episode": EPISODE})
    assert item_row(engine, rule_id).content["episode"] == EPISODE


def test_what_a_rule_names_as_its_episode_is_an_injury_or_an_illness_that_was_not_withdrawn(engine):
    """Else any id at all would take a limit of the athlete's own past the check."""
    _injury(engine, status="withdrawn")
    for named, said in (("i_bbbbbbbbbbb2", "is of kind fact, not an injury or an illness"), (EPISODE, "was withdrawn")):
        assert said in refused(engine, new({**OWN_RULE, "episode": named}), code="UNKNOWN_ID")
    # One stored under an injury withdrawn since is lifted, and reviewed, as it stands.
    with session_scope(engine) as s:
        seed_item(s, "i_oldrule00001", {**OWN_RULE, "episode": EPISODE})
    for revision, change in ((1, {"review_on": "2027-02-01"}), (2, {"status": "lifted"})):
        put(engine, ({**OWN_RULE, "episode": EPISODE, **change, "id": "i_oldrule00001"},
                     item_token("i_oldrule00001", revision)))
    assert item_row(engine, "i_oldrule00001").status == "lifted"


def _asked(before: dict | None = None, **rule) -> list[tuple[str, str]]:
    found = setter_not_stated(parse_item({**RESTRICTION, "set_by": NOT_STATED, **rule}), before)
    return [(w.code, w.path) for w in found]


def test_a_rule_whose_setter_nobody_stated_is_written_and_asked_about(engine):
    """A refusal would keep a protection out, or have the setter guessed: what is unknown is not the athlete's own."""
    result = put(engine, new({**RESTRICTION, "set_by": NOT_STATED}))
    (warning,) = result.warnings
    assert (warning.code, warning.path) == ("SETTER_NOT_STATED", "set_by")
    assert "ask, and keep the limit until you know" in warning.message
    assert _asked(set_by="clinician") == _asked(episode=EPISODE) == _asked(status="lifted") == []
    stored = {**RESTRICTION, "set_by": NOT_STATED}
    assert _asked(before=stored, review_on="2027-02-01") == []  # asked when it was written
    assert _asked(before={**stored, "set_by": "athlete"}) == [("SETTER_NOT_STATED", "set_by")]


# ── a fact's window ──────────────────────────────────────────────────────────


def test_a_new_fact_takes_no_window_and_a_stored_one_keeps_its_own(engine):
    window = {"starts_on": "2026-11-24", "ends_on": "2026-11-30", "sports_closed": ["swim"]}
    message = refused(engine, new({**MINIMAL["fact"], "window": window}), code="WRONG_KIND")
    assert "a schedule item (dates: a trip, a closure)" in message
    with session_scope(engine) as s:
        seed_item(s, "i_oldwindow001", {**MINIMAL["fact"], "window": window})
    put(engine, ({**MINIMAL["fact"], "window": window, "id": "i_oldwindow001", "context": "said on the phone"},
                 item_token("i_oldwindow001", 1)))
    assert item_row(engine, "i_oldwindow001").content["window"]["sports_closed"] == ["swim"]


# ── a limit or a preference that says when ───────────────────────────────────


def _warned(before: dict | None = None, **said) -> list[tuple[str, str]]:
    found = schedule_in_a_profile(parse_item({**MINIMAL["profile"], **said}), before)
    return [(w.code, w.path) for w in found]


@pytest.mark.parametrize("profile_type", ["limit", "preference"])
@pytest.mark.parametrize("said", SCHEDULE.values(), ids=SCHEDULE.keys())
def test_what_says_how_much_of_a_day_they_have_is_warned(profile_type, said):
    assert _warned(profile_type=profile_type, note=said) == [("SCHEDULE_ELSEWHERE", "note")]


@pytest.mark.parametrize("said", NOT_A_SCHEDULE.values(), ids=NOT_A_SCHEDULE.keys())
def test_a_limit_on_training_itself_is_not(said):
    assert _warned(note=said) == []


def test_the_name_is_read_too_equipment_is_not_and_a_stored_entry_only_where_its_words_change():
    assert _warned(title="Tue and Thu 50 min") == [("SCHEDULE_ELSEWHERE", "title")]
    daily = {"note": SCHEDULE["a daily cap"]}
    assert _warned(profile_type="equipment", **daily) == [] and _warned(status="ended", **daily) == []
    assert _warned(before={**MINIMAL["profile"], **daily}, profile_type="preference", **daily) == []
    assert _warned(before={**MINIMAL["profile"], "note": "A dark road."}, **daily) != []


def test_a_least_amount_for_a_weekday_is_warned_as_any_other():
    """It is a preference and no limit (E-S344), and the warning sends the coach to the week it speaks of."""
    assert _warned(profile_type="preference", title="Long ride on Saturdays, 3 hours or more") == [
        ("SCHEDULE_ELSEWHERE", "title")]


def test_the_write_lands_it_and_warns_with_no_more_than_a_few_words_of_it(engine):
    long = "Tue 40 minutes " + "and made-up words " * 12
    result = put(engine, new({**MINIMAL["profile"], "note": long}))
    (warning,) = result.warnings
    assert (warning.code, warning.path) == ("SCHEDULE_ELSEWHERE", "note")
    assert "made-up words and made-up words" not in warning.message
    assert item_row(engine, result.items[0].id).content["note"].startswith("Tue 40 minutes and made-up")
