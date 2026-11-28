"""The shoe-pick eval's own parts (WP45 PR 3; WP46 PR 3): the corpus and its expander, the scorer, the report,
the confusion table, the thresholds and the machine-readable copy, a run that raises counted as a failure.

No model runs: answers are given by hand, or by an injected client that refuses, stops short or answers outside
the enum. The live eval (``scripts/eval/shoe_pick.py``) is opt-in and billable, and never runs in CI.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import anyio
import pytest

from scripts.eval import shoe_pick as shoe_eval
from traen.llm import accounting
from traen.llm.shoe_pick import MODEL_ROWS, SYSTEM_PROMPT, RunKind, planned_run_of
from traen.plan.schema import PlannedSession
from traen.shoes.rules import RuleRow, plain_rule_row


@pytest.fixture(scope="module")
def cases() -> list[shoe_eval.EvalCase]:
    """The smoke set: WP45's 30 hand-made cases."""
    return shoe_eval.load_cases()


@pytest.fixture(scope="module")
def corpus() -> list[shoe_eval.EvalCase]:
    """The tuning corpus: 840 compact lines, expanded."""
    return shoe_eval.load_corpus_dir()


# ── the smoke set ────────────────────────────────────────────────────────────


def test_the_smoke_set_is_about_25_made_up_planned_runs(cases):
    assert 24 <= len(cases) <= 30
    assert len({case.name for case in cases}) == len(cases)
    for case in cases:
        session = PlannedSession.model_validate(case.session)
        assert session.sport == "run", case.name


def test_the_smoke_set_expects_every_kind_but_general(cases):
    """The smoke set predates ``general``; the corpus covers all eleven kinds (below)."""
    assert {case.expected for case in cases} == set(MODEL_ROWS) - {RuleRow.GENERAL}


@pytest.mark.parametrize("tag", sorted(shoe_eval.REQUIRED_TAGS))
def test_the_smoke_set_holds_the_cases_the_brief_names(cases, tag):
    assert any(tag in case.tags for case in cases), tag


def test_the_plain_rule_misses_what_only_the_words_say(cases):
    """A track, a trail or a race written only in the title is where the model earns its place: the plain rule
    gets those wrong, so the comparison has something to measure."""
    words_only = [case for case in cases if {"track", "trail", "race_in_title"} & set(case.tags)]
    assert words_only
    assert all(plain_rule_row(PlannedSession.model_validate(c.session)) is not c.expected for c in words_only)


def _ngrams(text: str, n: int) -> set[tuple[str, ...]]:
    words = re.findall(r"[\wæøå]+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def test_no_smoke_case_copies_the_prompt(cases):
    """The eval must not be flattered by the prompt: no case's title appears in the prompt, and no case's title,
    purpose or description shares a run of three words with it (single ordinary words, "easy", "track", may)."""
    prompt = SYSTEM_PROMPT.lower()
    prompt_trigrams = _ngrams(SYSTEM_PROMPT, 3)
    for case in cases:
        session = case.session
        texts = [session["title"], session["purpose"], session["prescription"]["description"]]
        assert session["title"].lower() not in prompt, case.name
        shared = set().union(*(_ngrams(t, 3) for t in texts)) & prompt_trigrams
        assert not shared, (case.name, shared)


# ── the corpus and its expander ──────────────────────────────────────────────


def test_every_one_of_the_840_lines_expands_to_a_valid_planned_run(corpus):
    """Every line of the tuning corpus becomes a ``PlannedSession`` (the schema's own validation), a run, with a
    planned run the model can be sent; none is left out."""
    assert len(corpus) == 840
    assert len({case.name for case in corpus}) == 840
    for case in corpus:
        session = PlannedSession.model_validate(case.session)
        assert session.sport == "run", case.name
        run = planned_run_of(session)
        assert run.title and run.structure, case.name


def test_the_corpus_covers_every_kind_slice_and_language(corpus):
    assert {case.expected for case in corpus} == set(MODEL_ROWS)
    assert {case.slice for case in corpus} == {"main", "hybrid", "negation", "pair", "boundary"}
    assert {case.lang for case in corpus} == {"en", "da"}
    assert all(sum(case.expected is kind for case in corpus) >= 60 for kind in MODEL_ROWS)


def test_no_corpus_text_is_copied_into_the_prompt(corpus):
    """The brief: no sentence of the corpus in the prompt or its examples. No title appears in it, and no
    title, purpose or description shares a run of five words with it."""
    prompt = SYSTEM_PROMPT.lower()
    prompt_grams = _ngrams(SYSTEM_PROMPT, 5)
    for case in corpus:
        line = case.line
        assert line is not None
        if len(line.title) >= 12:
            assert line.title.lower() not in prompt, case.name
        shared = set().union(*(_ngrams(t, 5) for t in (line.title, line.purpose, line.description))) & prompt_grams
        assert not shared, (case.name, shared)


def _line(**overrides) -> shoe_eval.CorpusLine:
    raw = {
        "name": "made-up-1", "kind": "easy", "slice": "main", "lang": "en", "pair": None,
        "title": "Forty and strides", "purpose": "", "description": "Easy, then strides.",
        "workout_type": "easy", "intensity": "moderate", "minutes": 48,
        "steps": [
            {"name": "Easy", "minutes": 40, "km": None, "zone": "Z2", "repeat": None, "rest_minutes": None},
            {"name": "Strides", "minutes": 0.33, "km": None, "zone": "Z5", "repeat": 6, "rest_minutes": 1},
            {"name": "Jog home", "minutes": None, "km": 1.5, "zone": None, "repeat": None, "rest_minutes": 2},
        ],
        "rule": "R6",
    } | overrides
    return shoe_eval.CorpusLine.model_validate(raw)


def test_the_expander_writes_the_line_as_the_plan_stores_a_run():
    session = shoe_eval.expand(_line())
    info = session.prescription.general_info
    assert (session.sport, session.title, session.purpose) == ("run", "Forty and strides", "")
    assert (info.workout_type, info.effective_intensity, info.estimated_duration_minutes) == ("easy", "quality", 48)
    assert session.prescription.description == "Easy, then strides."
    easy, strides, home, rest = session.prescription.session_structure
    assert (easy.type, easy.name, easy.prescription.time_minutes, easy.targets.intensity.zone) == (
        "segment", "Easy", 40, "Z2")
    assert easy.intent is None  # no intent is guessed from a step's name
    # A repeat: its count, one work child and the rest as a recovery child (the authoring contract's shape).
    assert (strides.type, strides.repeat.count) == ("repeat", 6)
    work, recovery = strides.children
    assert (work.intent, work.prescription.time_minutes, work.targets.intensity.zone) == ("work", 0.33, "Z5")
    assert (recovery.intent, recovery.prescription.time_minutes, recovery.targets) == ("recovery", 1, None)
    # A distance, no zone: no target; a rest after a single step follows it as a recovery segment.
    assert (home.prescription.mode, home.prescription.distance_meters, home.targets) == ("distance", 1500.0, None)
    assert (rest.intent, rest.prescription.time_minutes) == ("recovery", 2)


@pytest.mark.parametrize(("intensity", "effective"), [("easy", "easy"), ("moderate", "quality"), ("hard", "hard")])
def test_the_corpus_intensity_maps_onto_the_plans_three_words(intensity, effective):
    """The plan's effective intensity has three words (hard, quality, easy); the corpus says moderate where the
    plan says quality."""
    assert shoe_eval.expand(_line(intensity=intensity)).prescription.general_info.effective_intensity == effective


def test_the_planned_run_sent_for_an_expanded_line():
    from traen.llm.shoe_pick import build_user_prompt

    run = planned_run_of(shoe_eval.expand(_line()))
    assert "Purpose:" not in build_user_prompt(run)  # an empty purpose is not sent
    assert run.structure == (
        "Easy, run, 40 min, zone Z2 of threshold_pace",
        "6 × Strides:",
        "  work: Strides, run, 0.33 min, zone Z5 of threshold_pace",
        "  recovery: Recovery, 1 min",
        "Jog home, run, 1.5 km",
        "recovery: Recovery, 2 min",
    )


def test_a_corpus_folder_from_outside_the_repo_is_read_the_same_way(tmp_path):
    (tmp_path / "a.jsonl").write_text(_line().model_dump_json() + "\n\n", encoding="utf-8")
    (tmp_path / "b.jsonl").write_text(_line(name="made-up-2", kind="trail").model_dump_json() + "\n",
                                      encoding="utf-8")
    loaded = shoe_eval.load_corpus_dir(tmp_path)
    assert [(c.name, c.expected, c.slice, c.lang, c.rule) for c in loaded] == [
        ("made-up-1", RuleRow.EASY, "main", "en", "R6"), ("made-up-2", RuleRow.TRAIL, "main", "en", "R6")]


# ── the report ───────────────────────────────────────────────────────────────


def _case(name: str, expected: str, *, slice_: str = "main", lang: str = "en", rule: str | None = None,
          workout: str = "easy") -> shoe_eval.EvalCase:
    line = _line(name=name, kind=expected, slice=slice_, lang=lang, rule=rule, workout_type=workout)
    return shoe_eval.case_of(line)


_E, _L, _T, _TR = RuleRow.EASY, RuleRow.LONG, RuleRow.TEMPO, RuleRow.TRAIL


def _report(cases, answers, usage=None) -> shoe_eval.Report:
    return shoe_eval.build_report(cases, answers, usage or [])


def test_the_report_scores_per_kind_slice_rule_and_language_with_a_confusion_table():
    cases = [
        _case("a", "easy", lang="en"), _case("b", "easy", lang="da", slice_="negation", rule="R9"),
        _case("c", "trail", lang="da", slice_="hybrid", rule="R12"), _case("d", "tempo", workout="tempo"),
    ]
    answers = {"a": [_E, _E, _E], "b": [_E, _L, None], "c": [_TR, _TR, _TR], "d": [_T, _T, _T]}
    report = _report(cases, answers)
    # Scored on what the job stores: b's failed run falls back to the plan's workout type (easy), so it is right.
    assert (report.cases, report.runs, report.right, report.failed) == (4, 12, 11, 1)
    assert (report.raw_right, report.guarded) == (10, 0)
    assert report.kinds["easy"].model_dump() == {"cases": 2, "runs": 6, "right": 5, "recall": pytest.approx(5 / 6)}
    assert report.kinds["general"].cases == 0  # a kind with no case is reported, not failed
    assert report.confusion["easy"] == {"easy": 5, "long": 1}
    assert report.confusion["trail"] == {"trail": 3}
    assert report.slices["negation"].recall == pytest.approx(2 / 3)
    assert report.slices["hybrid"].recall == 1.0
    assert report.rules["R9"].runs == 3 and report.rules["R12"].right == 3
    assert report.langs["en"].recall == 1.0 and report.langs["da"].recall == pytest.approx(5 / 6)
    # The same answer all three times: a, c, d; b's runs differ (and a failed run is never "the same").
    assert report.consistency == pytest.approx(3 / 4)
    # The fixed rule on the same runs: every case is filed easy but d (tempo): a, b and d are right.
    assert report.plain_right == 9 and report.plain_rate == pytest.approx(9 / 12)


def test_the_score_is_the_kind_the_job_stores_with_the_raw_answer_beside_it():
    """R7's guards (the science post-review of #810): a session filed as a test is ``test`` with no call; the
    model's ``test`` for any other session falls back to the plan's kind, as does a run that raised."""
    cases = [_case("t", "test", workout="test"), _case("e", "easy"), _case("g", "general", workout="mixed")]
    answers = {"t": [shoe_eval.NO_CALL] * 2, "e": [RuleRow.TEST, None], "g": [RuleRow.TEST, RuleRow.GENERAL]}
    assert [shoe_eval.stored(c, a) for c in cases for a in answers[c.name]] == [
        RuleRow.TEST, RuleRow.TEST, RuleRow.EASY, RuleRow.EASY, RuleRow.HILLS_MIXED, RuleRow.GENERAL]
    report = _report(cases, answers)
    assert (report.runs, report.right, report.raw_right, report.failed, report.guarded) == (6, 5, 1, 1, 2)
    assert report.confusion["general"] == {"hills_mixed": 1, "general": 1}  # mixed's fixed rule: hills_mixed
    assert report.raw_confusion["easy"] == {"test": 1, "FAILED": 1}
    assert report.raw_confusion["test"] == {"no call": 2}


def test_no_call_is_made_for_a_session_filed_as_a_test(monkeypatch):
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    client = _Client([_reply(RunKind(kind="easy"))])  # one reply: only the easy case is asked
    answers = anyio.run(lambda: shoe_eval.ask([_case("t", "test", workout="test"), _case("e", "easy")],
                                              client=client))
    assert answers == {"t": [shoe_eval.NO_CALL], "e": [RuleRow.EASY]}


def test_a_failed_run_never_counts_as_the_same_answer():
    report = _report([_case("a", "easy")], {"a": [None, None, None]})
    assert report.consistency == 0.0


def test_one_run_per_case_measures_no_consistency():
    report = _report([_case("a", "easy")], {"a": [_E]})
    assert report.consistency is None
    assert shoe_eval.threshold_failures(report) == []


def test_the_report_adds_up_the_usage_with_its_cache_fields_and_the_cost():
    events = [SimpleNamespace(input_tokens=600, output_tokens=8, cache_read_tokens=None, cache_write_tokens=700,
                              cost_usd=0.001),
              SimpleNamespace(input_tokens=60, output_tokens=8, cache_read_tokens=700, cache_write_tokens=None,
                              cost_usd=0.0001)]
    report = _report([_case("a", "easy")], {"a": [_E, _E]}, events)
    assert report.usage.model_dump() == {"calls": 2, "input_tokens": 660, "output_tokens": 16, "thinking_tokens": 0,
                                         "cache_read_tokens": 700, "cache_write_tokens": 700,
                                         "cost_usd": pytest.approx(0.0011)}


# ── the thresholds ───────────────────────────────────────────────────────────


def _uniform(per_kind: dict[str, tuple[int, int]], *, slice_: str = "main", lang: str = "en"):
    """Cases and answers: for each kind, ``(right, wrong)`` cases with one run each."""
    cases, answers = [], {}
    for kind, (right, wrong) in per_kind.items():
        for i in range(right + wrong):
            name = f"{kind}-{slice_}-{lang}-{i}"
            workout = "test" if kind == "test" else "easy"  # a test is only ever one filed as a test (R7)
            cases.append(_case(name, kind, slice_=slice_, lang=lang, workout=workout))
            answers[name] = [RuleRow(kind) if i < right else (_L if kind != "long" else _E)]
    return cases, answers


def test_every_kind_at_ninety_percent_passes_and_below_fails():
    cases, answers = _uniform({k.value: (9, 1) for k in MODEL_ROWS})
    assert shoe_eval.threshold_failures(_report(cases, answers)) == []
    cases, answers = _uniform({k.value: (9, 1) for k in MODEL_ROWS} | {"general": (8, 2)})
    assert shoe_eval.threshold_failures(_report(cases, answers)) == ["kind general: recall 80.0% < 90%"]


@pytest.mark.parametrize("slice_", ["hybrid", "negation", "pair", "boundary"])
def test_each_hard_slice_needs_eighty_percent(slice_):
    base, base_answers = _uniform({"easy": (10, 0)})
    ok, ok_answers = _uniform({"easy": (8, 2)}, slice_=slice_)
    assert [f for f in shoe_eval.threshold_failures(_report(base + ok, base_answers | ok_answers))
            if f.startswith("slice")] == []
    low, low_answers = _uniform({"easy": (7, 3)}, slice_=slice_)
    assert f"slice {slice_}: recall 70.0% < 80%" in shoe_eval.threshold_failures(
        _report(base + low, base_answers | low_answers))


def test_repeats_must_agree_in_ninety_five_percent_of_the_cases():
    cases = [_case(f"c{i}", "easy") for i in range(20)]
    answers = {f"c{i}": [_E, _E, _E] for i in range(20)}
    answers["c0"] = [_E, _L, _E]
    report = _report(cases, answers)
    assert report.consistency == pytest.approx(0.95)
    assert not [f for f in shoe_eval.threshold_failures(report) if f.startswith("repeats")]
    answers["c1"] = [_E, _E, None]
    report = _report(cases, answers)
    assert "repeats: 90.0% the same < 95%" in shoe_eval.threshold_failures(report)


def test_danish_may_be_at_most_five_points_below_english():
    en, en_answers = _uniform({"easy": (20, 0)})
    da_ok, da_ok_answers = _uniform({"easy": (19, 1)}, lang="da")  # 95 %: five points below
    report = _report(en + da_ok, en_answers | da_ok_answers)
    assert not [f for f in shoe_eval.threshold_failures(report) if f.startswith("Danish")]
    da_low, da_low_answers = _uniform({"easy": (18, 2)}, lang="da")  # 90 %: ten points below
    report = _report(en + da_low, en_answers | da_low_answers)
    assert "Danish: 90.0% is more than 5 points below English 100.0%" in shoe_eval.threshold_failures(report)


# ── the machine-readable copy ────────────────────────────────────────────────


def test_the_json_copy_holds_every_case_answer_and_the_report(tmp_path):
    cases = [_case("a", "easy"), _case("b", "trail", lang="da")]
    answers = {"a": [_E, None], "b": [_E, _TR]}
    report = _report(cases, answers)
    out = tmp_path / "run.json"
    shoe_eval.write_json(out, cases, answers, report)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["cases"] == [
        {"name": "a", "expected": "easy", "slice": "main", "lang": "en", "rule": None, "plain": "easy",
         "answers": ["easy", None], "stored": ["easy", "easy"]},
        {"name": "b", "expected": "trail", "slice": "main", "lang": "da", "rule": None, "plain": "easy",
         "answers": ["easy", "trail"], "stored": ["easy", "trail"]},
    ]
    assert data["report"]["runs"] == 4 and data["report"]["confusion"]["trail"] == {"easy": 1, "trail": 1}


# ── the script end to end, with the calls stubbed ────────────────────────────


def test_main_runs_a_corpus_folder_writes_the_json_and_prints_the_report(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "corpus"
    folder.mkdir()
    (folder / "a.jsonl").write_text("\n".join(
        _line(name=f"c{i}", kind=kind, lang=lang).model_dump_json()
        for i, (kind, lang) in enumerate([("easy", "en"), ("easy", "da"), ("trail", "en")])) + "\n",
        encoding="utf-8")

    async def _ask(cases, *, repeat, subject, concurrency):
        return {case.name: [case.expected] * repeat for case in cases}

    monkeypatch.setattr(shoe_eval, "ask", _ask)
    out = tmp_path / "run.json"
    code = shoe_eval.main(["--corpus-dir", str(folder), "--repeat", "3", "--json", str(out), "--show"])
    printed = capsys.readouterr().out
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["report"]["runs"] == 9
    assert "confusion of the stored kind (rows: expected; columns: stored):" in printed
    assert "the same answer every run: 100.0% of cases" in printed
    assert "thresholds: MET" in printed


def test_main_fails_when_no_case_loads(tmp_path, monkeypatch):
    async def _ask(*_, **__):
        raise AssertionError("nothing may be asked")

    monkeypatch.setattr(shoe_eval, "ask", _ask)
    assert shoe_eval.main(["--corpus-dir", str(tmp_path)]) != 0
    assert shoe_eval.main(["--case", "no-such-case"]) != 0


# ── a run that raises is a failure, not a crash ──────────────────────────────


class _Client:
    def __init__(self, replies):
        self._replies = list(replies)
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        reply = self._replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def _reply(parsed, stop_reason="end_turn", usage=None):
    return SimpleNamespace(parsed_output=parsed, model="claude-haiku-5-5", stop_reason=stop_reason, usage=usage)


def test_refused_truncated_and_invalid_answers_are_failed_runs(monkeypatch):
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    cases = [_case("easy", "easy"), _case("trail", "trail")]
    client = _Client([
        _reply(None, "refusal"), _reply(None, "max_tokens"),
        _reply(SimpleNamespace(kind="road_race")), _reply(RunKind(kind="trail")),
    ])
    answers = anyio.run(lambda: shoe_eval.ask(cases, repeat=2, client=client))
    assert answers == {"easy": [None, None], "trail": [None, RuleRow.TRAIL]}
    report = _report(cases, answers)
    assert (report.failed, report.right, report.raw_right) == (3, 3, 1)
    assert report.raw_confusion["easy"] == {"FAILED": 2} and report.confusion["easy"] == {"easy": 2}


def test_the_usage_of_every_call_is_collected_and_no_ledger_row_is_written(monkeypatch):
    def _no_ledger(**_):
        raise AssertionError("the eval writes no ledger row")

    monkeypatch.setattr(accounting, "record_cost_events", _no_ledger)
    usage = SimpleNamespace(input_tokens=40, output_tokens=6, cache_read_input_tokens=800,
                            cache_creation_input_tokens=0)
    client = _Client([_reply(RunKind(kind="easy"), usage=usage), _reply(RunKind(kind="easy"), usage=usage)])
    with shoe_eval.collect_usage() as events:
        anyio.run(lambda: shoe_eval.ask([_case("a", "easy")], repeat=2, client=client))
    report = _report([_case("a", "easy")], {"a": [_E, _E]}, events)
    assert (report.usage.calls, report.usage.cache_read_tokens, report.usage.output_tokens) == (2, 1600, 12)
    assert report.usage.cost_usd > 0


# ── the arm and a stratified part (tuning round 3) ───────────────────────────


def test_sample_takes_every_kth_case_of_each_file(tmp_path):
    for stem in ("a", "b"):
        (tmp_path / f"{stem}.jsonl").write_text("\n".join(
            _line(name=f"{stem}{i}").model_dump_json() for i in range(7)) + "\n", encoding="utf-8")
    picked = [c.name for c in shoe_eval.load_corpus_dir(tmp_path, sample=3)]
    assert picked == ["a0", "a3", "a6", "b0", "b3", "b6"]  # deterministic, the same share of every file
    assert len(shoe_eval.load_corpus_dir(sample=4)) < 840 / 3


def test_the_printout_names_the_arm_and_counts_the_thinking_tokens(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "corpus"
    folder.mkdir()
    (folder / "a.jsonl").write_text(_line(name="c0").model_dump_json() + "\n", encoding="utf-8")

    async def _ask(cases, *, repeat, subject, concurrency):
        return {case.name: [case.expected] * repeat for case in cases}

    monkeypatch.setattr(shoe_eval, "ask", _ask)
    monkeypatch.setenv("SHOE_PICK_MODEL", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("SHOE_PICK_EFFORT", "high")
    assert shoe_eval.main(["--corpus-dir", str(folder)]) == 0
    printed = capsys.readouterr().out
    assert "arm: anthropic:claude-haiku-5-5, effort high, thinking adaptive" in printed
    assert "thinking " in printed.split("usage:", 1)[1]


def test_the_usage_adds_up_the_thinking_tokens():
    events = [SimpleNamespace(input_tokens=10, output_tokens=50, reasoning_tokens=40, cache_read_tokens=None,
                              cache_write_tokens=None, cost_usd=0.0)]
    report = _report([_case("a", "easy")], {"a": [_E]}, events)
    assert report.usage.thinking_tokens == 40
