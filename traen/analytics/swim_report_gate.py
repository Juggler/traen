"""The deterministic gate over a parsed swim report — no model, no DB, no cost.

The model is the least-trusted component in this pipeline, and most of the ways
it goes wrong are *arithmetic*: a send-off read as a rest, a per-rep time read as
a set total, a pace attached to the wrong distance. All of those die here, for
free, before anything is written.

Three things this deliberately does NOT do:

- **It does not compute the athlete's paces.** Inference is the model's job —
  handed "CSS 1:20" a coach lands near 2:00/100 for easy swimming, which no
  offset formula does. The gate bounds that judgment; it does not replace it.
- **It does not demand the envelope balance.** A coached swim is full of time
  nobody records. The residual is dead time and is reported as itself; only an
  *overrun* — the parts exceeding the stated total — is an error, and that check
  is sharp precisely because it is one-directional.
- **It does not let the model set its own severity.** An ambiguity earns the
  athlete's attention only when the competing readings actually differ in their
  pace-weighted measure or in structure, and the gate settles that by parsing both.
  That measure is internal: the load shown is the flat rate on the stated total, or
  without one on what will be logged and at least the swimming.

A vague description reaches the gate already completed by the fill
(``analytics/swim_fill.py``), so the gate checks the filled sets like any others,
plus the one promise the fill makes and cannot always keep: that the sets meet a
stated total distance (``TOTAL_DISTANCE_UNMET``).

Design: ``wiki/data-pipeline.md``, "Swim reports"; the original spec is
``b5ff3d60:wiki/history/design-specs/2026-07-27-swim-report-parsing-design.md``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from traen.clock_text import clock_seconds, clock_text
from traen.schemas.swim_report import (
    Equipment,
    IntensityLabel,
    ParseFlag,
    SetIntent,
    Severity,
    Stroke,
    SwimReport,
    SwimSet,
)
from traen.swim_load import swim_load
from traen.transformers.swim_report import (
    EFFORT_RANK,
    MAX_PLAUSIBLE_SPEED_RATIO,
    SHORT_REP_M,
    ResolvedSet,
    pace_weighted_measure,
    resolve_report,
    scored_seconds,
    swum_seconds,
)

# Plausibility bands, as a fraction of CSS speed. The stated band is tight
# because that number reaches CSS itself; the inferred band only has to
# exclude the physically impossible, because being 14 % out there moves about
# 6 % of the session's measure under the cubed speed ratio (under 4 % when it was
# squared; `SWIM_LOAD_EXPONENT`). Both come from physiology, NOT from tuning
# until one session passes.
STATED_SPEED_BAND = (0.55, 1.55)
INFERRED_SPEED_BAND = (0.40, 1.70)
# Paddles and fins genuinely move an athlete faster; widen rather than flag.
EQUIPMENT_BAND_SLACK = 0.15
_FAST_EQUIPMENT: set[Equipment] = {"paddles", "fins", "parachute"}

# Dead time above this fraction of the envelope is worth one question — not
# "your parse is wrong" but "was there a set you didn't write down?".
LARGE_DEAD_TIME_FRACTION = 0.25
# Rounding slack before swimming-exceeds-envelope counts as a real overrun.
OVERRUN_TOLERANCE_S = 60.0
# An ambiguity whose readings differ by less than this share of the pace-weighted
# measure, and not at all in structure, is not worth interrupting for.
LOAD_IMPACT_FRACTION = 0.05

_INTENT_CODE = {
    "warmup": "WU",
    "work": "WORK",
    "recovery": "EZ",
    "cooldown": "CD",
    "technique": "TECH",
}
_CODE_INTENT = {v: k for k, v in _INTENT_CODE.items()}


@dataclass(frozen=True)
class GateResult:
    """What the gate settled: the flags (with severities), the resolved timing,
    and the canonical string the athlete confirms."""

    flags: list[ParseFlag]
    resolved: list[ResolvedSet]
    swum_seconds: float
    dead_time_seconds: int
    canonical: str
    #: The load the confirm shows, which is the one stored: the flat rate on the total, or
    #: without one on the minutes to be logged and at least the swimming (`scored_seconds`).
    #: None when the caller cannot know those minutes.
    estimated_tss: float | None
    #: The pace-weighted measure the materiality questions rest on (`pace_weighted_measure`), and
    #: what the parse eval scores: never shown, never a load.
    pace_measure: float | None

    @property
    def blocking(self) -> list[ParseFlag]:
        return [f for f in self.flags if f.severity == "blocking"]

    @property
    def asks(self) -> list[ParseFlag]:
        return [f for f in self.flags if f.severity == "ask"]

    @property
    def clean(self) -> bool:
        """No blocking failure and nothing worth asking about — the condition for
        accepting a parse without making the athlete tap."""
        return not self.blocking and not self.asks


# ── canonical form ───────────────────────────────────────────────────────────


def _parse_time(text: str) -> float:
    seconds = clock_seconds(text)
    if seconds is None:
        raise ValueError(f"not a clock time: {text!r}")
    return seconds


def normalised_timing(fields: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """``(send_off, rest)`` with the two spellings of one clock folded together.

    Rest and send-off say the same thing whenever the rep time is known:
    ``@5:15 r30`` and ``@5:15 st5:45`` describe the same wall clock. Left apart
    they make k-sample agreement treat identical timing as a disagreement, and
    make exact-match scoring punish a correct parse for choosing the other word.
    Send-off wins because it survives on its own; rest is recoverable from it by
    subtraction. With no rep time there is nothing to add, so both stand as given;
    nor with per-rep times that differ: each rep's clock is its own time plus the
    rest, so there is no single send-off (E-S138), and folding the slowest time
    would shorten every faster rep's rest. Equal per-rep times are one rep time.

    Takes a mapping rather than a ``SwimSet`` so the eval can normalise a corpus
    label — a bare dict of expected fields — through this exact rule instead of a
    second copy of it that drifts.

    A send-off makes any rest alongside it dead data, not a second fact:
    ``resolve_set`` derives rest as ``send_off - rep_seconds`` and never reads
    ``rest_seconds`` at all once a send-off is present. Rendering both would put
    a number in the canonical form that changes nothing downstream — and it did:
    samples that agreed on ``st3:10`` split on whether to also write ``r30``,
    and every one of those splits became an athlete-facing question about a
    difference that does not exist.
    """
    send_off, rest = fields.get("send_off_seconds"), fields.get("rest_seconds")
    each = fields.get("rep_seconds_each")
    rep_time = fields.get("rep_seconds")
    if each:
        rep_time = each[0] if len(set(each)) == 1 else None
    if send_off is not None:
        return send_off, None
    if rest is not None and rep_time is not None:
        return rep_time + rest, None
    return None, rest


def _head(rounds: int, reps: int, rep_distance_m: float | None) -> str:
    """The repeat dimensions and the distance: ``600m``, ``7x100m``, ``4x3x25m``."""
    dims = []
    if rounds > 1:
        dims.append(str(rounds))
    if reps > 1 or rounds > 1:
        dims.append(str(reps))
    dist = f"{rep_distance_m:g}m" if rep_distance_m else "?m"
    return "x".join([*dims, dist]) if dims else dist


def _shape(s: SwimSet) -> tuple[int, int]:
    """``(rounds, reps)`` with a one-rep round folded away.

    ``resolve_set`` flattens rounds x reps into one run of reps under one rest,
    so 2 rounds of 1 x 100 IS 2 x 100 — and samples split on which of the two to
    write. Only a real nesting, both factors above one, keeps both.
    """
    return (1, s.total_reps) if s.reps == 1 else (s.rounds, s.reps)


def set_to_canonical(s: SwimSet) -> str:
    """One set as a single lossless line.

    Carries exactly what changes a number or a set-table: intent, the two repeat
    dimensions, distance, times, send-off, rest, equipment, stroke, intensity.
    Deliberately omits the athlete's free-text label and the stated-field list —
    those cannot make the arithmetic wrong, and including them would make the
    round-trip fail on cosmetic differences.
    """
    parts = [_INTENT_CODE[s.intent], _head(s.rounds, s.reps, s.rep_distance_m)]

    if s.rep_seconds_each:
        parts.append("@" + "/".join(clock_text(v) for v in s.rep_seconds_each))
    elif s.rep_seconds is not None:
        parts.append("@" + clock_text(s.rep_seconds))
    send_off, rest = normalised_timing(s.model_dump())
    if send_off is not None:
        parts.append("st" + clock_text(send_off))
    if rest is not None:
        parts.append(f"r{int(round(rest))}")
    if s.stroke != "free":
        parts.append(f"~{s.stroke}")
    for e in sorted(s.equipment):
        parts.append(f"+{e}")
    if s.intensity:
        # A lone label reaches every rep whatever the scope says — see
        # `intensity_for`, which short-circuits on `len(labels) == 1`. So render
        # the scope that means "throughout" rather than letting a difference with
        # no downstream effect read as a structural one.
        scope = "set" if len(s.intensity) == 1 else s.intensity_scope
        parts.append("!" + "/".join(s.intensity) + f"@{scope}")
    return " ".join(parts)


def to_canonical(report: SwimReport) -> str:
    return "\n".join(set_to_canonical(s) for s in report.sets)


def set_to_agreement_form(s: SwimSet) -> str:
    """One set as the string k-sample voting compares — the structure and the
    athlete's OWN numbers, with everything the parse estimated or classified
    left out.

    The canonical form is the wrong comparator for agreement, and using it made
    Layer 1 fire on every parse in the corpus: it renders inferred durations to
    the second, so two samples that put a 600 m warm-up at 11:30 and 12:00 —
    both correct under the error budget, and indistinguishable to anything
    downstream — read as a disagreement.

    The cost of that was not merely noise. Every report carried
    ``SAMPLES_DISAGREED``, so no parse could ever be auto-accepted and the
    athlete was asked to adjudicate a question they cannot answer: they did not
    time the warm-up, which is *why* it was inferred. An ask nobody can resolve
    is pure friction, and it trains the athlete to tap past the asks that matter.

    So agreement is scored on what the athlete actually said. A grossly wrong
    inference is still caught — by the gate's plausibility band, which is
    deterministic, free, and the right layer for "that is not a speed a human
    swims". Layer 1 is for localising ambiguity in the TEXT, and spending it as
    a second implausibility detector is what made it useless at its own job.

    Classification is left out for the same reason. Intent, stroke, equipment
    and effort labels are how a sample filed the athlete's words into a closed
    vocabulary — WORK or TECH for a kick set, whether "pull" means a buoy,
    ``race`` or ``sprint`` for "all out" — and none of them moves the load, the
    rep structure or the timing, which is the gate's own test for an ask worth
    making. Compared, they were the commonest reason a parse asked first on Muse
    Spark (2026-09-25), and an intent-only split offered two options that read
    identically: options are described without an intent, and ``apply_choice``
    never applies one.
    Counting a label only when a sample marked it stated did not help — samples
    split on the marking, and when both marked it, on the word. The samples that
    agree here settle classification by majority instead (``parse_swim_report``),
    silently, the way an inferred time is settled.
    """
    parts = [_head(*_shape(s), s.rep_distance_m)]

    # Times only when the athlete gave them. No fold: the fold's inputs would
    # themselves be part-estimated, and two samples that disagree about which
    # convention the TEXT used are genuinely disagreeing about the text.
    if s.pace_is_stated:
        if s.rep_seconds_each:
            parts.append("@" + "/".join(clock_text(v) for v in s.rep_seconds_each))
        elif s.rep_seconds is not None:
            parts.append("@" + clock_text(s.rep_seconds))
    if s.send_off_seconds is not None and s.is_stated("send_off_seconds"):
        parts.append("st" + clock_text(s.send_off_seconds))
    if s.rest_seconds is not None and s.is_stated("rest_seconds"):
        parts.append(f"r{int(round(s.rest_seconds))}")
    return " ".join(parts)


def to_agreement_form(report: SwimReport) -> str:
    return "\n".join(set_to_agreement_form(s) for s in report.sets)


def agreement_option(intent: SetIntent, line: str) -> str:
    """An agreement-form line as an option the athlete can pick.

    Options go back through ``apply_choice``, which reads the canonical grammar,
    and that grammar leads with the intent code the agreement form leaves out.
    The chosen set's own code is borrowed for every option, so the options
    differ exactly where the samples did — and ``apply_choice`` ignores it.
    """
    return f"{_INTENT_CODE[intent]} {line}"


_LINE_RE = re.compile(
    r"^(?P<intent>WU|WORK|EZ|CD|TECH)\s+"
    r"(?:(?P<rounds>\d+)x)?(?:(?P<reps>\d+)x)?(?P<dist>[\d.]+|\?)m"
    r"(?P<rest_of_line>.*)$"
)


def canonical_to_set(line: str, order: int) -> SwimSet:
    """Re-parse one canonical line. Deterministic — no model involved.

    This is the round-trip's other half: if a structure cannot survive being
    written down and read back, it is not a structure we can render, compare, or
    let an athlete confirm.
    """
    m = _LINE_RE.match(line.strip())
    if not m:
        raise ValueError(f"unparseable canonical line: {line!r}")
    rounds = int(m.group("rounds") or 1)
    reps = int(m.group("reps") or 1)
    # "3x25m" means 3 reps, not 3 rounds — the renderer emits a lone dimension
    # as the rep count, so put it back where it came from.
    if m.group("rounds") and not m.group("reps"):
        rounds, reps = 1, int(m.group("rounds"))
    dist = m.group("dist")

    rep_seconds: float | None = None
    rep_seconds_each: list[float] | None = None
    send_off: float | None = None
    rest: float | None = None
    stroke: Stroke = "free"
    equipment: list[Equipment] = []
    intensity: list[IntensityLabel] = []
    scope = None

    for token in m.group("rest_of_line").split():
        if token.startswith("@"):
            values = [_parse_time(v) for v in token[1:].split("/")]
            if len(values) == 1:
                rep_seconds = values[0]
            else:
                rep_seconds_each = values
        elif token.startswith("st"):
            send_off = _parse_time(token[2:])
        elif token.startswith("r") and token[1:].isdigit():
            rest = float(token[1:])
        elif token.startswith("~"):
            stroke = token[1:]  # type: ignore[assignment]
        elif token.startswith("+"):
            equipment.append(token[1:])  # type: ignore[arg-type]
        elif token.startswith("!"):
            labels, _, scope_text = token[1:].partition("@")
            intensity = labels.split("/")  # type: ignore[assignment]
            scope = scope_text or None
        else:
            raise ValueError(f"unrecognised canonical token {token!r} in {line!r}")

    return SwimSet(
        order=order,
        label=line.strip(),
        intent=_CODE_INTENT[m.group("intent")],
        rounds=rounds,
        reps=reps,
        rep_distance_m=None if dist == "?" else float(dist),
        rep_seconds=rep_seconds,
        rep_seconds_each=rep_seconds_each,
        send_off_seconds=send_off,
        rest_seconds=rest,
        stroke=stroke,
        equipment=equipment,
        intensity=intensity,
        intensity_scope=scope,  # type: ignore[arg-type]
    )


_SCOPE_PHRASE = {"round": "each round", "rep": "each rep", "set": "throughout"}


def describe_canonical(line: str, order: int = 1) -> str:
    """One canonical line as a phrase an athlete can choose between.

    The competing readings on an ``ask`` are canonical shorthand, which is the
    right thing to COMPARE and the wrong thing to show: nobody can pick between
    ``!easy/moderate/hard@round`` and ``!easy/moderate/hard/sprint@rep``. This
    renders the same reading in the vocabulary the rest of the app uses, so the
    tap is a choice about the swim rather than about notation.

    Falls back to the raw line if it will not parse — an unreadable option is
    still better than no option.
    """
    try:
        s = canonical_to_set(line, order)
    except (ValueError, KeyError):
        return line

    dims = [str(s.rounds)] if s.rounds > 1 else []
    if s.reps > 1 or s.rounds > 1:
        dims.append(str(s.reps))
    distance = f"{s.rep_distance_m:g} m" if s.rep_distance_m else "?"
    head = " × ".join([*dims, distance]) if dims else distance

    parts = [head]
    if s.rep_seconds_each:
        parts.append("holding " + "/".join(clock_text(v) for v in s.rep_seconds_each))
    elif s.rep_seconds is not None:
        parts.append(f"holding {clock_text(s.rep_seconds)}")
    send_off, rest = normalised_timing(s.model_dump())
    if send_off is not None:
        parts.append(f"on {clock_text(send_off)}")
    elif rest is not None:
        parts.append(f"{int(round(rest))} s rest")

    tail = []
    if s.stroke != "free":
        tail.append(s.stroke)
    tail.extend(sorted(e.replace("_", " ") for e in s.equipment))
    if s.intensity:
        effort = "/".join(s.intensity)
        scope = _SCOPE_PHRASE.get(s.intensity_scope or "set", "")
        tail.append(f"{effort} {scope}".strip() if len(s.intensity) > 1 else effort)

    return " · ".join([" ".join(parts), *tail])


def apply_choice(report: SwimReport, set_order: int, option: str) -> SwimReport:
    """Replace one set's reading with the one the athlete picked.

    The option is a canonical line for that set, so the structure it names wins
    outright. Everything else is applied only when the option names it: the form
    the options come from carries a time only when the athlete stated it, and no
    classification at all, so an ABSENT value means "unchanged", never
    "cleared". Dropping the parser's inferred durations here would silently
    empty the session's load, and resetting stroke, kit and effort would turn a
    kick set into free swimming on an answer about its rep count.

    The structure is compared as a swim, not as an encoding: the options fold a
    one-rep round away (``_shape``), so a choice that names the same swim keeps
    the set's own rounds and reps, and the per-rep times sized against them.

    Re-validated rather than copied: ``model_copy`` skips validators, and
    changing the repeat dimensions can invalidate a ``rep_seconds_each`` whose
    length was tied to the old ones.
    """
    chosen = canonical_to_set(option, set_order)
    sets: list[dict] = []
    for s in report.sets:
        if s.order != set_order:
            sets.append(s.model_dump())
            continue
        dims_changed = _shape(chosen) != _shape(s)
        merged = s.model_dump()
        if dims_changed:
            # An answer that names the count is a number now: the word it may
            # have stood for is no longer the fill's to turn into one.
            merged.update({"rounds": chosen.rounds, "reps": chosen.reps, "count_word": None})
        merged["rep_distance_m"] = chosen.rep_distance_m or s.rep_distance_m
        # The grammar has no token for free, kit-less or unlabelled swimming, so
        # a default here is the option saying nothing.
        if chosen.stroke != "free":
            merged["stroke"] = chosen.stroke
        if chosen.equipment:
            merged["equipment"] = chosen.equipment
        if chosen.intensity:
            merged["intensity"] = chosen.intensity
            merged["intensity_scope"] = chosen.intensity_scope
        if chosen.rep_seconds is not None:
            merged["rep_seconds"] = chosen.rep_seconds
        if chosen.rep_seconds_each is not None:
            merged["rep_seconds_each"] = chosen.rep_seconds_each
        elif dims_changed:
            merged["rep_seconds_each"] = None
        if chosen.send_off_seconds is not None:
            merged["send_off_seconds"] = chosen.send_off_seconds
        if chosen.rest_seconds is not None:
            merged["rest_seconds"] = chosen.rest_seconds
        sets.append(merged)
    return SwimReport.model_validate({**report.model_dump(), "sets": sets})


def roundtrips(report: SwimReport) -> bool:
    """Render → re-parse → render, and require the two renderings to match."""
    first = to_canonical(report)
    try:
        reparsed = [canonical_to_set(line, i) for i, line in enumerate(first.splitlines(), start=1)]
    except (ValueError, KeyError):
        return False
    return "\n".join(set_to_canonical(s) for s in reparsed) == first


# ── checks ───────────────────────────────────────────────────────────────────


def _band_for(s: SwimSet, stated: bool) -> tuple[float, float]:
    low, high = STATED_SPEED_BAND if stated else INFERRED_SPEED_BAND
    if _FAST_EQUIPMENT.intersection(s.equipment):
        high += EQUIPMENT_BAND_SLACK
    if s.rep_distance_m is not None and s.rep_distance_m <= SHORT_REP_M:
        # A rep of 50 m or less is swum off a push, at speeds no longer rep
        # reaches: 25 m in 18 s at CSS 2:00 is 1.67x, a sprint and not a unit
        # slip (WP13). Its ceiling is the widest band, the pace-weighted measure's own cap.
        high = max(high, MAX_PLAUSIBLE_SPEED_RATIO)
    return low, high


def _severity_by_load_delta(report: SwimReport, resolved: list[ResolvedSet], set_order: int) -> Severity:
    """Is an out-of-band pace worth the athlete's attention, or is it noise? Judged on the
    pace-weighted measure: the flat load would never move, and a misread pace never be asked.

    The alternate reading is the one the ladder would have produced had the model
    said nothing about this set's pace — so the question becomes "does believing
    the impossible number change the answer versus falling back to the default?".

    The load usually moves through DURATION rather than intensity: 2000 m at
    2:30 is only ~14 TSS once the intensity is capped, but the same 2000 m at a
    plausible pace takes half an hour and scores ~45. Capping the intensity alone
    would therefore have hidden this behind a plausible-looking number, which is
    exactly why the cap is a backstop and this is the check.
    """
    baseline = pace_weighted_measure(report, resolved)
    stripped = []
    for s in report.sets:
        if s.order == set_order:
            s = s.model_copy(update={
                "rep_seconds": None,
                "rep_seconds_each": None,
                "stated": [f for f in s.stated if f not in ("rep_seconds", "rep_seconds_each")],
            })
        stripped.append(s)
    alternate = report.model_copy(update={"sets": stripped})
    alt = pace_weighted_measure(alternate, resolve_report(alternate))
    if baseline is None or alt is None:
        return "ask"  # cannot prove it is harmless
    return "ask" if abs(alt - baseline) > max(baseline, alt) * LOAD_IMPACT_FRACTION else "info"


def _pace_checks(report: SwimReport, resolved: list[ResolvedSet]) -> list[ParseFlag]:
    """Every rep's speed against a CSS-relative band, and each set's labelled
    efforts against each other.

    The band catches the failure a language model cannot feel: a unit slip. "Avg
    pace 1:21" attached to a 25 instead of a 100 is a 4× error that reads
    perfectly fluently.
    """
    flags: list[ParseFlag] = []
    css = report.css_seconds_per_100m
    by_order = {s.order: s for s in report.sets}
    for rs in resolved:
        source = by_order[rs.order]
        if css is not None:
            css_speed = 100.0 / css
            for rep in rs.reps:
                speed = rep.speed_ms
                if speed is None:
                    continue
                ratio = speed / css_speed
                low, high = _band_for(source, rep.pace_is_stated)
                if low <= ratio <= high:
                    continue
                is_work = rs.intent in ("work", "technique")
                flags.append(
                    ParseFlag(
                        code="PACE_IMPLAUSIBLE",
                        set_order=rs.order,
                        # A stated work pace out of band is almost always a unit
                        # slip and must not reach the record or CSS. Everything else is
                        # judged on what it does to the session's measure — NOT on
                        # whether the value was inferred. Provenance already had
                        # its say when it chose which band to apply; spending it
                        # a second time here is what let "2000 m in 2:30" score
                        # 573 TSS as a mere `info`. The premise that an inferred
                        # pace "barely moves the answer" comes from the error
                        # budget, which is about wrong guesses at *plausible*
                        # swimming — and out of band is where that stops holding.
                        severity=(
                            "blocking"
                            if (rep.pace_is_stated and is_work)
                            else _severity_by_load_delta(report, resolved, rs.order)
                        ),
                        message=(
                            f"rep {rep.rep_index} of {source.label!r} implies "
                            f"{ratio:.2f}× CSS speed, outside {low:.2f}–{high:.2f}"
                        ),
                    )
                )
                break  # one flag per set is enough to make the point

        # Relative efforts inside one set must actually be ordered: an easier label's rep is
        # never faster than a harder one's. Only across ranks: labels that share one (threshold,
        # hard and race, E-S162) say nothing about which is faster.
        ordered = [(r.intensity, r.duration_s) for r in rs.reps if r.intensity and r.distance_m]
        distinct = {label: dur for label, dur in ordered}
        if len(distinct) > 1 and len({r.distance_m for r in rs.reps}) == 1:
            by_effort = sorted(distinct.items(), key=lambda kv: EFFORT_RANK[kv[0]])
            if any(
                EFFORT_RANK[easier] < EFFORT_RANK[harder] and easier_s < harder_s
                for easier, easier_s in by_effort
                for harder, harder_s in by_effort
            ):
                flags.append(
                    ParseFlag(
                        code="INTENSITY_NOT_MONOTONE",
                        set_order=rs.order,
                        severity="ask",
                        message=(
                            f"{source.label!r}: harder reps are not faster "
                            f"({', '.join(f'{k} {v:.0f}s' for k, v in by_effort)})"
                        ),
                    )
                )
    return flags


def _structural_checks(report: SwimReport) -> list[ParseFlag]:
    flags: list[ParseFlag] = []
    for s in report.sets:
        if s.send_off_seconds is not None:
            work = s.rep_seconds or (max(s.rep_seconds_each) if s.rep_seconds_each else None)
            if work is not None and s.send_off_seconds < work:
                flags.append(
                    ParseFlag(
                        code="SEND_OFF_BELOW_WORK",
                        set_order=s.order,
                        severity="blocking",
                        message=(
                            f"{s.label!r}: send-off {clock_text(s.send_off_seconds)} is shorter than "
                            f"the {clock_text(work)} rep — one of the two was misread"
                        ),
                    )
                )
        if report.pool_length_m and s.rep_distance_m:
            if abs(s.rep_distance_m % report.pool_length_m) > 1e-6:
                flags.append(
                    ParseFlag(
                        code="DISTANCE_NOT_POOL_MULTIPLE",
                        set_order=s.order,
                        severity="ask",
                        message=(
                            f"{s.label!r}: {s.rep_distance_m:g} m is not a multiple of the "
                            f"{report.pool_length_m} m pool"
                        ),
                    )
                )
        # Provenance, not presence: the parser FILLS an unstated pace with its
        # coaching estimate, so an absent flag would hide every inferred set.
        stated_pace = s.pace_is_stated
        if not stated_pace:
            flags.append(
                ParseFlag(
                    code="PACE_NOT_STATED",
                    set_order=s.order,
                    severity="info",
                    message=f"{s.label!r}: no time given — duration is a coaching estimate",
                )
            )
        if s.total_reps > 1 and s.rest_seconds is None and s.send_off_seconds is None:
            flags.append(
                ParseFlag(
                    code="REST_NOT_STATED",
                    set_order=s.order,
                    severity="info",
                    message=f"{s.label!r}: no rest or send-off given",
                )
            )
    return flags


def _envelope_checks(report: SwimReport, swum: float) -> tuple[list[ParseFlag], int]:
    """The one-directional reconciliation, plus the dead-time residual.

    And the large-gap question, which breaks the fill sized count toward (D36).
    The fill hands breaks the athlete mentioned whatever time the sets leave
    (`swim_fill`), so a set they never wrote down would vanish into them: the
    time is in ``swum`` as rest, yet nobody accounted for it any more than for
    dead time. Past the same share, the same question.
    """
    if report.total_minutes is None:
        return (
            [
                ParseFlag(
                    code="TOTAL_UNSTATED",
                    severity="info",
                    message="no total time given — the minutes already logged or planned stand, dead time unknown",
                )
            ],
            0,
        )
    envelope = report.total_minutes * 60.0
    if swum > envelope + OVERRUN_TOLERANCE_S:
        over = swum - envelope
        # A filled report already had its easy parts sped up as far as their zone
        # allows (`swim_fill`), so the culprit is a count or a time it was given.
        culprit = (
            "even with the parts filled in from your words as fast as their effort allows — "
            "a count, a time or the total was misread"
            if report.fill_version is not None
            else "a send-off, rep count or rep time was misread"
        )
        return (
            [
                ParseFlag(
                    code="OVERRUNS_ENVELOPE",
                    severity="blocking",
                    message=(
                        f"the sets add up to {clock_text(swum)}, {clock_text(over)} more than the "
                        f"stated {report.total_minutes} min — {culprit}"
                    ),
                )
            ],
            0,
        )
    dead = int(round(max(0.0, envelope - swum)))
    breaks = sum(s.break_after_seconds or 0.0 for s in report.sets)
    flags: list[ParseFlag] = []
    if dead + breaks > envelope * LARGE_DEAD_TIME_FRACTION:
        if not breaks:
            gap = f"{clock_text(dead)} of the session is unaccounted for"
        elif dead < OVERRUN_TOLERANCE_S:
            # Beside sized breaks, dead time is the fill's rounding: not worth a word.
            gap = f"the breaks fill {clock_text(breaks)} of the session"
        else:
            gap = f"the breaks fill {clock_text(breaks)} of the session and {clock_text(dead)} is unaccounted for"
        flags.append(
            ParseFlag(
                code="LARGE_DEAD_TIME",
                severity="ask",
                message=f"{gap} — was there a set you didn't write down?",
            )
        )
    return flags, dead


def _fill_checks(report: SwimReport) -> list[ParseFlag]:
    """The fill's promise to meet a stated total distance, checked where it ran.

    Only a filled report is held to it. A written-out swim whose sets miss a
    distance the athlete also wrote is gated as it always was: asking there would
    change the verdict on swims nothing was filled into.
    """
    if report.fill_version is None or report.total_distance_m is None:
        return []
    swum_m = report.distance_m
    if abs(swum_m - report.total_distance_m) < 0.5:
        return []
    return [
        ParseFlag(
            code="TOTAL_DISTANCE_UNMET",
            severity="ask",
            message=(
                f"the sets add up to {swum_m:,.0f} m, not the {report.total_distance_m:,} m you gave — "
                "the counts and distances filled in from your words could not be fitted to it"
            ),
        )
    ]


# ── severity by impact ───────────────────────────────────────────────────────


def _alternate_reading(report: SwimReport, flag: ParseFlag) -> SwimReport | None:
    """The competing reading of an ambiguity, built mechanically.

    Only the two ambiguities with a derivable alternate are handled: nesting
    (swap the repeat dimensions) and intensity scope (round ↔ rep). Anything else
    returns None and falls back to a conservative severity.
    """
    if flag.set_order is None:
        return None
    sets = list(report.sets)
    index = next((i for i, s in enumerate(sets) if s.order == flag.set_order), None)
    if index is None:
        return None
    s = sets[index]
    if flag.code == "AMBIGUOUS_REPEAT_NESTING":
        if s.rounds == s.reps:
            return None
        # rep_seconds_each is sized against one dimension; dropping it keeps the
        # alternate constructible and does not affect the comparison.
        sets[index] = s.model_copy(update={"rounds": s.reps, "reps": s.rounds, "rep_seconds_each": None})
    elif flag.code == "AMBIGUOUS_INTENSITY_PATTERN":
        if not s.intensity or s.intensity_scope is None:
            return None
        flipped = "rep" if s.intensity_scope == "round" else "round"
        sets[index] = s.model_copy(update={"intensity_scope": flipped})
    else:
        return None
    return report.model_copy(update={"sets": sets})


def _structure_signature(resolved: list[ResolvedSet]) -> tuple:
    """What the set-table draws and the adherence comparator aligns against."""
    return tuple(
        (rs.order, len(rs.reps), tuple(round(r.duration_s, 1) for r in rs.reps)) for rs in resolved
    )


def _severity_by_impact(report: SwimReport, flag: ParseFlag, baseline_measure: float | None) -> Severity:
    """Ask only when the readings actually differ — in load or in structure.

    A load-neutral difference still earns the tap when it changes the structure:
    4 rounds of 3 and 3 rounds of 4 draw a different set-table and align
    differently against a plan, even when the TSS is identical.
    """
    alternate = _alternate_reading(report, flag)
    if alternate is None:
        # Nothing mechanical to compare. A unit ambiguity moves distance and must
        # be asked; an unknown word usually names equipment and does not.
        return "ask" if flag.code == "UNIT_AMBIGUOUS" else "info"

    base_resolved = resolve_report(report)
    alt_resolved = resolve_report(alternate)
    if _structure_signature(base_resolved) != _structure_signature(alt_resolved):
        return "ask"
    alt_measure = pace_weighted_measure(alternate, alt_resolved)
    if baseline_measure and alt_measure is not None:
        if abs(alt_measure - baseline_measure) > baseline_measure * LOAD_IMPACT_FRACTION:
            return "ask"
    return "info"


# ── the gate ─────────────────────────────────────────────────────────────────


def run_gate(report: SwimReport, logged_minutes: float | None = None) -> GateResult:
    """Validate a parsed report and settle its timing. Pure, free, no model.
    ``logged_minutes`` are the ones the write would book without a stated total: they reach
    the load shown and nothing else.

    The returned flags REPLACE any severity the model asserted on its own
    ambiguity flags — the model reports what it was unsure about, the gate
    decides whether that uncertainty is worth an athlete's attention.
    """
    resolved = resolve_report(report)
    swum = swum_seconds(resolved)
    envelope_flags, dead = _envelope_checks(report, swum)

    settled = report.model_copy(update={"dead_time_seconds": dead})
    baseline_measure = pace_weighted_measure(settled, resolved)

    flags: list[ParseFlag] = []
    for flag in report.flags:
        # Gate-owned codes never arrive from the model; re-derive them below.
        if flag.code in ("AMBIGUOUS_REPEAT_NESTING", "AMBIGUOUS_INTENSITY_PATTERN", "UNKNOWN_TERM", "UNIT_AMBIGUOUS"):
            flags.append(
                flag.model_copy(update={"severity": _severity_by_impact(settled, flag, baseline_measure)})
            )
        elif flag.code == "SAMPLES_DISAGREED":
            # Independent reads split on this set. That is a question by
            # construction — the impact test cannot settle it, because the
            # competing readings are whole alternative parses rather than two
            # branches of one. Always an ask, so a contested parse can never be
            # auto-accepted as clean.
            flags.append(flag.model_copy(update={"severity": "ask"}))
    flags.extend(_structural_checks(report))
    flags.extend(_pace_checks(settled, resolved))
    flags.extend(envelope_flags)
    flags.extend(_fill_checks(report))

    if not roundtrips(report):
        flags.append(
            ParseFlag(
                code="CANONICAL_ROUNDTRIP_FAILED",
                severity="blocking",
                message="the parsed structure cannot be written down and read back unchanged",
            )
        )

    minutes = report.total_minutes or logged_minutes
    return GateResult(
        flags=flags,
        resolved=resolved,
        swum_seconds=swum,
        dead_time_seconds=dead,
        canonical=to_canonical(report),
        estimated_tss=swim_load(scored_seconds(minutes, report, resolved)) if minutes else None,
        pace_measure=baseline_measure,
    )
