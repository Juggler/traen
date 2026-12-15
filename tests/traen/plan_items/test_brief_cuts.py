"""What a cut brief still names (package 4, fix round 1: ruling 1, D154 as amended), and the index's history and
graded cut (D280).

A rule in force and a standing fact whose window lies over this week or the next keep a line with
their id through every cut and the fallback; the rest, reviews included, is counted and the count names
plan_items, but for the newest lines the last step gives back while the brief fits. A stored gate (a retired
kind, D260) is history: never named, never counted. A past week, an ended phase and an ended fact window leave
the index for its history count. A brief that left parts out says so in part 1. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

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
    FALLBACK,
    INDEX_CUT,
    INDEX_NEWEST,
    INDEX_READ,
    ITEM_CUTS,
    LEFT_OUT_KEPT_AIMS,
    build_brief,
    cut_note,
)
from traen.db.plan_item_models import PlanItem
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


def _index(brief) -> list[str]:
    return brief.text.split("== index ==\n")[1].splitlines()


def _given_back(brief) -> list[str]:
    """The index lines the last step gave back (D280): every line of a cut index but those kept through the cut
    (``KEPT``) and its count line."""
    if INDEX_CUT not in brief.cut and FALLBACK not in brief.cut:
        return []
    return [line for line in _index(brief) if not line.startswith(KEPT) and not line.endswith(INDEX_READ)]


def _tighter(size: int, brief) -> int:
    """The next size down: one that takes another cut; after the fallback, the never-cut part alone over. The lines
    the last step gave back come off first, or the sizes would step down a line at a time."""
    if FALLBACK in brief.cut:
        return 1
    return min(size, brief.chars - sum(len(line) + 1 for line in _given_back(brief))) - 1


def _updated(engine) -> dict[str, object]:
    """Each open item's ``updated_at``."""
    with session_scope(engine) as s:
        return dict(s.execute(select(PlanItem.id, PlanItem.updated_at).where(PlanItem.is_open)).all())


def _newest_kept(brief, updated: dict[str, object]) -> None:
    """The lines given back are the newest of what the cut index counts: none it counts is newer than one it
    lists. What it counts is what no part names (the last changes name items by their writes alone), but what
    never prints (a retired gate, history)."""
    listed = {line.split(" ")[0] for line in _given_back(brief)}
    parts = brief.text.split("== last changes ==")[0] + brief.text.split("== index ==")[1]
    unnamed = {item_id for item_id in updated if item_id not in parts} - {GATE, PAST}
    if listed and unnamed:
        assert min(updated[i] for i in listed) >= max(updated[i] for i in unnamed), (listed, unnamed)


def test_every_cut_and_the_fallback_still_name_each_rule_and_window(engine, monkeypatch):
    """Through every cut and the fallback each rule and window keeps its line, and what the cut index lists beside
    them is the newest of what it counts (D280); every size in the sweep fits its budget."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed(engine)
    updated = _updated(engine)
    seen, size = [], 24_000
    while True:
        brief = _brief(engine, size)
        seen.append(brief)
        assert brief.chars <= size or brief.cut == [FALLBACK], (size, brief.cut)
        lines = brief.text.splitlines()
        for item_id in KEPT:
            assert any(item_id in line for line in lines), (item_id, brief.cut)
        assert GATE not in brief.text and "gate" not in brief.text.split("== index ==")[1], brief.cut
        if INDEX_CUT in brief.cut or FALLBACK in brief.cut:
            *kept, count = _index(brief)
            assert all(line.startswith(KEPT) or line in _given_back(brief) for line in kept), kept
            assert "written reviews: 2" in count and count.endswith(INDEX_READ)
            _newest_kept(brief, updated)
            if not _given_back(brief):
                assert "more open items" in count
                for item_id in COUNTED:
                    assert item_id not in brief.text.split("== index ==")[1], item_id
        if brief.cut == [FALLBACK]:
            break
        size = _tighter(size, brief)
    made = {step for brief in seen for step in brief.cut}
    assert made == {*CUT_ORDER, FALLBACK}
    assert any(brief.cut == [*CUT_ORDER, FALLBACK] for brief in seen), "the fallback after cuts"
    assert any(_given_back(brief) for brief in seen) and any(
        INDEX_CUT in brief.cut and not _given_back(brief) for brief in seen)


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
        if not brief.cut or FALLBACK in brief.cut:
            assert noted == [], brief.cut
        else:
            (note,) = noted
            printed = note.removeprefix("cut to fit: ").split("; ")[0].split(", ")
            # The index's cut by what it printed (D280): its newest lines when the last step gave one back.
            assert (INDEX_NEWEST in printed) is bool(_given_back(brief)), (printed, _given_back(brief))
            named = [INDEX_CUT if step == INDEX_NEWEST else step for step in printed]
            assert named == [step for step in brief.cut if step in named], (named, brief.cut)
            assert note == cut_note(printed) and CLOSED_CUT not in named
            assert note.endswith(f"; {CUT_READ}") is bool(ITEM_CUTS.intersection(named)), note
            assert LEFT_OUT not in brief.text.split("\n\n")[0]
            notes.append((note, brief.cut))
        if brief.cut == [FALLBACK]:
            break
        size = _tighter(size, brief)
    assert not seen[0].cut, "the first brief is whole"
    assert any(1 <= len(b.cut) < len(CUT_ORDER) for b in seen) and any(b.cut == list(CUT_ORDER) for b in seen)
    assert any(CLOSED_CUT in cut for _, cut in notes), "made, never named"
    assert ("cut to fit: index to its newest lines", ["index to its counts"]) in notes
    assert any(note.startswith("cut to fit: index to its counts") for note, _ in notes)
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
    # Each goal the fallback left out is in its index: by a line given back, the newest first (D280), or counted.
    index = brief.text.split("== index ==")[1]
    listed = sum(item_id in index for item_id in _ids("goal", 6))
    assert listed and (listed == 6 or f"goal {6 - listed}" in index)
    # Here every line came back, the phase's too, and no review is counted: the index is whole, so part 1 names no
    # index cut (D280's review).
    assert listed == 6 and NOW in index and INDEX_READ not in index
    left_out = next(line for line in brief.text.split("\n\n")[0].splitlines() if line.startswith(LEFT_OUT))
    assert left_out == "left out to fit: goals, current phase, week items' intent, hypotheses, drift, last changes"


def test_the_tool_says_which_rules_are_in_full():
    said = " ".join(description_for(plan_brief).split())
    assert "rules in force (another phase's by id) and open episodes in full" in said


# ── the index's history and its graded cut (D280) ────────────────────────────


def _brief_on(engine, day: dt.date, max_chars: int = DEFAULT_CHARS, *, stub: bool = False):
    """The brief on ``day`` at noon; ``stub``: the dose part and the block one line each, so a sweep of sizes is
    quick (the index's cut reads neither)."""
    def one_line(session, *, today):
        return ["made-up part"]

    readers = (one_line, one_line) if stub else (brief_dose, brief_block)
    with time_machine.travel(dt.datetime.combine(day, dt.time(12), tzinfo=dt.UTC), tick=False), \
            session_scope(engine) as s:
        return build_brief(s, max_chars=max_chars, today=day, measure_reader=pm.print_measure,
                           dose_reader=readers[0], block_reader=readers[1])


PAST_WEEKS = ("i_histweek0046", "i_histweek0047")
ENDED_PHASE, ENDED_WINDOWS = "i_histphase002", ("i_histfact0001", "i_histfact0004")
EXPIRED = (*PAST_WEEKS, ENDED_PHASE, *ENDED_WINDOWS)


def _seed_history(engine) -> None:
    """Two past weeks, an ended phase and two ended fact windows beside the items that hold now (``TODAY`` in
    2026-W48, its Monday 2026-11-23): this week's item, the current phase, a window ending on this Monday, a fact
    with no window and a note."""
    fact = MINIMAL["fact"]
    with session_scope(engine) as s:
        seed_item(s, "i_histphase001", MINIMAL["phase"])
        seed_item(s, ENDED_PHASE, {**MINIMAL["phase"], "title": "Ended", "starts_on": "2026-10-26",
                                   "ends_on": "2026-11-22"})
        for item_id, week in ((PAST_WEEKS[0], "2026-W46"), (PAST_WEEKS[1], "2026-W47"), ("i_histweek0048", "2026-W48")):
            seed_item(s, item_id, {**MINIMAL["week"], "week": week})
        for item_id, window in (
            (ENDED_WINDOWS[0], {"starts_on": "2026-11-01", "ends_on": "2026-11-22", "sports_closed": ["run"]}),
            ("i_histfact0002", {"starts_on": "2026-11-16", "ends_on": "2026-11-23", "sports_closed": ["bike"]}),
            (ENDED_WINDOWS[1], {"starts_on": "2026-06-01", "ends_on": "2026-06-30", "sports_closed": ["swim"]}),
        ):
            seed_item(s, item_id, {**fact, "quote": f"window {item_id}", "window": window})
        seed_item(s, "i_histfact0003", {**fact, "quote": "no window"})
        seed_item(s, "i_histnote0001", MINIMAL["note"])


def test_a_past_week_an_ended_phase_and_an_ended_window_leave_the_index_for_its_history(engine, monkeypatch):
    """An open item past its span is history, not current (D280): no index line, one count by kind naming
    plan_items, in the whole index and, while it fits, in the cut one. A week ends on its Sunday, a phase on its
    ``ends_on``, a window on its ``ends_on`` before this week's Monday; nothing is closed in the store."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_history(engine)
    whole = _brief_on(engine, TODAY)
    index = whole.text.split("== index ==\n")[1]
    assert not whole.cut and index.splitlines()[-1] == (
        "history: 2 past weeks, 1 ended phase, 2 ended fact windows (plan_items, open or kind)")
    for item_id in EXPIRED:
        assert item_id not in index, item_id
    for item_id in ("i_histfact0003", "i_histnote0001"):
        assert item_id in index, item_id
    assert "i_histfact0002" in whole.text.split("== this week and next ==")[1].split("== open hypotheses")[0]
    with session_scope(engine) as s:
        assert set(s.execute(select(PlanItem.id).where(PlanItem.is_open, PlanItem.id.in_(EXPIRED))).scalars()) == set(
            EXPIRED)

    cut = _brief_on(engine, TODAY, whole.chars - 1)
    assert cut.cut == [INDEX_CUT] and cut.chars < whole.chars
    count = cut.text.split("== index ==\n")[1].splitlines()[-1]
    assert count.endswith("; history: 2 past weeks, 1 ended phase, 2 ended fact windows (plan_items, open or kind)")
    for item_id in EXPIRED:
        assert item_id not in cut.text.split("== index ==")[1], item_id

    # Five weeks earlier nothing has passed its span but the June window: one ended fact window, said so.
    earlier = _brief_on(engine, dt.date(2026, 10, 21))
    assert earlier.text.split("== index ==\n")[1].splitlines()[-1] == (
        "history: 1 ended fact window (plan_items, open or kind)")
    # And in June none has: no history line.
    assert "history:" not in _brief_on(engine, dt.date(2026, 6, 3)).text


NOTES = 30
#: The notes' ids in the order they were written: newest last, never the order of the ids.
WRITTEN = [f"i_gradnote{(n * 7) % NOTES:04d}" for n in range(NOTES)]
UNDATED = "i_gradfact0009"


def _seed_graded(engine) -> None:
    """What holds now (a rule of the next phase, a window over this week), thirty notes each written a minute after
    the one before, ids out of that order, and last a fact with no window."""
    start = dt.datetime(2026, 11, 2, 8, 0, tzinfo=dt.UTC)
    with time_machine.travel(start - dt.timedelta(hours=1), tick=False), session_scope(engine) as s:
        seed_item(s, NOW, MINIMAL["phase"])
        seed_item(s, FUTURE, {**MINIMAL["phase"], "title": "Next", "starts_on": "2026-12-21", "ends_on": "2027-01-17"})
        seed_item(s, RULE_NEXT, {**MINIMAL["rule"], "title": "Of the next phase", "phase": FUTURE,
                                 "review_on": "standing"})
        seed_item(s, WINDOW, {**MINIMAL["fact"], "quote": "made-up window",
                              "window": {"starts_on": "2026-11-20", "ends_on": "2026-11-29", "sports_closed": ["run"]}})
    for minute, item_id in enumerate([*WRITTEN, UNDATED]):
        with time_machine.travel(start + dt.timedelta(minutes=minute), tick=False), session_scope(engine) as s:
            content = MINIMAL["fact"] if item_id == UNDATED else {**MINIMAL["note"], "title": _words(90, item_id)}
            seed_item(s, item_id, {**content, "quote": "made-up words, no window"} if item_id == UNDATED else content)


def test_the_cut_index_keeps_the_newest_lines_that_fit_and_counts_the_rest(engine, monkeypatch):
    """The graded cut (D280), swept over sizes: never over ``max_chars`` while the never-cut part fits; what holds
    now always listed; beside it the newest counted items by ``updated_at`` (never by id), the rest counted; the
    fact with no window, written last, listed whenever any line is given back; part 1 names the cut by what the
    index printed."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_graded(engine)
    order = [UNDATED, *reversed(WRITTEN), FUTURE]  # newest first; the next phase written first
    opened = _updated(engine)
    whole = _brief_on(engine, TODAY, stub=True)
    assert not whole.cut and all(item_id in whole.text for item_id in opened)
    given_back = set()
    for size in range(whole.chars - 1, 600, -23):
        brief = _brief_on(engine, TODAY, size, stub=True)
        if brief.over_budget:
            assert brief.cut == [FALLBACK] and brief.fixed_chars > size
            break
        assert brief.chars <= size, (size, brief.cut)
        index = brief.text.split("== index ==\n")[1].splitlines()
        # The rule of the next phase has its line in the index; the window its own in part 8, else in the index.
        assert any(line.startswith(RULE_NEXT) for line in index) and WINDOW in brief.text, (size, index)
        listed = [item_id for item_id in order if item_id in brief.text.split("== index ==")[1]]
        assert listed == order[: len(listed)], (size, listed)
        # What the cut index counts: what no part names (the last changes name items by their writes alone).
        parts = brief.text.split("== last changes ==")[0] + brief.text.split("== index ==")[1]
        unnamed = [item_id for item_id in opened if item_id not in parts]
        if unnamed:
            assert index[-1].startswith(f"{len(unnamed)} more open item") and index[-1].endswith(INDEX_READ), size
        part_1 = brief.text.split("\n\n")[0]
        # Named by what it printed: no reviews and no history here, so with nothing counted the index is whole.
        assert (INDEX_NEWEST in part_1) is bool(listed and unnamed), (size, part_1)
        assert (INDEX_CUT in part_1) is bool(unnamed and not listed), (size, part_1)
        given_back.add(len(listed))
    assert {0, 1} <= given_back and len(given_back) > 10, sorted(given_back)


# ── part 1 names the index by what it printed (D280's review) ────────────────


def _part_1(brief) -> list[str]:
    return brief.text.split("\n\n")[0].splitlines()


def _seed_changes(engine) -> None:
    """Twelve goals in no phase, each written with a long reason: ten long lines of last changes, which their cut
    takes to one."""
    with session_scope(engine) as s:
        for n, item_id in enumerate(_ids("chgoal", 12)):
            seed_item(s, item_id, {**MINIMAL["goal"], "title": f"Goal {n}"}, reason=_words(150, f"reason {n}"))


def test_an_index_given_back_whole_names_no_index_cut(engine, monkeypatch):
    """Case 1: the index cut made, then a later cut leaves room for every counted line, and no review is written:
    the index prints whole, so part 1 names only the other cut."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_changes(engine)
    with session_scope(engine) as s:
        for n, item_id in enumerate(_ids("wbnote", 3)):
            seed_item(s, item_id, {**MINIMAL["note"], "title": _words(110, f"note {n}")})
    whole = _brief_on(engine, TODAY, stub=True)
    index = whole.text.split("== index ==")[1]
    assert not whole.cut and INDEX_READ not in index
    # The size the index cut alone cannot reach: the whole index's length below the whole brief.
    brief = _brief_on(engine, TODAY, whole.chars - len(index), stub=True)
    assert brief.cut == [INDEX_CUT, "changes to one line"] and brief.chars <= whole.chars - len(index)
    assert brief.text.split("== index ==")[1] == index
    assert "cut to fit: changes to one line" in _part_1(brief)
    assert not any(INDEX_CUT in line or INDEX_NEWEST in line for line in _part_1(brief))


def test_an_index_that_fits_whole_prints_whole_though_a_lower_grade_does_not_fit(engine, monkeypatch):
    """The brief's length is not monotonic in the grade: the last grade drops the count line and part 1's index
    clause. With the oldest line a little longer than the count line it replaces, the grade before the last prints
    an index just shorter than the whole one, and the clause in part 1 makes that brief the longer. Every grade is
    weighed, so an index whole that fits prints whole, though the grade before it would pass ``max_chars``."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_changes(engine)
    start = dt.datetime(2026, 11, 2, 8, 0, tzinfo=dt.UTC)
    # The oldest note's line is 65 characters: past the count line's 51, short of it with part 1's clause (27).
    for minute, (item_id, title) in enumerate((("i_gradeolder01", _words(38, "older")),
                                               ("i_gradenewer01", _words(140, "newer")))):
        with time_machine.travel(start + dt.timedelta(minutes=minute), tick=False), session_scope(engine) as s:
            seed_item(s, item_id, {**MINIMAL["note"], "title": title})
    whole = _brief_on(engine, TODAY, stub=True)
    index = whole.text.split("== index ==")[1]
    assert not whole.cut and INDEX_READ not in index
    # The brief with the changes cut and the index whole: what the cut order without the index's cut prints.
    monkeypatch.setattr(brief_module, "CUT_ORDER", ("changes to one line",))
    fits = _brief_on(engine, TODAY, whole.chars - 1, stub=True)
    monkeypatch.undo()
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    assert fits.cut == ["changes to one line"] and fits.text.split("== index ==")[1] == index
    brief = _brief_on(engine, TODAY, fits.chars, stub=True)
    assert brief.cut == [INDEX_CUT, "changes to one line"] and brief.chars <= fits.chars
    assert brief.text == fits.text


def test_the_index_cut_is_not_made_where_it_would_lengthen_the_brief(engine, monkeypatch):
    """Case 2 and the cut's length: an index of history alone counts it shorter as history (``past weeks``) than
    among the kinds, or so near it that the cut's name in part 1 costs more than it saves (``ended fact windows``);
    the index cut is then not made, the index prints whole and part 1 names only the cut that was."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_changes(engine)
    with session_scope(engine) as s:
        for item_id, week in ((PAST_WEEKS[0], "2026-W46"), (PAST_WEEKS[1], "2026-W47")):
            seed_item(s, item_id, {**MINIMAL["week"], "week": week})
    whole = _brief_on(engine, TODAY, stub=True)
    index = whole.text.split("== index ==")[1]
    assert index == "\nhistory: 2 past weeks (plan_items, open or kind)"
    brief = _brief_on(engine, TODAY, whole.chars - 1, stub=True)
    assert brief.cut == ["changes to one line"] and brief.chars < whole.chars
    assert brief.text.split("== index ==")[1] == index and "cut to fit: changes to one line" in _part_1(brief)

    with session_scope(engine) as s:
        for item_id, window in ((ENDED_WINDOWS[0], {"starts_on": "2026-11-01", "ends_on": "2026-11-22"}),
                                (ENDED_WINDOWS[1], {"starts_on": "2026-06-01", "ends_on": "2026-06-30"})):
            seed_item(s, item_id, {**MINIMAL["fact"], "window": {**window, "sports_closed": ["run"]}})
    whole = _brief_on(engine, TODAY, stub=True)
    index = whole.text.split("== index ==")[1]
    # Counted among the kinds the line is shorter (``4 more open items: fact 2, week 2``), but not by its name's length.
    assert index == "\nhistory: 2 past weeks, 2 ended fact windows (plan_items, open or kind)"
    brief = _brief_on(engine, TODAY, whole.chars - 1, stub=True)
    assert brief.cut == ["changes to one line"] and brief.chars < whole.chars
    assert brief.text.split("== index ==")[1] == index and "cut to fit: changes to one line" in _part_1(brief)


def _seed_fallback(engine, *, windows: bool) -> None:
    """Long rules (part 7, never cut), two goals and a phase with a long method, no week item, and an index of history
    alone: two past weeks and, with ``windows``, two ended fact windows."""
    with session_scope(engine) as s:
        seed_item(s, NOW, {**MINIMAL["phase"], "method": {"run": _words(1_500, "method")}})
        for n, item_id in enumerate(_ids("fbrule", 4)):
            seed_item(s, item_id, {**MINIMAL["rule"], "title": f"Rule {n}", "review_on": "standing",
                                   "limit": _words(555, f"limit {n}"), "reason": _words(555, f"why {n}")})
        for n, item_id in enumerate(_ids("fbgoal", 2)):
            seed_item(s, item_id, {**MINIMAL["goal"], "title": f"Goal {n}", "on": "2026-12-18",
                                   "target": _words(400, f"target {n}")})
        for item_id, week in ((PAST_WEEKS[0], "2026-W46"), (PAST_WEEKS[1], "2026-W47")):
            seed_item(s, item_id, {**MINIMAL["week"], "week": week})
        if windows:
            for item_id, ends_on in ((ENDED_WINDOWS[0], "2026-11-22"), (ENDED_WINDOWS[1], "2026-06-30")):
                seed_item(s, item_id, {**MINIMAL["fact"], "window": {"starts_on": "2026-06-01", "ends_on": ends_on,
                                                                     "sports_closed": ["swim"]}})


@pytest.mark.parametrize("windows", [False, True], ids=["history shorter", "counts shorter"])
def test_a_fallback_whose_index_prints_whole_leaves_out_its_index_clause(engine, monkeypatch, windows):
    """Case 2 in the fallback: what it keeps (the goals, the phase) shown, its index holds history alone. Where the
    history is the shorter line it prints at once (:func:`_index_cut`); where the counts are, the last step gives the
    history back. Either way the index is whole and part 1's note ends before its index clause."""
    monkeypatch.setattr(brief_module, "MIN_CHARS", 1)
    _seed_fallback(engine, windows=windows)
    history = "history: 2 past weeks" + (", 2 ended fact windows" if windows else "") + f" {INDEX_READ}"
    size = _brief_on(engine, TODAY, stub=True).chars
    while True:
        size -= 40
        brief = _brief_on(engine, TODAY, size, stub=True)
        assert brief.chars <= size, (size, brief.cut)
        if FALLBACK in brief.cut:
            break
    assert "\n== goals ==\n" in brief.text, "the fallback keeps the goals"
    assert brief.text.split("== index ==\n")[1] == history
    assert LEFT_OUT_KEPT_AIMS.removesuffix(f"; {INDEX_CUT}") in _part_1(brief)


@pytest.mark.parametrize("bare", [False, True], ids=["reviews and history", "nothing beside"])
def test_each_grade_is_sized_as_it_prints(engine, bare):
    """The last step's sizes (:func:`_grade_sizes`) are the cut index's printed lengths, grade by grade: the line
    given back, the count line as it then reads (per kind, plural), beside a review and the history or, ``bare``,
    gone once the last item is listed."""
    _seed_history(engine)
    with session_scope(engine) as s:
        for n, item_id in enumerate(_ids("szgoal", 2)):
            seed_item(s, item_id, {**MINIMAL["goal"], "title": f"Goal {n}"})
        if not bare:
            seed_item(s, "i_szreview0001", MINIMAL["review"])
    with time_machine.travel(CLOCK, tick=False), session_scope(engine) as s:
        ctx = brief_module._Context(s, TODAY, pm.print_measure)
        ctx.shown = {"i_histweek0048", *(EXPIRED if bare else ())}
        sizes = brief_module._grade_sizes(ctx)
        assert len(sizes) == len(brief_module._counted(ctx)) + 1 >= 4
        for newest, size in enumerate(sizes):
            assert size == len(brief_module._section("index", brief_module._index_counts(ctx, newest))), newest
