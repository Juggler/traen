"""The session toolkit's boundary shapes, pure (epic #318, #320): the stat spec
refuses a parameter its member does not take and demands the one it needs, and
its text form (the tools' since the MCP pivot) parses every key a result carries
back to its spec; the segment-id grammar is closed; every stream channel has a unit.

Both grammars are published as patterns (the toolkit evaluation's item 5,
2026-10-17), each derived from the parser it describes, and each is held here to
agree with that parser on every text a seeded generator writes: the statistic's
pattern is the canonical text (lowercase, no spaces), which the parser also takes
in any case and with spaces between its tokens; the segment id's is the very
pattern its validator runs."""

from __future__ import annotations

import random
import re
import time

import pytest
from pydantic import ValidationError

from traen.schemas.segment_id import SEGMENT_ID_PATTERN
from traen.schemas.session_analysis import SEGMENT_ID_RE, is_span_id, parse_span_id, validate_segment_id
from traen.schemas.stat_vocabulary import (
    _BAND,
    _TEXT_RE,
    _TOLERANCE,
    MAX_STAT_TEXT_CHARS,
    PARAMETERISED,
    STAT_NAMES,
    STAT_TEXT_PATTERN,
    StatSpec,
)
from traen.schemas.streams import CHANNEL_UNITS, STREAM_CHANNELS


def test_the_vocabulary_is_closed_and_every_member_builds_a_bare_or_parameterised_spec():
    for name in STAT_NAMES:
        if name == "value_at":
            spec = StatSpec(stat=name, t_s=30)
        elif name in ("time_above", "time_below"):
            spec = StatSpec(stat=name, x=200.0)
        else:
            spec = StatSpec(stat=name)
        assert spec.key().startswith(name)
    with pytest.raises(ValidationError):
        StatSpec(stat="kurtosis")
    assert set(PARAMETERISED) <= set(STAT_NAMES)


@pytest.mark.parametrize("bad", [
    {"stat": "mean", "x": 1.0},
    {"stat": "median", "t_s": 5},
    {"stat": "value_at"},
    {"stat": "time_above"},
    {"stat": "time_in_band", "low": 200.0},
    {"stat": "time_in_band", "low": 260.0, "high": 240.0},
    {"stat": "time_in_band", "low": 240.0, "high": 260.0, "tolerance_pct": 5},
    {"stat": "time_in_band", "tolerance_pct": 0},
    {"stat": "quartile_means", "low": 1.0, "high": 2.0},
    {"stat": "mean", "extra": 1},
])
def test_a_parameter_that_does_not_belong_or_is_missing_is_refused(bad):
    with pytest.raises(ValidationError):
        StatSpec(**bad)


def test_spec_keys_name_the_member_and_its_parameter():
    assert StatSpec(stat="value_at", t_s=120).key() == "value_at(120)"
    assert StatSpec(stat="time_above", x=250).key() == "time_above(250)"
    assert StatSpec(stat="time_in_band").key() == "time_in_band(target)"
    assert StatSpec(stat="time_in_band", tolerance_pct=10).key() == "time_in_band(target±10%)"
    assert StatSpec(stat="time_in_band", low=240, high=260).key() == "time_in_band(240..260)"


#: Every form of every member, as a spec — each one's key must parse back to it. The last
#: rows carry more significant digits than ``:g`` prints: their keys fall back to ``repr``.
EVERY_FORM = [
    *(StatSpec(stat=name) for name in STAT_NAMES if name not in ("value_at", "time_above", "time_below")),
    StatSpec(stat="value_at", t_s=0), StatSpec(stat="value_at", t_s=290),
    StatSpec(stat="time_above", x=250.0), StatSpec(stat="time_below", x=-2.5), StatSpec(stat="time_above", x=0.25),
    StatSpec(stat="time_in_band", tolerance_pct=7.5), StatSpec(stat="time_in_band", low=-5.0, high=5.0),
    StatSpec(stat="time_in_band", low=237.5, high=262.5),
    StatSpec(stat="time_above", x=1234567.0), StatSpec(stat="time_below", x=4.1666667),
    StatSpec(stat="time_in_band", low=0.1 + 0.2, high=0.6000000000000001),
    StatSpec(stat="time_in_band", low=-1.2345678901234567e-300, high=-1.2345678901234566e-300),
]


def test_a_label_says_its_parameter_exactly():
    """Six significant digits are printed as before; a parameter that needs more is printed
    in full, so two that differ never share a label (session_compare pairs rows by it)."""
    assert StatSpec(stat="time_above", x=1234567.0).key() == "time_above(1234567.0)"
    assert StatSpec(stat="time_above", x=4.1666667).key() != StatSpec(stat="time_above", x=4.1666669).key()
    assert StatSpec(stat="time_in_band", low=240.0, high=260.0).key() == "time_in_band(240..260)"
    widest = max((spec.key() for spec in EVERY_FORM), key=len)
    assert len(widest) <= MAX_STAT_TEXT_CHARS, widest  # every key fits the text bound


@pytest.mark.parametrize("spec", EVERY_FORM, ids=lambda spec: spec.key())
def test_every_key_a_result_carries_parses_back_to_its_spec(spec):
    """The text form a tool takes (the MCP pivot) is the key a result row carries, so the
    two are one vocabulary: what a reader sees is what it can ask for."""
    assert StatSpec.parse(spec.key()) == spec


@pytest.mark.parametrize("text,spec", [
    ("mean", StatSpec(stat="mean")),
    ("  Mean ", StatSpec(stat="mean")),
    ("value_at( 120 )", StatSpec(stat="value_at", t_s=120)),
    ("time_above(1e2)", StatSpec(stat="time_above", x=100.0)),
    ("time_in_band", StatSpec(stat="time_in_band")),
    ("time_in_band(target)", StatSpec(stat="time_in_band")),
    ("time_in_band(±10%)", StatSpec(stat="time_in_band", tolerance_pct=10.0)),
    ("time_in_band(+-10 %)", StatSpec(stat="time_in_band", tolerance_pct=10.0)),
    ("time_in_band(10%)", StatSpec(stat="time_in_band", tolerance_pct=10.0)),
    ("time_in_band(240 .. 260)", StatSpec(stat="time_in_band", low=240.0, high=260.0)),
])
def test_the_text_forms_a_caller_may_write(text, spec):
    assert StatSpec.parse(text) == spec


@pytest.mark.parametrize("text,refusal", [
    ("kurtosis", "unknown statistic 'kurtosis'; the vocabulary is mean, median"),
    ("mean(5)", "mean takes no parameter"),
    ("value_at", "value_at takes whole seconds"),
    ("value_at(1.5)", "value_at takes whole seconds"),
    ("value_at(-1)", "value_at takes whole seconds"),
    ("time_below", "time_below takes a number in the channel's unit"),
    ("time_above(fast)", "time_above takes a number"),
    ("time_in_band(fast)", "time_in_band takes nothing (the prescribed target), LO..HI or ±P%"),
    ("time_in_band(260..240)", "time_in_band needs low < high"),
    ("time_in_band(±0%)", "greater than 0"),
    ("time_in_band(±60%)", "less than or equal to 50"),
    ("mean)(", "is not a statistic"),
    ("", "is not a statistic"),
    ("time_above(1e999)", "time_above takes a finite number; 1e999 is out of range"),
    ("time_in_band(-1e999..1e999)", "time_in_band takes a finite number"),
    ("value_at(١٢٠)", "value_at takes whole seconds"),
    # A number is written as every key prints one: digits, a decimal part only with digits
    # after the point, an exponent (the published pattern says exactly this). The refusal
    # shows the decimal written as it is taken.
    ("time_above(.5)", "time_above takes a number in the channel's unit, e.g. time_above(250) or time_above(0.5)"),
    ("time_below(5.)", "time_below takes a number in the channel's unit, e.g. time_below(250) or time_below(0.5)"),
    ("time_in_band(240..260.)", "time_in_band takes nothing (the prescribed target), LO..HI or ±P%"),
])
def test_text_outside_the_grammar_or_the_specs_rules_is_refused_by_name(text, refusal):
    with pytest.raises(ValueError, match=re.escape(refusal)):
        StatSpec.parse(text)


# ── the published patterns agree with the parsers ─────────────────────────────

#: A refusal by one of the spec's own rules, after the grammar held: low < high, a tolerance in
#: (0, 50], a finite number. A pattern cannot say these; it may admit a text they refuse.
SPEC_RULES = ("needs low < high", "greater than 0", "less than or equal to 50", "finite number")
#: The tokens the generator writes statistics from: every member and two that are not, every
#: piece of every parameter form and the near misses around them, case and spaces.
NAME_TOKENS = (*STAT_NAMES, "kurtosis", "Mean", "TIME_IN_BAND", "value", "time_")
ARG_TOKENS = ("0", "7", "12", "250", "1.5", ".", "..", "-", "+", "e", "E", "e-3", "±", "+/-", "+-", "%",
              "target", "TARGET", " ", "x", "(", ")", "1e999")


def _statistic_verdict(text: str) -> str:
    """``ok``, ``rule`` (the grammar held and a spec rule refused) or ``grammar``."""
    try:
        StatSpec.parse(text)
    except ValueError as exc:
        return "rule" if any(rule in str(exc) for rule in SPEC_RULES) else "grammar"
    return "ok"


def _generated_statistics(count: int, seed: int = 20261017) -> list[str]:
    rng = random.Random(seed)
    texts = []
    for _ in range(count):
        text = rng.choice(NAME_TOKENS)
        shape = rng.random()
        if shape < 0.85:
            arg = "".join(rng.choice(ARG_TOKENS) for _ in range(rng.randint(0, 4)))
            text += rng.choice(("", " ")) + f"({arg})"
        if rng.random() < 0.2:
            text = rng.choice((" ", "  ")) + text + rng.choice(("", " "))
        texts.append(text)
    return texts


#: Hand-written edges beside the generated texts: every form, both sides of each refusal.
STATISTIC_EDGES = [
    *(spec.key() for spec in EVERY_FORM), "mean", "mean()", "time_in_band()", "time_in_band(target)",
    "time_in_band(±10%)", "time_in_band(+/-10%)", "time_in_band(+-10%)", "time_in_band(10%)",
    "time_in_band(target±10%)", "time_in_band(target10%)", "time_in_band(-5..5)", "time_above(-2.5)",
    "time_above(+5)", "time_above(1e2)", "time_above(1e+2)", "time_above(1E2)", "time_in_band(260..240)",
    "time_in_band(±0%)", "time_in_band(±60%)", "time_above(1e999)", "value_at(0)", "value_at(-1)",
    "value_at(1.5)", "value_at", "value_at()", "time_above", "mean(5)", "kurtosis", "", "  Mean ",
    "value_at( 120 )", "time_in_band(+-10 %)", "time_in_band(240 .. 260)", "time_above(.5)", "time_above(5.)",
    "time_in_band(target target)", "time_in_band(±±10%)", "mean)(", "time_in_band(10)", "value_at(١٢٠)",
]


def test_the_statistic_pattern_is_the_parsers_grammar_in_canonical_text():
    """The pattern ``session_stats`` publishes for a statistic and the parser that validates
    one agree, both ways, on every text: what the pattern admits the parser takes (or refuses
    by a spec rule no pattern can state), and what the parser takes, lowercased and without
    its spaces, the pattern admits. The pattern is built from the parser's own forms, so this
    holds by construction; the test is what keeps it so."""
    published = re.compile(STAT_TEXT_PATTERN)
    texts = [*STATISTIC_EDGES, *_generated_statistics(6_000)]
    verdicts = {text: _statistic_verdict(text) for text in texts}
    assert {"ok", "rule", "grammar"} <= set(verdicts.values())  # the generator reaches all three
    admitted_but_refused = [t for t in texts if published.fullmatch(t) and verdicts[t] == "grammar"]
    assert admitted_but_refused == []
    taken_but_not_admitted = [
        t for t in texts if verdicts[t] != "grammar" and not published.fullmatch(re.sub(r"\s+", "", t).lower())
    ]
    assert taken_but_not_admitted == []
    # Every key a result carries is published text as it stands.
    assert all(published.fullmatch(spec.key()) for spec in EVERY_FORM)
    assert sum(1 for t in texts if verdicts[t] == "ok") > 500


def test_the_segment_pattern_is_the_one_its_validator_runs():
    """The segment id's published pattern is the text ``validate_segment_id`` full-matches —
    one pattern, so the two cannot differ; a span whose END is not after its START is the one
    refusal the pattern leaves to the parser."""
    assert SEGMENT_ID_RE.pattern == SEGMENT_ID_PATTERN
    rng = random.Random(20261017)
    tokens = ("warmup", "cooldown", "steady", "rep", "rest", "work", "recovery", "unmatched", "lap", "t", ":",
              "0", "1", "9", "12", "-", " ", "\n", "١", "Rep", "x")
    texts = ["".join(rng.choice(tokens) for _ in range(rng.randint(1, 4))) for _ in range(6_000)]
    texts += ["rep:1", "t:0-3660", "t:900-600", "t:5-5", "rep:0", "rep:1\n", "t:0-60\n", "rep:١", "t:١٠-٢٠"]
    accepted = 0
    for text in texts:
        try:
            validate_segment_id(text)
            verdict = "ok"
        except ValueError as exc:
            verdict = "rule" if "END must be after START" in str(exc) else "grammar"
        assert (re.fullmatch(SEGMENT_ID_PATTERN, text) is not None) == (verdict != "grammar"), text
        accepted += verdict == "ok"
    assert accepted > 100


@pytest.mark.parametrize("pattern", [STAT_TEXT_PATTERN, SEGMENT_ID_PATTERN], ids=["statistic", "segment"])
def test_the_published_patterns_read_the_same_in_ecma_262(pattern):
    """A JSON Schema pattern is an ECMA-262 regular expression, so a published one keeps to
    what reads the same there as in Python: anchored at both ends, no named group, no
    lookaround, no inline flag, and ``[0-9]`` and literal spaces rather than ``\\d`` and
    ``\\s``, whose classes differ between the two. A literal hyphen in a class is escaped:
    ECMA-262's unicode-sets mode (the ``v`` flag) refuses the whole pattern over an
    unescaped one at a class's edge (``[-+]``), as V8 did the first cut of the statistic's."""
    assert pattern.startswith("^") and pattern.endswith("$")
    for construct in ("(?P<", "(?<", "(?=", "(?!", "(?i", "\\d", "\\s", "\\Z", "\\A", "\\w", "\\b"):
        assert construct not in pattern, construct
    assert re.search(r"\[-|(?<!\\)-\]", pattern) is None, "an unescaped hyphen at a class's edge"


#: Text that makes a pattern with two ``\s*`` around an optional group (the first cut of
#: this grammar) try every split of a whitespace run: quadratic, seconds at this length.
ADVERSARIAL = 40_000


@pytest.mark.parametrize("pattern,text", [
    (_TEXT_RE, "mean" + " " * ADVERSARIAL + "x"),
    (_TEXT_RE, "mean(" + "1" * ADVERSARIAL),
    (re.compile(_TOLERANCE), "target" + " " * ADVERSARIAL + "x%"),
    (re.compile(_TOLERANCE), "±" + " " * ADVERSARIAL + "x%"),
    (re.compile(_BAND), "1" * ADVERSARIAL + "x"),
    (re.compile(_BAND), "1" + " " * ADVERSARIAL + "..x"),
], ids=["text-spaces", "text-arg", "tolerance-target", "tolerance-sign", "band-digits", "band-spaces"])
def test_every_pattern_of_the_grammar_fails_in_linear_time(pattern, text):
    """The bound below keeps any text short; the patterns are linear as well, so the bound is
    not the only thing between a model's argument and the event loop."""
    started = time.perf_counter()
    assert pattern.fullmatch(text) is None
    assert time.perf_counter() - started < 0.5


def test_a_text_past_the_bound_is_refused_by_its_length_before_it_is_parsed():
    """A statistic is parsed on the server's event loop, before any thread (the tool
    handler validates its arguments there), so its length is bounded first — and the
    refusal names the length rather than echoing a megabyte back to the model."""
    # The plain run first: without the bound it fails at once; the other two would hang.
    for huge in ("m" * 1_000_000, "mean" + " " * 1_000_000 + "x", "time_in_band(target" + " " * 1_000_000 + "x%)"):
        started = time.perf_counter()
        with pytest.raises(ValueError, match=f"at most {MAX_STAT_TEXT_CHARS} characters") as refused:
            StatSpec.parse(huge)
        assert time.perf_counter() - started < 0.5
        assert len(str(refused.value)) < 200 and "1,000,0" in str(refused.value)
    assert StatSpec.parse(" " * (MAX_STAT_TEXT_CHARS - 4) + "mean") == StatSpec(stat="mean")


@pytest.mark.parametrize("ok", ["warmup", "cooldown", "steady", "rep:1", "rest:12", "work:3", "recovery:3",
                                "unmatched:2", "t:0-3660", "t:600-900"])
def test_the_segment_id_grammar_accepts_its_members(ok):
    assert SEGMENT_ID_RE.match(ok) and validate_segment_id(ok) == ok


@pytest.mark.parametrize("bad", ["rep:0", "rep", "lap:3", "Rep:1", "t:900-600", "t:5", "", "rep:1 ", "set:1",
                                 "rep:1\n", "t:0-60\n", "rep:١", "t:١٠-٢٠"])
def test_the_segment_id_grammar_refuses_the_rest(bad):
    """Including a trailing newline (``$`` matched before it) and another script's digits
    (``\\d`` matched them): both passed the grammar until it was published as a pattern."""
    with pytest.raises(ValueError):
        validate_segment_id(bad)


def test_spans_parse_to_offsets():
    assert is_span_id("t:10-20") and parse_span_id("t:10-20") == (10, 20)
    assert not is_span_id("rep:1")


def test_every_stream_channel_has_a_unit():
    assert tuple(CHANNEL_UNITS) == STREAM_CHANNELS
    assert CHANNEL_UNITS["power"] == "W" and CHANNEL_UNITS["hr"] == "bpm" and CHANNEL_UNITS["grade"] == "%"
