"""Live shoe-pick eval: run the real model over labelled planned runs and report, per kind, how often it is right.

Opt-in and billable; CI never runs it (its parts are unit-tested without a model:
``tests/traen/eval/test_shoe_pick_eval.py``). Use it when the prompt, the model or the kinds change.

    uv run python scripts/eval/shoe_pick.py --repeat 3 --concurrency 8 --json <a file outside the repo>
    uv run python scripts/eval/shoe_pick.py --corpus-dir <a folder of .jsonl files> --repeat 3 --json <file>
    uv run python scripts/eval/shoe_pick.py --smoke --show               # WP45's 30 hand-made cases
    uv run python scripts/eval/shoe_pick.py --corpus <a JSON list of cases outside the repo>

The configuration under test is the settings' own (``SHOE_PICK_MODEL``, ``SHOE_PICK_EFFORT``,
``SHOE_PICK_MAX_TOKENS``; the Anthropic default needs ``ANTHROPIC_API_KEY``), so a candidate is evaluated as
production would read it. No ledger row is written: each call's usage is collected here instead
(:func:`collect_usage`) and printed with its cache fields and its cost.

**The corpus** (WP46): made-up planned runs, one compact line per case in ``.jsonl`` files
(:class:`CorpusLine`: name, kind, slice, lang, pair, title, purpose, description, workout_type, intensity,
minutes, steps, rule), expanded into a ``PlannedSession`` by :func:`expand`. The repo holds the tuning part
(``tests/traen/shoe_pick/corpus/``, the default); the held-out part is given from outside the repo with
``--corpus-dir`` and is run once, after the prompt is frozen. ``--corpus`` reads a JSON list of whole cases
(:class:`EvalCase`), the form real sessions are exported in: athlete data is never committed.

**Scoring is exact match on the kind the job STORES** (:func:`stored`, the job's own ``pick_job.stored_kind``): a
session filed as a test is ``test`` and is not asked (its raw answer is ``NO_CALL``); the model's ``test`` for
any other session, and a run that raises (a refusal, a cut-off or invalid answer, the provider unreachable),
take the plan's kind, as the job does. The model's raw answer is reported beside it (right, failed, replaced by
the guards, and its own confusion table); a run that raises is never a crash. The fixed rule on the plan's
workout type (``traen.shoes.rules.plain_rule_row``) is scored on the same runs.

**The report** (:func:`build_report`): overall; per kind (cases, runs, right, recall); a confusion table
(expected kind by stored kind) and one of the raw answers (``FAILED`` for a run that raised); per slice (main,
hybrid, negation, pair, boundary) and per rule id; English against Danish; with ``--repeat`` above 1, the share
of cases the model answered the same every time (a failed run is never "the same"); the fixed rule's score; the
usage with its cache fields; the cost. Rates are per run.

**The thresholds** (WP46; E-A56; :func:`threshold_failures`): every kind at least 90 % recall; the hybrid,
negation, pair and boundary slices at least 80 % each; repeats at least 95 % the same; Danish at most 5 points
below English. A kind or slice with no case is reported, not failed. The exit code is non-zero when one fails.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from traen.config import get_settings  # noqa: E402
from traen.llm import accounting  # noqa: E402
from traen.llm.shoe_pick import MODEL_ROWS, name_rule_row, planned_run_of  # noqa: E402
from traen.plan.schema import PlannedSession  # noqa: E402
from traen.shoes.pick_job import stored_kind  # noqa: E402
from traen.shoes.rules import RuleRow, plain_rule_row  # noqa: E402

_TESTS = Path(__file__).resolve().parents[2] / "tests" / "traen" / "shoe_pick"
#: WP45's 30 hand-made cases: the smoke set.
CORPUS = _TESTS / "cases.json"
#: The tuning corpus (WP46): 840 compact lines.
CORPUS_DIR = _TESTS / "corpus"

#: The kinds of case the smoke set must hold (the WP45 brief): free text and Danish titles, a track, a trail and a
#: race written only in the words, an easy run with strides, a long run with a fast finish, a treadmill run, a test.
REQUIRED_TAGS = frozenset({
    "free_text", "danish", "track", "trail", "race_in_title", "strides", "fast_finish", "treadmill", "test",
})

#: The thresholds (the brief; E-A56).
KIND_RECALL = 0.90
SLICE_RECALL = 0.80
HARD_SLICES = ("hybrid", "negation", "pair", "boundary")
SAME_SHARE = 0.95
DANISH_GAP = 0.05

FAILED = "FAILED"
#: The answer of a run the job makes no call for: a session filed as a test (KIND-RULES R7, held in code).
NO_CALL = "no call"
#: One run's raw answer: the model's kind, None when no kind came back, or :data:`NO_CALL`.
Answer = RuleRow | str | None


# ── the corpus ───────────────────────────────────────────────────────────────


class CorpusStep(BaseModel):
    """One step of a compact line: a time or a distance, a zone, a repeat count and the rest after it."""

    model_config = ConfigDict(extra="forbid")

    name: str
    minutes: float | None
    km: float | None
    zone: str | None
    repeat: int | None
    rest_minutes: float | None


class CorpusLine(BaseModel):
    """One made-up planned run of the corpus, as one line of a ``.jsonl`` file."""

    model_config = ConfigDict(extra="forbid")

    name: str
    kind: RuleRow
    slice: Literal["main", "hybrid", "negation", "pair", "boundary"]
    lang: Literal["en", "da"]
    pair: str | None
    title: str
    purpose: str
    description: str
    workout_type: str
    intensity: Literal["easy", "moderate", "hard"]
    minutes: float
    steps: list[CorpusStep]
    rule: str | None


#: The corpus says ``moderate`` where the plan's effective intensity says ``quality`` (its three words are hard,
#: quality and easy).
_INTENSITY = {"easy": "easy", "moderate": "quality", "hard": "hard"}


def _amount(minutes: float | None, km: float | None) -> dict:
    if minutes is not None:
        return {"mode": "time", "time_minutes": minutes}
    return {"mode": "distance", "distance_meters": round(km * 1000, 3)}


def _segment(name: str, minutes: float | None, km: float | None, zone: str | None, *,
             intent: str | None = None) -> dict:
    step: dict = {"type": "segment", "name": name, "activity": "run", "prescription": _amount(minutes, km)}
    if intent is not None:
        step["intent"] = intent
    if zone is not None:
        step["targets"] = {"intensity": {"zone": zone, "of": "threshold_pace"}}
    return step


def _recovery(minutes: float) -> dict:
    return {"type": "segment", "name": "Recovery", "intent": "recovery",
            "prescription": {"mode": "time", "time_minutes": minutes}}


def _steps(steps: list[CorpusStep]) -> list[dict]:
    """The structure as the authoring contract writes it: a repeat is a ``repeat`` with its count, one work child
    and its rest as a recovery child; a rest after a single step is a recovery segment after it. No intent is
    guessed from a step's name."""
    out: list[dict] = []
    for step in steps:
        if step.repeat is not None:
            children = [_segment(step.name, step.minutes, step.km, step.zone, intent="work")]
            if step.rest_minutes:
                children.append(_recovery(step.rest_minutes))
            out.append({"type": "repeat", "name": step.name, "repeat": {"count": step.repeat},
                        "children": children})
        else:
            out.append(_segment(step.name, step.minutes, step.km, step.zone))
            if step.rest_minutes:
                out.append(_recovery(step.rest_minutes))
    return out


def _session_id(name: str) -> str:
    return "s_" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:10]


def expand(line: CorpusLine) -> PlannedSession:
    """One compact line as the plan stores a run (validated by the schema; the write gates are not run)."""
    return PlannedSession.model_validate({
        "id": _session_id(line.name), "day": "sat", "sport": "run", "title": line.title, "purpose": line.purpose,
        "prescription": {
            "description": line.description,
            "general_info": {
                "title": line.title, "purpose": line.purpose, "workout_type": line.workout_type, "difficulty": 5,
                "estimated_duration_minutes": line.minutes, "effective_intensity": _INTENSITY[line.intensity],
            },
            "session_structure": _steps(line.steps),
        },
    })


class EvalCase(BaseModel):
    """One labelled planned run: the kind it is, and where it sits in the grid."""

    model_config = ConfigDict(extra="forbid")

    name: str
    expected: RuleRow
    tags: list[str] = Field(default_factory=list)
    #: A planned session as the plan stores it (``PlannedSession``).
    session: dict
    slice: str = "smoke"
    lang: str = "en"
    rule: str | None = None
    #: The compact line the case was expanded from, when it was.
    line: CorpusLine | None = None


def case_of(line: CorpusLine) -> EvalCase:
    return EvalCase(name=line.name, expected=line.kind, session=expand(line).model_dump(mode="json"),
                    slice=line.slice, lang=line.lang, rule=line.rule, line=line)


def load_cases(path: Path = CORPUS, names: list[str] | None = None) -> list[EvalCase]:
    """A JSON list of whole cases (the smoke set, or an export of real sessions)."""
    cases = [EvalCase.model_validate(raw) for raw in json.loads(path.read_text(encoding="utf-8"))]
    for case in cases:
        if "danish" in case.tags:
            case.lang = "da"
    return [case for case in cases if not names or case.name in names]


def load_corpus_dir(folder: Path = CORPUS_DIR, names: list[str] | None = None, *,
                    sample: int = 1) -> list[EvalCase]:
    """Every line of every ``.jsonl`` file in ``folder`` (in name order), expanded. ``sample`` k keeps every k-th
    case of each file, from its first: a deterministic part with the same share of every kind and slice."""
    cases: list[EvalCase] = []
    for path in sorted(folder.glob("*.jsonl")):
        lines = [text for text in path.read_text(encoding="utf-8").splitlines() if text.strip()]
        cases.extend(case_of(CorpusLine.model_validate_json(text)) for text in lines[::max(1, sample)])
    return [case for case in cases if not names or case.name in names]


# ── the report ───────────────────────────────────────────────────────────────


class Rate(BaseModel):
    """Right runs out of runs, for one group of cases."""

    cases: int
    runs: int
    right: int
    recall: float


class Usage(BaseModel):
    """The calls' token counts (cache fields included) and their cost, from the collected cost events."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: The thinking share of the output tokens, where the provider itemises it.
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0


class Report(BaseModel):
    cases: int
    runs: int
    #: Runs whose STORED kind (:func:`stored`) is the case's.
    right: int
    #: Runs whose raw model answer is the case's kind (a session filed as a test is not asked: never right here).
    raw_right: int
    #: Runs that raised: no answer came back.
    failed: int
    #: Runs whose model answer the job's guards replaced (the model's ``test`` for a session not filed as one).
    guarded: int
    rate: float
    kinds: dict[str, Rate]
    #: expected kind -> stored kind -> runs; only the cells that hold a run.
    confusion: dict[str, dict[str, int]]
    #: expected kind -> the model's raw answer (``FAILED``, or ``NO_CALL`` for a session filed as a test) -> runs.
    raw_confusion: dict[str, dict[str, int]]
    slices: dict[str, Rate]
    rules: dict[str, Rate]
    langs: dict[str, Rate]
    #: The share of cases answered the same in every run; None with one run per case.
    consistency: float | None
    plain_right: int
    plain_rate: float
    usage: Usage


def _rate(groups: dict[str, list[tuple[int, int]]]) -> dict[str, Rate]:
    out = {}
    for key, rows in groups.items():
        runs = sum(n for n, _ in rows)
        right = sum(r for _, r in rows)
        out[key] = Rate(cases=len(rows), runs=runs, right=right, recall=right / runs if runs else 0.0)
    return out


def _usage(events) -> Usage:
    usage = Usage()
    for event in events:
        usage.calls += 1
        usage.input_tokens += event.input_tokens or 0
        usage.output_tokens += event.output_tokens or 0
        usage.thinking_tokens += getattr(event, "reasoning_tokens", None) or 0
        usage.cache_read_tokens += event.cache_read_tokens or 0
        usage.cache_write_tokens += event.cache_write_tokens or 0
        usage.cost_usd += event.cost_usd or 0.0
    return usage


def _plain(case: EvalCase) -> RuleRow | None:
    return plain_rule_row(PlannedSession.model_validate(case.session))


def stored(case: EvalCase, answer: Answer) -> RuleRow | None:
    """The kind the job stores for ``case`` when the model answered ``answer`` (``pick_job.stored_kind``, the
    job's own guards: a session filed as a test is ``test`` with no call; the model's ``test`` for any other
    session, or no answer, takes the plan's kind)."""
    raw = answer if isinstance(answer, RuleRow) else None
    return stored_kind(_plain(case), raw)[0]


def _raw_label(answer: Answer) -> str:
    return answer.value if isinstance(answer, RuleRow) else (NO_CALL if answer == NO_CALL else FAILED)


def build_report(cases: list[EvalCase], answers: dict[str, list[Answer]], usage_events=()) -> Report:
    """The report over every case's runs (the module docstring): scored on the kind the job stores
    (:func:`stored`), the model's raw answers beside it."""
    kinds: dict[str, list[tuple[int, int]]] = {row.value: [] for row in MODEL_ROWS}
    slices: dict[str, list[tuple[int, int]]] = {}
    rules: dict[str, list[tuple[int, int]]] = {}
    langs: dict[str, list[tuple[int, int]]] = {}
    confusion: dict[str, Counter] = {}
    raw_confusion: dict[str, Counter] = {}
    runs = right = raw_right = failed = guarded = plain_right = same = repeated = 0
    for case in cases:
        got = answers.get(case.name, [])
        kept = [stored(case, answer) for answer in got]
        hits = sum(kind is case.expected for kind in kept)
        runs += len(got)
        right += hits
        raw_right += sum(answer is case.expected for answer in got)
        failed += sum(answer is None for answer in got)
        guarded += sum(isinstance(a, RuleRow) and k is not a for a, k in zip(got, kept, strict=True))
        plain_right += len(got) * (_plain(case) is case.expected)
        cell = (len(got), hits)
        kinds.setdefault(case.expected.value, []).append(cell)
        slices.setdefault(case.slice, []).append(cell)
        langs.setdefault(case.lang, []).append(cell)
        if case.rule:
            rules.setdefault(case.rule, []).append(cell)
        confusion.setdefault(case.expected.value, Counter()).update(
            kind.value if kind is not None else FAILED for kind in kept)
        raw_confusion.setdefault(case.expected.value, Counter()).update(_raw_label(a) for a in got)
        if len(got) > 1:  # the model's own answers: a failed run is never "the same"
            repeated += 1
            same += None not in got and len(set(got)) == 1
    return Report(
        cases=len(cases), runs=runs, right=right, raw_right=raw_right, failed=failed, guarded=guarded,
        rate=right / runs if runs else 0.0,
        kinds=_rate(kinds), confusion={k: dict(v) for k, v in confusion.items()},
        raw_confusion={k: dict(v) for k, v in raw_confusion.items()},
        slices=_rate(slices), rules=_rate(rules), langs=_rate(langs),
        consistency=same / repeated if repeated else None,
        plain_right=plain_right, plain_rate=plain_right / runs if runs else 0.0, usage=_usage(usage_events),
    )


def threshold_failures(report: Report) -> list[str]:
    """Each threshold the report misses, as one line; empty when every one holds."""
    out = [f"kind {kind}: recall {rate.recall:.1%} < {KIND_RECALL:.0%}"
           for kind, rate in report.kinds.items() if rate.runs and rate.recall < KIND_RECALL]
    out += [f"slice {name}: recall {report.slices[name].recall:.1%} < {SLICE_RECALL:.0%}"
            for name in HARD_SLICES if name in report.slices and report.slices[name].runs
            and report.slices[name].recall < SLICE_RECALL]
    if report.consistency is not None and report.consistency < SAME_SHARE:
        out.append(f"repeats: {report.consistency:.1%} the same < {SAME_SHARE:.0%}")
    en, da = report.langs.get("en"), report.langs.get("da")
    if en and da and en.runs and da.runs and da.recall < en.recall - DANISH_GAP - 1e-9:
        out.append(f"Danish: {da.recall:.1%} is more than {DANISH_GAP * 100:.0f} points below English "
                   f"{en.recall:.1%}")
    return out


def write_json(path: Path, cases: list[EvalCase], answers: dict[str, list[Answer]], report: Report) -> None:
    """The machine-readable copy: every case's answers and the report (for a file outside the repo)."""
    data = {
        "cases": [
            {"name": case.name, "expected": case.expected.value, "slice": case.slice, "lang": case.lang,
             "rule": case.rule, "plain": plain.value if (plain := _plain(case)) is not None else None,
             "answers": [answer.value if isinstance(answer, RuleRow) else answer
                         for answer in answers.get(case.name, [])],
             "stored": [kind.value if (kind := stored(case, answer)) is not None else None
                        for answer in answers.get(case.name, [])]}
            for case in cases
        ],
        "report": report.model_dump(mode="json"),
    }
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


# ── the calls ────────────────────────────────────────────────────────────────


@contextlib.contextmanager
def collect_usage() -> Iterator[list]:
    """Every call's cost events, collected here instead of written to the ledger (the eval has no athlete)."""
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


async def ask(cases: list[EvalCase], *, repeat: int = 1, subject: str = "eval@local", client=None,
              concurrency: int = 1) -> dict[str, list[Answer]]:
    """The model's kind for every case, ``repeat`` times; a run that raises answers None. A session filed as a
    test is not asked (the job asks nothing for it): it answers :data:`NO_CALL`."""
    gate = asyncio.Semaphore(max(1, concurrency))

    async def _one(case: EvalCase) -> Answer:
        if _plain(case) is RuleRow.TEST:
            return NO_CALL
        async with gate:
            try:
                run = planned_run_of(PlannedSession.model_validate(case.session))
                return await name_rule_row(run, subject=subject, client=client)
            except Exception as exc:  # noqa: BLE001 — a failed run is scored, never a crash
                print(f"  {case.name}: {type(exc).__name__}: {getattr(exc, 'outcome', exc)}", file=sys.stderr)
                return None

    answers: dict[str, list[Answer]] = {case.name: [] for case in cases}
    if concurrency <= 1:
        for case in cases:
            for _ in range(repeat):
                answers[case.name].append(await _one(case))
        return answers
    jobs = [(case.name, asyncio.ensure_future(_one(case))) for case in cases for _ in range(repeat)]
    for name, job in jobs:
        answers[name].append(await job)
    return answers


# ── the printout ─────────────────────────────────────────────────────────────


def _line_of(label: str, rate: Rate) -> str:
    return f"  {label:18} cases {rate.cases:4}  runs {rate.runs:5}  right {rate.right:5}  {rate.recall:6.1%}"


def _table(title: str, cells: dict[str, dict[str, int]], columns: list[str]) -> None:
    print(title)
    print("  " + " " * 16 + " ".join(f"{c[:6]:>6}" for c in columns))
    for kind in (row.value for row in MODEL_ROWS):
        counts = cells.get(kind, {})
        print(f"  {kind:16}" + " ".join(f"{counts.get(c, 0) or '.':>6}" for c in columns))


def print_report(report: Report, cases: list[EvalCase], answers: dict[str, list[Answer]], *,
                 show: bool) -> None:
    if show:
        for case in cases:
            got = [_raw_label(a) for a in answers[case.name]]
            kept = [k.value if (k := stored(case, a)) else FAILED for a in answers[case.name]]
            plain = _plain(case)
            print(f"{case.name:22} expected {case.expected.value:16} stored {', '.join(kept):46} "
                  f"model {', '.join(got):46} plain {plain.value if plain else '-'}")
    print(f"cases {report.cases}, runs {report.runs}: stored kind {report.right} right ({report.rate:.1%}); "
          f"model's raw answer {report.raw_right} right, {report.failed} failed, {report.guarded} replaced by "
          f"the guards; fixed rule {report.plain_right} right ({report.plain_rate:.1%})")
    print("per kind (stored):")
    for kind, rate in report.kinds.items():
        print(_line_of(kind, rate))
    labels = [row.value for row in MODEL_ROWS]
    _table("confusion of the stored kind (rows: expected; columns: stored):", report.confusion, [*labels, FAILED])
    _table("confusion of the model's raw answer (rows: expected; columns: answered):", report.raw_confusion,
           [*labels, FAILED, NO_CALL])
    for title, groups in (("per slice:", report.slices), ("per rule:", report.rules), ("per language:", report.langs)):
        print(title)
        for key in sorted(groups, key=lambda k: (len(k), k)):
            print(_line_of(key, groups[key]))
    if report.consistency is not None:
        print(f"the same answer every run: {report.consistency:.1%} of cases")
    u = report.usage
    print(f"usage: {u.calls} calls, input {u.input_tokens}, output {u.output_tokens} (thinking "
          f"{u.thinking_tokens}), cache read {u.cache_read_tokens}, cache write {u.cache_write_tokens}; "
          f"cost {u.cost_usd:.4f} USD")
    wrong = sorted({case.name for case in cases
                    if any(stored(case, a) is not case.expected for a in answers[case.name])})
    print(f"cases with a run whose stored kind is wrong ({len(wrong)}): {', '.join(wrong) if wrong else '-'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--corpus-dir", type=Path, help="a folder of .jsonl corpus files (default: the repo's)")
    source.add_argument("--corpus", type=Path, help="a JSON list of whole cases")
    source.add_argument("--smoke", action="store_true", help="WP45's 30 hand-made cases")
    ap.add_argument("--case", action="append", dest="cases")
    ap.add_argument("--subject", default="eval@local")
    ap.add_argument("--repeat", type=int, default=1, help="ask about every case this many times")
    ap.add_argument("--concurrency", type=int, default=1, help="calls in flight at once")
    ap.add_argument("--show", action="store_true", help="print every case's answers")
    ap.add_argument("--json", type=Path, help="write every case's answers and the report to this file")
    ap.add_argument("--sample", type=int, default=1, metavar="K",
                    help="a corpus folder only: every K-th case of each file, from its first (deterministic)")
    args = ap.parse_args(argv)

    if args.corpus is not None:
        cases = load_cases(args.corpus, args.cases)
    elif args.smoke:
        cases = load_cases(CORPUS, args.cases)
    else:
        cases = load_corpus_dir(args.corpus_dir or CORPUS_DIR, args.cases, sample=args.sample)
    settings = get_settings()  # the arm under test is the settings' own, as production reads it
    effort = settings.shoe_pick_effort
    print(f"arm: {settings.shoe_pick_model}, effort {effort}, thinking {'off' if effort == 'none' else 'adaptive'}, "
          f"max_tokens {settings.shoe_pick_max_tokens}; {len(cases)} cases")
    if not cases:  # a mistyped folder or name must never read as thresholds met
        print("no case loaded: nothing was asked", file=sys.stderr)
        return 2
    with collect_usage() as events:
        answers = asyncio.run(ask(cases, repeat=args.repeat, subject=args.subject, concurrency=args.concurrency))
    report = build_report(cases, answers, events)
    if args.json is not None:  # written first: the answers are what the calls cost
        write_json(args.json, cases, answers, report)
        print(f"written: {args.json}")
    print_report(report, cases, answers, show=args.show)
    failures = threshold_failures(report)
    for failure in failures:
        print(f"THRESHOLD NOT MET: {failure}")
    print("thresholds: " + ("MET" if not failures else "NOT MET"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
