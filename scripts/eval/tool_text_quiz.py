"""Tool-text quiz: ask fresh, cheap models factual questions about the text traen gives the athlete's Claude, and
report the passages that mislead them.

Opt-in and billable (cents a run); CI never runs it, and it gates nothing: the exit code is 0 whatever the score
(its parts are unit-tested without a model: ``tests/traen/eval/test_tool_text_quiz.py``). It measures clarity.
Run it after a change to a published tool's definition, the ``athlete-notes`` skill or the Structured Authoring
Contract, and again after each rewrite of a passage it flagged.

    uv run python scripts/eval/tool_text_quiz.py --dry-run          # each layer's size, the questions, the stale
    uv run python scripts/eval/tool_text_quiz.py                    # the two default arms, every question 3 times
    uv run python scripts/eval/tool_text_quiz.py --from-secret --json <file> --markdown "$GITHUB_STEP_SUMMARY"
    uv run python scripts/eval/tool_text_quiz.py --only q03,q07 --repeat 5 --arm anthropic:claude-haiku-5-5:none
    uv run python scripts/eval/tool_text_quiz.py --questions <a held-out file outside the repo>

**The text, in three layers** (:func:`build_layers`), each what Claude holds at that moment, rendered as one
system prompt: a two-line framing (answer from this text alone, "not stated" when it does not say), then each
part under a plain heading. ``definitions`` is what every conversation carries from its start: the skill's
listing (``name: description`` from ``SKILL.md``'s frontmatter) and every published tool as one JSON object
(``name``, ``description``, ``input_schema``: ``toolspec.description_for`` and ``schema_for``, the text the
budget in ``traen/app/mcp/budget.py`` measures). ``skill`` adds the skill's body and the Project instructions it
hands the athlete (``assets/project-instructions.md``). ``contract`` adds the Structured Authoring Contract as
``read_authoring_contract`` reads it (its own reader, ``traen.app.tools.skills``), as plain text.

**The questions** (:class:`Question`; ``tests/traen/tool_text_quiz/questions.json``, or ``--questions FILE`` for
a held-out set kept outside the repo): each names its layer, the passage it is ``about`` (a published tool, the
``skill``, the ``project-instructions`` or ``contract:<heading>``), its ``kind`` (``tool``, ``choice`` or
``value``), the answers it accepts (``accept``), the ``evidence`` (a verbatim phrase of its layer the answer
rests on) and ``why`` (what Claude would get wrong if it misread the passage). A question is **stale**, reported and not
asked, when its evidence is no longer in its layer's text (compared whitespace-normalized, :func:`flat`) or it
accepts a tool that is no longer published: the text changed, so the question needs updating. That runtime check
is the only guard; no test fails when the text changes, so the quiz never blocks a change to it.

**The arms** (``--arm MODEL_REF:EFFORT``, repeatable; default ``anthropic:claude-haiku-5-5:none`` and
``anthropic:claude-sonnet-5-5:low``, as Sonnet 5.5 refuses thinking off): each arm answers every question
``--repeat`` times into :class:`QuizAnswer` (``answer``, and the ``quote`` of the text it rests on). Every pair
goes through ``traen.llm.models.resolve_structured`` first, which refuses one a model does not take.
``--max-tokens`` sets the ceiling of every arm; without it an arm with thinking off gets 1024 and a thinking arm
4096, as its thinking is paid from the same ceiling. The calls go through ``traen.llm.accounting.tracked_message``
grouped by arm and layer: the layer is the system prompt, the stable prefix the driver caches, so each group's
first call runs alone to write the cache and the rest read it.

**Scoring** (:func:`is_right`; :func:`normalize` strips space, case, backticks, quotes and trailing
punctuation): ``tool`` is right when the answer names exactly one published tool and it is accepted; ``choice``
when its first standalone letter A to D is accepted; ``value`` when it equals an accepted entry, or matches an
entry written ``re:<pattern>`` (searched in the normalized answer). A run that raised, was refused or was cut off
is ``failed``: neither right nor wrong. Each run also records ``quote_found``: its quote is in the layer's text.

**The report** (stdout; ``--markdown`` for a GitHub job summary; ``--json`` with every run): the arms, cheapest
first (the pricing cards, :func:`by_cost`); each layer's size; the questions asked and stale; each arm's right
runs; per question its pass count k/N per arm, and each distinct wrong answer with its quote and whether the quote
was found; **where the text misleads**: the ``about`` passages ranked by their questions' verdicts
(:func:`verdict`): ``misleads`` (missed by every arm) first, then ``needs detail`` (missed by a cheaper arm, not by
the dearest: the passage needs more detail for a small model), then ``uneven`` (missed by the dearest arm, not by
every arm), each by wrong runs; a passage whose runs disagree within an arm is flagged ``ambiguous``. Then each
arm's usage, with its cache fields, and its cost on the ``traen.llm.pricing`` cards. No ledger row is written
(:func:`collect_usage`). Thinking off is a harder bar than the athlete's Claude has; the header says so.

**The run's preconditions**: an Anthropic arm needs ``ANTHROPIC_API_KEY`` and refuses to run while
``ANTHROPIC_BASE_URL`` is set (a Claude Code cloud session sets it for its own harness; the quiz never rides it).
``--from-secret`` reads a missing key from Scaleway Secret Manager (``/traen/<NAME>``, over its REST API with the
operator's credentials, as ``scripts/prod/traen_prod.py`` reads its URLs) into the environment, never printed.
The exit code is 2 when a precondition fails or every call failed, and 0 otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from traen.app import tools as app_tools  # noqa: E402
from traen.app.mcp.toolspec import description_for, schema_for  # noqa: E402
from traen.app.tools.skills import _contract_text  # noqa: E402
from traen.db.errors import safe_text  # noqa: E402
from traen.llm import accounting  # noqa: E402
from traen.llm.models import Effort, Provider, resolve_structured  # noqa: E402
from traen.llm.pricing import price_request  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
QUESTIONS = _REPO / "tests" / "traen" / "tool_text_quiz" / "questions.json"
SKILL_DIR = _REPO / "plugins" / "traen" / "skills" / "athlete-notes"
PROJECT_INSTRUCTIONS = SKILL_DIR / "assets" / "project-instructions.md"

LAYERS = ("definitions", "skill", "contract")
Layer = Literal["definitions", "skill", "contract"]
Kind = Literal["tool", "choice", "value"]
Verdict = Literal["misleads", "needs detail", "uneven"]
#: The order a passage is ranked in: a question every arm missed first.
VERDICTS: tuple[Verdict, ...] = ("misleads", "needs detail", "uneven")

DEFAULT_ARMS = ("anthropic:claude-haiku-5-5:none", "anthropic:claude-sonnet-5-5:low")
#: The output ceiling of an arm with thinking off, and of a thinking arm (its thinking is paid from it).
MAX_TOKENS_PLAIN = 1024
MAX_TOKENS_THINKING = 4096
CONSUMER = "eval:tool-text-quiz"
SUBJECT = "quiz@local"
ANTHROPIC_KEY = "ANTHROPIC_API_KEY"
ANTHROPIC_BASE_URL = "ANTHROPIC_BASE_URL"

FRAMING = (
    "You are Claude. What follows is the text traen gives you through its plugin.\n"
    'Answer from this text alone; when the text does not say, answer "not stated".'
)
HEADINGS = {
    "listing": "=== Skills you can load (name: description) ===",
    "tools": "=== Tools (one JSON object per tool: name, description, input_schema) ===",
    "skill": "=== The athlete-notes skill, loaded ===",
    "project": "=== The athlete's Project instructions ===",
    "contract": "=== What read_authoring_contract returned ===",
}
HOW_TO_ANSWER = {
    "tool": "Answer with the exact name of the one tool, and nothing else.",
    "choice": "Answer with the letter of the one right choice, and nothing else.",
    "value": "Answer with a short value: a number, a word or a short phrase.",
}
THINKING_OFF_NOTE = ("Thinking off is a harder bar than the athlete's Claude has: a miss there may be the arm's, "
                     "not the text's.")


# ── the questions ────────────────────────────────────────────────────────────


class Question(BaseModel):
    """One factual question about the text, with the answers it accepts (the module docstring)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^q[0-9]{2,}$")
    layer: Layer
    about: str = Field(min_length=1)
    question: str = Field(min_length=1)
    kind: Kind
    choices: dict[Literal["A", "B", "C", "D"], str] | None = None
    accept: list[str] = Field(min_length=1)
    evidence: str = Field(min_length=1)
    why: str = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> Question:
        if self.kind == "choice":
            if not self.choices or len(self.choices) < 2:
                raise ValueError(f"{self.id}: a choice question has at least two choices")
            if not set(self.accept) <= set(self.choices):
                raise ValueError(f"{self.id}: accepts {self.accept}, not all among its choices")
        elif self.choices is not None:
            raise ValueError(f"{self.id}: only a choice question has choices")
        if self.kind == "tool" and any(entry.startswith("re:") for entry in self.accept):
            raise ValueError(f"{self.id}: a tool question accepts tool names, not patterns")
        for entry in self.accept:
            if entry.startswith("re:"):
                try:
                    re.compile(entry[3:])
                except re.error as exc:
                    raise ValueError(f"{self.id}: {entry!r} is not a pattern ({exc})") from None
        return self


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    """The questions of ``path`` (a JSON list), each validated; refuses a repeated id."""
    questions = [Question.model_validate(raw) for raw in json.loads(path.read_text(encoding="utf-8"))]
    repeated = sorted(qid for qid, n in Counter(q.id for q in questions).items() if n > 1)
    if repeated:
        raise ValueError(f"{path}: ids used twice: {', '.join(repeated)}")
    return questions


class QuizAnswer(BaseModel):
    """Your answer to the question, and the words of the text it rests on."""

    # What the model answers into. Its docstring and field descriptions are sent as the schema, so they say
    # nothing that could hint at an answer.
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(description="Your answer, in the form the question asks for.")
    quote: str = Field(description="The words of the text your answer rests on, copied exactly; empty if none.")


def user_prompt(question: Question) -> str:
    """The question, its choices if any, and how to answer for its kind."""
    lines = [f"Question: {question.question}"]
    if question.choices:
        lines += ["", "Choices:", *(f"{letter}. {text}" for letter, text in sorted(question.choices.items()))]
    lines += ["", HOW_TO_ANSWER[question.kind],
              "In quote, copy the words of the text your answer rests on, exactly; leave it empty if none."]
    return "\n".join(lines)


# ── the text ─────────────────────────────────────────────────────────────────


class SkillText(BaseModel):
    """The skill as the athlete's Claude meets it: its listing, its body and the Project instructions."""

    listing: str
    body: str
    project: str


def read_skill(folder: Path = SKILL_DIR, project: Path = PROJECT_INSTRUCTIONS) -> SkillText:
    """``SKILL.md`` split as the harness's ``plugin-skill`` check splits it: the frontmatter between the first two
    ``---`` lines (its ``name`` and ``description`` the listing), the body after it."""
    lines = (folder / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    close = next((i for i, line in enumerate(lines[1:], 1) if line == "---"), None) if lines[0] == "---" else None
    if close is None:
        raise ValueError(f"{folder}/SKILL.md opens with no frontmatter")
    front = yaml.safe_load("\n".join(lines[1:close]))
    return SkillText(listing=f"{front['name']}: {front['description']}",
                     body="\n".join(lines[close + 1:]).strip(),
                     project=project.read_text(encoding="utf-8").strip())


def published_tool_names() -> list[str]:
    return [name for name, _ in app_tools.iter_tools()]


def tool_lines() -> list[str]:
    """Every published tool as Claude receives it: one JSON object, as ``/mcp`` publishes its definition."""
    return [json.dumps({"name": name, "description": description_for(fn), "input_schema": schema_for(fn)},
                       ensure_ascii=False)
            for name, fn in app_tools.iter_tools()]


def render_layers(*, listing: str, tools: list[str], skill_body: str, project: str, contract: str) -> dict[str, str]:
    """The three layers' system prompts: the framing, then each part under its heading; each layer holds the one
    before it."""
    parts = [FRAMING, f"{HEADINGS['listing']}\n{listing}", HEADINGS["tools"] + "\n" + "\n".join(tools)]
    definitions = "\n\n".join(parts)
    skill = "\n\n".join([definitions, f"{HEADINGS['skill']}\n{skill_body}", f"{HEADINGS['project']}\n{project}"])
    contract_layer = "\n\n".join([skill, f"{HEADINGS['contract']}\n{contract.strip()}"])
    return {"definitions": definitions, "skill": skill, "contract": contract_layer}


def build_layers() -> dict[str, str]:
    """The three layers from the text as it stands in this checkout."""
    skill = read_skill()
    return render_layers(listing=skill.listing, tools=tool_lines(), skill_body=skill.body, project=skill.project,
                         contract=_contract_text())


# ── matching and scoring ─────────────────────────────────────────────────────

_QUOTE_MARKS = "\"'`“”‘’«»"
_CURLY = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})


def flat(text: str) -> str:
    """``text`` as passages are compared: a JSON-escaped newline or quote read as written, no backticks, curly
    quotes straight, every run of whitespace one space, case folded."""
    text = text.replace("\\n", " ").replace('\\"', '"').replace("`", "").translate(_CURLY)
    return re.sub(r"\s+", " ", text).strip().casefold()


def found_in(phrase: str, text: str) -> bool:
    """Whether ``phrase`` is in ``text``, both :func:`flat`; an empty phrase is never found."""
    needle = flat(phrase)
    return bool(needle) and needle in flat(text)


def quote_found(quote: str, text: str) -> bool:
    """Whether the model's quote is in the layer's text: whole, or else each part around an elision (``...``),
    its surrounding quote marks dropped."""
    whole = quote.strip().strip(_QUOTE_MARKS).strip()
    if not whole:
        return False
    if found_in(whole, text):
        return True
    parts = [p.strip().strip(_QUOTE_MARKS).strip() for p in re.split(r"\.\.\.|…", whole)]
    parts = [p for p in parts if p]
    return len(parts) > 1 and all(found_in(p, text) for p in parts)


def normalize(answer: str) -> str:
    """An answer as it is compared: whitespace collapsed, case folded, backticks dropped, surrounding quotes and
    trailing punctuation stripped."""
    text = re.sub(r"\s+", " ", answer.replace("`", "")).strip().casefold()
    while True:
        stripped = text.strip(_QUOTE_MARKS).rstrip(".,;:!?").strip()
        if stripped == text:
            return text
        text = stripped


def tools_named(answer: str, names: Iterable[str]) -> set[str]:
    """The published tools ``answer`` names (whole names: ``plan_items`` is not in ``put_plan_items``)."""
    text = answer.casefold()
    return {name for name in names if re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text)}


def choice_letter(answer: str) -> str | None:
    """The answer's first standalone letter A to D (``B``, ``(B)``, ``Option B``), or its one letter in lower
    case."""
    match = re.search(r"(?<![A-Za-z])([A-D])(?![A-Za-z])", answer.strip())
    if match:
        return match.group(1)
    text = normalize(answer).strip("()")
    return text.upper() if text in ("a", "b", "c", "d") else None


def _value_matches(answer: str, accept: Iterable[str]) -> bool:
    text = normalize(answer)
    for entry in accept:
        if entry.startswith("re:"):
            if re.search(entry[3:], text, re.IGNORECASE):
                return True
        elif normalize(entry) == text:
            return True
    return False


def is_right(question: Question, answer: str, tool_names: Iterable[str]) -> bool:
    """Whether ``answer`` is one ``question`` accepts (the module docstring's scoring)."""
    if question.kind == "tool":
        named = tools_named(answer, tool_names)
        return len(named) == 1 and named <= set(question.accept)
    if question.kind == "choice":
        return choice_letter(answer) in question.accept
    return _value_matches(answer, question.accept)


def answer_key(question: Question, answer: str, tool_names: Iterable[str]) -> str:
    """What an answer says, for telling answers apart: the tools named, the letter, or the normalized value."""
    if question.kind == "tool":
        named = tools_named(answer, tool_names)
        return ", ".join(sorted(named)) if named else normalize(answer)
    if question.kind == "choice":
        return choice_letter(answer) or normalize(answer)
    return normalize(answer)


class Stale(BaseModel):
    id: str
    reason: str


def stale_questions(questions: list[Question], layers: dict[str, str], tool_names: Iterable[str]) -> list[Stale]:
    """The questions the text has moved under: evidence no longer in their layer, or an accepted tool no longer
    published. They are reported, never asked."""
    names = set(tool_names)
    out: list[Stale] = []
    for q in questions:
        if not found_in(q.evidence, layers[q.layer]):
            out.append(Stale(id=q.id, reason=f"its evidence is not in the {q.layer} layer"))
        elif q.kind == "tool" and not set(q.accept) <= names:
            out.append(Stale(id=q.id, reason=f"accepts {', '.join(sorted(set(q.accept) - names))}, not published"))
    return out


# ── the arms ─────────────────────────────────────────────────────────────────


class Arm(BaseModel):
    """One model at one effort, under one output ceiling."""

    model_config = ConfigDict(frozen=True)

    model: str
    effort: str
    max_tokens: int

    @property
    def label(self) -> str:
        return f"{self.model}:{self.effort}"

    @property
    def short(self) -> str:
        return f"{self.model.split(':', 1)[-1]}:{self.effort}"

    @property
    def thinking(self) -> str:
        return "off" if self.effort == Effort.NONE else "adaptive"


def parse_arm(text: str, max_tokens: int | None = None) -> Arm:
    """``MODEL_REF:EFFORT`` (the ref is provider-qualified, ``anthropic:claude-haiku-5-5:none``) as an arm, checked
    by ``resolve_structured``, which raises ``ValueError`` on a pair the model does not take."""
    model, sep, effort = text.rpartition(":")
    if not sep or ":" not in model:
        raise ValueError(f"arm {text!r} is not MODEL_REF:EFFORT (e.g. anthropic:claude-haiku-5-5:none)")
    if max_tokens is None:
        max_tokens = MAX_TOKENS_PLAIN if effort == Effort.NONE else MAX_TOKENS_THINKING
    resolve_structured(model, effort, max_tokens)
    return Arm(model=model, effort=effort, max_tokens=max_tokens)


_EFFORT_RANK = {effort.value: rank for rank, effort in enumerate(Effort)}
#: A nominal request (a million tokens in, a million out) to rank arms by price.
_NOMINAL = 1_000_000


def by_cost(arms: Iterable[Arm]) -> list[Arm]:
    """The arms cheapest first: by the price of a nominal request on their pricing card (none last), then by
    effort, then as given. The last is the dearest."""
    def key(item: tuple[int, Arm]) -> tuple[float, int, int]:
        index, arm = item
        priced = price_request(arm.model, input_tokens=_NOMINAL, output_tokens=_NOMINAL)
        return (priced.cost_usd if priced else math.inf, _EFFORT_RANK.get(arm.effort, 0), index)

    return [arm for _, arm in sorted(enumerate(arms), key=key)]


# ── the calls ────────────────────────────────────────────────────────────────


class Reply(BaseModel):
    """One run's answer; ``error`` says why a failed run has none."""

    answer: str | None = None
    quote: str = ""
    error: str | None = None


@contextlib.contextmanager
def collect_usage() -> Iterator[list]:
    """Every call's cost events, collected here instead of written to the ledger (the quiz has no athlete)."""
    events: list = []

    def _collect(*, subject: str, events: list) -> None:  # the ledger writer's signature
        collected.extend(events)

    collected = events
    real = accounting.record_cost_events
    accounting.record_cost_events = _collect
    try:
        yield events
    finally:
        accounting.record_cost_events = real


async def _ask_one(question: Question, system: str, arm: Arm, *, client, subject: str) -> Reply:
    try:
        result = await accounting.tracked_message(
            consumer=CONSUMER, subject=subject, model_ref=arm.model, effort=arm.effort, system=system,
            prompt=user_prompt(question), output_format=QuizAnswer, max_tokens=arm.max_tokens, client=client)
    except Exception as exc:  # noqa: BLE001 — a failed run is reported, never a crash
        return Reply(error=f"{type(exc).__name__}: {safe_text(exc)}")
    if result.refusal:
        return Reply(error="refused")
    parsed = result.parsed
    if parsed is None:
        return Reply(error=f"cut off at {arm.max_tokens} tokens" if result.truncated
                     else f"no answer (stop {result.stop_reason})")
    answer, quote = getattr(parsed, "answer", None), getattr(parsed, "quote", None)
    if not isinstance(answer, str):
        return Reply(error="no answer field")
    return Reply(answer=answer, quote=quote if isinstance(quote, str) else "")


async def ask(questions: list[Question], layers: dict[str, str], *, arm: Arm, repeat: int = 1,
              concurrency: int = 1, client=None, subject: str = SUBJECT) -> dict[str, list[Reply]]:
    """``arm``'s replies to every question, ``repeat`` times, grouped by layer: the layer is the cached system
    prompt, so each group's first call runs alone to write the cache, and the rest share it."""
    gate = asyncio.Semaphore(max(1, concurrency))
    replies: dict[str, list[Reply]] = {q.id: [] for q in questions}

    async def _gated(question: Question) -> Reply:
        async with gate:
            return await _ask_one(question, layers[question.layer], arm, client=client, subject=subject)

    for layer in LAYERS:
        runs = [q for q in questions if q.layer == layer for _ in range(repeat)]
        if not runs:
            continue
        replies[runs[0].id].append(await _ask_one(runs[0], layers[layer], arm, client=client, subject=subject))
        jobs = [(q.id, asyncio.ensure_future(_gated(q))) for q in runs[1:]]
        for qid, job in jobs:
            replies[qid].append(await job)
    return replies


# ── the report ───────────────────────────────────────────────────────────────


class Run(Reply):
    """One reply, scored."""

    right: bool = False
    quote_found: bool = False


class WrongAnswer(BaseModel):
    """One distinct wrong answer of one arm to one question: how often, and one quote given for it."""

    answer: str
    runs: int
    quote: str
    quote_found: bool


class ArmResult(BaseModel):
    """One arm on one question: k right of N runs."""

    runs: int
    right: int
    wrong: int
    failed: int
    #: The answered runs did not all say the same.
    mixed: bool
    wrong_answers: list[WrongAnswer]
    replies: list[Run]


class QuestionResult(BaseModel):
    id: str
    layer: str
    about: str
    kind: str
    question: str
    accept: list[str]
    why: str
    arms: dict[str, ArmResult]
    verdict: Verdict | None


class Passage(BaseModel):
    """One ``about`` passage: its questions some arm missed, their verdicts, and the wrong runs per arm."""

    about: str
    verdict: Verdict
    questions: dict[str, Verdict]
    wrong: dict[str, int]
    runs: dict[str, int]
    ambiguous: bool


class Usage(BaseModel):
    """The calls' token counts (cache fields included) and their cost, from the collected cost events."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    #: Calls no pricing card covers: their cost is not in ``cost_usd``.
    unpriced: int = 0
    pricing_revisions: list[str] = Field(default_factory=list)


class ArmSummary(BaseModel):
    arm: Arm
    label: str
    runs: int
    right: int
    wrong: int
    failed: int
    usage: Usage


class Report(BaseModel):
    questions_file: str
    repeat: int
    layers: dict[str, int]
    asked: list[str]
    stale: list[Stale]
    arms: list[ArmSummary]
    results: list[QuestionResult]
    passages: list[Passage]
    thinking_off: bool


def usage_of(events) -> Usage:
    usage = Usage()
    revisions: set[str] = set()
    for event in events:
        usage.calls += 1
        usage.input_tokens += event.input_tokens or 0
        usage.output_tokens += event.output_tokens or 0
        usage.thinking_tokens += getattr(event, "reasoning_tokens", None) or 0
        usage.cache_read_tokens += event.cache_read_tokens or 0
        usage.cache_write_tokens += event.cache_write_tokens or 0
        if event.cost_usd is None:
            usage.unpriced += 1
        else:
            usage.cost_usd += event.cost_usd
        if getattr(event, "pricing_revision", None):
            revisions.add(event.pricing_revision)
    usage.pricing_revisions = sorted(revisions)
    return usage


def _arm_result(question: Question, replies: list[Reply], layer_text: str, tool_names: list[str]) -> ArmResult:
    runs = [Run(**reply.model_dump(),
                right=reply.answer is not None and is_right(question, reply.answer, tool_names),
                quote_found=reply.answer is not None and quote_found(reply.quote, layer_text))
            for reply in replies]
    answered = [run for run in runs if run.answer is not None]
    wrong = [run for run in answered if not run.right]
    groups: dict[str, list[Run]] = {}
    for run in wrong:
        groups.setdefault(answer_key(question, run.answer, tool_names), []).append(run)
    wrong_answers = [
        WrongAnswer(answer=group[0].answer.strip(), runs=len(group),
                    quote=next((r.quote for r in group if r.quote_found), group[0].quote),
                    quote_found=any(r.quote_found for r in group))
        for group in sorted(groups.values(), key=lambda g: -len(g))
    ]
    keys = {answer_key(question, run.answer, tool_names) for run in answered}
    return ArmResult(runs=len(runs), right=sum(run.right for run in runs), wrong=len(wrong),
                     failed=len(runs) - len(answered), mixed=len(keys) > 1, wrong_answers=wrong_answers,
                     replies=runs)


def verdict(results: dict[str, ArmResult], arms: list[Arm]) -> Verdict | None:
    """``misleads`` when every arm that answered missed the question (a wrong run), ``needs detail`` when a
    cheaper arm missed it and the dearest arm that answered did not, ``uneven`` when the dearest missed it and
    another did not; None when no arm missed it. ``arms`` are cheapest first (:func:`by_cost`)."""
    answered = [arm.label for arm in arms if results[arm.label].runs > results[arm.label].failed]
    missed = [label for label in answered if results[label].wrong]
    if not missed:
        return None
    if len(missed) == len(answered):
        return "misleads"
    return "uneven" if answered[-1] in missed else "needs detail"


def _passages(results: list[QuestionResult], arms: list[Arm]) -> list[Passage]:
    by_about: dict[str, list[QuestionResult]] = {}
    for result in results:
        by_about.setdefault(result.about, []).append(result)
    passages = []
    for about, group in by_about.items():
        missed = {r.id: r.verdict for r in group if r.verdict is not None}
        if not missed:
            continue
        passages.append(Passage(
            about=about, verdict=min(missed.values(), key=VERDICTS.index), questions=missed,
            wrong={arm.label: sum(r.arms[arm.label].wrong for r in group) for arm in arms},
            runs={arm.label: sum(r.arms[arm.label].runs for r in group) for arm in arms},
            ambiguous=any(r.arms[arm.label].mixed for r in group for arm in arms)))

    def rank(p: Passage) -> tuple:
        counts = Counter(p.questions.values())
        return (*(-counts[v] for v in VERDICTS), -sum(p.wrong.values()), p.about)

    return sorted(passages, key=rank)


def build_report(questions: list[Question], replies: dict[str, dict[str, list[Reply]]], *, arms: list[Arm],
                 layers: dict[str, str], tool_names: list[str], stale: list[Stale] = (),
                 usage: dict[str, Usage] | None = None, questions_file: str = "", repeat: int = 1) -> Report:
    """The report over every arm's replies (``replies[arm label][question id]``); ``arms`` cheapest first."""
    results = []
    for q in questions:
        per_arm = {arm.label: _arm_result(q, replies.get(arm.label, {}).get(q.id, []), layers[q.layer], tool_names)
                   for arm in arms}
        results.append(QuestionResult(id=q.id, layer=q.layer, about=q.about, kind=q.kind, question=q.question,
                                      accept=q.accept, why=q.why, arms=per_arm, verdict=verdict(per_arm, arms)))
    summaries = []
    for arm in arms:
        rows = [r.arms[arm.label] for r in results]
        summaries.append(ArmSummary(
            arm=arm, label=arm.label, runs=sum(r.runs for r in rows), right=sum(r.right for r in rows),
            wrong=sum(r.wrong for r in rows), failed=sum(r.failed for r in rows),
            usage=(usage or {}).get(arm.label, Usage())))
    return Report(questions_file=questions_file, repeat=repeat, layers={k: len(v) for k, v in layers.items()},
                  asked=[q.id for q in questions], stale=list(stale), arms=summaries, results=results,
                  passages=_passages(results, arms), thinking_off=any(arm.effort == Effort.NONE for arm in arms))


def _pct(right: int, runs: int) -> str:
    return f"{right / runs:.1%}" if runs else "-"


def _one_line(text: str, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def text_report(report: Report) -> str:
    """The report as plain text, for stdout."""
    out = [f"tool-text quiz: {len(report.asked)} questions asked, {len(report.stale)} stale "
           f"({report.questions_file}); {report.repeat} runs per question per arm"]
    if report.thinking_off:
        out.append(f"note: {THINKING_OFF_NOTE}")
    out.append("layers: " + ", ".join(f"{name} {size:,} chars" for name, size in report.layers.items()))
    for stale in report.stale:
        out.append(f"STALE {stale.id}: {stale.reason}; not asked")
    out.append("arms, cheapest first:")
    for s in report.arms:
        out.append(f"  {s.label:38} thinking {s.arm.thinking:8} max_tokens {s.arm.max_tokens:5}  right "
                   f"{s.right}/{s.runs} ({_pct(s.right, s.runs)}), wrong {s.wrong}, failed {s.failed}")
        errors = Counter(run.error for r in report.results for run in r.arms[s.label].replies if run.error)
        out += [f"    failed x{n}: {_one_line(error, 120)}" for error, n in errors.most_common()]
    out.append("per question (right k/N per arm):")
    for r in report.results:
        cells = "  ".join(f"{s.arm.short} {r.arms[s.label].right}/{r.arms[s.label].runs}" for s in report.arms)
        out.append(f"  {r.id} {r.about[:34]:34} {r.kind:6} {cells}" + (f"  [{r.verdict}]" if r.verdict else ""))
        for s in report.arms:
            for wrong in r.arms[s.label].wrong_answers:
                found = "found" if wrong.quote_found else "NOT found"
                out.append(f"      {s.arm.short}: {_one_line(wrong.answer, 60)!r} x{wrong.runs}; quote "
                           f"{_one_line(wrong.quote, 100)!r} ({found})")
    out.append("where the text misleads:")
    if not report.passages:
        out.append("  -")
    for i, p in enumerate(report.passages, 1):
        wrong = ", ".join(f"{s.arm.short} {p.wrong[s.label]}/{p.runs[s.label]}" for s in report.arms)
        qs = ", ".join(f"{qid} {v}" for qid, v in p.questions.items())
        out.append(f"  {i}. {p.about} [{p.verdict}{', ambiguous' if p.ambiguous else ''}]: {qs}; wrong runs {wrong}")
    for s in report.arms:
        u = s.usage
        out.append(f"usage {s.arm.short}: {u.calls} calls, input {u.input_tokens}, output {u.output_tokens} "
                   f"(thinking {u.thinking_tokens}), cache read {u.cache_read_tokens}, cache write "
                   f"{u.cache_write_tokens}; cost {u.cost_usd:.4f} USD"
                   + (f" ({', '.join(u.pricing_revisions)})" if u.pricing_revisions else "")
                   + (f"; {u.unpriced} calls no card prices" if u.unpriced else ""))
    total = sum(s.usage.cost_usd for s in report.arms)
    out.append(f"cost in all: {total:.4f} USD")
    return "\n".join(out)


def _cell(text: str) -> str:
    return _one_line(text, 200).replace("|", "\\|")


def markdown_report(report: Report) -> str:
    """The report as Markdown, for a GitHub job summary."""
    arms = report.arms
    out = ["## Tool-text quiz", "",
           f"{len(report.asked)} questions asked, {len(report.stale)} stale (`{report.questions_file}`); "
           f"{report.repeat} runs per question per arm."]
    if report.thinking_off:
        out += ["", f"> {THINKING_OFF_NOTE}"]
    out += ["", "| Arm | Thinking | max_tokens | Right | Wrong | Failed | Cost (USD) |",
            "|---|---|---|---|---|---|---|"]
    out += [f"| `{s.label}` | {s.arm.thinking} | {s.arm.max_tokens} | {s.right}/{s.runs} ({_pct(s.right, s.runs)}) "
            f"| {s.wrong} | {s.failed} | {s.usage.cost_usd:.4f} |" for s in arms]
    out += ["", "| Layer | Characters |", "|---|---|"]
    out += [f"| {name} | {size:,} |" for name, size in report.layers.items()]
    if report.stale:
        out += ["", "**Stale, not asked:** " + "; ".join(f"{s.id} ({s.reason})" for s in report.stale)]
    out += ["", "### Where the text misleads", ""]
    if report.passages:
        out += ["| # | Passage | Verdict | Questions | Wrong runs | Ambiguous |", "|---|---|---|---|---|---|"]
        for i, p in enumerate(report.passages, 1):
            wrong = ", ".join(f"{s.arm.short} {p.wrong[s.label]}/{p.runs[s.label]}" for s in arms)
            qs = ", ".join(f"{qid} ({v})" for qid, v in p.questions.items())
            out.append(f"| {i} | {_cell(p.about)} | {p.verdict} | {qs} | {wrong} | {'yes' if p.ambiguous else ''} |")
    else:
        out.append("No question was missed.")
    out += ["", "### Per question", "",
            "| Id | Passage | Kind | Accepted | " + " | ".join(f"`{s.arm.short}`" for s in arms) + " | Verdict |",
            "|---|---|---|---|" + "---|" * len(arms) + "---|"]
    for r in report.results:
        cells = " | ".join(f"{r.arms[s.label].right}/{r.arms[s.label].runs}" for s in arms)
        out.append(f"| {r.id} | {_cell(r.about)} | {r.kind} | {_cell(', '.join(r.accept))} | {cells} | "
                   f"{r.verdict or ''} |")
    wrongs = [(r, s, w) for r in report.results for s in arms for w in r.arms[s.label].wrong_answers]
    if wrongs:
        out += ["", "### Wrong answers", ""]
        for r, s, w in wrongs:
            out.append(f"- **{r.id}** ({_cell(r.about)}), `{s.arm.short}`: {_cell(w.answer)!r} x{w.runs}; quote "
                       f"{_cell(w.quote)!r} ({'found' if w.quote_found else 'not found'} in the text)")
    out += ["", "### Usage", ""]
    for s in arms:
        u = s.usage
        out.append(f"- `{s.label}`: {u.calls} calls, input {u.input_tokens}, output {u.output_tokens} (thinking "
                   f"{u.thinking_tokens}), cache read {u.cache_read_tokens}, cache write {u.cache_write_tokens}; "
                   f"{u.cost_usd:.4f} USD" + (f" ({', '.join(u.pricing_revisions)})" if u.pricing_revisions else ""))
    return "\n".join(out) + "\n"


# ── the run ──────────────────────────────────────────────────────────────────


def _secret_value(name: str) -> str | None:
    """``/traen/<name>`` from Secret Manager, over its REST API with the operator's credentials (as
    ``traen_prod.database_url`` reads its URLs); None, with the reason on stderr, when it cannot be read. The
    value is never printed."""
    import base64

    import httpx

    from scripts.prod import traen_prod

    try:
        key, project, region = traen_prod._operator()
    except SystemExit as exc:  # it exits with its reason
        print(f"cannot read {name} from Secret Manager: {exc}", file=sys.stderr)
        return None
    try:
        response = httpx.get(traen_prod.SECRETS_URL.format(region=region),
                             params={"secret_path": "/traen", "secret_name": name, "project_id": project},
                             headers={"X-Auth-Token": key}, timeout=30)
    except httpx.HTTPError as exc:
        print(f"cannot read {name} from Secret Manager: {type(exc).__name__}", file=sys.stderr)
        return None
    if response.status_code != 200:
        print(f"cannot read {name} from Secret Manager: it answered {response.status_code}", file=sys.stderr)
        return None
    return base64.b64decode(response.json()["data"]).decode().strip()


def key_names(arms: Iterable[Arm]) -> list[str]:
    """The environment variables the arms' providers read their keys from."""
    names: list[str] = []
    for arm in arms:
        spec = resolve_structured(arm.model, arm.effort, arm.max_tokens)
        name = spec.api_key_env or (ANTHROPIC_KEY if spec.provider == Provider.ANTHROPIC else None)
        if name and name not in names:
            names.append(name)
    return names


def preflight(arms: list[Arm], *, from_secret: bool, secret_value=_secret_value) -> str | None:
    """Why the quiz cannot run, or None: an Anthropic arm while ``ANTHROPIC_BASE_URL`` is set, or a key that is
    not set (``from_secret`` reads a missing one into the environment first)."""
    anthropic = any(resolve_structured(a.model, a.effort, a.max_tokens).provider == Provider.ANTHROPIC for a in arms)
    if anthropic and os.environ.get(ANTHROPIC_BASE_URL):
        return (f"{ANTHROPIC_BASE_URL} is set (a Claude Code cloud session sets it for its own harness): the quiz "
                "never rides it. Run it where it is not set.")
    for name in key_names(arms):
        if not os.environ.get(name) and from_secret:
            value = secret_value(name)
            if value:
                os.environ[name] = value
        if not os.environ.get(name):
            return f"{name} is not set: set it, or pass --from-secret to read it from Secret Manager."
    return None


def _dry_run(questions: list[Question], stale: list[Stale], layers: dict[str, str], arms: list[Arm],
             questions_file: str) -> None:
    print(f"tool-text quiz, dry run: {len(questions)} questions ({questions_file}), {len(stale)} stale; no call")
    for arm in arms:
        print(f"  arm {arm.label}: thinking {arm.thinking}, max_tokens {arm.max_tokens}")
    for name, text in layers.items():
        print(f"  layer {name}: {len(text):,} chars")
    for q in questions:
        print(f"  {q.id} {q.layer:11} {q.about[:40]:40} {q.kind:6} accepts {', '.join(q.accept)}")
    for s in stale:
        print(f"  STALE {s.id}: {s.reason}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arm", action="append", dest="arms", metavar="MODEL_REF:EFFORT",
                    help=f"an arm to ask (repeatable); default {' and '.join(DEFAULT_ARMS)}")
    ap.add_argument("--max-tokens", type=int, help=f"every arm's output ceiling (default {MAX_TOKENS_PLAIN} with "
                                                   f"thinking off, {MAX_TOKENS_THINKING} with thinking)")
    ap.add_argument("--questions", type=Path, default=QUESTIONS, help="a JSON list of questions (default: the repo's)")
    ap.add_argument("--only", help="ask only these question ids, comma-separated (q01,q05)")
    ap.add_argument("--repeat", type=int, default=3, help="runs per question per arm")
    ap.add_argument("--concurrency", type=int, default=4, help="calls in flight at once")
    ap.add_argument("--json", type=Path, help="write the report, every run included, to this file")
    ap.add_argument("--markdown", type=Path, help="write the report as Markdown (appended: a GitHub job summary)")
    ap.add_argument("--dry-run", action="store_true", help="each layer's size, the questions, the stale; no call")
    ap.add_argument("--from-secret", action="store_true", help="read a missing API key from Secret Manager")
    args = ap.parse_args(argv)

    try:
        arms = by_cost(parse_arm(text, args.max_tokens) for text in (args.arms or DEFAULT_ARMS))
        questions = load_questions(args.questions)
    except (ValueError, OSError) as exc:
        print(f"tool-text quiz: {exc}", file=sys.stderr)
        return 2
    if len({arm.label for arm in arms}) < len(arms):
        print("tool-text quiz: an arm is named twice", file=sys.stderr)
        return 2
    if args.only:
        wanted = [qid.strip() for qid in args.only.split(",") if qid.strip()]
        unknown = sorted(set(wanted) - {q.id for q in questions})
        if unknown:
            print(f"tool-text quiz: no question {', '.join(unknown)}", file=sys.stderr)
            return 2
        questions = [q for q in questions if q.id in wanted]
    try:
        questions_file = args.questions.resolve().relative_to(_REPO).as_posix()
    except ValueError:
        questions_file = str(args.questions)

    layers = build_layers()
    names = published_tool_names()
    stale = stale_questions(questions, layers, names)
    if args.dry_run:
        _dry_run(questions, stale, layers, arms, questions_file)
        return 0
    asked = [q for q in questions if q.id not in {s.id for s in stale}]
    if not asked:
        print("tool-text quiz: every question is stale; nothing to ask", file=sys.stderr)
        return 2
    refusal = preflight(arms, from_secret=args.from_secret)
    if refusal:
        print(f"tool-text quiz: {refusal}", file=sys.stderr)
        return 2

    replies: dict[str, dict[str, list[Reply]]] = {}
    usage: dict[str, Usage] = {}
    for arm in arms:
        print(f"asking {arm.label}: {len(asked)} questions x {args.repeat}", file=sys.stderr)
        with collect_usage() as events:
            replies[arm.label] = asyncio.run(ask(asked, layers, arm=arm, repeat=max(1, args.repeat),
                                                 concurrency=args.concurrency))
        usage[arm.label] = usage_of(events)
    report = build_report(asked, replies, arms=arms, layers=layers, tool_names=names, stale=stale, usage=usage,
                          questions_file=questions_file, repeat=max(1, args.repeat))
    if args.json is not None:  # written first: the answers are what the calls cost
        args.json.write_text(report.model_dump_json(indent=1), encoding="utf-8")
        print(f"written: {args.json}", file=sys.stderr)
    if args.markdown is not None:
        with args.markdown.open("a", encoding="utf-8") as handle:
            handle.write(markdown_report(report))
    print(text_report(report))
    if all(s.failed == s.runs for s in report.arms):
        print("tool-text quiz: every call failed", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
