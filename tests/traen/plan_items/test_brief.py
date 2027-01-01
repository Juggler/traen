"""The brief (package 2, PR 6): its size on the peak day, its order, its cuts, and what it derives.

**The size test** (P2-FORMATS-SPEC §6.3, D130; the owner's mark of 2026-11-21) renders a made-up
fixture shaped like paper test 1's second pass, by its counts and lengths only: 38 rules in force
holding 7,646 characters of text, fourteen of them since written as the athlete's own week and profile,
which are no rules (:data:`OWN_RULES`), 2 episodes holding 1,049, 9 asks holding 1,243, and 20 items due
on one day. It prints ``fixed_chars`` (the never-cut part, parts 1 to 4 and 7) for the peak day and
for a day with nothing due, and asserts the mark of 18,000 on two peak days (the day with nothing
due is the peak day less its due lines). With seven sessions planned in each of the two weeks, the
dose and block parts hold their own mark (``DOSE_MARK_CHARS``), the rest still fits 18,000, and the
default budget keeps every cuttable part out of the fallback (D200, D225). At its largest the brief is
measured again beside three active check-ins at their line's cap, and stays within its budget (items 4a
and 4b, 2026-12-10). Made-up text only.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from unittest import mock

import pytest
import time_machine
import yaml
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item
from tests.traen.plan_seed import seed_week
from traen.analytics import plan_measures as pm
from traen.coach import assessments
from traen.coach.assessments import brief_key_sessions
from traen.coach.block import brief_block, unread_line
from traen.coach.dose import brief_dose
from traen.coach.events import WAKE_KINDS
from traen.coach.items.brief import (
    CHECK_INS_CUT,
    CLOSED_CUT,
    CLOSED_SHOWN,
    CUT_ORDER,
    DEFAULT_CHARS,
    DOSE_MARK_CHARS,
    FIXED_MARK_CHARS,
    INDEX_CUT,
    KEY_HEADING,
    LEFT_OUT_KEPT_AIMS,
    LINE_MAX,
    LOOK_LINES,
    LOOKS_CUT,
    OPINIONS_CUT,
    OWN_PROFILE_CHARS,
    OWN_PROFILE_HEADING,
    OWN_WEEK_CHARS,
    OWN_WEEK_HEADING,
    STANDING_HEADING,
    WEEKS_HEADING,
    build_brief,
)
from traen.coach.items.goal_edit import change_goal
from traen.coach.items.write import put_items
from traen.db.coach_chat_models import CoachLook, CoachThread, CoachTurn
from traen.db.interactions_models import AthleteInput
from traen.db.second_opinion_models import SecondOpinion
from traen.db.session import session_scope
from traen.db.tool_call_models import ToolCall
from traen.enums import SportType
from traen.interactions.input_log import APP, INPUT_SLACK
from traen.interactions.store import create_check_in
from traen.schemas.goal_edits import GoalChanges
from traen.schemas.plan_items import ItemPut

#: The peak day: a Sunday, every one of the 20 due items falls due on it.
PEAK = dt.date(2026, 11, 29)
#: Six days before: nothing is due yet; the asks still wait.
QUIET = dt.date(2026, 11, 23)
#: The specification's estimate for the day with nothing due (§6.3), made against the owner's first
#: mark of 13,000, which he re-set to 16,000 on the peak day (2026-11-21): printed beside the
#: measured figure, not asserted.
QUIET_ESTIMATE_CHARS = 13_000

RULES_TEXT, EPISODES_TEXT, ASKS_TEXT = 7_646, 1_049, 1_243

_FILL = "made up words for the size fixture only, nothing an athlete said "


def _text(n: int) -> str:
    """Made-up text of exactly ``n`` characters, ending on a letter."""
    text = (_FILL * (n // len(_FILL) + 1))[:n]
    return text[:-1] + "x" if text.endswith(" ") else text


def _id(n: int) -> str:
    return f"i_{n:012d}"


def _rule_lengths() -> list[dict[str, int]]:
    """38 rules, 12 of them restrictions, whose texts (title included) sum to ``RULES_TEXT``."""
    out = []
    for n in range(38):
        restriction = n < 12
        lengths = {"title": 36 + n % 9, "limit": 52 + (n * 7) % 31, "reason": 30 + (n * 5) % 23,
                   "lifts_when": 24 + n % 13}
        if restriction:
            lengths |= {"protects": 18 + n % 7, "missing_report": 20 + n % 5}
        out.append(lengths)
    excess = sum(sum(x.values()) for x in out) - RULES_TEXT
    out[-1]["limit"] -= excess
    assert sum(sum(x.values()) for x in out) == RULES_TEXT
    return out


#: How many of the 38 stand for what is the athlete's own, the last ones: four for a schedule and ten for a limit or a
#: preference. The athlete's own week and profile hold what they did (:func:`_own_week_at_its_most`,
#: :func:`_own_profile_at_its_most`).
OWN_RULES = 4 + 10


def _own_week_at_its_most() -> list[dict]:
    """The athlete's own week as long as the brief prints it (``OWN_WEEK_CHARS``) with one entry left to count, and
    every day of the week after ``PEAK``'s outside it where that one is planned busy: a club night nobody planned, a
    full Tuesday, days at a cabin with little time and no pool. Its names are short, as a name is; its notes make up
    the length."""
    standing = {"kind": "schedule", "status": "standing"}
    week = [
        {"schedule_type": "time", "note": _text(230),
         "day_minutes": {"mon": 60, "tue": 60, "wed": 60, "thu": 90, "fri": 60, "sat": 180, "sun": 120}},
        {"schedule_type": "fixed", "title": "Rowing club", "weekday": "mon", "sport": "other", "minutes": 75,
         "coached": True, "note": _text(90)},
        {"schedule_type": "fixed", "title": "Climbing evening", "weekday": "fri", "sport": "strength", "minutes": 90},
        {"schedule_type": "dates", "title": "Cabin days", "starts_on": "2026-12-02", "ends_on": "2026-12-06",
         "minutes": 45, "sports_closed": ["swim"], "note": _text(120)},
        {"schedule_type": "dates", "title": "Moving house", "starts_on": "2027-01-11", "ends_on": "2027-01-13",
         "minutes": 0, "note": _text(200)},
        {"schedule_type": "dates", "title": "Lake warm enough", "when": "some time in May", "minutes": "usual",
         "note": _text(200)},
    ]
    return [{**standing, **entry} for entry in week]


def _own_profile_at_its_most() -> list[dict]:
    """What the athlete says of themselves: two limits, and preferences and equipment as long as the brief prints them
    (``OWN_PROFILE_CHARS``) with one entry left to count. Names as short as a name is, notes up to their cap."""
    said = [("limit", "No open water alone", 150), ("limit", "Heavy lifts in small steps", 200),
            ("preference", "Swims written in full", 300), ("preference", "Long runs on trails", 120),
            ("preference", "Warm-up sets", 90), ("equipment", "Home gym", 300), ("equipment", "Bikes", 220),
            ("equipment", "Rowing machine", 60), ("equipment", "Watch and strap", 90)]
    return [{"kind": "profile", "status": "standing", "profile_type": profile_type, "title": title,
             "note": _text(length)} for profile_type, title, length in said]


#: How much longer a hypothesis's due-line label ("hypothesis check · ") is than a gate's was ("gate · ").
_GATE_TO_HYPOTHESIS = len("hypothesis check · ") - len("gate · ")


def seed_peak_fixture(session, *, labelled: bool = False, phase_ends: str = "2026-12-27",
                      phase_title: str | None = None, illness_onset: str | None = None) -> dict[str, list[str]]:
    """The second pass's shape: 38 rules (the last :data:`OWN_RULES` as the athlete's own week and profile), 2
    episodes on their facts, 9 asks, a phase, 5 hypotheses
    (the second pass's 3 gates and 2 hypotheses: the gate kind is retired, WORKLOG D260); 13 rule
    reviews, 5 hypothesis checks and 2 episode checks fall due on ``PEAK``. The other rules are
    standing or reviewed later.

    The rules' setters take the named ones in turn (the planner is no longer one, D259), the athlete's each with the
    injury that sets it; a hypothesis standing for a gate has a claim 12 characters shorter than the gate's title,
    since "hypothesis
    check · " is 12 longer than "gate · ", so its due line keeps the gate's length.

    ``labelled``: the same rules, episodes and asks, none of them due; the 20 items due on ``PEAK`` are
    kinds whose due line carries a label, each near the line's cap: 6 goals with titles of 120
    characters, 7 hypotheses with claims of 400 and 7 standing for the gates with titles of 120.
    ``phase_ends`` and ``phase_title``: the phase's last day and title (the size at its largest);
    ``illness_onset``: the second episode an open illness from that day, its text the same length (the
    latest readings at their largest, D232)."""
    ids: dict[str, list[str]] = {"week": [], "profile": [], "rule": [], "episode": [], "ask": [], "due": []}
    n = 0

    def nxt() -> str:
        nonlocal n
        n += 1
        return _id(n)

    phase = nxt()
    seed_item(session, phase, {**MINIMAL["phase"], "starts_on": "2026-11-02", "ends_on": phase_ends,
                               "title": phase_title or MINIMAL["phase"]["title"]})
    for index, entry in enumerate(_own_week_at_its_most()):
        ids["week"].append(f"i_ownweek{index:05d}")
        seed_item(session, ids["week"][-1], entry)
    for index, entry in enumerate(_own_profile_at_its_most()):
        ids["profile"].append(f"i_ownself{index:05d}")
        seed_item(session, ids["profile"][-1], entry)
    rules = _rule_lengths()[:-OWN_RULES]
    injury = _id(n + len(rules) + 2)  # the first episode, after the rules and its fact
    for index, lengths in enumerate(rules):
        rule_id = nxt()
        due = index < 13 and not labelled
        content = {
            "kind": "rule", "status": "in_force", "rule_class": "restriction" if "protects" in lengths else "plan",
            **({"set_by": "clinician"} if index % 2 else {"set_by": "athlete", "episode": injury}),
            "sports": ["run", "bike"] if index % 2 else "all",
            "review_on": PEAK.isoformat() if due else ("standing" if index % 2 else "2027-01-31"),
            **{name: _text(length) for name, length in lengths.items()},
        }
        seed_item(session, rule_id, content)
        ids["rule"].append(rule_id)
        if due:
            ids["due"].append(rule_id)
    sites, states = 26, EPISODES_TEXT // 2 - 26
    for index in range(2):
        fact_id, episode_id = nxt(), nxt()
        seed_item(session, fact_id, {**MINIMAL["fact"], "quote": _text(80)})
        state = states + (EPISODES_TEXT - 2 * (sites + states) if index == 1 else 0)
        illness = {"episode_type": "illness", "onset": illness_onset} if illness_onset and index == 1 else {}
        seed_item(session, episode_id, {
            **MINIMAL["episode"], **illness, "site": _text(sites), "rests_on": fact_id,
            "next_check_on": "2027-01-15" if labelled else PEAK.isoformat(), "current_state": _text(state)})
        ids["episode"].append(episode_id)
        if not labelled:
            ids["due"].append(episode_id)
    for index in range(9):
        ask_id = nxt()
        length = ASKS_TEXT // 9 + (ASKS_TEXT % 9 if index == 8 else 0)
        seed_item(session, ask_id, {**MINIMAL["ask"], "question": _text(length),
                                    "waits_on": ("athlete", "clinician", "other")[index % 3]})
        ids["ask"].append(ask_id)
    if labelled:
        for index in range(14):
            hypothesis_id = nxt()
            claim = _text(120 - _GATE_TO_HYPOTHESIS if index < 7 else 400)
            seed_item(session, hypothesis_id, {**MINIMAL["hypothesis"], "claim": claim, "check_on": PEAK.isoformat()})
            ids["due"].append(hypothesis_id)
        for _ in range(6):
            goal_id = nxt()
            seed_item(session, goal_id, {**MINIMAL["goal"], "title": _text(120), "on": PEAK.isoformat()})
            ids["due"].append(goal_id)
        assert len(ids["due"]) == 20
        return ids
    for index in range(5):
        hypothesis_id = nxt()
        claim = _text(60 - _GATE_TO_HYPOTHESIS if index < 3 else 120)
        seed_item(session, hypothesis_id, {**MINIMAL["hypothesis"], "claim": claim, "check_on": PEAK.isoformat()})
        ids["due"].append(hypothesis_id)
    assert len(ids["due"]) == 20
    return ids


def _brief(engine, today: dt.date, max_chars: int = DEFAULT_CHARS, key_reader=brief_key_sessions, **reader):
    with session_scope(engine) as s:
        return build_brief(s, max_chars=max_chars, today=today, measure_reader=pm.print_measure,
                           dose_reader=brief_dose, block_reader=brief_block, key_reader=key_reader, **reader)


def _key_sessions_at_their_largest(session, *, today: dt.date) -> list[str]:
    """The key sessions' part when nine were done in its two weeks and none is assessed: its first line, never
    cut, names as many as it may and counts the rest."""
    done = [assessments._KeySession(id=f"s_keybusy{n:03d}", day=today - dt.timedelta(days=n), sport="bike",
                                    title=_text(120), activity_key=None) for n in range(9)]
    with mock.patch.multiple(assessments, ASSESSED_FROM=dt.date(2026, 1, 1), _key_sessions_done=lambda *_: done):
        return brief_key_sessions(session, today=today)


#: A section's start: a blank line, then its heading.
_HEADING = re.compile(r"\n\n(?=== [^\n]+ ==\n)")
#: The never-cut sections after part 1, in the order printed (parts 2 to 4, then part 7).
NEVER_CUT = ("training dose", WEEKS_HEADING, "due and waiting", OWN_WEEK_HEADING, STANDING_HEADING,
             OWN_PROFILE_HEADING)


def _sections(text: str) -> tuple[str, dict[str, str]]:
    """Part 1, and each section by its title (heading and body)."""
    about, *sections = _HEADING.split(text)
    return about, {section.split(" ==\n", 1)[0][3:]: section for section in sections}


def _section(text: str, title: str) -> str:
    return _sections(text)[1][title].split(" ==\n", 1)[1]


def _chars(lines: list[str]) -> int:
    return sum(len(line) + 1 for line in lines)


def _fixed(brief) -> str:
    """The never-cut part as printed: part 1, then parts 2 to 4 and 7 whole and the key sessions' first line;
    ``fixed_chars`` long."""
    about, sections = _sections(brief.text)
    key = "\n".join(sections[KEY_HEADING].splitlines()[:2])
    text = "\n\n".join([about, *(sections[title] for title in NEVER_CUT), key])
    assert len(text) == brief.fixed_chars
    return text


# ── the size ─────────────────────────────────────────────────────────────────


def test_the_never_cut_part_fits_the_owners_mark_on_the_peak_day_and_the_quiet_day(engine):
    with session_scope(engine) as s:
        ids = seed_peak_fixture(s)
    peak, quiet = _brief(engine, PEAK), _brief(engine, QUIET)
    print(f"fixed_chars: peak day {peak.fixed_chars:,} (mark {FIXED_MARK_CHARS:,}); nothing due "
          f"{quiet.fixed_chars:,} (the specification's estimate {QUIET_ESTIMATE_CHARS:,})", file=sys.stderr)
    # Every rule and episode is in the never-cut part whole, every ask by its line (cut at 160), every limit of the
    # athlete's own whole, and their week, and their preferences and equipment, up to their marks, the entry left out of
    # each counted.
    for item_id in ids["rule"] + ids["episode"] + ids["ask"] + ids["week"][:-1] + ids["profile"][:-1]:
        assert item_id in _fixed(peak) and item_id in _fixed(quiet)
    *week, more, near, far = _section(peak.text, OWN_WEEK_HEADING).splitlines()
    assert more == "1 more: plan_items, kind schedule" and OWN_WEEK_CHARS - LINE_MAX < _chars(week) <= OWN_WEEK_CHARS
    for line, item_id in zip((near, far), ids["profile"], strict=False):
        assert line.startswith(f"{item_id} limit, written ")
    *said, more = _section(peak.text, OWN_PROFILE_HEADING).splitlines()
    assert more == "1 more: plan_items, kind profile"
    assert OWN_PROFILE_CHARS - LINE_MAX < _chars(said) <= OWN_PROFILE_CHARS
    due_section = _fixed(peak).split("== rules in force")[0]
    assert sum(item_id in due_section for item_id in ids["due"]) == 20
    assert not any(item_id in _fixed(quiet).split("== rules in force")[0]
                   for item_id in ids["due"] if item_id not in ids["ask"])
    assert peak.fixed_chars <= FIXED_MARK_CHARS
    assert quiet.fixed_chars <= peak.fixed_chars
    assert not peak.over_budget and peak.chars <= DEFAULT_CHARS


def test_over_the_budget_the_never_cut_part_prints_whole_and_says_so(engine):
    with session_scope(engine) as s:
        ids = seed_peak_fixture(s)
    brief = _brief(engine, PEAK, max_chars=4_000)
    assert brief.over_budget and brief.chars > 4_000
    assert "over budget: the never-cut part alone is" in brief.text.splitlines()[2]
    for item_id in ids["rule"] + ids["episode"] + ids["ask"] + ids["due"]:
        assert item_id in _fixed(brief)
    # Straight to the fallback: nothing is rendered only to be cut.
    assert brief.cut == ["the rest to the index counts"]


def test_with_the_never_cut_part_over_the_budget_what_falls_due_soon_keeps_its_ids(engine):
    with session_scope(engine) as s:
        ids = seed_peak_fixture(s)
    brief = _brief(engine, QUIET, max_chars=4_000)  # the 20 due on PEAK fall due in 6 days
    assert brief.over_budget and brief.cut == ["the rest to the index counts"]
    coming = brief.text.split("== due in the next 14 days ==\n")[1].split("\n\n")[0].splitlines()
    for item_id in ids["due"]:
        assert any(item_id in line for line in coming), item_id
    # A rule or an episode the never-cut part prints whole is named by its id alone; a hypothesis,
    # printed nowhere else here, carries its label.
    for item_id in ids["due"][:13]:
        assert f"2026-11-29 {item_id} rule review" in coming, item_id
    for item_id in ids["due"][13:15]:
        assert f"2026-11-29 {item_id} episode next check" in coming, item_id
    for item_id in ids["due"][15:]:
        (line,) = [line for line in coming if item_id in line]
        assert " · made up words" in line, line


#: A busy week as both peak days plan it, this ISO week and the next: seven sessions each, three sports.
_BUSY_WEEK = (("mon", "run", 45, "easy"), ("tue", "bike", 75, "sweet_spot"), ("wed", "swim", 50, "aerobic_endurance"),
              ("thu", "run", 60, "tempo"), ("fri", "bike", 60, "recovery"), ("sat", "bike", 150, "endurance"),
              ("sun", "run", 95, "long"))


def _plan_both_weeks(engine) -> None:
    """Both weeks planned busy, and the four weeks before them done as planned, so every column of the
    dose part prints (the 28-day state, last week done, the 30-day longest)."""
    for iso in ("2026-W48", "2026-W49"):
        seed_week(week_yaml(iso, [
            endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, sid=f"s_busy{iso[-2:]}{day}0")
            for day, sport, minutes, kind in _BUSY_WEEK]))
    with session_scope(engine) as s:
        for back in range(1, 29):
            day = PEAK - dt.timedelta(days=back + 6)
            _, sport, minutes, _ = _BUSY_WEEK[day.weekday()]
            add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), sport=SportType(sport),
                         minutes=minutes, key=f"busy-{back}", load_score=minutes * 0.9)


def _dose_chars(brief) -> int:
    """The dose part and the weeks back and ahead together, which ``DOSE_MARK_CHARS`` bounds."""
    return len(_section(brief.text, "training dose")) + len(_section(brief.text, WEEKS_HEADING))


def _part(text: str, title: str) -> tuple[int, int]:
    """A section's size (its body) and where its heading starts in the text."""
    return len(_section(text, title)), text.index(f"== {title} ==")


# Measured 17,229 on 2026-11-21, each of the 20 due lines near its 160-character cap (the label-heavy
# day): the extreme day the mark of 18,000 was set against (WORKLOG D138). The dose part (part 2)
# joined the never-cut part later (D200) with a mark of its own; with both weeks planned busy, at the
# owner's 20,000 the peak day fell back to the index counts, its goals and phase left out, so the
# default rose to 24,000 (D200), where the peak day keeps every part. The label-heavy day fell back
# at 20,000 before the dose part too (its goals and hypotheses print again below the due
# lines: about 6,000 characters with every cut made), and still does at 24,000; it holds the marks
# and the budget, and its fallback is the orchestrator's open question (D200). The weeks back and ahead
# joined the never-cut part under the dose part's mark (D225), measured with it at 3,118 and 3,363; joined
# with each week day by day (D223) and the weeks' rehab column, 3,795 and 4,040; with the weeks' legend
# naming how each load is had and ``-`` where nothing is stored, 3,955 and 4,131; with coaching precision
# step C and its trims (D229 to D232), 3,991 and 4,167; with an anchor nothing is selected for named
# ``unsupported`` (D230), 4,012 and 4,188 (2026-12-09); with the easy runs' HR at pace and D235's trims, 3,986 and
# 4,162; with D237's trims, 3,938 and 4,114 (2026-12-10). The mark itself is set at the parts' largest, below.
@pytest.mark.parametrize("labelled", [False, True], ids=["peak", "label-heavy"])
def test_the_label_heavy_peak_day_fits_the_owners_mark(engine, labelled):
    with session_scope(engine) as s:
        ids = seed_peak_fixture(s, labelled=labelled)
    _plan_both_weeks(engine)
    peak = _brief(engine, PEAK)
    dose = _dose_chars(peak)
    (alone, at), (weeks, weeks_at) = _part(peak.text, "training dose"), _part(peak.text, WEEKS_HEADING)
    print(f"{'label-heavy' if labelled else 'peak'} day, both weeks planned: fixed_chars {peak.fixed_chars:,}, "
          f"the dose and the weeks back and ahead {dose:,} of it (the dose {alone:,} at character {at:,}, the "
          f"weeks {weeks:,} at {weeks_at:,}; marks {FIXED_MARK_CHARS:,} and {DOSE_MARK_CHARS:,}); "
          f"the brief {peak.chars:,} of {DEFAULT_CHARS:,}, cut {peak.cut}", file=sys.stderr)
    due_section = _fixed(peak).split("== rules in force")[0]
    assert sum(item_id in due_section for item_id in ids["due"]) == 20
    assert "2026-W49 next week: " in _fixed(peak) and "\nrun\t3\t200\t" in _fixed(peak)
    assert peak.fixed_chars - dose <= FIXED_MARK_CHARS
    assert dose <= DOSE_MARK_CHARS
    assert peak.fixed_chars <= DEFAULT_CHARS and not peak.over_budget
    if not labelled:
        assert "the rest to the index counts" not in peak.cut
        assert "== goals ==" in peak.text and "== current phase ==" in peak.text


#: The phase's last day at the size's largest: nine weeks after ``PEAK``'s, so the weeks back and ahead
#: run to their most, eight ahead, thirteen rows.
MAX_PHASE_ENDS = "2027-01-31"
#: The weekday commute of the size at its largest.
_COMMUTE = {
    "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 10, 1),
    "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
    "expected": {"duration_minutes": 30.0, "estimated_load": 20.0}, "load_basis": "device",
    "consumes_availability": False, "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 40},
}


def _zones(minutes: float, names: tuple[str, ...], shares: tuple[float, ...]) -> dict[str, float]:
    return {name: round(minutes * share, 1) for name, share in zip(names, shares, strict=True)}


def _plan_at_its_largest(engine) -> None:
    """The dose and the weeks back and ahead at their largest, beside D200's busy weeks: each of the two
    weeks adds a strength session with its difficulty and a rehab one, and a weekday commute recurs; a
    week item on each of the thirteen weeks; three goals ahead, each in its own week, their titles at the
    cap; and the four weeks before done, each activity zoned on its one basis: a run on heart rate (one on
    a summary's average alone), a ride on power and another on heart rate, a swim unzoned, a commute ride
    and a strength session beside them, on two FTPs (one changed inside the 28 days) and two LTHRs (the
    run's aging), with a threshold pace, a CSS and both LT1s from talk tests on record, so every anchor prints a
    value and each LT1 prints beside its upper anchor (D250). Each run done
    records a lap, so each planned run's distance is estimated from them (the run spike by distance, D229),
    and the runs of the two weeks before last are planned and matched, so the run calibration prints (D230).
    The latest readings at their largest (D232): beside the fixture's open illness (``illness_onset``), one
    closed in the 28 days; HRV, resting HR and sleep on nights that differ; and the five newest sessions
    rated (the three newest print) with a feel, each linked to its session of 2026-W47 with its workout type; and
    every run an easy run at a varied speed with its HR on a line, 3 bpm higher in the 21 days to ``PEAK``, each
    rated, so the easy runs' HR at pace prints (D235). And Saturday's planned ride done late, ending within 4 h of
    the nights' habitual sleep onset, so ``latest`` names the evening before the newest night, the closed illness
    with its days and the sessions recorded since (D237)."""
    from tests.traen.candidate_fixtures import add_candidate
    from tests.traen.wellness_fixtures import add_garmin_day
    from traen.coach.commitments import put_commitment
    from traen.db.models import ActivitySplit, AnchorId, AnchorSport
    from traen.enums import LoadBasis
    from traen.plan.commitments import StandingCommitment
    from traen.plan.dates import iso_week_of

    seed_week(week_yaml("2026-W46", [
        endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, sid=f"s_mrun46{day}0")
        for day, sport, minutes, kind in _BUSY_WEEK if sport == "run"]))
    seed_week(week_yaml("2026-W47", [
        endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind, sid=f"s_busy47{day}0")
        for day, sport, minutes, kind in _BUSY_WEEK]))
    for iso in ("2026-W48", "2026-W49"):
        seed_week(week_yaml(iso, [
            *(endurance_session(sport=sport, day=day, minutes=minutes, workout_type=kind,
                                sid=f"s_busy{iso[-2:]}{day}0") for day, sport, minutes, kind in _BUSY_WEEK),
            strength_session(day="tue", minutes=45, workout_type="lower", difficulty=7, sid=f"s_bstr{iso[-2:]}tue0"),
            strength_session(day="thu", minutes=20, workout_type="rehab", sid=f"s_breh{iso[-2:]}thu0"),
        ]))
    hr, power = ("Z1", "Z2", "Z3", "Z4", "Z5a"), ("Z1", "Z2", "Z3", "Z4", "Z5")
    with session_scope(engine) as s:
        put_commitment(s, StandingCommitment.model_validate(_COMMUTE))
        for n in range(13):
            iso = iso_week_of(PEAK + dt.timedelta(weeks=n - 4))
            seed_item(s, _id(9_100 + n), {**MINIMAL["week"], "week": iso, "role": ("step", "unload", "taper")[n % 3],
                                          "hours": {"min": 10.5, "max": 12.5}})
        for n, (on, priority) in enumerate((("2026-12-20", "C"), ("2027-01-10", "B"), ("2027-01-24", "A"))):
            seed_item(s, _id(9_200 + n), {**MINIMAL["goal"], "title": _text(120), "on": on, "priority": priority})
        seed_item(s, _id(9_301), {**MINIMAL["episode"], "episode_type": "illness", "site": "made up",
                                  "status": "resolved", "onset": "2026-11-09", "closed_on": "2026-11-12",
                                  "current_state": "made up"})
        for back in range(60, -1, -1):  # the HRV night a day behind the others: each reading dated
            add_garmin_day(s, PEAK - dt.timedelta(days=back), overnight_hrv=None if back == 0 else 55 + back % 9,
                           resting_hr=44 + back % 5, sleep_min=420 + (back * 13) % 70)
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 240.0, "W", dt.date(2026, 10, 1))
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 251.0, "W", dt.date(2026, 11, 10))
        add_candidate(s, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 171.0, "bpm", dt.date(2026, 5, 1))
        add_candidate(s, AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 158.0, "bpm", dt.date(2026, 10, 1))
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 4, 15))
        add_candidate(s, AnchorSport.SWIMMING, AnchorId.CSS, 1.2, "m/s", dt.date(2026, 10, 1))
        for sport, anchor, value, unit, day, protocol in (
            (AnchorSport.CYCLING, AnchorId.LT1_POWER, 186.0, "W", dt.date(2026, 10, 20), "lt1_power_talk"),
            (AnchorSport.RUNNING, AnchorId.LT1_PACE, 3.2, "m/s", dt.date(2026, 11, 1), "lt1_pace_talk"),
        ):
            add_candidate(s, sport, anchor, value, unit, day, evidence_ref={"test_protocol_id": protocol})
        s.flush()
        for back in range(1, 29):
            day = PEAK - dt.timedelta(days=back + 6)
            at = dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC)
            _, sport, minutes, _ = _BUSY_WEEK[day.weekday()]
            zoned: dict = {}
            if sport == "run":
                zoned = {"load_basis": LoadBasis.HR, "zone_distribution": _zones(minutes, hr, (.2, .6, .1, .07, .03))}
                if back == 7:  # a summary alone: the whole duration in its average's zone
                    zoned = {"load_basis": LoadBasis.HR, "zone_distribution": {"Z2": minutes}, "data_tier": "partial"}
            elif sport == "bike" and day.weekday() == 4:
                zoned = {"load_basis": LoadBasis.HR, "zone_distribution": _zones(minutes, hr, (.3, .6, .1, 0, 0))}
            elif sport == "bike":
                zoned = {"load_basis": LoadBasis.POWER, "zone_distribution": _zones(minutes, hr, (.2, .5, .2, .1, 0)),
                         "power_zone_distribution": _zones(minutes, power, (.1, .5, .25, .1, .05))}
            week, day_code = iso_week_of(day), _BUSY_WEEK[day.weekday()][0]
            if sport == "run" and week == "2026-W46":
                zoned["planned_session_id"] = f"s_mrun46{day_code}0"
            elif week == "2026-W47" and (sport == "run" or back <= 5):
                zoned["planned_session_id"] = f"s_busy47{day_code}0"
            if back <= 5:  # the five newest rated, each completing its session of 2026-W47
                zoned["workout_rpe"] = 20 + 10 * back
                zoned["feel"] = 25 * (back % 3 + 2)
            if sport == "run":  # each an easy run (D235): its speed varied, its HR on a line, 3 bpm up in 21 days
                share = (1.0, 0.92, 1.06)[back % 3]
                speed = 1000 / 5.5 / 60 / share
                zoned |= {"moving_duration_s": round(minutes * 60 * share),
                          "avg_hr": round(60 + 25 * speed + (3 if back <= 14 else 0))}
                zoned.setdefault("workout_rpe", 30 + 10 * (back % 2))
                zoned.setdefault("feel", 50 + 25 * (back % 2))
            # A run recorded outdoors with a position fix, as an easy run must be (D235).
            located = {"activityType": {"typeKey": "running"}, "startLatitude": 55.7} if sport == "run" else None
            row = add_activity(s, at, sport=SportType(sport), minutes=minutes, key=f"max-{back}", raw_data=located,
                               load_score=minutes * 0.9, distance_km=minutes / 5.5 if sport == "run" else None, **zoned)
            if sport == "run":
                s.add(ActivitySplit(activity_result_id=row.id, split_order=0, duration_seconds=minutes * 60,
                                    distance_meters=minutes / 5.5 * 1000))
            if day.weekday() in (0, 2):
                add_activity(s, at + dt.timedelta(hours=10), sport=SportType.BIKE, minutes=32, key=f"maxcom-{back}",
                             load_score=20.0)
            if day.weekday() == 1:
                add_activity(s, at + dt.timedelta(hours=10), sport=SportType.STRENGTH, minutes=40,
                             key=f"maxstr-{back}", load_score=20.0)
        # The evening before PEAK's newest night (D237): Saturday's planned ride, done late, ending 21:00, within
        # 4 h of the fixture's habitual sleep onset (the nights' sleep starts, about 21:25), so ``latest`` names it.
        add_activity(s, dt.datetime.combine(PEAK - dt.timedelta(days=1), dt.time(18, 30), tzinfo=dt.UTC),
                     sport=SportType.BIKE, minutes=150, key="max-evening", load_score=135.0,
                     planned_session_id="s_busy48sat0", load_basis=LoadBasis.POWER,
                     zone_distribution=_zones(150, hr, (.2, .5, .2, .1, 0)),
                     power_zone_distribution=_zones(150, power, (.1, .5, .25, .1, .05)))


def _check_ins_at_their_largest(engine) -> dict[str, str]:
    """Three active check-ins beside the size at its largest, each prompt long enough that its line is cut at
    ``LINE_MAX`` (items 4a and 4b): a daily 0-10 answered on six of the seven days to ``PEAK``, today too; one
    asked on the long run's days, which ``PEAK`` holds, with no answer today; and a text one asked on the
    sweet-spot rides' days, answered on Tuesday's and not asked on ``PEAK``. Returns their ids by name."""
    from traen.interactions.store import record_check_in_answer

    ids: dict[str, str] = {}
    with session_scope(engine) as s:
        for name, kind, on_session in (("daily", "scale_0_10", None), ("long run", "scale_0_10", ("run", "long")),
                                       ("ride", "text", ("bike", "sweet_spot"))):
            question, _ = create_check_in(s, prompt=f"{name} {_text(150)}?", kind=kind, active_from="2026-11-16",
                                          active_to="2026-12-31", why=None, source="mcp", today=PEAK,
                                          on_session=on_session)
            ids[name] = question.id
        for back in (0, 1, 2, 4, 5, 6):
            record_check_in_answer(s, ids["daily"], str(back + 2), (PEAK - dt.timedelta(days=back)).isoformat(),
                                   source="mcp", today=PEAK)
        record_check_in_answer(s, ids["ride"], _text(60), "2026-11-24", source="mcp", today=PEAK)
    return ids


# The dose and the weeks back and ahead at their largest (the science post-review's size finding, 2026-12-09):
# the mark above was measured on D200's peak plan, nine rows of weeks and no zoned activity. Here the phase
# runs eight weeks ahead (thirteen rows), a week item sits on each, three goals with titles at the cap fall
# in three weeks, the 28 days are zoned on heart rate and power on two FTPs and two LTHRs, and each dose
# week holds strength, rehab and a weekday commute. ``DOSE_MARK_CHARS`` is set from this measurement:
# 6,041 on the peak day once joined with the days dated in full (dose 4,633 at character 347, 19.7 % of the
# brief; the weeks 1,408 at 5,002, 6.0 %) and 5,909 on the label-heavy day (2026-12-09). On the peak day the
# never-cut part is then 21,634 of 24,000 and every cut is made; the fallback keeps the goals one line each
# and the phase without its method (23,576 characters), where it used to leave them out (21,568): the
# owner's 24,000 is there so the dose does not push goals and phase out (D200). Then every anchor went on
# record, each run done records a lap and the runs of two weeks are planned and matched, so the run spike
# by distance, the anchors line and the run calibration print (D229, D230): 6,425 on the peak day, the
# brief 23,960 with goals and phase kept. With the latest readings at their largest too (D232: a closed and
# an open illness, the HRV a night behind the others, five sessions rated), joined: 6,906 on the peak day
# (dose 5,497, weeks 1,409), the brief leaving goals and phase out (22,582), and 6,774 on the label-heavy
# day, its never-cut part 24,343, over the default. Trimmed so it fits again (D232): ``latest`` 545 to 463
# characters, the weeks' legend 371 to 297, the brief saying the sports columns once, and the dose's
# zero counts, the spike's minutes reference and the difference cells' basis word said where they first
# stand: 6,378 on the peak day (dose 5,043 at character 347, 21.1 %; the weeks 1,335 at 5,412, 5.6 %), the
# brief 23,914 with goals one line each and the phase without its method; 6,246 on the label-heavy day,
# its never-cut part 23,717. Then each anchor's staleness band where not fresh and the run calibration on a
# line of its own, the anchors' sports said by their names (D230's review): 6,389 on the peak day (dose 5,054
# at character 347, 21.1 %), the brief 23,925; 6,257 on the label-heavy day (2026-12-09). Then the 3-night means
# (D234): 6,395 and 6,263. Then each reading whose reference left the closed illness's nights out says so, on all
# three (D234's review): 6,422 on the peak day (dose 5,087 at character 347, 21.2 %), the brief 23,958 with goals
# and phase kept; 6,290 on the label-heavy day (2026-12-10). Then each session's feel beside its RPE and the easy
# runs' HR at pace, the runs seeded so it prints at the snapshot's longest line (D235): 6,571, goals and phase out;
# trimmed (``DOSE_MARK_CHARS`` says how): 6,473 on the peak day (dose 5,138 at character 328, 21.4 %; the weeks 1,335
# at 5,488, 5.6 %), the brief 23,990 with goals and phase kept; 6,341 on the label-heavy day (2026-12-10). On k from
# the anchors (the science post-review's must 1) the line reads the fixture's +3 where the fitted line read +2, at
# the same length: no size moved (2026-12-10). An easy run needs a position fix since the code review, so the runs
# carry one; the HR at pace is the brief's alone, a write's ``latest`` 611 to 494 here: no size of the brief moved.
# Then the evening before the newest night and a closed illness's days and sessions since (D237), seeded so both
# print: 6,546 on the peak day (dose 5,205, weeks 1,341), goals and phase out, and 6,414 on the label-heavy day, its
# brief 24,088 over the default; trimmed (``DOSE_MARK_CHARS`` says how): 6,462 on the peak day (dose 5,137 at
# character 312, 21.4 %; the weeks 1,325 at 5,471, 5.5 %; ``latest`` 619 to 686, a write's 494 to 561), the brief
# 23,963 with goals and phase kept; 6,330 on the label-heavy day, its brief 23,919 (2026-12-10). With the night's
# habitual onset after the evening's finish (``, onset 21:25``) and ``activities since`` for ``sessions since`` (the
# science post-review's shoulds 1 and 4): 6,477 on the peak day (dose 5,152, weeks 1,325; ``latest`` 701, a write's
# 576), the brief 23,978 with goals and phase kept, 3 under the mark and 22 under the default; 6,345 on the
# label-heavy day, its brief 23,934 (2026-12-10). Then both LT1s on record from talk tests, current, so each prints
# beside its upper anchor, and the time-in-zone rule naming drift as well as lag (D250): 6,527 (dose 5,202), the
# goals and phase pushed out; paid for inside the dose by trims each fact kept (``DOSE_MARK_CHARS`` says how):
# 6,476 on the peak day (dose 5,151, weeks 1,325), the brief 23,977 with goals and phase kept; 6,351 on the
# label-heavy day (2026-12-10).
# Then run and bike tempo as quality (D255 a): 6,526; trimmed inside the dose (DOSE_MARK_CHARS says how):
# 6,471 on the peak day (2026-12-10). Then ``quality, not hard:`` back and the key ``time_in_zone_28d`` (+23), with
# trims inside the dose (DOSE_MARK_CHARS says how): 6,476 on the peak day (dose 5,151, weeks 1,325), the brief
# 23,977; 6,351 on the label-heavy day, its brief 23,940 (2026-12-10).
# With the weeks' runs column (D243) and its trims outside the dose part: 6,528 on the peak day (weeks 1,377 at
# 5,472, 5.7 %), the brief 23,972 with goals and phase kept, 2 under the mark of 6,530; 6,403 on the label-heavy
# day, its brief 23,945 (2026-12-11). With five labels defined where they print, swim's mid zones named and their
# trims (D274 and its reviews; ``DOSE_MARK_CHARS`` says how): 6,570 on the peak day (dose 5,195, weeks 1,375), its
# brief 22,932 with goals one line each and the phase kept (the phase lost its gates with D260); 6,445 on the
# label-heavy day, its brief 23,940 (2026-12-12). With the index's history and its graded cut (D280), no cut moved and
# no mark: the peak day's fallback gives back its eleven open items' lines, the four past weeks counted as history
# (23,522, part 1 +6 for ``index to its newest lines``); the label-heavy day counts the history apart (23,967). With
# D280's review part 1 names no index cut once the index printed whole: the peak day 23,495, the label-heavy day as
# before (2026-12-12). With the athlete's own week in place of four rules and all seven days of the next week outside it
# (E-S342): 6,970 on the peak day (dose 5,595 at character 219, 23.8 %; the weeks 1,375), the brief 23,499 with goals
# and phase kept, that week 1,002 of it at character 10,690 (4.3 %), after the goals and the phase; 6,845 on the
# label-heavy day, its brief 23,990 (2026-12-31).
@pytest.mark.parametrize("labelled", [False, True], ids=["peak", "label-heavy"])
def test_the_dose_and_the_weeks_back_and_ahead_fit_their_mark_at_their_largest(engine, labelled):
    with session_scope(engine) as s:
        seed_peak_fixture(s, labelled=labelled, phase_ends=MAX_PHASE_ENDS, phase_title=_text(120),
                          illness_onset="2026-11-26")
    _plan_at_its_largest(engine)
    peak = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    (dose, dose_at), (weeks, weeks_at) = _part(peak.text, "training dose"), _part(peak.text, WEEKS_HEADING)
    intensity = next(line for line in _section(peak.text, "training dose").splitlines()
                     if line.startswith("time_in_zone_28d: "))
    latest = next(line for line in _section(peak.text, "training dose").splitlines() if line.startswith("latest: "))
    print(f"{'label-heavy' if labelled else 'peak'} day at its largest: the brief {peak.chars:,} of "
          f"{DEFAULT_CHARS:,}, cut {peak.cut}; fixed_chars {peak.fixed_chars:,}, the rest of it "
          f"{peak.fixed_chars - dose - weeks:,} (mark {FIXED_MARK_CHARS:,}); the dose {dose:,} at character "
          f"{dose_at:,} ({dose / peak.chars:.1%}), the weeks back and ahead {weeks:,} at {weeks_at:,} "
          f"({weeks / peak.chars:.1%}), together {dose + weeks:,} (mark {DOSE_MARK_CHARS:,}); "
          f"time_in_zone_28d {len(intensity)}, latest {len(latest)}", file=sys.stderr)
    print(intensity, latest, _section(peak.text, WEEKS_HEADING), sep="\n", file=sys.stderr)
    rows = _section(peak.text, WEEKS_HEADING).splitlines()[2:]
    assert len(rows) == 4 + 1 + 8 and all("\t10.5-12.5\t" in row for row in rows)
    # The anchors that zoned the minutes by name, their values said once on the anchors line (D230); the FTP
    # that zoned rides before it changed keeps its value and date.
    assert "(zoned on lthr_run)" in intensity and "(zoned on ftp, lthr_bike, ftp 240 W 2026-10-01 fresh)" in intensity
    assert "by avg HR only" in intensity
    anchors = next(line for line in _section(peak.text, "training dose").splitlines() if line.startswith("anchors: "))
    # Each LT1 beside its upper anchor, compact (D250).
    assert anchors == ("anchors: threshold_pace 4:16/km 2026-04-15 stale very_stale, lt1 5:12/km talk, lthr_run 171 "
                       "bpm 2026-05-01 current aging, ftp 251 W 2026-11-10 current, lt1 186 W talk, lthr_bike 158 bpm "
                       "2026-10-01 current, css 1:23/100m 2026-10-01 current aging")
    assert intensity.startswith("time_in_zone_28d: low Z1-2, mid Z3-4 (swim Tempo-Threshold), high Z5+; one basis per "
                                "activity; HR lags short reps, drifts up on long work: ")
    assert "· easy runs HR at pace +3 bpm, 21d (6) vs 56d before (6); RPE/feel 3.5/4 vs 3.5/3.5; pace 0.79" in latest
    calibration = "\ncalibration: recorded run load median 1.10 of planned, 60d (n 6,"
    assert calibration in _section(peak.text, "training dose")
    assert "by distance: est. 17.3 km (all laps, 90d)" in _section(peak.text, "training dose")
    assert "illness i_000000009301 2026-11-09 to 2026-11-12, 17d ago, 14 activities since, " in latest
    assert "normal, 433; after bike endurance 150 min to 21:00, habitual onset 21:25 · RPE/feel" in latest
    # Each label the coach reads defined where it prints (D274): no review written, the projected baseline's own
    # days, the weeks' intensity as planned; the day lines' unit on the brief's first day with a total alone.
    dose_text = _section(peak.text, "training dose")
    assert "\ndeviations_28d: no review written\n" in dose_text
    assert " · baseline projected: 1 of its 28d planned · " in dose_text
    assert dose_text.count("\nplanned_time_in_zone: run low 200; bike low 285; swim low 50 min\n") == 2
    assert "\nintensity: " not in dose_text
    assert dose_text.count(" min, load ") == 1
    assert "\nMon 2026-11-23 run 45 easy missed · bike 30 commitment = 75 min, load 57\n" in dose_text
    # The seven days of the next week outside the athlete's own, each said; no day before today is.
    outside = [line for line in dose_text.splitlines() if " · counts " in line]
    assert len(outside) == 7 and outside[0] == (
        "Mon 2026-11-30 run 45 easy · bike 30 commitment = 75, load 57 · counts 120 min with Rowing club 75 not "
        "planned, over the athlete's usual 60 min")
    assert outside[2].endswith("· counts 50 min, over the 45 min of Cabin days · swim is closed to the athlete")
    assert dose + weeks <= DOSE_MARK_CHARS
    assert peak.fixed_chars - dose - weeks <= FIXED_MARK_CHARS
    assert peak.fixed_chars <= DEFAULT_CHARS and not peak.over_budget
    if not labelled:
        # The fallback's index then gives back every line in the room left (D280), so it is whole and part 1 says no
        # index cut (D280's review).
        assert _section(peak.text, "index").splitlines()[-1] == "history: 4 past weeks (plan_items, open or kind)"
        assert LEFT_OUT_KEPT_AIMS.removesuffix(f"; {INDEX_CUT}") in peak.text.split("\n\n")[0].splitlines()
        assert "\n== goals ==\n" in peak.text and "\n== current phase ==\n" in peak.text


# The check-ins at their largest beside the size at its largest (items 4a and 4b, 2026-12-10): three active, each
# line cut at ``LINE_MAX``, one with no answer today. The fixtures above hold no check-in, and at 23,925 and
# 23,862 characters no line of 160 fits beside them. Before 4a the same three printed two lines (the
# unanswered one, and the ride's on a day Today does not ask it, the 4b bug): on the peak day the brief left
# goals and phase out (22,382), on the label-heavy day it went over the budget (24,248, its never-cut part
# alone 24,114 with the note). With 4a and 4b, on the peak day the three lines print whole (483 characters at
# character 9,389, 2.1 % of the brief) and the goals and phase are left out: the brief 22,543. On the
# label-heavy day they do not fit even with goals and phase left out, so the fallback cuts them to one line
# (91 at 11,198, 0.4 %): the brief 23,948, within the budget (2026-12-10). Joined with D235, whose trims left
# the label-heavy day at its largest 23,946 (54 to spare), that line went over: 24,101, over budget. The cut
# line names no tool since (D236): the peak day 22,627, the three lines 483 at 9,473 (2.1 %), goals and phase
# left out; the label-heavy day 23,995, the line 54 at 11,282 (0.2 %) (2026-12-10).
# Joined with D237's ``latest`` and trims: the peak day 22,600, the three lines 483 at 9,446 (2.1 %), goals and phase
# left out; the label-heavy day 23,968, the line 54 at 11,255 (0.2 %), 32 to spare (2026-12-10). With the onset and
# ``activities since`` in ``latest``: the peak day 22,615 (the lines at 9,461), the label-heavy day 23,983 (the line
# at 11,270), 17 to spare (2026-12-10). With the dose's
# trims since (DOSE_MARK_CHARS): the peak day 22,618, the label-heavy day 23,993, 7 to spare (2026-12-10).
# With the weeks' runs column and its trims (D243): the peak day 22,623, the label-heavy day 23,998, 2 to spare
# (2026-12-11). With the gate kind retired (D260) the phase no longer prints gates under it, so on the peak day
# the fallback keeps the goals one line each and the phase without its method beside the three whole lines:
# 23,419; the label-heavy day 23,998 (2026-12-11). With D274's labels, swim's mid zones named and the trims
# (``DOSE_MARK_CHARS``): the peak day 23,414, the label-heavy day 23,993, 7 to spare, its cuts as before (2026-12-12).
# With the index's history and graded cut (D280): the peak day 23,918, its index ten lines given back; the label-heavy
# day 23,998 as measured just before it, 2 to spare and so no room for the history, which stays counted among the weeks.
# With D280's review part 1 names no index cut once the index printed whole: the peak day gives back all eleven lines,
# 23,977; the label-heavy day 23,998 as before (2026-12-12).
# With the key sessions' first line at its largest (nine done, none assessed: +188), paid for by a rule's standing
# review said once, in the part's heading (13 rules on the peak day, 19 on the label-heavy one): the peak day 23,967,
# the label-heavy day 23,902 with its history counted apart, 98 to spare (2026-12-30). With the athlete's own week and
# the days outside it: the peak day 23,981, the label-heavy day 23,876, 124 to spare (2026-12-31).
@pytest.mark.parametrize("labelled", [False, True], ids=["peak", "label-heavy"])
def test_the_check_ins_at_their_largest_keep_the_brief_within_its_budget(engine, labelled):
    with session_scope(engine) as s:
        seed_peak_fixture(s, labelled=labelled, phase_ends=MAX_PHASE_ENDS, phase_title=_text(120),
                          illness_onset="2026-11-26")
    _plan_at_its_largest(engine)
    ids = _check_ins_at_their_largest(engine)
    peak = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    due = _section(peak.text, "due and waiting")
    lines = [line for line in due.splitlines() if "check-in" in line]
    size, at = sum(len(line) + 1 for line in lines), peak.text.index(lines[0])
    dose = _dose_chars(peak)
    print(f"{'label-heavy' if labelled else 'peak'} day at its largest with three check-ins: the brief {peak.chars:,} "
          f"of {DEFAULT_CHARS:,}, cut {peak.cut}; fixed_chars {peak.fixed_chars:,}; the check-ins {size:,} in "
          f"{len(lines)} lines at character {at:,} ({size / peak.chars:.1%})", file=sys.stderr)
    assert peak.chars <= DEFAULT_CHARS and not peak.over_budget
    assert peak.fixed_chars - dose <= FIXED_MARK_CHARS
    if labelled:
        assert peak.cut[-1] == CHECK_INS_CUT
        assert lines == [f"3 check-ins cut to fit; no answer today: {ids['long run']}"]
        given_back, kept, counted = _section(peak.text, "index").splitlines()
        assert " goal planned · " in given_back  # the one line the room left holds
        assert kept == "i_ownself00008 profile standing · Watch and strap"
        assert counted == ("15 more open items: fact 2, goal 2, phase 1, schedule 1, week 9; history: 4 past weeks "
                           "(plan_items, open or kind)")
        return
    # The athlete's answers whole, and what the plan is for in its cut form beside them; the index gives back every
    # line in the room left (D280), so it is whole and part 1 says no index cut (D280's review).
    assert CHECK_INS_CUT not in peak.cut
    assert _section(peak.text, "index").splitlines()[-1] == "history: 4 past weeks (plan_items, open or kind)"
    assert LEFT_OUT_KEPT_AIMS.removesuffix(f"; {INDEX_CUT}") in peak.text.split("\n\n")[0].splitlines()
    assert len(lines) == 3 and all(len(line) == LINE_MAX for line in lines)
    assert lines[0].startswith(f"{ids['daily']} check-in · last 7 days: 11-23 8, 11-24 7, 11-25 6, 11-27 4, 11-28 3, "
                               "11-29 2 · daily made up")
    assert lines[1].startswith(f"{ids['long run']} check-in on run/long days · no answer today · last 7 days: none · ")
    assert lines[2].startswith(f"{ids['ride']} check-in on bike/sweet_spot days · last 7 days: 11-24 text · ride ")


def _opinions_at_their_most(engine) -> None:
    """Three opinions in a week, each with two points kept and a day to watch by, and the longest texts kept."""
    point = {"weight": "material", "about": "x", "read": "x", "stake": "x", "watch": _text(900),
             "watch_by": "2026-12-20"}
    with session_scope(engine) as s:
        for n in range(3):
            s.add(SecondOpinion(
                id=f"o_00000000000{n}", caller="mcp", decision="block", starts_on=PEAK, ends_on=dt.date(2026, 12, 20),
                asked={}, status="done", report={"points": [{"n": 1, **point}, {"n": 2, **point}]},
                created_at=dt.datetime.combine(PEAK, dt.time(8)),
                answers=[{"point": p, "did": "kept", "why": "x"} for p in (1, 2)]))


@pytest.mark.parametrize("labelled", [False, True], ids=["peak", "label-heavy"])
def test_second_opinions_never_push_the_goals_and_the_phase_out(engine, labelled):
    """On the largest day they are left out and named; the never-cut part is what it was without them."""
    with session_scope(engine) as s:
        seed_peak_fixture(s, labelled=labelled, phase_ends=MAX_PHASE_ENDS, phase_title=_text(120),
                          illness_onset="2026-11-26")
    _plan_at_its_largest(engine)
    before = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    _opinions_at_their_most(engine)
    after = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    assert after.cut == before.cut and after.chars <= DEFAULT_CHARS and not after.over_budget
    assert "hypotheses, second opinions, drift, last changes" in after.text and "o_0000" not in after.text
    for heading in ("goals", "current phase"):
        assert (f"\n== {heading} ==\n" in after.text) == (f"\n== {heading} ==\n" in before.text)


def test_second_opinions_are_cut_to_their_count_before_the_hypotheses(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", {**MINIMAL["phase"], "starts_on": "2026-11-16", "ends_on": "2026-12-20"})
    _opinions_at_their_most(engine)
    whole = _brief(engine, PEAK)
    head, *lines = _section(whole.text, "second opinions").splitlines()
    assert head == "0 points without an answer, 6 to watch; second_opinion(id) returns each whole"
    assert len(lines) == 6 and all(len(line) == 2 * LINE_MAX for line in lines)
    assert lines[0].startswith("by 2026-12-20 o_000000000000 point 1, kept · watch for: ")
    cut = _brief(engine, PEAK, max_chars=whole.chars - 1_500)
    assert OPINIONS_CUT in cut.cut and "hypotheses to one line each" not in cut.cut
    assert _section(cut.text, "second opinions") == head and OPINIONS_CUT in cut.text


def _looks_at_their_most(engine) -> None:
    """More looks between reviews than the part lists, each about four things, the newest first to be read."""
    refs = [[f"s_madeup{n}{k}0" for k in range(4)] for n in range(LOOK_LINES + 1)]
    with session_scope(engine) as s:
        thread = CoachThread()
        s.add(thread)
        s.flush()
        for n, sessions in enumerate(refs):
            began = dt.datetime.combine(PEAK, dt.time(8)) - dt.timedelta(days=n)
            turn = CoachTurn(thread_id=thread.id, athlete_seq=n + 1, status="done", created_at=began)
            s.add(turn)
            s.flush()
            about = [("no_trace", ref) for ref in sessions] if n != 1 else [(k, f"wake_{k[0]}") for k in WAKE_KINDS]
            s.add(CoachLook(turn_id=turn.id, created_at=began, outcome="no_change" if n else "changed",
                            changes=0 if n else 2,
                            events=[{"kind": kind, "ref": ref, "day": "2026-11-30"} for kind, ref in about]))
        failed = CoachTurn(thread_id=thread.id, athlete_seq=99, status="failed", created_at=began)
        s.add(failed)
        s.flush()
        s.add(CoachLook(turn_id=failed.id, created_at=began, outcome="failed", events=[]))


@pytest.mark.parametrize("labelled", [False, True], ids=["peak", "label-heavy"])
def test_looks_never_push_the_goals_and_the_phase_out(engine, labelled):
    """On the largest day they are left out and named, as the second opinions are."""
    with session_scope(engine) as s:
        seed_peak_fixture(s, labelled=labelled, phase_ends=MAX_PHASE_ENDS, phase_title=_text(120),
                          illness_onset="2026-11-26")
    _plan_at_its_largest(engine)
    before = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    _looks_at_their_most(engine)
    after = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    assert after.cut == before.cut and after.chars <= DEFAULT_CHARS and not after.over_budget
    assert "hypotheses, looks between reviews, drift, last changes" in after.text and "s_madeup" not in after.text
    for heading in ("goals", "current phase"):
        assert (f"\n== {heading} ==\n" in after.text) == (f"\n== {heading} ==\n" in before.text)


def test_looks_are_listed_newest_first_and_cut_to_their_count_before_the_drift(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", {**MINIMAL["phase"], "starts_on": "2026-11-16", "ends_on": "2026-12-20"})
    assert "looks between reviews" not in _brief(engine, PEAK).text
    _looks_at_their_most(engine)
    whole = _brief(engine, PEAK)
    head, *lines = _section(whole.text, "looks between reviews").splitlines()
    assert head == ("6 in the last 8 days by the coach in the app, 1 changed the plan; "
                    "what is named here has been looked at, and one that asked waits for the athlete's answer")
    assert len(lines) == LOOK_LINES and all(len(line) <= LINE_MAX for line in lines)
    assert lines[0].endswith(" · changed 2") and lines[1].endswith(" · no change")
    assert lines[0].startswith(f"{PEAK.isoformat()} · no_trace s_madeup000, no_trace s_madeup010, ")
    assert " · wake-up wake_p, wake-up wake_w · no change" in lines[1]
    cut = _brief(engine, PEAK, max_chars=max(4_000, whole.chars - 300))
    assert LOOKS_CUT in cut.cut and "drift list to its first findings" not in cut.cut
    assert _section(cut.text, "looks between reviews") == head and LOOKS_CUT in cut.text


# ── the order and what each part holds ───────────────────────────────────────


def _yaml(content: dict) -> str:
    return yaml.safe_dump(content, sort_keys=False)


def _create(engine, *contents: dict, clock: dt.datetime) -> list[str]:
    with time_machine.travel(clock, tick=False):
        result = put_items(engine, [ItemPut(item_yaml=_yaml(c), base_revision="new") for c in contents],
                           reason="made-up reason", author="mcp", stamp_measures=pm.stamp,
                           print_measure=pm.print_measure)
    return [o.id for o in result.items]


CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
TODAY = dt.date(2026, 11, 25)


def test_the_parts_come_in_order_and_a_rule_of_a_phase_not_current_goes_to_the_index(engine):
    phase, later = _create(engine, MINIMAL["phase"], {**MINIMAL["phase"], "title": "Build", "starts_on": "2026-12-21",
                                                      "ends_on": "2027-01-17"}, clock=CLOCK)
    goal, kept, tied, ask, week = _create(
        engine, {**MINIMAL["goal"], "on": "2026-12-20"},
        {**MINIMAL["rule"], "title": "Current rule", "phase": phase},
        {**MINIMAL["rule"], "title": "Later rule", "limit": "later limit", "phase": later, "review_on": "standing"},
        {**MINIMAL["ask"], "question": "made-up question?"},
        MINIMAL["week"], clock=CLOCK)
    text = _brief(engine, TODAY).text
    headings = [line for line in text.splitlines() if line.startswith("== ")]
    # What the plan is for (the dose, the weeks around, the goals, the phase) before what limits it (D225).
    assert headings == [
        "== training dose ==", "== weeks back and ahead ==", "== due and waiting ==", "== goals ==",
        "== current phase ==", f"== {OWN_WEEK_HEADING} ==", f"== {STANDING_HEADING} ==",
        f"== {OWN_PROFILE_HEADING} ==", f"== {KEY_HEADING} ==", "== this week and next ==", "== open hypotheses ==",
        "== due in the next 14 days ==", "== drift ==", "== last changes ==", "== index ==",
    ]
    sections = dict(zip(headings, text.split("\n== ")[1:], strict=True))
    assert ask in sections["== due and waiting =="]
    assert kept in sections["== rules in force (review standing unless said) and episodes =="]
    assert tied not in sections["== rules in force (review standing unless said) and episodes =="]
    assert tied in sections["== index =="]
    assert "later limit" not in text  # the index line holds the title, not the rule
    assert goal in sections["== goals =="] and phase in sections["== current phase =="]
    assert f"2026-W48 this week: {week}\n" in sections["== this week and next =="]
    assert "\n2026-W48\thold\t" in sections["== weeks back and ahead =="]
    assert "hold" not in sections["== this week and next =="]
    assert later in sections["== index =="]


def test_due_lines_run_oldest_first_and_an_unanswered_check_in_is_listed(engine):
    late, early = "i_dddddddddd01", "i_dddddddddd02"
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", MINIMAL["phase"])
        seed_item(s, late, {**MINIMAL["hypothesis"], "check_on": "2026-11-24"})
        seed_item(s, early, {**MINIMAL["hypothesis"], "claim": "an earlier claim", "check_on": "2026-11-20"})
        seed_item(s, "i_dddddddddd03", {**MINIMAL["hypothesis"], "claim": "a later claim", "check_on": "2026-11-26"})
        question, _ = create_check_in(s, prompt="made-up check-in?", kind="bool", active_from="2026-11-20",
                                      active_to="2026-11-30", why=None, source="mcp", today=TODAY)
    due = _section(_brief(engine, TODAY).text, "due and waiting")
    assert due.index(early) < due.index(late)
    assert "i_dddddddddd03" not in due  # due tomorrow: in the next 14 days, not due
    assert f"{question.id} check-in · no answer today" in due


def test_part_one_names_the_previous_brief_and_the_writes_since(engine):
    _create(engine, MINIMAL["note"], clock=CLOCK)
    assert "previous plan_brief call: none recorded" in _brief(engine, TODAY).text
    # A revision's ts is the database's clock (WORKLOG D136), so the recorded call takes it too.
    with session_scope(engine) as s:
        s.add(ToolCall(tool="plan_brief", called_at=func.clock_timestamp(), duration_ms=5, outcome="ok",
                       caller="mcp"))
    _create(engine, {**MINIMAL["note"], "title": "Second"}, {**MINIMAL["note"], "title": "Third"},
            clock=CLOCK + dt.timedelta(hours=2))
    _create(engine, {**MINIMAL["note"], "title": "Fourth"}, clock=CLOCK + dt.timedelta(hours=3))
    assert re.search(r"previous plan_brief call: \d{4}-\d\d-\d\dT\d\d:\d\dZ · plan writes since: 2\n",
                     _brief(engine, TODAY).text)


def _goal_edit(engine, goal_id: str, *, clock: dt.datetime, revision: int = 1, **fields) -> None:
    with time_machine.travel(clock, tick=False):
        change_goal(engine, goal_id, GoalChanges(revision=revision, **fields), author=APP)


def test_part_one_says_how_many_of_the_writes_since_are_the_athletes_own(engine):
    """The athlete's changes of a goal in the app are plan writes a coach did not make: counted among them, and said."""
    (goal,) = _create(engine, {**MINIMAL["goal"], "on": "2026-12-20"}, clock=CLOCK)
    with session_scope(engine) as s:
        s.add(ToolCall(tool="plan_brief", called_at=func.clock_timestamp(), duration_ms=5, outcome="ok",
                       caller="mcp"))
    _create(engine, MINIMAL["note"], clock=CLOCK + dt.timedelta(hours=1))
    assert "· plan writes since: 1\n" in _brief(engine, TODAY).text
    _goal_edit(engine, goal, clock=CLOCK + dt.timedelta(hours=2), target_time_s=5_700)
    assert "· plan writes since: 2, 1 by the athlete in the app\n" in _brief(engine, TODAY).text


def test_the_goals_and_the_last_changes_print_what_the_athlete_changed(engine):
    """What it is now stands with the goal, what it was with the change: the coach need read no revision to know."""
    (goal,) = _create(engine, {**MINIMAL["goal"], "on": "2026-12-20", "target": "not stated"}, clock=CLOCK)
    assert "target: not stated" in _section(_brief(engine, TODAY).text, "goals")
    _goal_edit(engine, goal, clock=CLOCK + dt.timedelta(hours=1), on="2026-12-21", target_time_s=5_700)
    text = _brief(engine, TODAY).text
    goals = _section(text, "goals")
    assert "target time: 1:35:00" in goals and "target: not stated" not in goals
    edited, created = [row for row in _section(text, "last changes").splitlines() if goal in row]
    assert edited.endswith(
        " · by the athlete · Changed on the Profile: day (was Sun 20 Dec 2026), target time (was none).")
    assert "by the athlete" not in created


@pytest.mark.parametrize("caller, whose, hours_ago", [
    ("mcp", " through the plugin", 3), ("coach", " in the app's coach chat", 2),
    ("cli", "", 1), (None, "", 1),  # no surface: the latest call of any caller
])
def test_part_one_counts_from_the_callers_own_previous_call_and_says_whose(engine, caller, whose, hours_ago):
    assert f"\nprevious plan_brief call{whose}: none recorded\n" in _brief(engine, TODAY, caller=caller).text
    with session_scope(engine) as s:
        now = s.execute(select(func.clock_timestamp())).scalar_one()
        for called_by, hours in (("mcp", 3), ("coach", 2), ("cli", 1)):
            s.add(ToolCall(tool="plan_brief", called_at=now - dt.timedelta(hours=hours), duration_ms=5, outcome="ok",
                           caller=called_by))
    called = f"{now - dt.timedelta(hours=hours_ago):%Y-%m-%dT%H:%MZ}"
    assert (f"\nprevious plan_brief call{whose}: {called} · plan writes since: 0\n"
            in _brief(engine, TODAY, caller=caller).text)


def test_part_one_counts_input_that_landed_while_the_previous_brief_was_read(engine):
    """The previous call's record is stamped after it was answered, so the window opens where that
    brief began, less the slack: an input landing while it was read counts in the next brief; one
    from before it does not."""
    with session_scope(engine) as s:
        s.add(ToolCall(tool="plan_brief", called_at=func.clock_timestamp(), duration_ms=1_500, outcome="ok",
                       caller="mcp"))
    with session_scope(engine) as s:
        recorded = s.execute(select(func.max(ToolCall.called_at))).scalar_one()
        began = recorded - dt.timedelta(milliseconds=1_500)
        s.add(AthleteInput(kind="comment", ref="c_during", at=recorded - dt.timedelta(milliseconds=200)))
        s.add(AthleteInput(kind="report", ref="r_at_start", at=began - INPUT_SLACK / 2))
        s.add(AthleteInput(kind="answer", ref="a_before", at=began - INPUT_SLACK - dt.timedelta(seconds=1)))
    about = _brief(engine, TODAY).text.split("\n\n")[0]
    assert "athlete's input in the app since: session comments 1 · session reports 1 (" in about, about


def test_a_week_written_before_its_phase_moved_is_drift_until_confirmed(engine):
    phase, week = _create(engine, MINIMAL["phase"], MINIMAL["week"], clock=CLOCK)
    drift = _brief(engine, TODAY).text.split("== drift ==")[1].split("== last changes")[0]
    assert week not in drift
    with session_scope(engine) as s:
        from traen.plan.items_read import item_token_for

        token = item_token_for(s, phase)
    moved = {**MINIMAL["phase"], "id": phase, "ends_on": "2026-12-27"}
    with time_machine.travel(CLOCK + dt.timedelta(hours=1), tick=False):
        put_items(engine, [ItemPut(item_yaml=_yaml(moved), base_revision=token)], reason="longer base",
                  author="mcp", stamp_measures=pm.stamp, print_measure=pm.print_measure)
    drift = _brief(engine, TODAY).text.split("== drift ==")[1].split("== last changes")[0]
    assert f"written before its parent changed: {week} week was last written before {phase}'s dates changed" in drift
    with time_machine.travel(CLOCK + dt.timedelta(hours=2), tick=False):
        put_items(engine, [], reason="the week stands", author="mcp", stamp_measures=pm.stamp,
                  print_measure=pm.print_measure, confirm=[week])
    drift = _brief(engine, TODAY).text.split("== drift ==")[1].split("== last changes")[0]
    assert week not in drift


def test_cuts_are_made_from_the_end_inward_and_a_cut_item_keeps_its_id(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", {**MINIMAL["phase"], "method": {"run": _text(3_800)}})
        for n in range(30):
            seed_item(s, _id(500 + n), {**MINIMAL["note"], "title": f"Note {n}", "text": _text(50)})
    whole = _brief(engine, TODAY, max_chars=24_000)
    assert whole.cut == [] and _text(3_800) in whole.text
    cut = _brief(engine, TODAY, max_chars=4_000)
    assert cut.cut == list(CUT_ORDER[: len(cut.cut)]) and "phase method to the index" in cut.cut
    assert _text(3_800) not in cut.text and "i_aaaaaaaaaaa1" in cut.text
    assert cut.chars <= 4_000 and not cut.over_budget


def test_the_index_is_cut_before_the_phase_s_method_the_goals_and_the_weeks(engine):
    """What a Claude can list again with plan_items goes first; what it plans from stays (D154)."""
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", {**MINIMAL["phase"], "method": {"run": _text(2_000)}})
        for n in range(60):
            seed_item(s, _id(800 + n), {**MINIMAL["note"], "title": f"Note {n} {_text(60)}", "text": _text(50)})
    cut = _brief(engine, TODAY, max_chars=7_000)
    assert cut.cut == ["index to its counts"]
    assert _text(2_000) in cut.text and cut.chars <= 7_000


# ── session writes beside the items ─────────────────────────────────────────


def _sessions_week(sid: str) -> None:
    seed_week(week_yaml("2026-W49", [endurance_session(sport="run", day="wed", minutes=40, workout_type="easy",
                                                       sid=sid, title="Easy")]))


def test_a_session_write_after_the_previous_brief_counts_among_the_writes_since(engine):
    with session_scope(engine) as s:
        s.add(ToolCall(tool="plan_brief", called_at=func.clock_timestamp(), duration_ms=5, outcome="ok",
                       caller="mcp"))
    _sessions_week("s_briefsince")
    about = _brief(engine, TODAY).text.split("\n\n")[0]
    assert re.search(r"plan writes since: [1-9]", about), about


def test_a_session_written_before_its_phase_moved_is_drift(engine):
    _sessions_week("s_briefdrift")
    (phase,) = _create(engine, MINIMAL["phase"], clock=CLOCK)
    with session_scope(engine) as s:
        from traen.plan.items_read import item_token_for

        token = item_token_for(s, phase)
    with time_machine.travel(CLOCK + dt.timedelta(hours=1), tick=False):
        put_items(engine, [ItemPut(item_yaml=_yaml({**MINIMAL["phase"], "id": phase, "ends_on": "2026-12-27"}),
                                   base_revision=token)], reason="longer base", author="mcp",
                  stamp_measures=pm.stamp, print_measure=pm.print_measure)
    drift = _brief(engine, TODAY).text.split("== drift ==")[1].split("== last changes")[0]
    assert f"s_briefdrift session on 2026-12-02 was last written before {phase}'s dates changed" in drift


def test_a_stored_session_whose_day_reads_as_no_date_leaves_the_drift_read_standing(engine):
    """``day`` is free text in storage: a row no date can be read from names no phase span, and
    must not take the whole brief down with a ValueError."""
    from sqlalchemy import update

    from traen.db.coach_models import PlanSession

    _sessions_week("s_briefdrift")
    # A later week than the brief's now and next, whose loads read every session of their weeks.
    seed_week(week_yaml("2026-W51", [endurance_session(sport="run", day="fri", minutes=40, workout_type="easy",
                                                       sid="s_briefbadd1", title="Easy")]))
    with session_scope(engine) as s:
        s.execute(update(PlanSession).where(PlanSession.id == "s_briefbadd1").values(day="not-a-day"))
    (phase,) = _create(engine, MINIMAL["phase"], clock=CLOCK)
    with session_scope(engine) as s:
        from traen.plan.items_read import item_token_for

        token = item_token_for(s, phase)
    with time_machine.travel(CLOCK + dt.timedelta(hours=1), tick=False):
        put_items(engine, [ItemPut(item_yaml=_yaml({**MINIMAL["phase"], "id": phase, "ends_on": "2026-12-27"}),
                                   base_revision=token)], reason="longer base", author="mcp",
                  stamp_measures=pm.stamp, print_measure=pm.print_measure)
    text = _brief(engine, TODAY).text
    drift = text.split("== drift ==")[1].split("== last changes")[0]
    assert f"s_briefdrift session on 2026-12-02 was last written before {phase}'s dates changed" in drift
    assert "s_briefbadd1" not in drift
    # That week no longer loads as a plan week: the weeks back and ahead stand, its planned cells read -
    # and the line under the table counts the session (D225); the other weeks keep their figures.
    weeks = _section(text, WEEKS_HEADING).splitlines()
    assert weeks[-1] == unread_line("2026-W51", 1)
    assert weeks[-1] == "2026-W51: 1 stored session could not be read, so its planned cells read -"
    rows = {line.split("\t")[0]: line.split("\t") for line in weeks[2:-1]}
    assert rows["2026-W51"][3:7:2] == ["-", "-"]  # planned_h, load_planned
    assert rows["2026-W49"][3] == "0.7" and rows["2026-W49"][7] == "40"  # the easy run, planned


def test_an_item_that_no_longer_parses_is_named_in_the_never_cut_part(engine):
    from sqlalchemy import update

    from traen.db.plan_item_models import PlanItem

    with session_scope(engine) as s:
        for n in range(22):
            seed_item(s, _id(600 + n), MINIMAL["note"] | {"title": f"Note {n}"})
            s.execute(update(PlanItem).where(PlanItem.id == _id(600 + n)).values(content={"title": 7}))
        seed_item(s, "i_unreadable01", MINIMAL["note"])  # content that is no JSON object at all
        s.execute(update(PlanItem).where(PlanItem.id == "i_unreadable01").values(content=[1, 2]))
        seed_item(s, "i_unreadable02", MINIMAL["note"] | {"status": "closed"})
        s.execute(update(PlanItem).where(PlanItem.id == "i_unreadable02").values(content={"title": 7}))
    brief = _brief(engine, TODAY, max_chars=4_000)
    named = ", ".join(_id(600 + n) for n in range(20))
    assert f"23 open items unreadable (their content no longer parses): {named} +3" in _fixed(brief)
    assert "1 closed or withdrawn items unreadable" in _fixed(brief)
    assert "i_unreadable02" not in _fixed(brief)


def _drift(brief) -> list[str]:
    return brief.text.split("== drift ==\n")[1].split("\n\n")[0].splitlines()


def test_the_drift_list_cut_down_keeps_its_first_findings_in_words_and_counts_the_rest(engine):
    from traen.coach.items.brief import DRIFT_CUT_CHARS, DRIFT_POINTER, DRIFT_SHOWN

    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", {**MINIMAL["phase"], "method": {"run": _text(3_900)}})
        for n in range(12):  # with the four weeks that have no week item: 16 gaps, over DRIFT_SHOWN
            seed_item(s, f"i_goalnophas{n:02d}", {**MINIMAL["goal"], "title": f"Race {n}", "on": "2027-03-01"})
    whole = _drift(_brief(engine, TODAY, max_chars=24_000))
    assert whole[0] == DRIFT_POINTER and len(whole) == DRIFT_SHOWN + 2
    assert "gap: i_goalnophas00 goal on 2027-03-01 lies in no phase" in whole
    assert whole[-1] == f"+{16 - DRIFT_SHOWN} more: gap {16 - DRIFT_SHOWN}"
    # A budget the brief fits with its cuts made, short of the fallback: 4,140 on 2026-12-09, with room for
    # the dose and the weeks back and ahead to grow (the phase's method, 3,900, is cut after the drift list);
    # 4,554 once part 1 names the cuts that changed it (D274 and its review, 120 characters); then the athlete's own
    # week and profile, not stated here (91 and 100 characters).
    cut = _brief(engine, TODAY, max_chars=4_900)
    assert "drift list to its first findings" in cut.cut and "the rest to the index counts" not in cut.cut
    # Part 1 names the cuts that changed the text (D274), and the never-cut part's size counts that line. Here the
    # ten findings shown whole fit DRIFT_CUT_CHARS, so the drift list's cut leaves it as it was and is not named;
    # nor are the index's, the hypotheses', the weeks' and the resolved injuries', which have nothing to shorten.
    assert ("\ncut to fit: changes to one line, phase method to the index, goals to one line each; plan_items reads "
            "each cut item whole\n") in _fixed(cut)
    pointer, *lines = _drift(cut)
    assert pointer == DRIFT_POINTER and lines[0] == whole[1]
    assert sum(len(line) + 1 for line in lines[:-1]) <= DRIFT_CUT_CHARS
    assert lines[-1] == f"+{16 - len(lines[:-1])} more: gap {16 - len(lines[:-1])}"


def test_the_index_cut_to_its_counts_counts_open_items_and_the_reviews_apart(engine):
    with session_scope(engine) as s:
        for n in range(60):
            seed_item(s, _id(700 + n), {**MINIMAL["note"], "title": f"Note {n} {_text(60)}", "text": _text(50)})
        seed_item(s, "i_reviewxxxxx1", {**MINIMAL["review"], "deviations": [{"cause": "life", "note": "made up"}]})
    full = _brief(engine, TODAY, max_chars=24_000)
    assert "i_reviewxxxxx1 review" in full.text.split("== index ==")[1]
    cut = _brief(engine, TODAY, max_chars=4_000)
    assert "index to its counts" in cut.cut and cut.chars <= 4_000
    # The newest notes given back in the room left (D280), the written last first; the rest counted, the review apart.
    *listed, count = cut.text.split("== index ==\n")[1].strip().splitlines()
    kept = len(listed)
    assert kept and [line.split(" ")[0] for line in listed] == [_id(760 - kept + n) for n in range(kept)]
    assert count == f"{60 - kept} more open items: note {60 - kept}; written reviews: 1 (plan_items, open or kind)"
    assert "cut to fit: index to its newest lines" in cut.text.split("\n\n")[0]


def test_an_ask_due_soon_is_listed_once(engine):
    (ask,) = _create(engine, {**MINIMAL["ask"], "due_on": "2026-11-28"}, clock=CLOCK)
    assert _brief(engine, TODAY).text.split("== last changes ==")[0].count(ask) == 1


def test_over_the_budget_after_every_cut_is_said_from_the_length_as_rendered(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaa1", MINIMAL["phase"])
        for n in range(40):  # due in 5 days: their coming-due lines are never cut
            seed_item(s, _id(900 + n), {**MINIMAL["hypothesis"], "claim": f"{n} {_text(120)}",
                                         "check_on": "2026-11-30"})
    brief = _brief(engine, TODAY, max_chars=4_000)
    assert brief.fixed_chars < 4_000 < brief.chars and brief.over_budget
    assert brief.cut[-1] == "the rest to the index counts"
    assert "over budget: with every cut made the brief is above max_chars 4,000" in _fixed(brief)


def test_coming_due_leaves_out_what_its_own_part_prints_whole(engine):
    phase, goal, hypothesis, rule = _create(
        engine, MINIMAL["phase"], {**MINIMAL["goal"], "on": "2026-11-30"},
        {**MINIMAL["hypothesis"], "check_on": "2026-11-30"}, {**MINIMAL["rule"], "review_on": "2026-11-30"},
        clock=CLOCK)
    with session_scope(engine) as s:  # a stored gate is history: never due (WORKLOG D260)
        seed_gate(s, "i_gatestored01", {**STORED_GATE, "about": phase, "due_on": "2026-11-30"},
                  due_on=dt.date(2026, 11, 30))
    brief = _brief(engine, TODAY).text
    coming = brief.split("== due in the next 14 days ==\n")[1].split("\n\n")[0]
    assert "i_gatestored01" not in brief.split("== last changes ==")[0] and "unreadable" not in brief
    for printed_whole in (goal, hypothesis):
        assert printed_whole not in coming
    assert coming == f"2026-11-30 {rule} rule review"


def test_the_drift_list_prints_its_first_findings_by_kind_and_counts_the_rest():
    from traen.coach.items.brief import DRIFT_CUT_CHARS, DRIFT_POINTER, DRIFT_SHOWN, drift_list

    drift = ([("loose end", f"{_id(n)} note links {_id(n + 100)} rule, which is lifted") for n in range(3)]
             + [("gap", f"no phase from 2027-03-01 to 2027-03-07, between {_id(n)} and {_id(n + 1)}")
                for n in range(60)])
    whole = drift_list(drift)
    assert whole[0] == DRIFT_POINTER and len(whole) == DRIFT_SHOWN + 2
    assert all(line.startswith("gap: no phase") for line in whole[1:-1])  # the kinds' order, not the list's
    assert whole[-1] == f"+{63 - DRIFT_SHOWN} more: gap {60 - DRIFT_SHOWN}, loose end 3"
    cut = drift_list(drift, cut=True)
    assert sum(len(line) + 1 for line in cut[1:-1]) <= DRIFT_CUT_CHARS < sum(len(line) + 1 for line in whole[1:-1])
    assert cut[-1] == f"+{63 - (len(cut) - 2)} more: gap {60 - (len(cut) - 2)}, loose end 3"
    assert drift_list(drift[:2]) == [DRIFT_POINTER] + [f"loose end: {line}" for _, line in drift[:2]]


def test_every_kind_of_drift_is_listed_or_counted(engine):
    from traen.analytics.threshold_state.declare import record_declared_candidate
    from traen.db.models import AnchorId, AnchorSport

    _sessions_week("s_onelinedft")
    with session_scope(engine) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                                  protocol_id="ftp_20min", via="test_fixture")
    (phase,) = _create(engine, {**MINIMAL["phase"], "method": {"run": _text(3_900)}}, clock=CLOCK)
    goal, refuted = _create(
        engine, {**MINIMAL["goal"], "measures": [{"measure": "threshold", "anchor": "ftp"}]},
        {**MINIMAL["hypothesis"], "status": "refuted", "outcome": "made-up outcome"}, clock=CLOCK)
    (ask,) = _create(engine, {**MINIMAL["ask"], "hypotheses": [refuted]}, clock=CLOCK)
    with session_scope(engine) as s:
        from traen.plan.items_read import item_token_for

        token = item_token_for(s, phase)
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 300.0, dt.date(2026, 11, 20),
                                  protocol_id="ftp_20min", via="test_fixture")
    with time_machine.travel(CLOCK + dt.timedelta(hours=1), tick=False):
        put_items(engine, [ItemPut(item_yaml=_yaml({**MINIMAL["phase"], "method": {"run": _text(3_900)},
                                                    "id": phase, "ends_on": "2026-12-27"}), base_revision=token)],
                  reason="longer base", author="mcp", stamp_measures=pm.stamp, print_measure=pm.print_measure)
    lines = _drift(_brief(engine, TODAY, max_chars=24_000))
    for kind in ("gap", "written before its parent changed", "measure moved", "loose end"):
        assert any(line.startswith(f"{kind}: ") for line in lines) or f"{kind} " in lines[-1], lines
    assert any(line.startswith("written before its parent changed: s_onelinedft session on ") for line in lines)
    assert any(line.startswith(f"measure moved: {goal} goal · threshold ftp") for line in lines), lines
    loose = f"loose end: {ask} ask links {refuted} hypothesis, which is refuted"
    assert loose in lines or "loose end 1" in lines[-1], lines


def test_a_w_per_kg_with_no_weight_reading_says_what_is_missing(engine):
    """With no weight reading in the week to the test the printer has no mean: the goal's line says what it is
    missing, never a weight of None."""
    from traen.analytics.threshold_state.declare import record_declared_candidate
    from traen.db.models import AnchorId, AnchorSport

    with session_scope(engine) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                                  protocol_id="ftp_20min", via="test_fixture")
        seed_item(s, "i_wkgnoweight1", {**MINIMAL["goal"], "measures": [{"measure": "w_per_kg", "anchor": "ftp"}]})
    goals = _section(_brief(engine, TODAY).text, "goals")
    (line,) = [line for line in goals.splitlines() if line.startswith("  w_per_kg ftp: ")]
    assert "None" not in line and line.endswith("· no weight reading in the 7 days to 2026-10-01"), line


def test_stock_texts_and_silences_no_write_settles_are_no_loose_end(engine):
    """Texts shared by design across items (a rule's "when met", a context shared by facts said together, the name of a
    club that meets twice a week) and "not stated" where the format allows it and no write settles it."""
    _create(engine,
            {**MINIMAL["rule"], "title": "Base exit", "lifts_when": "when met", "review_on": "not stated",
             "reason": "not stated"},
            {**MINIMAL["rule"], "title": "Build exit", "lifts_when": "when met", "sports": "not stated"},
            {**MINIMAL["fact"], "context": "carried over", "said_on": "not stated"},
            {**MINIMAL["fact"], "quote": "other made-up words", "context": "carried over"},
            {**MINIMAL["goal"], "target": "not stated"},
            FIXED_SESSION, {**FIXED_SESSION, "weekday": "fri"}, clock=CLOCK)
    drift = _brief(engine, TODAY, max_chars=24_000).text.split("== drift ==\n")[1].split("\n\n")[0]
    assert "loose end" not in drift, drift


def test_an_item_written_twice_and_a_check_never_due_are_loose_ends(engine):
    first, second, other_kind, hypothesis, *clubs = _create(
        engine, {**MINIMAL["rule"], "title": "No hills"}, {**MINIMAL["rule"], "title": "No hills", "limit": "x"},
        {**MINIMAL["note"], "title": "No hills"}, {**MINIMAL["hypothesis"], "check_on": "not stated"},
        FIXED_SESSION, {**FIXED_SESSION, "minutes": 60}, clock=CLOCK)
    lines = _drift(_brief(engine, TODAY, max_chars=24_000))
    assert f"loose end: {max(first, second)} rule: the same title as {min(first, second)}" in lines
    assert f"loose end: {max(clubs)} schedule: the same title as {min(clubs)}" in lines, "one weekday"
    assert not any(other_kind in line for line in lines)
    assert f"loose end: {hypothesis} hypothesis: check_on not stated, so it never comes due" in lines


def _closed_injuries_at_their_largest(engine) -> None:
    """Resolved injuries at their largest beside the size fixture (WORKLOG D242): four closed in the year (three
    printed, one counted), each with a dated onset, runs during it and since; four closed before it (three named,
    one counted); each site 26 characters, as the fixture's open episodes'."""
    with session_scope(engine) as s:
        for n in range(CLOSED_SHOWN + 1):
            fact_id, episode_id = f"i_closedfct{n:03d}", f"i_closedinj{n:03d}"
            seed_item(s, fact_id, {**MINIMAL["fact"], "quote": _text(80)})
            closed = PEAK - dt.timedelta(days=40 + 60 * n)
            seed_item(s, episode_id, {**MINIMAL["episode"], "status": "resolved", "site": _text(26),
                                      "onset": (closed - dt.timedelta(days=30)).isoformat(),
                                      "closed_on": closed.isoformat(), "rests_on": fact_id, "current_state": _text(60)})
        for n in range(CLOSED_SHOWN + 1):
            fact_id, episode_id = f"i_oldclofct{n:03d}", f"i_oldcloinj{n:03d}"
            seed_item(s, fact_id, {**MINIMAL["fact"], "quote": _text(80)})
            seed_item(s, episode_id, {**MINIMAL["episode"], "status": "resolved", "site": _text(26),
                                      "onset": f"{2024 - n}-01-01", "closed_on": f"{2024 - n}-03-01",
                                      "rests_on": fact_id, "current_state": _text(60)})
        for back in range(8, 300, 9):
            add_activity(s, dt.datetime.combine(PEAK - dt.timedelta(days=back), dt.time(7), tzinfo=dt.UTC),
                         sport=SportType.RUN, minutes=100 + back % 7, key=f"closed-{back}")


# Resolved injuries at their largest (D242, measured 2026-12-11): four closed in the year, each with runs during it
# and since, and four before it, sites as long as the fixture's open episodes'. On the peak day they print whole: 743
# characters in 5 lines after the goals and the phase (3.2 % of the brief, 22,889). At the size's largest the brief
# needs the fallback, which prints them cut to their ids ("closed injuries to their ids": id, site, closing day; the
# earlier ones a count), 296 characters. The goals and the phase still go there: that fixture holds 23,973 with them
# and no injury closed, 27 characters of room, so any line in part 7 pushes them out. The cut comes before the
# phase's method in CUT_ORDER, so below the fallback the injuries shorten before the goals and the phase do.
@pytest.mark.parametrize("largest", [False, True], ids=["peak", "largest"])
def test_resolved_injuries_at_their_largest_print_in_part_7_and_cut_to_their_ids(engine, largest):
    with session_scope(engine) as s:
        if largest:
            seed_peak_fixture(s, phase_ends=MAX_PHASE_ENDS, phase_title=_text(120), illness_onset="2026-11-26")
        else:
            seed_peak_fixture(s)
    if largest:
        _plan_at_its_largest(engine)
    _closed_injuries_at_their_largest(engine)
    peak = _brief(engine, PEAK, key_reader=_key_sessions_at_their_largest)
    part_7 = _section(peak.text, STANDING_HEADING)
    closed = [line for line in part_7.splitlines() if " · closed 2" in line or "closed in the year" in line
              or "closed earlier" in line]
    size = sum(len(line) + 1 for line in closed)
    dose = _dose_chars(peak)
    print(f"{'largest' if largest else 'peak'} day with resolved injuries at their largest: the brief {peak.chars:,} "
          f"of {DEFAULT_CHARS:,}, cut {peak.cut}; fixed_chars {peak.fixed_chars:,}, less the dose and weeks "
          f"{peak.fixed_chars - dose:,} (mark {FIXED_MARK_CHARS:,}); the closed injuries {size:,} in {len(closed)} "
          f"lines at character {peak.text.index(closed[0]):,} ({size / peak.chars:.1%})", file=sys.stderr)
    print(*closed, sep="\n", file=sys.stderr)
    assert len(closed) == CLOSED_SHOWN + 2
    assert closed[CLOSED_SHOWN] == "1 more injury closed in the year: plan_items"
    assert peak.fixed_chars - dose <= FIXED_MARK_CHARS
    assert peak.chars <= DEFAULT_CHARS and not peak.over_budget
    if largest:
        assert CLOSED_CUT in peak.cut
        assert closed[0] == f"i_closedinj000 injury · {_text(26)} · closed {(PEAK - dt.timedelta(days=40)).isoformat()}"
        assert closed[-1] == "4 injuries closed earlier: plan_items"
        assert CUT_ORDER.index(CLOSED_CUT) == CUT_ORDER.index("phase method to the index") - 1
        _fixed(peak)  # the never-cut size is the printed one: part 7 with its injuries cut
    else:
        assert CLOSED_CUT not in peak.cut and " runs in it · since: " in closed[0]
        assert closed[-1].startswith("injuries closed earlier: i_oldcloinj000 ") and closed[-1].endswith(" +1")
