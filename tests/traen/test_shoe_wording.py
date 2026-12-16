"""The words the shoe table and the offer may use (WP46 PR 2; the science pre-review, points 5 and 6).

Every sentence traen serves about which shoe a run takes (the labels, the stand-in marks, the line beside a pin's
pick, the offer, the retired note, the test row's sentence, PR 1's lines) and every piece of text the shoe screens
show is scanned, as rendered words, for the words the reviewer ruled out: a pick is a convention, never a claim
of benefit. "rotation" must not appear on any screen at all: it reads as a benefit (E-S46 is observational).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from traen.enums import ShoeType
from traen.shoes import pick_job, rules, store
from traen.shoes.rules import RuleRow

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

BANNED = ("best", "right", "recommended", "recommend", "suits", "suit", "protects", "protect", "faster", "better",
          "lasts longer", "lasts", "grip", "risk", "wear", "unsuitable", "rotation", "rotate", "needs", "need")
WEB = Path(__file__).resolve().parents[2] / "web" / "src" / "lib"
SCREENS = (WEB / "components" / "ShoesCard.svelte", WEB / "components" / "ShoePick.svelte")
SCRIPTS = (WEB / "shoes.svelte.js",)


def _served() -> list[str]:
    kinds = [row for row in RuleRow if row is not RuleRow.ONLY_SHOE]
    out = [rules.kind_label(row) for row in kinds]
    out += [rules.RULE_LINES[row] for row in RuleRow]
    out += [rules.rule_line(row, t) for row in RuleRow for t in [*ShoeType, None]]
    out += [line for row in kinds for t in ShoeType if (line := rules.stand_in_line(row, t))]
    out += [rules.pin_line(row) for row in rules.PINNABLE]
    out += [rules.offer_sentence(row, "Grey pair") for row in rules.PINNABLE]
    out += [rules.retired_line("Grey pair"), rules.TEST_ROW_SENTENCE, rules.TEST_WITH_NO_SHOE]
    out += [store.NO_SUCH_KIND, store.TEST_NOT_PINNED, store.RETIRED_NOT_PINNED]  # a refused pin's answer
    # WP46 PR 3: the sentence a pick gains when its kind came from the plan's workout type, alone and on
    # every line it can be added to.
    out += [rules.KIND_FROM_PLAN]
    out += [rules.with_kind_source(rules.rule_line(row, t), "plan", kind=row)
            for row in RuleRow for t in [*ShoeType, None]]
    # WP46 PR 3, part 2: the kind shown and corrected, and a refused correction's sentences.
    out += [rules.kind_line(row, source) for row in kinds for source in ("model", "plan", "athlete", None)]
    out += [rules.READ_AS, rules.KIND_IS, rules.SET_BY_YOU, rules.CHANGE_KIND, rules.TRAENS_READING]
    out += [pick_job.DONE_KIND, pick_job.TEST_KIND, pick_job.NO_SHOE_FOR_KIND]
    return out


def test_the_kind_lines_are_exactly_the_briefs():
    """The science pre-review addendum, point 3: "Read as" reports a classification; the control lists the
    labels and "traen's reading"; a corrected kind says "Set by you"."""
    assert (rules.READ_AS, rules.KIND_IS, rules.SET_BY_YOU, rules.CHANGE_KIND, rules.TRAENS_READING) == (
        "Read as", "Kind: ", "Set by you", "Change kind", "traen's reading")
    assert pick_job.NO_SHOE_FOR_KIND == "No shoe of yours is in traen's order for that kind of run."


def test_read_as_is_said_only_of_a_kind_the_model_read():
    """The science post-review of #813: "Read as" where the model read the kind (or a pick stored before the
    source was, which is the model's); "Kind: " for the plan's workout type, a test, and the athlete's kind."""
    easy = RuleRow.EASY
    assert rules.kind_line(easy, "model") == "Read as: Easy run"
    assert rules.kind_line(easy, None) == "Read as: Easy run"
    assert rules.kind_line(easy, "plan") == "Kind: Easy run"
    assert rules.kind_line(easy, "athlete") == "Kind: Easy run"
    assert rules.kind_line(RuleRow.TEST, "plan") == "Kind: Test"
    assert [rules.kind_label(row) for row in rules.PINNABLE] == [
        "Race or race-pace run", "Track session", "Fast intervals off the track", "Tempo, threshold or fartlek",
        "Long run with quality", "Long run", "Easy run", "Hills or mixed run", "General run", "Trail run"]


def test_the_shoe_screens_say_the_kind_words_as_the_server_gives_them():
    """The screen shows the server's kind line, the mark and the control's two words; the only line it composes
    is the athlete's own kind on its way ("Kind: <label>", ``shoes.svelte.js``). Each is the server's constant."""
    text = _screen_text(WEB / "components" / "ShoePick.svelte")
    for words in ("Set by you", "Change kind", "traen's reading"):
        assert words in text, words
    assert "Read as" not in text  # the server's line, never the screen's
    assert "Kind: ${kindLabel}" in (WEB / "shoes.svelte.js").read_text(encoding="utf-8")


def test_the_line_a_plan_kind_gains_is_exactly_the_reviewers():
    """The science pre-review addendum, point 1: the words, exactly; added only where the plan named the kind."""
    assert rules.KIND_FROM_PLAN == "Kind from the plan's workout type; the session's text was not read."
    line = rules.rule_line(RuleRow.EASY, ShoeType.MAX_CUSHION)
    assert rules.with_kind_source(line, "plan", kind=RuleRow.EASY) == (
        "Easy run → max-cushion shoe. Kind from the plan's workout type; the session's text was not read.")
    assert rules.with_kind_source(line, "model", kind=RuleRow.EASY) == line
    assert rules.with_kind_source(line, None, kind=RuleRow.EASY) == line  # stored before the source was: the model's


def test_a_test_picks_line_carries_no_plan_sentence():
    """The science reviewer, round 1: a test is the plan's word by definition, so its line says nothing of the
    plan's workout type."""
    line = rules.rule_line(RuleRow.TEST, ShoeType.RACE)
    assert rules.with_kind_source(line, "plan", kind=RuleRow.TEST) == rules.RULE_LINES[RuleRow.TEST]


def _screen_text(path: Path) -> str:
    """The markup's words: the script and style blocks dropped, the tags dropped, braces kept (their strings
    are what a screen shows)."""
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"<script>.*?</script>", " ", source, flags=re.S)
    source = re.sub(r"<style>.*?</style>", " ", source, flags=re.S)
    return re.sub(r"<[^>]+>", " ", source)


def _literals(path: Path) -> list[str]:
    source = re.sub(r"//[^\n]*|/\*.*?\*/", " ", path.read_text(encoding="utf-8"), flags=re.S)
    return re.findall(r'"([^"\n]*)"|`([^`]*)`', source)


def _hits(text: str) -> list[str]:
    return [word for word in BANNED if re.search(rf"\b{re.escape(word)}\b", text, flags=re.I)]


def test_no_served_line_uses_a_banned_word():
    assert [(line, _hits(line)) for line in _served() if _hits(line)] == []


@pytest.mark.parametrize("path", SCREENS, ids=lambda p: p.name)
def test_no_shoe_screen_uses_a_banned_word(path):
    assert _hits(_screen_text(path)) == []


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_no_shoe_script_string_uses_a_banned_word(path):
    texts = [" ".join(pair) for pair in _literals(path)]
    assert [(t, _hits(t)) for t in texts if _hits(t)] == []


def test_the_labels_are_the_left_halves_of_the_rule_lines():
    for row in RuleRow:
        if row is not RuleRow.ONLY_SHOE:
            assert rules.kind_label(row) == rules.RULE_LINES[row].split(" → ")[0]
    assert rules.TEST_ROW_SENTENCE == (
        "The shoe of your last test of the same kind, if you chose or confirmed it; else you pick.")
    assert rules.RULE_LINES[RuleRow.TEST] == "Test → the shoe of your last test"  # beside a kept shoe: unchanged


def test_the_offer_and_the_marks_render_exactly():
    """Every offer the screens can show, rendered: the label as the rule line names it, and " run" added only
    where the label does not already name a run or a session (never "Easy run run")."""
    assert {row.value: rules.offer_sentence(row, "Grey pair") for row in rules.PINNABLE} == {
        "race": "Use Grey pair for every Race or race-pace run",
        "track_intervals": "Use Grey pair for every Track session",
        "fast_intervals": "Use Grey pair for every Fast intervals off the track run",
        "tempo": "Use Grey pair for every Tempo, threshold or fartlek run",
        "long_quality": "Use Grey pair for every Long run with quality",
        "long": "Use Grey pair for every Long run",
        "easy": "Use Grey pair for every Easy run",
        "hills_mixed": "Use Grey pair for every Hills or mixed run",
        "general": "Use Grey pair for every General run",
        "trail": "Use Grey pair for every Trail run",
    }
    assert rules.pin_line(RuleRow.EASY) == "Easy run: set by you"
    assert rules.retired_line("Grey pair") == "Changed: Grey pair retired"
    assert rules.stand_in_line(RuleRow.TEMPO, ShoeType.DAILY) == "Stand-in: you have no active tempo shoe"
    assert rules.stand_in_line(RuleRow.TEMPO, ShoeType.TEMPO) is None
    assert rules.stand_in_line(RuleRow.TRAIL, ShoeType.DAILY) == "Stand-in: you have no active trail shoe (a road shoe)"
    # A pinned `other` shoe is the athlete's statement, never a stand-in of the order.
    assert rules.stand_in_line(RuleRow.TEST, ShoeType.DAILY) is None
    assert rules.PINNABLE == tuple(rules.SHOE_ORDER)  # every kind with an order, never `test`
