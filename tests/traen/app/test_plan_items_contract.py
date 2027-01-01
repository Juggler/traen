"""The contract's "Plan items" part (package 4, B): the thirteen formats as the athlete's Claude reads them.

Each kind has an example of each of its shapes that the write takes as served (written here for real, through the
published tools, and checked without a database by ``authoring-contract-examples``). The lists the
part states (fields, statuses, values, measures, caps, codes) are read off the code, so a format
that gains a value fails here until the contract says it. Invented text only.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import get_args

import pytest
import time_machine
import yaml

from scripts.harness import served_text
from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.app.mcp.toolspec import description_for
from traen.app.tools import plan_store, read_authoring_contract
from traen.coach.items import checks
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.dates import iso_week_of
from traen.plan.my_week import OVER_FROM_MIN
from traen.schemas import plan_items as pi
from traen.schemas.anchor_names import AnchorName

CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "mcp" / "authoring-contract.md"
SUBJECT = "test|plan-items-contract"
HEADING = "\n## Plan items\n"
KINDS = get_args(pi.ItemKind)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _part() -> str:
    return CONTRACT.read_text(encoding="utf-8").split(HEADING, 1)[1].split("\n## ", 1)[0]


def _examples() -> list[dict]:
    return [pi.load_item_yaml(body) for body in re.findall(r"```yaml\n(.*?)```", _part(), flags=re.DOTALL)]


def test_the_tool_says_it_holds_both_formats():
    described = _flat(description_for(read_authoring_contract))
    assert "put_sessions" in described and "put_plan_items" in described and "plan item" in described


def test_there_is_one_example_per_kind():
    """And two of a goal: the event, and one with no day to race on; and three of the athlete's own week, one a type.
    The fields of each differ."""
    examples = _examples()
    assert sorted(example["kind"] for example in examples) == sorted([*KINDS, "goal", "schedule", "schedule"])
    assert [e.get("goal_type", "event") for e in examples if e["kind"] == "goal"] == ["event", "skill"]
    assert [e["schedule_type"] for e in examples if e["kind"] == "schedule"] == list(get_args(pi.ScheduleType))
    assert len(KINDS) == 13 and "one of thirteen kinds" in _part()


def test_a_retired_kind_is_named_nowhere_and_its_refusal_says_where_its_text_goes():
    """The gate kind is retired (WORKLOG D260): the part says where a step that waits on a check goes,
    and so does the refusal a gate's write meets."""
    part = _flat(_part())
    assert "A step that waits on a check is a line in a week's `intent` or a phase's `method`" in part
    assert "gate" not in part
    refusal = pi.RETIRED_KINDS["gate"]
    assert "week's intent" in refusal and "phase's method" in refusal and "hypothesis" in refusal


def _kind(kind: str) -> str:
    return _flat(_part().split(f"\n### {kind}\n", 1)[1].split("\n### ", 1)[0])


def test_a_rule_is_a_present_injurys_an_illnesss_or_a_clinicians():
    """D259: the part names no planner among its setters. Since 2027-01-01 what the athlete set for themselves is
    theirs, and one they set for a lasting condition is too: an illness that stays open would explain every empty day.
    What a clinician set stays a rule, which the athlete cannot end on their own screen."""
    assert ("A limit on training, or a way to plan it, that a present injury or illness or a clinician sets; it "
            "applies again until lifted. Set by the athlete, it names its `episode`; with none it is a `profile` "
            "item.") in _kind("rule")
    assert ("A limit they set for an old injury or a lasting condition is theirs; a present one's or a clinician's is "
            "a `rule`.") in _kind("profile")
    assert "planner" not in _flat(_part())


def test_what_the_athlete_says_of_themselves_is_taught_as_theirs():
    """What no field shows (the science review of 2027-01-01): a limit never binds the coach to more training, a
    preference is followed until they choose otherwise, what is not listed is unknown (E-S344 to E-S346), and a rest day
    they asked for is the stricter of the two."""
    own = _kind("profile")
    for said in ("They edit it on their Profile; you write one only to record what they said.",
                 "`limit`: training they will not do, or not beyond; never a least amount. Plan inside it. Where it "
                 "stands in a goal's way, say so and let them decide.",
                 "Follow it; where the goal needs otherwise, say why and let them choose.",
                 "What is not listed is unknown, not missing: ask."):
        assert said in own, said
    assert "a rest day they asked for is a `profile` limit" in _kind("schedule")


def test_words_that_moved_to_an_item_of_the_athletes_own_are_kept_once():
    assert ("So is a `schedule` or `profile` item that now says all it said, unless an open episode or goal rests on "
            "the fact; such an item needs no fact beside it.") in _kind("fact")


def test_the_athletes_week_is_taught_as_the_code_reads_it():
    """The parts a coach cannot see from the fields: whose it is, that the time is a limit and never a target (E-S343),
    what a silence reads as, how far over a day is before it is said (``my_week.OVER_FROM_MIN``), and that a sport an
    injury stops stays a rule whatever closure stands beside it (the science review of 2026-12-31)."""
    own = _kind("schedule")
    for said in ("They edit it on their Profile (My week); you change it only to record what they said.",
                 "A limit, never a target. A day left out is not stated; 0 is no time at all",
                 "until then its day counts it, but not in a stretch that says its own time.",
                 "without it a closure leaves the usual time, and a stretch that closes no sport leaves the time not "
                 "stated",
                 f"A planned day {OVER_FROM_MIN} minutes or more over its time, or holding a closed sport, is said to "
                 "you and to them; nothing is refused.",
                 "A sport an injury or a clinician stops is a rule; a closure beside it lifts nothing when it ends."):
        assert said in own, said
    assert not re.search(r"\b(?:total|per week|a week's time|fill|left over)\b", own)


@pytest.mark.parametrize("sentence", [
    "Examples are invented and teach format only; their values recommend nothing.",
    "A hypothesis's would_change names a measure, a direction and a size beyond noise, or says the noise is unknown.",
    "The roles are traen's own",
    "a recovery week is `unload`",
    "The 10 % band describes `hold` and is no progression limit.",
])
def test_the_science_reviews_sentences_are_there(sentence):
    assert sentence in _flat(_part())


@pytest.mark.parametrize("kind", KINDS)
def test_every_field_and_status_of_a_kind_is_named(kind):
    """A fact's ``window`` too, which no new fact takes: its refusal's line names it."""
    part = _part()
    for field in pi.ITEM_FORMATS[kind].model_fields:
        assert re.search(rf"(?<!\w){field}(?!\w)", part), field
    for status in pi.STATUSES[kind]:
        assert re.search(rf"(?<!\w){status}(?!\w)", part), status


@pytest.mark.parametrize("model", [pi.HoursRange, pi.Deviation, pi.Lesson, *pi.MEASURE_FORMATS.values()],
                         ids=lambda model: model.__name__)
def test_every_nested_field_is_named(model):
    for field in model.model_fields:
        assert re.search(rf"(?<!\w){field}(?!\w)", _part()), field


def test_every_listed_value_is_named():
    values = [*pi.MEASURE_NAMES, *get_args(AnchorName), *get_args(pi.WeekRole),
              *get_args(pi.SportName), *get_args(pi.ReviewedProtocol), *get_args(pi.BikeEffort),
              *get_args(pi.RunEffort), *get_args(pi.DeviationCause), *get_args(pi.ScheduleType),
              *get_args(pi.Weekday), pi.USUAL_TIME, *get_args(checks.Code),
              *get_args(checks.WarningCode)]
    part = _part()
    assert [value for value in values if not re.search(rf"(?<!\w){re.escape(value)}(?!\w)", part)] == []


def test_the_caps_are_the_codes():
    part = _flat(_part())
    caps = {pi.ITEMS_MAX}
    caps.add(pi.REASON_MAX_CHARS)
    for model in [*pi.ITEM_FORMATS.values(), pi.Deviation, pi.Lesson]:
        for field in model.model_fields.values():
            caps |= {mark.cap for mark in field.metadata if isinstance(mark, pi.Prose) and mark.cap}
    for cap in caps:
        assert re.search(rf"(?<![\d,]){cap:,}(?![\d])", part), cap


def test_not_stated_and_after_the_fact_are_taught():
    part = _flat(_part())
    assert "`not stated`" in part and "`after_the_fact: true`" in part and "two calls" in part


@pytest.mark.parametrize("old", ["plan_macro", "plan_weeks", "plan_revisions", "plan_sessions", "readiness_rules"])
def test_it_names_no_old_table(old):
    assert old not in _part()


def test_the_restriction_and_the_fact_are_the_ones_the_science_review_allows():
    (rule,) = [e for e in _examples() if e["kind"] == "rule"]
    assert (rule["rule_class"], rule["set_by"], rule["missing_report"]) == ("restriction", "clinician", pi.NOT_STATED)
    assert rule["sports"] != "all" and dt.date.fromisoformat(rule["review_on"])
    # A clinician's word, and no limit of the athlete's own: that one is the example of a profile item.
    assert rule["limit"] == "No downhill running."
    (own,) = [e for e in _examples() if e["kind"] == "profile"]
    assert (own["profile_type"], own["title"]) == ("limit", "No treadmill runs")
    (fact,) = [e for e in _examples() if e["kind"] == "fact"]
    assert dt.date.fromisoformat(fact["said_on"])
    (episode,) = [e for e in _examples() if e["kind"] == "episode"]
    assert (episode["site"], episode["onset"], episode["current_state"]) == (pi.NOT_STATED,) * 3  # no diagnosis
    (hypothesis,) = [e for e in _examples() if e["kind"] == "hypothesis"]
    assert "noise is unknown" in hypothesis["would_change"]


def test_the_examples_are_written_as_served_through_the_tools():
    """The order the contract teaches: parents first, a fact in the call before its episode. The session the
    assessment judges is planned the week before and recorded."""
    athlete = provision_user(SUBJECT)
    noon = dt.datetime.combine(dt.date.fromisoformat(served_text.CONTRACT_ITEMS_DAY), dt.time(12), tzinfo=dt.UTC)

    by_kind = {example["kind"]: example for example in _examples() if example["kind"] != "schedule"}
    week = [example for example in _examples() if example["kind"] == "schedule"]
    judged, day = by_kind["assessment"]["session"], noon - dt.timedelta(days=4)
    with time_machine.travel(noon - dt.timedelta(days=9), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(iso_week_of(day.date()), [endurance_session(
            sport="run", day="thu", minutes=50, workout_type="threshold", sid=judged)]))
    with use_athlete(athlete), open_session() as s:
        add_activity(s, day, minutes=50, planned_session_id=judged)
        s.commit()
    ids: dict[str, str] = {}
    parents = ("fact", "goal", "phase")
    with time_machine.travel(noon, tick=False):
        token = mcp_call(SUBJECT, "plan_brief")["brief_token"]
        out = mcp_call(SUBJECT, "put_plan_items", {
            "items": [{"item_yaml": yaml.safe_dump(example, sort_keys=False), "base_revision": "new"}
                      for example in week],
            "brief": token, "reason": "the contract's examples of the athlete's own week"})
        assert [item["status"] for item in out["items"]] == ["created"] * 3 and out["warnings"] == []
        token = out["brief_token"]
        for kinds in (parents, tuple(kind for kind in by_kind if kind not in parents)):
            items = []
            for kind in kinds:
                text = yaml.safe_dump(by_kind[kind], sort_keys=False)
                text = re.sub(r"i_example([a-z]+?)\d*(?!\w)", lambda found: ids.get(found.group(1), found.group(0)),
                              text)
                items.append({"item_yaml": text, "base_revision": "new"})
            out = mcp_call(SUBJECT, "put_plan_items",
                           {"items": items, "brief": token, "reason": "the contract's examples"})
            assert [item["status"] for item in out["items"]] == ["created"] * len(kinds)
            assert out["warnings"] == []
            token = out["brief_token"]
            ids |= {item["kind"]: item["id"] for item in out["items"]}


@pytest.mark.parametrize("old, new, said", [
    ("kind: note\nstatus: open", "kind: note\nstatus: unread", "FORMAT"),
    ("ends_on: 2027-03-28", "ends_on: 2027-03-27", "PHASE_WEEKS"),
    ("protects: The knee.\n", "", "REQUIRED_TEXT"),
    ("set_by: clinician ", "set_by: athlete ", "WRONG_KIND"),
    ("set_by: clinician ", "set_by: not stated ", "SETTER_NOT_STATED"),
    ("title: No treadmill runs", "title: Tue and Thu at most 50 minutes", "SCHEDULE_ELSEWHERE"),
    ("profile_type: limit ", "profile_type: shoes ", "FORMAT"),
    ("schedule_type: fixed\ntitle: Rowing club\n", "schedule_type: fixed\n", "FORMAT"),
    ("measure: done_of_planned", "measure: acwr", "MEASURE_NOT_ON_LIST"),
    ("rests_on: i_examplefact2", "rests_on: i_examplephase", "EPISODE_NO_FACT"),
    ("rests_on: i_examplefact2", "rests_on: i_exampleabsent", "FORMAT"),
    ("week: 2027-W10\nrole", "week: 2027-W07\nrole", "FROZEN_PAST"),
    ("title: Club key", "title: " + "k" * 121, "TEXT_CAP"),
    ("on: 2027-03-01\nwhat_happened", "on: 2027-03-01\nafter_the_fact: true\nwhat_happened", "FORMAT"),
    ("text: The key to", "text: 6x800m then the key to", "INTERVAL_PATTERN"),
    ("### ask\n", "### question\n", "ask"),
])
def test_the_examples_check_fails_a_broken_example(old, new, said):
    text = CONTRACT.read_text(encoding="utf-8")
    assert old in text
    problems = served_text.authoring_contract_example_problems(text.replace(old, new, 1))
    assert any(said in problem for problem in problems), problems


@pytest.mark.parametrize("sentence", [
    "it is neither recent nor lapsed, and supersedes nothing by date",
    "A `restriction` holds training back; a `plan` rule says how training is planned.",
    'closed_on (last day with symptoms, included; "not stated" only when # resolved, then a recurrence is a new'
    " episode)",
    "a withdrawn past week recorded after the fact is corrected by an update of that item",
    "an anchor, alias or merge key",
])
def test_the_fix_rounds_rules_are_there(sentence):
    assert sentence in _flat(_part())


def test_the_bounds_are_the_codes():
    part = _flat(_part())
    said = [f"at most {pi.PHASE_MAX_DAYS} days", f"{pi.DAY_FIRST.year} to {pi.DAY_LAST.year}",
            f"sports {pi.SPORTS_MAX}", f"activity_keys {pi.ACTIVITY_KEYS_MAX}", f"facts {pi.REVIEW_FACTS_MAX}",
            f"hypotheses {pi.ASK_HYPOTHESES_MAX}", f"hours {pi.WEEK_HOURS_MAX}",
            f"target_time_s and official_time_s {pi.OFFICIAL_TIME_MAX_S:,}"]
    assert [words for words in said if words not in part] == []


def test_the_pages_are_said_where_the_read_is_defined():
    """Once: the contract repeated them until 2026-12-31."""
    described = _flat(description_for(plan_store.plan_items))
    assert f"{plan_store.PAGE_ITEMS} a page: while next is returned, call again with after=next." in described


def test_the_part_says_which_of_a_goals_fields_are_the_athletes():
    """The fields the athlete edits on their Profile (``GOAL_OWN_FIELDS``): a coach changes one only to record what
    they said, and the athlete sees who did and can take it back."""
    named = [f"`{name}`" for name in pi.GOAL_OWN_FIELDS]
    assert (f"{', '.join(named[:-1])} and {named[-1]} are theirs: they edit them, and drop a goal, on their Profile; "
            "you change them only to record what they said.") in _flat(_part())


def test_the_part_stays_bounded():
    """Served whole on every read of the contract: bounded apart from the session contract's 18,000. It was 12,500
    until a goal could be ongoing (2026-12-30): a second goal example and two measures. It was 14,200 until the
    athlete's own week had a kind (2026-12-31): 1,760 characters with three examples, one for each of its shapes, less
    what the part said that ``plan_brief`` and ``plan_items`` define themselves. The kind stands 71 % into the contract
    and is 5 % of it. It was 15,900 until the in-app coach got a prompt of its own (2027-01-01): how a key session and
    an ongoing goal are judged and what a rule's silences mean moved here, 3,100 characters read when a record is
    written, from a text read with every message. It was 19,100 until what the athlete says of themselves had a kind
    (2027-01-01): 976 characters, 3 % of the contract, and 560 on what is no longer a rule, a fact beside it, and how
    the old rules move."""
    assert len(_part()) <= 20_550
