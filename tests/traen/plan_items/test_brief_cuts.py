"""What a cut brief still names (package 4, fix round 1: ruling 1, D154 as amended).

A rule in force and a standing fact whose window lies over this week or the next keep a line with
their id through every cut and the fallback; the rest, reviews included, is counted and the count names
plan_items. A stored gate (a retired kind, D260) is history: never named, never counted. A brief that
left parts out says so in part 1. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import time_machine

from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item
from traen.analytics import plan_measures as pm
from traen.app.mcp.toolspec import description_for
from traen.app.tools import plan_brief
from traen.coach.block import brief_block
from traen.coach.dose import brief_dose
from traen.coach.items import brief as brief_module
from traen.coach.items.brief import (
    CLOSED_CUT,
    CUT_ORDER,
    CUT_READ,
    DEFAULT_CHARS,
    ITEM_CUTS,
    build_brief,
    cut_note,
)
from traen.db.session import session_scope

#: Wednesday 2026-11-25 (2026-W48).
CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
TODAY = CLOCK.date()
NOW, PAST, FUTURE = "i_phasenow0010", "i_phasepast010", "i_phasenext010"
RULE_PAST, RULE_NEXT, RULE_DUE = "i_rulepast0010", "i_rulenext0010", "i_ruledue00010"
GATE = "i_gateopen0010"
WINDOW, WINDOW_NEXT, WINDOW_OPEN = "i_factwindow10", "i_factwindow20", "i_factwindow30"
KEPT = (RULE_PAST, RULE_NEXT, RULE_DUE, WINDOW, WINDOW_NEXT, WINDOW_OPEN)
COUNTED = ("i_notesnote010", "i_factplain010", "i_factlater010")
LEFT_OUT = "left out to fit"


def _ids(name: str, count: int) -> list[str]:
    return [f"i_{name}{n:0{12 - len(name)}d}" for n in range(count)]


def _words(count: int, tag: str) -> str:
    return (f"{tag} " + "made up words " * (count // 14 + 1))[:count].rstrip()


def _seed(engine) -> None:
    phase, rule, fact = MINIMAL["phase"], MINIMAL["rule"], MINIMAL["fact"]
    with session_scope(engine) as s:
        seed_item(s, NOW, {**phase, "method": {"run": _words(2_000, "method")}})
        seed_item(s, PAST, {**phase, "title": "Past", "starts_on": "2026-10-26", "ends_on": "2026-11-22"})
        seed_item(s, FUTURE, {**phase, "title": "Next", "starts_on": "2026-12-21", "ends_on": "2027-01-17"})
        seed_item(s, RULE_PAST, {**rule, "title": "Of the past phase", "phase": PAST, "review_on": "standing"})
        seed_item(s, RULE_NEXT, {**rule, "title": "Of the next phase", "phase": FUTURE, "review_on": "standing"})
        seed_item(s, RULE_DUE, {**rule, "title": "Of the past, due", "phase": PAST, "review_on": "2026-11-30"})
        seed_gate(s, GATE, {**STORED_GATE, "about": FUTURE})
        for item_id, window in (
            (WINDOW, {"starts_on": "2026-11-20", "ends_on": "2026-11-23", "sports_closed": ["swim"]}),
            (WINDOW_NEXT, {"starts_on": "2026-12-06", "ends_on": "2026-12-09", "sports_closed": ["run"]}),
            (WINDOW_OPEN, {"starts_on": "2026-01-01", "sports_closed": ["bike"]}),
            ("i_factlater010", {"starts_on": "2026-12-07", "sports_closed": ["run"]}),
        ):
            seed_item(s, item_id, {**fact, "quote": _words(400, item_id), "window": window})
        seed_item(s, "i_factplain010", {**fact, "quote": "outside every window"})
        seed_item(s, "i_notesnote010", MINIMAL["note"])
        for n, item_id in enumerate(_ids("note", 40)):
            seed_item(s, item_id, {**MINIMAL["note"], "title": _words(100, f"note {n}")})
        for n, item_id in enumerate(_ids("goal", 6)):
            seed_item(s, item_id, {**MINIMAL["goal"], "title": f"Goal {n}", "on": "2026-12-18",
                                   "target": _words(400, f"target {n}")})
        for n, item_id in enumerate(_ids("hypo", 5)):
            seed_item(s, item_id, {**MINIMAL["hypothesis"], "check_on": "not stated", "claim": f"claim {n}",
                                   "evidence": _words(400, f"evidence {n}")})
        seed_item(s, "i_weeknow00010", {**MINIMAL["week"], "intent": _words(500, "intent")})
        for n, item_id in enumerate(_ids("revw", 2)):
            seed_item(s, item_id, {**MINIMAL["review"], "what_happened": f"happened {n}"})


def _brief(engine, max_chars: int):
    with time_machine.travel(CLOCK, tick=False), session_scope(engine) as s:
        return build_brief(s, max_chars=max_chars, today=TODAY, measure_reader=pm.print_measure,
                           dose_reader=brief_dose, block_reader=brief_block)


def _tighter(size: int, brief) -> int:
    """The next size down: one that takes another cut; after the fallback, the never-cut part alone over."""
    return 1 if "the rest to the index counts" in brief.cut else min(size, brief.chars) - 1


def test_every_cut_and_the_fallback_still_name_each_rule_and_window(engine, monkeypatch):
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed(engine)
    seen, size = [], 24_000
    while True:
        brief = _brief(engine, size)
        seen.append(brief)
        lines = brief.text.splitlines()
        for item_id in KEPT:
            assert any(item_id in line for line in lines), (item_id, brief.cut)
        assert GATE not in brief.text and "gate" not in brief.text.split("== index ==")[1], brief.cut
        if "index to its counts" in brief.cut or "the rest to the index counts" in brief.cut:
            index = brief.text.split("== index ==\n")[1].splitlines()
            *kept, count = index
            assert all(line.startswith(tuple(KEPT)) for line in kept), kept
            assert "more open items" in count and "written reviews: 2" in count
            assert count.endswith("(plan_items, open or kind)")
            for item_id in COUNTED:
                assert item_id not in brief.text.split("== index ==")[1], item_id
        if brief.cut == ["the rest to the index counts"]:
            break
        size = _tighter(size, brief)
    made = {step for brief in seen for step in brief.cut}
    assert made == {*CUT_ORDER, "the rest to the index counts"}
    assert any(brief.cut == [*CUT_ORDER, "the rest to the index counts"] for brief in seen), "the fallback after cuts"


def test_the_fallback_says_in_part_1_what_it_left_out(engine, monkeypatch):
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed(engine)
    size, fallbacks = 24_000, 0
    while True:
        brief = _brief(engine, size)
        part_1 = brief.text.split("\n\n")[0]
        fell_back = "the rest to the index counts" in brief.cut
        assert (LEFT_OUT in part_1) is fell_back, brief.cut
        if fell_back:
            fallbacks += 1
            for part in ("goals", "phase", "week items' intent", "hypotheses", "drift", "last changes"):
                assert part in part_1, part
        if brief.cut == ["the rest to the index counts"]:
            break
        size = _tighter(size, brief)
    assert fallbacks >= 2


def test_part_1_names_the_cuts_that_changed_the_text_and_where_an_item_cut_down_reads_whole(engine, monkeypatch):
    """A cut on the way to the fallback says so in part 1, by its name and in the order made, when it changed the
    text (D274): a shortened item never reads as the whole of it. One with nothing to shorten is made but not named:
    here no injury is resolved. Where an item cut down reads whole follows only once a cut shortened items (a
    hypothesis, a week item, the phase, a goal): the index's count names ``plan_items`` itself, and the last changes
    and the drift list are no items (D274's review). An uncut brief prints no such line; the fallback says what it
    left out instead."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed(engine)
    size, seen, notes = 24_000, [], []
    while True:
        brief = _brief(engine, size)
        seen.append(brief)
        part_1 = brief.text.split("\n\n")[0].splitlines()
        noted = [line for line in part_1 if line.startswith("cut to fit: ")]
        if not brief.cut or "the rest to the index counts" in brief.cut:
            assert noted == [], brief.cut
        else:
            (note,) = noted
            named = note.removeprefix("cut to fit: ").split("; ")[0].split(", ")
            assert named == [step for step in brief.cut if step in named], (named, brief.cut)
            assert note == cut_note(named) and CLOSED_CUT not in named
            assert note.endswith(f"; {CUT_READ}") is bool(ITEM_CUTS.intersection(named)), note
            assert LEFT_OUT not in brief.text.split("\n\n")[0]
            notes.append((note, brief.cut))
        if brief.cut == ["the rest to the index counts"]:
            break
        size = _tighter(size, brief)
    assert not seen[0].cut, "the first brief is whole"
    assert any(1 <= len(b.cut) < len(CUT_ORDER) for b in seen) and any(b.cut == list(CUT_ORDER) for b in seen)
    assert any(CLOSED_CUT in cut for _, cut in notes), "made, never named"
    assert ("cut to fit: index to its counts", ["index to its counts"]) in notes
    assert any(note.endswith(CUT_READ) for note, _ in notes)
    assert cut_note([]) is None
    assert cut_note(["changes to one line", "drift list to its first findings"]) == (
        "cut to fit: changes to one line, drift list to its first findings")
    assert cut_note(["index to its counts", "goals to one line each"]) == (
        "cut to fit: index to its counts, goals to one line each; plan_items reads each cut item whole")


def test_at_the_default_budget_a_fallback_is_not_an_empty_plan(engine):
    """Code 2: ten long rules, six goals and a current phase printed 17,922 characters and no word at the
    default of 20,000; twelve at the default of 24,000, eleven once the weeks back and ahead joined the
    never-cut part (D225), since twelve now take that part alone past the default."""
    with session_scope(engine) as s:
        seed_item(s, NOW, {**MINIMAL["phase"], "purpose": _words(590, "purpose"), "rhythm": _words(590, "rhythm"),
                           "fuelling": _words(590, "fuelling"), "planned_tests": _words(590, "tests")})
        for n, item_id in enumerate(_ids("rule", 11)):
            seed_item(s, item_id, {**MINIMAL["rule"], "title": f"Rule {n}", "review_on": "standing",
                                   "limit": _words(555, f"limit {n}"), "reason": _words(555, f"why {n}"),
                                   "lifts_when": _words(555, f"lifts {n}")})
        for n, item_id in enumerate(_ids("goal", 6)):
            seed_item(s, item_id, {**MINIMAL["goal"], "on": "2027-03-07", "title": _words(118, f"goal {n}")})
    brief = _brief(engine, DEFAULT_CHARS)
    assert "the rest to the index counts" in brief.cut and not brief.over_budget
    assert LEFT_OUT in brief.text.split("\n\n")[0]
    assert "goal 6" in brief.text.split("== index ==")[1]


def test_the_tool_says_which_rules_are_in_full():
    said = " ".join(description_for(plan_brief).split())
    assert "rules in force (another phase's by id) and open episodes in full" in said
