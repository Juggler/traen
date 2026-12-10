"""The tool-text quiz's own parts: the question file, the scoring per kind, the normalization, the stale check, the
quote check, the layers, the arms, one ``ask`` through an injected client, the verdicts, the reports and the run's
preconditions.

No model runs. No test reads the real text's wording beyond its headings and the published tool names: the quiz
must never block a change to the text, so a question the text moved under is reported stale at run time, never
failed here. The live quiz (``scripts/eval/tool_text_quiz.py``) is opt-in and billable, and never runs in CI.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import anyio
import pytest

from scripts.eval import tool_text_quiz as quiz
from traen.app import tools as app_tools
from traen.app.tools.skills import _contract_text
from traen.llm import accounting
from traen.llm.models import EffortNotSupportedError

NAMES = ["plan_items", "put_plan_items", "plan_week", "sync_status", "sync_now", "session_structure"]
HAIKU, SONNET = "anthropic:claude-haiku-5-5:none", "anthropic:claude-sonnet-5-5:low"


def _q(**overrides) -> quiz.Question:
    raw = {"id": "q01", "layer": "definitions", "about": "plan_week", "question": "What?", "kind": "value",
           "accept": ["14"], "evidence": "at most 14 days", "why": "it matters"} | overrides
    return quiz.Question.model_validate(raw)


# ── the question file ────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def questions() -> list[quiz.Question]:
    return quiz.load_questions()


def test_the_question_file_parses_with_unique_ids(questions):
    assert 18 <= len(questions) <= 27
    assert len({q.id for q in questions}) == len(questions)
    assert {q.layer for q in questions} == set(quiz.LAYERS)
    assert {q.kind for q in questions} == {"tool", "choice", "value"}


def test_each_choice_question_accepts_letters_among_its_choices(questions):
    for q in (q for q in questions if q.kind == "choice"):
        assert q.choices and set(q.accept) <= set(q.choices), q.id
        assert len(q.accept) == 1, q.id  # one defensible answer


def test_each_about_names_a_kind_of_passage(questions):
    for q in questions:
        assert q.about in ("skill", "project-instructions") or q.about.startswith("contract:") or (
            q.about.replace("_", "").isalpha() and q.about.islower()), q.id


def test_a_repeated_id_is_refused(tmp_path):
    path = tmp_path / "q.json"
    path.write_text(json.dumps([_q().model_dump(), _q().model_dump()]), encoding="utf-8")
    with pytest.raises(ValueError, match="ids used twice: q01"):
        quiz.load_questions(path)


@pytest.mark.parametrize("overrides", [
    {"kind": "choice", "choices": {"A": "x", "B": "y"}, "accept": ["C"]},
    {"kind": "choice", "choices": None, "accept": ["A"]},
    {"kind": "value", "choices": {"A": "x", "B": "y"}},
    {"kind": "tool", "accept": ["re:plan_.*"]},
    {"accept": ["re:("]},
])
def test_a_malformed_question_is_refused(overrides):
    with pytest.raises(ValueError):
        _q(**overrides)


# ── normalization and scoring ────────────────────────────────────────────────


@pytest.mark.parametrize(("raw", "normal"), [
    ("  14 days. ", "14 days"),
    ("`Submission_Blockers`", "submission_blockers"),
    ('"Still   running."', "still running"),
    ("“none”!", "none"),
    ("'yes';", "yes"),
])
def test_normalize(raw, normal):
    assert quiz.normalize(raw) == normal


@pytest.mark.parametrize(("answer", "right"), [
    ("sync_status", True),
    ("`sync_status`.", True),
    ("Call sync_status first", True),
    ("sync_now", False),
    ("sync_status, then sync_now", False),  # two tools named: not one answer
    ("not stated", False),
])
def test_a_tool_answer_is_right_when_it_names_exactly_the_accepted_tool(answer, right):
    assert quiz.is_right(_q(kind="tool", accept=["sync_status"]), answer, NAMES) is right


def test_a_tool_name_inside_another_is_not_named():
    assert quiz.tools_named("put_plan_items", NAMES) == {"put_plan_items"}
    assert quiz.tools_named("plan_week(full=true)", NAMES) == {"plan_week"}


@pytest.mark.parametrize(("answer", "right"), [
    ("B", True), ("(B)", True), ("B. Executed zone minutes only", True), ("Option B", True), ("b", True),
    ("A", False), ("A and B", False), ("not stated", False),
])
def test_a_choice_answer_is_its_first_letter(answer, right):
    q = _q(kind="choice", choices={"A": "x", "B": "y", "C": "z", "D": "w"}, accept=["B"])
    assert quiz.is_right(q, answer, NAMES) is right


@pytest.mark.parametrize(("answer", "right"), [
    ("14", True), ("14 days.", True), ("`14`", True), ("fourteen", False), ("92", False), ("140", False),
])
def test_a_value_answer_equals_an_accepted_entry(answer, right):
    assert quiz.is_right(_q(accept=["14", "14 days"]), answer, NAMES) is right


@pytest.mark.parametrize(("answer", "right"), [
    ("95", True), ("percent: 95", True), ("95.0", True), ("0.95", False), ("195", False), ("95.5", False),
])
def test_a_value_answer_matches_an_accepted_pattern(answer, right):
    assert quiz.is_right(_q(accept=[r"re:(^|[^\d.])95(\.0+)?($|[^\d.])"]), answer, NAMES) is right


# ── the stale check and the quote check ──────────────────────────────────────

_LAYER = ('{"name": "plan_week", "description": "Planned sessions.\\nfull=true: at most 14\\ndays, as '
          '\\"items\\"."}\n\nA `session write` leaves it   good.')


def test_evidence_is_found_whitespace_and_escape_normalized():
    layers = {"definitions": _LAYER, "skill": _LAYER, "contract": _LAYER}
    found = [_q(id="q01", evidence="at most 14 days"),                 # across an escaped newline
             _q(id="q02", evidence='as "items"'),                      # an escaped quote
             _q(id="q03", evidence="A session write leaves it good"),  # backticks and spaces
             _q(id="q04", kind="tool", accept=["plan_week"], evidence="Planned sessions.")]
    assert quiz.stale_questions(found, layers, NAMES) == []


def test_a_question_the_text_moved_under_is_stale():
    layers = {"definitions": _LAYER, "skill": _LAYER, "contract": _LAYER}
    stale = quiz.stale_questions([
        _q(id="q01", evidence="at most 92 days"),
        _q(id="q02", kind="tool", accept=["plan_month"], evidence="Planned sessions."),
        _q(id="q03", layer="skill", evidence="Planned sessions."),
    ], layers, NAMES)
    assert [(s.id, s.reason) for s in stale] == [
        ("q01", "its evidence is not in the definitions layer"),
        ("q02", "accepts plan_month, not published"),
    ]


@pytest.mark.parametrize(("quote", "found"), [
    ("full=true: at most 14 days", True),
    ('"Planned sessions."', True),
    ("Planned sessions. ... at most 14 days", True),  # an elision: each part is found
    ("at most 92 days", False),
    ("Planned sessions … at most 92 days", False),
    ("", False),
])
def test_quote_found(quote, found):
    assert quiz.quote_found(quote, _LAYER) is found


# ── the layers ───────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def layers() -> dict[str, str]:
    return quiz.build_layers()


def test_each_layer_holds_the_one_before_it(layers):
    assert list(layers) == list(quiz.LAYERS)
    assert layers["definitions"].startswith(quiz.FRAMING)
    assert layers["skill"].startswith(layers["definitions"])
    assert layers["contract"].startswith(layers["skill"])


def test_definitions_name_every_published_tool_and_carry_the_skill_listing(layers):
    definitions = layers["definitions"]
    tool_lines = definitions.split(quiz.HEADINGS["tools"] + "\n", 1)[1].split("\n")
    assert [json.loads(line)["name"] for line in tool_lines] == [name for name, _ in app_tools.iter_tools()]
    assert all(set(json.loads(line)) == {"name", "description", "input_schema"} for line in tool_lines)
    assert f"{quiz.HEADINGS['listing']}\n{quiz.read_skill().listing}" in definitions
    assert quiz.read_skill().listing.startswith("athlete-notes: ")
    listings = quiz.skill_listings()
    assert [listing.split(":", 1)[0] for listing in listings] == ["athlete-notes", "training-evidence"]
    assert all(listing in definitions for listing in listings)
    assert quiz.HEADINGS["skill"] not in definitions


def test_the_skill_layer_adds_the_body_and_the_project_instructions(layers):
    skill = quiz.read_skill()
    assert f"{quiz.HEADINGS['skill']}\n{skill.body}" in layers["skill"]
    assert f"{quiz.HEADINGS['project']}\n{skill.project}" in layers["skill"]
    assert not skill.body.startswith("---")
    assert quiz.HEADINGS["contract"] not in layers["skill"]


def test_the_contract_layer_carries_the_contract_from_its_first_heading(layers):
    first_heading = next(line for line in _contract_text().splitlines() if line.startswith("# "))
    assert f"{quiz.HEADINGS['contract']}\n{first_heading}" in layers["contract"]
    assert first_heading not in layers["skill"]


def test_render_layers_puts_each_part_under_its_heading():
    rendered = quiz.render_layers(listing="s: d", tools=['{"name": "t"}'], skill_body="body", project="mine",
                                  contract="# C\n")
    assert rendered["contract"] == "\n\n".join([
        quiz.FRAMING, f"{quiz.HEADINGS['listing']}\ns: d", f"{quiz.HEADINGS['tools']}\n{{\"name\": \"t\"}}",
        f"{quiz.HEADINGS['skill']}\nbody", f"{quiz.HEADINGS['project']}\nmine", f"{quiz.HEADINGS['contract']}\n# C"])


def test_the_user_prompt_holds_the_question_its_choices_and_how_to_answer():
    prompt = quiz.user_prompt(_q(kind="choice", question="Which?", choices={"B": "two", "A": "one"}, accept=["A"]))
    assert prompt.startswith("Question: Which?\n\nChoices:\nA. one\nB. two\n\n")
    assert quiz.HOW_TO_ANSWER["choice"] in prompt
    assert quiz.HOW_TO_ANSWER["tool"] in quiz.user_prompt(_q(kind="tool", accept=["plan_week"]))


# ── the arms ─────────────────────────────────────────────────────────────────


def test_an_arm_is_a_model_ref_and_an_effort_checked_by_the_registry():
    haiku, sonnet = quiz.parse_arm(HAIKU), quiz.parse_arm(SONNET)
    assert (haiku.model, haiku.effort, haiku.max_tokens, haiku.thinking) == (
        "anthropic:claude-haiku-5-5", "none", quiz.MAX_TOKENS_PLAIN, "off")
    assert (sonnet.max_tokens, sonnet.thinking) == (quiz.MAX_TOKENS_THINKING, "adaptive")
    assert quiz.parse_arm(SONNET, 2048).max_tokens == 2048
    with pytest.raises(EffortNotSupportedError):
        quiz.parse_arm("anthropic:claude-sonnet-5-5:none")  # Sonnet 5.5 refuses thinking off
    with pytest.raises(ValueError, match="MODEL_REF:EFFORT"):
        quiz.parse_arm("claude-haiku-5-5")
    with pytest.raises(ValueError, match="not a Claude model"):  # the quiz measures what Claude reads
        quiz.parse_arm("openai:gpt-5.6-sol:low")


def test_the_arms_are_ranked_cheapest_first():
    arms = [quiz.parse_arm(SONNET), quiz.parse_arm("anthropic:claude-haiku-5-5:high"), quiz.parse_arm(HAIKU)]
    assert [a.label for a in quiz.by_cost(arms)] == [HAIKU, "anthropic:claude-haiku-5-5:high", SONNET]


# ── ask, through an injected client ──────────────────────────────────────────


class _Client:
    def __init__(self, replies):
        self._replies = list(replies)
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        reply = self._replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


def _reply(parsed, stop_reason="end_turn", usage=None):
    return SimpleNamespace(parsed_output=parsed, model="claude-haiku-5-5", stop_reason=stop_reason, usage=usage)


_LAYERS = {"definitions": "D text", "skill": "S text", "contract": "C text"}


def test_ask_sends_each_layer_as_the_system_prompt_grouped_by_layer(monkeypatch):
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    qs = [_q(id="q01", layer="contract"), _q(id="q02", layer="definitions"), _q(id="q03", layer="definitions")]
    client = _Client([_reply(quiz.QuizAnswer(answer=str(i), quote="q")) for i in range(6)])
    replies = anyio.run(lambda: quiz.ask(qs, _LAYERS, arm=quiz.parse_arm(HAIKU), repeat=2, concurrency=3,
                                         client=client))
    systems = [call["system"][0]["text"] for call in client.calls]
    assert systems == ["D text"] * 4 + ["C text"] * 2  # the definitions group first, then the contract's
    assert all(call["model"] == "claude-haiku-5-5" and call["max_tokens"] == 1024 for call in client.calls)
    assert client.calls[0]["output_format"] is quiz.QuizAnswer
    assert client.calls[0]["thinking"] == {"type": "disabled"}
    assert "Question: What?" in client.calls[0]["messages"][0]["content"]
    assert {qid: len(r) for qid, r in replies.items()} == {"q01": 2, "q02": 2, "q03": 2}
    assert all(r.answer is not None and r.quote == "q" for rs in replies.values() for r in rs)


def test_a_refused_cut_off_or_raising_call_is_a_failed_run(monkeypatch):
    monkeypatch.setattr(accounting, "record_cost_events", lambda **_: None)
    client = _Client([_reply(None, "refusal"), _reply(None, "max_tokens"), RuntimeError("no network"),
                      _reply(quiz.QuizAnswer(answer="14", quote="at most 14 days"))])
    replies = anyio.run(lambda: quiz.ask([_q()], _LAYERS, arm=quiz.parse_arm(HAIKU), repeat=4, client=client))
    assert [r.error for r in replies["q01"]] == [
        "refused", "cut off at 1024 tokens", "RuntimeError: no network", None]
    assert replies["q01"][3].answer == "14"


def test_the_usage_is_collected_and_no_ledger_row_is_written(monkeypatch):
    def _no_ledger(**_):
        raise AssertionError("the quiz writes no ledger row")

    monkeypatch.setattr(accounting, "record_cost_events", _no_ledger)
    usage = SimpleNamespace(input_tokens=40, output_tokens=12, cache_read_input_tokens=9000,
                            cache_creation_input_tokens=0)
    client = _Client([_reply(quiz.QuizAnswer(answer="14", quote=""), usage=usage)] * 2)
    with quiz.collect_usage() as events:
        anyio.run(lambda: quiz.ask([_q()], _LAYERS, arm=quiz.parse_arm(HAIKU), repeat=2, client=client))
    total = quiz.usage_of(events)
    assert (total.calls, total.cache_read_tokens, total.output_tokens, total.unpriced) == (2, 18000, 24, 0)
    assert total.cost_usd > 0 and total.pricing_revisions


# ── the verdicts and the reports ─────────────────────────────────────────────


def _answers(*answers):
    return [quiz.Reply(answer=a, quote="at most 14 days") if a is not None else quiz.Reply(error="refused")
            for a in answers]


@pytest.fixture
def report() -> quiz.Report:
    """Two arms; q01 missed by both (misleads), q02 by the cheap arm only (needs detail), q03 by the dear arm only
    (uneven), q04 by neither; q01 and q02 share a passage."""
    arms = quiz.by_cost([quiz.parse_arm(SONNET), quiz.parse_arm(HAIKU)])
    qs = [_q(id="q01", about="plan_week"), _q(id="q02", about="plan_week"), _q(id="q03", about="sync_status"),
          _q(id="q04", about="session_structure")]
    replies = {
        HAIKU: {"q01": _answers("92", "92", "14"), "q02": _answers("7", "14", None), "q03": _answers("14", "14", "14"),
                "q04": _answers("14", "14", "14")},
        SONNET: {"q01": _answers("92", "92", "92"), "q02": _answers("14", "14", "14"),
                 "q03": _answers("14", "28", "14"), "q04": _answers("14", "14", "14")},
    }
    layers = {"definitions": _LAYER, "skill": _LAYER, "contract": _LAYER}
    return quiz.build_report(qs, replies, arms=arms, layers=layers, tool_names=NAMES, repeat=3,
                             questions_file="q.json", stale=[quiz.Stale(id="q09", reason="moved")])


def test_each_question_reports_k_of_n_per_arm_and_its_verdict(report):
    q01, q02, q03, q04 = report.results
    assert [(r.arms[HAIKU].right, r.arms[HAIKU].runs) for r in report.results] == [(1, 3), (1, 3), (3, 3), (3, 3)]
    assert (q02.arms[HAIKU].wrong, q02.arms[HAIKU].failed) == (1, 1)  # a failed run is neither right nor wrong
    assert [r.verdict for r in report.results] == ["misleads", "needs detail", "uneven", None]
    assert [(w.answer, w.runs, w.quote_found) for w in q01.arms[SONNET].wrong_answers] == [("92", 3, True)]
    assert q01.arms[HAIKU].mixed and not q01.arms[SONNET].mixed
    assert [s.label for s in report.arms] == [HAIKU, SONNET]  # cheapest first
    assert (report.arms[0].right, report.arms[0].wrong, report.arms[0].failed) == (8, 3, 1)


def test_the_passages_rank_misleading_first_then_needs_detail(report):
    assert [(p.about, p.verdict) for p in report.passages] == [("plan_week", "misleads"), ("sync_status", "uneven")]
    plan_week = report.passages[0]
    assert plan_week.questions == {"q01": "misleads", "q02": "needs detail"}
    assert plan_week.wrong == {HAIKU: 3, SONNET: 3} and plan_week.ambiguous


def test_one_arm_alone_calls_a_miss_misleading():
    arm = quiz.parse_arm(HAIKU)
    results = {HAIKU: quiz.ArmResult(runs=3, right=2, wrong=1, failed=0, mixed=True, wrong_answers=[], replies=[])}
    assert quiz.verdict(results, [arm]) == "misleads"


def test_the_markdown_report_renders(report):
    text = quiz.markdown_report(report)
    assert text.startswith("## Tool-text quiz\n")
    assert quiz.THINKING_OFF_NOTE in text
    assert "### Where the text misleads" in text and "| 1 | plan_week | misleads |" in text
    assert "| q02 | plan_week | value | 14 | 1/3 | 3/3 | needs detail |" in text
    assert "**q01** (plan_week), `claude-sonnet-5-5:low`: '92' x3" in text
    assert "**Stale, not asked:** q09 (moved)" in text
    plain = quiz.text_report(report)
    assert "q02 plan_week" in plain and "claude-haiku-5-5:none 1/3" in plain and "failed x1: refused" in plain


# ── the run ──────────────────────────────────────────────────────────────────


def _question_file(tmp_path, *qs) -> str:
    path = tmp_path / "questions.json"
    path.write_text(json.dumps([q.model_dump(exclude_none=True) for q in qs]), encoding="utf-8")
    return str(path)


@pytest.fixture
def made_up(monkeypatch, tmp_path):
    """The run over made-up layers and questions, with ``ask`` stubbed: no model, no real text."""
    monkeypatch.setattr(quiz, "build_layers", lambda: {"definitions": _LAYER, "skill": _LAYER, "contract": _LAYER})
    monkeypatch.delenv(quiz.ANTHROPIC_BASE_URL, raising=False)
    monkeypatch.setenv(quiz.ANTHROPIC_KEY, "test-key")
    return _question_file(tmp_path, _q(id="q01"), _q(id="q02", evidence="no longer in the text"))


def _stub_ask(monkeypatch, answer):
    async def _ask(questions, layers, *, arm, repeat, concurrency):
        return {q.id: [quiz.Reply(**answer)] * repeat for q in questions}

    monkeypatch.setattr(quiz, "ask", _ask)


def test_the_dry_run_prints_the_layers_and_the_stale_without_a_call(made_up, monkeypatch, capsys):
    monkeypatch.setenv(quiz.ANTHROPIC_BASE_URL, "http://harness.invalid")  # a dry run needs neither
    monkeypatch.delenv(quiz.ANTHROPIC_KEY)
    monkeypatch.setattr(quiz, "ask", None)  # nothing may be asked
    assert quiz.main(["--dry-run", "--questions", made_up]) == 0
    printed = capsys.readouterr().out
    assert "2 questions" in printed and "1 stale" in printed
    assert f"layer definitions: {len(_LAYER):,} chars" in printed
    assert "STALE q02: its evidence is not in the definitions layer" in printed


def test_a_run_writes_the_reports_and_exits_0_whatever_the_score(made_up, monkeypatch, tmp_path, capsys):
    _stub_ask(monkeypatch, {"answer": "92", "quote": "at most 92 days"})
    out, md = tmp_path / "run.json", tmp_path / "summary.md"
    assert quiz.main(["--questions", made_up, "--json", str(out), "--markdown", str(md), "--repeat", "2"]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["asked"] == ["q01"] and [s["id"] for s in data["stale"]] == ["q02"]
    assert [r["arms"][HAIKU]["right"] for r in data["results"]] == [0]
    assert data["passages"][0]["verdict"] == "misleads"
    assert md.read_text(encoding="utf-8").startswith("## Tool-text quiz")
    assert "where the text misleads:" in capsys.readouterr().out


def test_a_run_where_every_call_failed_exits_2(made_up, monkeypatch):
    _stub_ask(monkeypatch, {"error": "refused"})
    assert quiz.main(["--questions", made_up, "--arm", HAIKU]) == 2


@pytest.mark.parametrize(("env", "message"), [
    ({quiz.ANTHROPIC_BASE_URL: "http://harness.invalid"}, "ANTHROPIC_BASE_URL is set"),
    ({quiz.ANTHROPIC_KEY: None}, "ANTHROPIC_API_KEY is not set"),
])
def test_the_run_refuses_without_a_key_or_on_the_harness_base_url(made_up, monkeypatch, capsys, env, message):
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.setattr(quiz, "ask", None)  # nothing may be asked
    assert quiz.main(["--questions", made_up]) == 2
    assert message in capsys.readouterr().err


def test_from_secret_reads_a_missing_key_into_the_environment(monkeypatch):
    monkeypatch.delenv(quiz.ANTHROPIC_BASE_URL, raising=False)
    monkeypatch.setenv(quiz.ANTHROPIC_KEY, "restored after the test")  # recorded, so the read key is undone
    monkeypatch.delenv(quiz.ANTHROPIC_KEY)
    asked: list[str] = []

    def _secret():
        asked.append(quiz.ANTHROPIC_KEY)
        return "from-the-manager"

    assert quiz.preflight(from_secret=False, secret_value=_secret) is not None and asked == []
    assert quiz.preflight(from_secret=True, secret_value=_secret) is None
    assert asked == [quiz.ANTHROPIC_KEY]
    assert os.environ[quiz.ANTHROPIC_KEY] == "from-the-manager"


def test_only_asks_the_named_questions_and_refuses_an_unknown_one(made_up, monkeypatch, capsys):
    _stub_ask(monkeypatch, {"answer": "14", "quote": "at most 14 days"})
    assert quiz.main(["--questions", made_up, "--only", "q09"]) == 2
    assert quiz.main(["--questions", made_up, "--only", "q01", "--arm", HAIKU]) == 0
    assert "1 questions asked" in capsys.readouterr().out
