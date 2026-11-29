"""Live swim-parse eval — run the real model over a corpus and score it.

Opt-in and billable; CI never runs this (it replays cassettes instead). Use it
when the prompt, the model, the effort or the output ceiling changes.

    uv run python scripts/eval/swim_parse.py                      # the whole corpus, once
    uv run python scripts/eval/swim_parse.py --case worked-example --show
    uv run python scripts/eval/swim_parse.py --repeat 5 --concurrency 6 --out runs.json
    uv run python scripts/eval/swim_parse.py --corpus <a directory outside the repo>

The configuration under test is the settings' own — ``SWIM_PARSE_MODEL``,
``SWIM_PARSE_EFFORT``, ``SWIM_PARSE_MAX_TOKENS`` in the environment — so a
candidate is evaluated exactly as production would read it, never through a
flag that could drift from it. ``--corpus`` exists so real athlete text can be
evaluated from where it lives: athlete data is never committed.

Scoring is **load-weighted, not exact-match**, because that is what the design
is for: an easy-set pace inside the plausible band is correct, since nothing
downstream can tell the difference. The metric that matters is wrong on a
*work set*, unflagged, and past the gate.

**A run that raises is a failure, not a crash.** What the athlete needs is that
every send comes back with a report, so each (case, repeat) is recorded as a
pass or as a failure with its exception, and the exit code is non-zero when any
run failed. A draft — a parse the gate wants the athlete to settle — is a pass:
asking about a genuine ambiguity is the design working.

**An expected set may be keyed by the athlete's words instead of its position**
(``"label": "8x100"``, matched against the parse's verbatim label, whitespace
and case ignored). Position is not stable across correct readings: whether a
"Pause 2 min" line becomes a set of its own, or where a line holding two swims
is split, is a legitimate choice either way. ``total_reps`` checks rounds x
reps where the nesting itself is genuinely open ("3x4x25"), and
``total_distance_m`` — a number, or a list of the readings the text admits —
checks the metres the parse accounts for: the one number a misread nested
repeat always changes, whether or not any labelled field moved.

**A case is scored on the sets the athlete reads back.** Production fills a vague
description after the vote (``analytics/swim_fill.py``), so the eval fills every
parse before scoring it; a written-out case is untouched by that. A case may
label the ``count_word`` a vague count should be transcribed as, beside the
filled ``reps`` it should come to. The fill is given the pool production would
give it: a case's ``planned_pool_length`` is its planned session's
``general_info.pool_length`` (``"25m"``, ``"50m"``, ``"25y"``, ``"open_water"``),
and a case without one is filled as a report with no planned session is. A value
the plan schema does not take fails the run before any model call, rather than
quietly reading as "no planned pool".

**A recorded case is labelled by the parse the athlete accepted.** ``traen swim
recorded-cases OUT`` (``interactions/swim_export.py``) writes the athlete's recorded
reports as cases outside the repository, each with an ``agreement`` label (the
accepted parse's agreement form, before the fill), the metres and the swum time;
``--corpus OUT`` scores a candidate on them. A run whose parse reads the words
otherwise is a miss, and a silent error unless the gate asked first.

The worked example is reported separately and excluded from the headline
numbers. It shaped the design, so scoring the design against it would only
measure how well we remembered it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pydantic import TypeAdapter  # noqa: E402

from traen.analytics.swim_fill import fill_report, planned_pool_m, unfill_report  # noqa: E402
from traen.analytics.swim_report_gate import (  # noqa: E402
    normalised_timing,
    run_gate,
    to_agreement_form,
    to_canonical,
)
from traen.config import get_settings  # noqa: E402
from traen.db.errors import safe_text  # noqa: E402
from traen.llm.swim_parse import parse_swim_report  # noqa: E402
from traen.plan.prescriptions.swim import SwimGeneralInfo  # noqa: E402

CORPUS = Path(__file__).resolve().parents[2] / "tests" / "traen" / "swim_parse" / "corpus"

# Fields whose value must match the label exactly — the numbers the athlete
# stated, which reach load and CSS, and the word a vague count was given in.
# Everything else is scored by band.
STATED_FIELDS = (
    "rounds", "reps", "rep_distance_m", "rep_seconds", "send_off_seconds", "rest_seconds", "count_word",
)

# ...except these two, which are one fact under two names. Scored as one clock,
# through the canonical form's own normalisation, so a parse is not marked wrong
# for answering "st5:45" where the label wrote "r30".
TIMING_FIELDS = ("send_off_seconds", "rest_seconds")


def _same_clock(want: dict, got) -> bool:
    """Do the label and the parse describe the same wall clock?

    Both sides are folded with ONE rep time — the label's when it states one,
    otherwise the parse's — because rest and send-off only convert into each
    other through it. Scoring them under different rep times would compare two
    different questions, and the rep time itself is already scored on its own.
    """
    rep_seconds = want.get("rep_seconds", got.rep_seconds)
    return (
        normalised_timing({**want, "rep_seconds": rep_seconds})
        == normalised_timing({**got.model_dump(), "rep_seconds": rep_seconds})
    )


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _match_set(want: dict, report, used: set[int]):
    """The parsed set an expected set is about.

    By position when the label keys it by ``order``; otherwise by the athlete's
    words, preferring the candidate at the labelled distance (one line can hold
    two swims — "400 warm up, 600 technique" — and both halves carry it), and
    falling back to the labelled shape when the model rewrote the line.
    """
    if "label" not in want:
        return next((s for s in report.sets if s.order == want["order"]), None)
    key = _squash(want["label"])
    candidates = [s for s in report.sets if s.order not in used and key in _squash(s.label)]
    if not candidates and "rep_distance_m" in want:
        candidates = [
            s for s in report.sets
            if s.order not in used and s.rep_distance_m == want["rep_distance_m"]
            and ("reps" not in want or s.reps == want["reps"])
        ]
    if "rep_distance_m" in want:
        candidates = [s for s in candidates if s.rep_distance_m == want["rep_distance_m"]] or candidates
    return candidates[0] if candidates else None


def _accounted_metres(report) -> float:
    return sum(s.rounds * s.reps * (s.rep_distance_m or 0.0) for s in report.sets)


_POOL_LENGTH = TypeAdapter(SwimGeneralInfo.model_fields["pool_length"].annotation)


def case_planned_pool_m(case: dict) -> int | None:
    """The planned pool the fill is given for a case, as production gives it the planned
    session's (``swim_jobs._planned_pool_in_scope``). Raises on a ``planned_pool_length`` the plan
    schema does not take: an unknown value would otherwise read as no planned pool."""
    return planned_pool_m(_POOL_LENGTH.validate_python(case.get("planned_pool_length")))


def load_cases(names: list[str] | None, corpus: Path = CORPUS) -> list[dict]:
    cases = []
    for path in sorted(corpus.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        case["name"] = path.stem
        if names and case["name"] not in names:
            continue
        case_planned_pool_m(case)  # a bad pool fails the run before any model call
        cases.append(case)
    return cases


def score_case(case: dict, report) -> dict:
    """One case → the per-metric verdict.

    ``work_fidelity`` compares only the sets the label marks as carrying stated
    numbers; ``load_error`` compares the gate's pace-weighted measure, which the corpus's
    ``estimated_tss`` labels hold (a swim's load is its clock alone, so it cannot tell a
    right parse from a wrong one); ``silent_error`` is the one
    that counts — a work-set miss that raised no flag and cleared the gate.
    """
    expected = case["expected"]
    result = run_gate(report)

    work_hits, work_total = 0, 0
    misses: list[str] = []
    used: set[int] = set()
    for want in expected.get("sets", []):
        got = _match_set(want, report, used)
        if got is not None:
            used.add(got.order)
        where = want.get("label", want.get("order"))
        for field in STATED_FIELDS:
            if field in TIMING_FIELDS or field not in want:
                continue
            work_total += 1
            value = getattr(got, field, None) if got is not None else None
            if value == want[field]:
                work_hits += 1
            else:
                misses.append(f"{where}.{field}: want {want[field]} got {value}")
        if "total_reps" in want:
            work_total += 1
            value = got.rounds * got.reps if got is not None else None
            if value == want["total_reps"]:
                work_hits += 1
            else:
                misses.append(f"{where}.total_reps: want {want['total_reps']} got {value}")
        if any(f in want for f in TIMING_FIELDS):
            work_total += 1
            if got is not None and _same_clock(want, got):
                work_hits += 1
            else:
                timing = None if got is None else (got.send_off_seconds, got.rest_seconds)
                misses.append(f"{where}.timing: want {normalised_timing(want)} got (send_off, rest) {timing}")

    want_tss = expected.get("estimated_tss")
    load_error = None
    if want_tss and result.pace_measure:
        load_error = abs(result.pace_measure - want_tss) / want_tss

    # Field fidelity cannot see the failure that matters most on an inferred
    # session. "2000 straight swim, steady" scored 100% here — reps and distance
    # were both exactly right — while the parse put the swim at 2:30 and 573 TSS.
    # A case may therefore bound what it never states outright, and a breach is
    # an error of the same kind as a wrong rep count.
    breaches = []
    for key, value in (("estimated_tss", result.pace_measure), ("swum_seconds", result.swum_seconds)):
        bounds = expected.get(f"{key}_range")
        if bounds is None:
            continue
        lo, hi = bounds
        if value is None or not (lo <= value <= hi):
            breaches.append(f"{key}={value} outside {lo}-{hi}")

    metres = _accounted_metres(report)
    distance_ok = None
    if "total_distance_m" in expected:
        allowed = expected["total_distance_m"]
        allowed = allowed if isinstance(allowed, list) else [allowed]
        distance_ok = any(abs(metres - a) < 0.5 for a in allowed)

    # A case without a canonical label is UNSCORED on structure, not failed —
    # comparing against "" would quietly drag the exact-match rate to zero and
    # read as a regression.
    want_canonical = expected.get("canonical")
    structure_ok = (
        to_canonical(report).strip() == want_canonical.strip() if want_canonical else None
    )
    # A recorded case (`traen swim recorded-cases`) is labelled with the parse the athlete
    # accepted, and compared on what the parse read from the words: the agreement form of the
    # parse before the fill, so neither an inferred time nor the fill can tell the two apart.
    want_agreement = expected.get("agreement")
    agreement_ok = (
        to_agreement_form(unfill_report(report)).strip() == want_agreement.strip() if want_agreement else None
    )
    # A case asserts nothing unless it carries a label, and "asserted nothing"
    # must not read as "failed" — the old `work_total > 0 and ...` scored an
    # unlabelled case as a silent error, which is the same vacuous-metric trap
    # as an empty graded set.
    verdicts = []
    if work_total:
        verdicts.append(work_hits == work_total)
    if any(f"{k}_range" in expected for k in ("estimated_tss", "swum_seconds")):
        verdicts.append(not breaches)
    if distance_ok is not None:
        verdicts.append(distance_ok)
    if agreement_ok is not None:
        verdicts.append(agreement_ok)
    flagged = bool(result.asks or result.blocking)

    return {
        "name": case["name"],
        "work_fidelity": (work_hits / work_total) if work_total else None,
        "misses": misses,
        "load_error": load_error,
        "structure_exact": structure_ok,
        "agreement_exact": agreement_ok,
        "breaches": breaches,
        "metres": metres,
        "distance_ok": distance_ok,
        "flags": [f"{f.code}:{f.severity}" for f in result.flags],
        "clean": result.clean,
        "agreement": report.parser.agreement if report.parser else None,
        "escalated": report.parser.escalated if report.parser else None,
        # Wrong where it matters, said nothing about it, and the gate let it past.
        "silent_error": bool(verdicts) and not all(verdicts) and not flagged,
        "tss": result.pace_measure,
        "canonical": to_canonical(report),
    }


async def _run_one(case: dict, repeat: int, *, subject: str, samples: int | None, gate: asyncio.Semaphore) -> dict:
    async with gate:
        started = time.monotonic()
        try:
            report = fill_report(await parse_swim_report(
                case["text"],
                subject=subject,
                css_seconds_per_100m=case.get("css_seconds_per_100m"),
                constants=case.get("constants"),
                samples=samples,
            ), planned_pool_m=case_planned_pool_m(case))
        except Exception as exc:  # noqa: BLE001 — a failed send is the thing being counted
            return {"name": case["name"], "repeat": repeat, "ok": False,
                    "error": f"{type(exc).__name__}: {safe_text(exc)}", "seconds": round(time.monotonic() - started, 1)}
        row = score_case(case, report)
        row.update(repeat=repeat, ok=True, error=None, seconds=round(time.monotonic() - started, 1),
                   report=report.model_dump(mode="json"))
        return row


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


async def run(
    names: list[str] | None, subject: str, show: bool, samples: int | None = None, *,
    corpus: Path = CORPUS, repeat: int = 1, concurrency: int = 1, out: Path | None = None,
) -> int:
    cases = load_cases(names, corpus)
    if not cases:
        print(f"no cases in {corpus}", file=sys.stderr)
        return 1

    settings = get_settings()
    print(
        f"model {settings.swim_parse_model} (escalation {settings.swim_parse_escalation_model}) "
        f"effort {settings.swim_parse_effort} max_tokens {settings.swim_parse_max_tokens} "
        f"samples {samples or settings.swim_parse_samples} | {len(cases)} cases x {repeat} "
        f"at concurrency {concurrency}",
        flush=True,
    )
    gate = asyncio.Semaphore(max(1, concurrency))
    tasks = [
        asyncio.ensure_future(_run_one(case, r, subject=subject, samples=samples, gate=gate))
        for r in range(1, repeat + 1) for case in cases
    ]
    by_name = {case["name"]: case for case in cases}
    rows: list[dict] = []
    for finished in asyncio.as_completed(tasks):
        row = await finished
        rows.append(row)
        if not row["ok"]:
            print(f"FAIL {row['name']} #{row['repeat']} after {row['seconds']}s — {row['error']}", flush=True)
            continue
        print(
            f"ok   {row['name']} #{row['repeat']} {row['seconds']}s fidelity {row['work_fidelity']} "
            f"metres {row['metres']:g} ({'ok' if row['distance_ok'] else row['distance_ok']}) "
            f"{'clean' if row['clean'] else 'draft'} agreement {row['agreement']}"
            + (f" misses {row['misses']}" if row["misses"] else ""),
            flush=True,
        )
        if show:
            print(row["canonical"])
            print(json.dumps(row["report"], indent=2))

    if out is not None:
        out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    failures = [r for r in rows if not r["ok"]]
    passed = [r for r in rows if r["ok"]]
    graded = [r for r in passed if not by_name[r["name"]].get("held_out")]
    held = [r for r in passed if by_name[r["name"]].get("held_out")]
    seconds = [r["seconds"] for r in passed]

    print(f"\n--- {len(rows)} runs: {len(passed)} returned a report, {len(failures)} FAILED ---")
    for r in failures:
        print(f"  - {r['name']} #{r['repeat']}: {r['error']}")
    if seconds:
        print(f"  wait per parse     p50 {statistics.median(seconds):.0f}s  "
              f"p95 {_percentile(seconds, 0.95):.0f}s  max {max(seconds):.0f}s")
        clean = sum(1 for r in passed if r["clean"])
        print(f"  written directly   {clean}/{len(passed)}   (the rest are drafts that ask first)")
    if not graded:
        # Every metric below is computed over `graded`. Exiting 0 with an empty
        # set would advertise a regression baseline that measures nothing — the
        # worst possible outcome for a guard.
        print(
            "\nFAIL: no graded runs — every returned case is held_out, so "
            "silent-error rate, work fidelity and structural match are all "
            "vacuous. Add corpus cases that are not the development example.",
            file=sys.stderr,
        )
        return 1
    silent = sum(1 for r in graded if r["silent_error"]) / len(graded)
    breached = [r for r in graded if r["breaches"]]
    scored_structure = [r for r in graded if r["structure_exact"] is not None]
    fidelity = [r["work_fidelity"] for r in graded if r["work_fidelity"] is not None]
    distance = [r for r in graded if r["distance_ok"] is not None]
    scored_agreement = [r for r in graded if r["agreement_exact"] is not None]
    print("\n--- corpus (held-out cases excluded) ---")
    print(f"  graded runs        {len(graded)}")
    print(f"  silent-error rate  {silent:.1%}   (target < 2%)")
    # Reported separately from the silent-error rate on purpose. Once the
    # gate asks about an implausible pace the parse is no longer *silently*
    # wrong — but it is still wrong, and field fidelity reads 100% right
    # through it, because the fields the case labels were all correct.
    print(f"  bounds breached    {len(breached)}/{len(graded)}   (target 0)")
    for r in breached:
        print(f"    - {r['name']} #{r['repeat']}: {', '.join(r['breaches'])}")
    if distance:
        wrong = [r for r in distance if not r["distance_ok"]]
        print(f"  metres accounted   {len(distance) - len(wrong)}/{len(distance)} right")
        for r in wrong:
            print(f"    - {r['name']} #{r['repeat']}: {r['metres']:g} m "
                  f"({'flagged' if not r['silent_error'] else 'SILENT'})")
    if scored_structure:
        exact = sum(1 for r in scored_structure if r["structure_exact"]) / len(scored_structure)
        print(f"  structure exact    {exact:.1%}   (target >= 90%, "
              f"{len(scored_structure)}/{len(graded)} runs labelled)")
    else:
        print("  structure exact    — (no case carries a canonical label)")
    if scored_agreement:
        read = [r for r in scored_agreement if r["agreement_exact"]]
        print(f"  read as recorded   {len(read)}/{len(scored_agreement)}   (the recorded cases: target >= 90%, "
              "and no miss silent)")
        for r in scored_agreement:
            if not r["agreement_exact"]:
                print(f"    - {r['name']} #{r['repeat']}: {'SILENT' if r['silent_error'] else 'asked first'}")
    if fidelity:
        print(f"  work fidelity      {sum(fidelity) / len(fidelity):.1%}   (target >= 98%)")
    for r in held:
        print(f"\n--- held out: {r['name']} #{r['repeat']} (not in the headline numbers) ---")
        print(f"  work fidelity {r['work_fidelity']}  exact {r['structure_exact']}")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append", dest="cases")
    ap.add_argument("--corpus", type=Path, default=CORPUS, help="a directory of case JSON (default: the repo corpus)")
    ap.add_argument("--subject", default="eval@local")
    ap.add_argument("--show", action="store_true", help="dump the full parsed report")
    ap.add_argument("--samples", type=int, default=None, help="override k (default: settings)")
    ap.add_argument("--repeat", type=int, default=1, help="parse every case this many times")
    ap.add_argument("--concurrency", type=int, default=1, help="parses in flight at once")
    ap.add_argument("--out", type=Path, default=None, help="write every run (with its report) as JSON")
    args = ap.parse_args()
    return asyncio.run(run(
        args.cases, args.subject, args.show, args.samples,
        corpus=args.corpus, repeat=args.repeat, concurrency=args.concurrency, out=args.out,
    ))


if __name__ == "__main__":
    raise SystemExit(main())
