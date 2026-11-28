"""The swim-report parse — an athlete's written set description in,
validated structure out.

One bounded extraction call, no tools, no agentic loop. It rides
``accounting.tracked_message`` — the bounded transport, not the agent harness — so
parse cost lands in ``llm_cost_events`` under the consumer label ``"swim:parse"``.

The model is chosen by ``settings.swim_parse_model``, a provider-qualified ref, and
this module never learns which vendor answered. The escalation model is a separate
setting and may name a different provider: a second opinion from another vendor is
strictly more information than a bigger model in the same family.

Two things make this a model rather than a regex:

**Notation is human.** ``st. 2:00`` is a send-off, ``5:15 pr 300m`` is Danish for
per, and "Poul boy" is a pull buoy written phonetically. Athletes write on
whiteboards, not in grammars.

**The unstated numbers need coaching judgment.** Most sets carry no time, and
the athlete does not care: it is easy swimming either way. But *something* has to
put a duration on 600 m of warm-up, and a CSS offset formula is bad at it — handed
"CSS 1:20" it says 1:38/100 for an athlete who swims 2:00. A model that knows what
CSS 1:20 implies gets close enough that the residual error moves under 4 % of
the session's pace-weighted measure. That judgment is the reason this call exists.

**What the athlete left vague is transcribed, not invented.** A count left to a
word ("a lot of 25s"), a part with no distance ("easy swimming for the rest"),
breaks without a length and the stated totals are recorded as such; the
deterministic fill (``analytics/swim_fill.py``) completes the sets after the vote,
so no sample can guess a number the others then disagree with.

Everything the model produces is then checked by
``analytics/swim_report_gate.py``, which is free, deterministic, and does not
believe a word of it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from traen.clock_text import clock_text
from traen.config import get_settings
from traen.db.errors import safe_text
from traen.llm.accounting import tracked_message
from traen.schemas.swim_report import (
    Equipment,
    IntensityLabel,
    ModelFlagCode,
    ParseFlag,
    ParserStamp,
    SetIntent,
    StatedField,
    Stroke,
    SwimReport,
    SwimSet,
)
from traen.timezone import utc_stamp

logger = structlog.get_logger(__name__)

CONSUMER = "swim:parse"
PROMPT_REVISION = 5

SYSTEM_PROMPT = """\
You are an experienced swim coach reading an athlete's training-group whiteboard \
notes and recording what they swam. The response schema is enforced for you — \
spend your attention on reading the notation correctly, not on formatting.

HOW TO SAY WHAT THE ATHLETE ACTUALLY TOLD YOU
Each set has a `stated` list naming the fields whose value came from the athlete. \
A number you worked out yourself is simply absent from that list — there is no \
marker to write for it. Never name a field you estimated: `stated` is what makes a \
number eligible to reset the athlete's training zones.

1. NEVER invent a number the athlete gave for a work set. If they stated a pace, \
a rep time, a send-off or a rest, use exactly that and name the field in `stated`.

2. DO fill in the times they left out, as a coach would, and leave those fields out of \
`stated`. Most sets carry no time and the athlete does not care — it is easy \
swimming either way. Use their CSS and the context (distance, effort word, \
equipment, where it sits in the session) to give a realistic number. Work from \
THEIR CSS, never from a pace that sounds about right — take their CSS pace per \
100 m and multiply it:
    warm-up, cool-down, loosening between sets .... CSS pace x 1.35 to 1.5
    steady / aerobic / continuous / "distance" .... CSS pace x 1.1 to 1.25
    threshold, CSS effort, "hard" repeats ......... CSS pace x 1.0
    short fast reps and sprints .................. CSS pace x 0.8 to 0.95
So for a CSS of 1:20 per 100 m, a warm-up runs about 1:50-2:00 per 100 and a \
steady continuous swim about 1:28-1:40 per 100. A round-sounding 2:30 per 100 is \
not an answer for that athlete at any intent — it is more than 1.85x their CSS \
pace. Steady or aerobic swimming is a WORK set, not a warm-up: pacing it like one \
understates both the time and the load. Short reps are swum far faster than long \
ones whatever the effort word says: "easy" on a 25 in a speed set is nothing like \
"easy" on a 600 warm-up.

3. `rep_seconds` IS A DURATION, NEVER A PACE. It is how long ONE rep takes, in \
seconds. A pace is per 100 m, so convert it before writing it down:
    rep_seconds = pace_per_100_seconds * rep_distance_m / 100
    "6x50, avg 0:41"          -> rep_distance_m 50,   rep_seconds 41
    "3x800 holding 12:20"     -> rep_distance_m 800,  rep_seconds 740
    "1200 steady at 1:45/100" -> reps 1, rep_distance_m 1200, rep_seconds 1260
A single continuous swim is ONE rep: reps 1, and rep_seconds is the time for the \
WHOLE distance, not the time for 100 m of it. Check every set before you write it: \
rep_seconds / rep_distance_m * 100 is the pace per 100 m. If that comes out far \
faster than anyone could swim, you have put a pace in a duration field. This check \
only catches gross errors — it is a bound, not a target. A real inferred pace sits \
near the athlete's CSS, per rule 2, nowhere near the edge of the possible.

4. Send-off vs rest — one clock, two conventions, and never both at once. \
"st. 2:00", "on 2:00", "off 2:00", "every 2:00" is a SEND-OFF: reps leave on that \
clock interval, so rest is whatever is left after the swim. Set `send_off_seconds` \
and leave `rest_seconds` at -1. "30 sec rest", "30 sek pause" is REST: it follows \
each rep. Set `rest_seconds` and leave `send_off_seconds` at 0. Never silently \
convert one into the other, and never fill both for the same set — the rest is \
already implied by the send-off, and stating it twice is not extra information.
A send-off also BOUNDS the rep time — stated or inferred — because a rep cannot \
take longer than the clock it leaves on. It disambiguates a stated pace: "8x200 \
off 3:20, avg 2:55" must be 2:55 per rep, since 2:55 per 100 would be 5:50 for a \
200 and the set could not fit. And it caps an inferred one: if the time you were \
going to write is longer than the send-off, it is wrong — the athlete made the \
interval, so pick a rep time inside it.

5. Nesting. In "3x4x25" one factor is rounds and the other is reps. An intensity \
list usually tells you which: three labels over "3x4x25" means 4 rounds of 3 reps, \
one label per rep. When the athlete spells it out ("3 rounds of 4x50"), rounds is 3 \
and reps is 4 and there is nothing to be unsure about. A plain "3x400" has no outer \
repeat at all: reps 3, rounds 1. Commit to a reading, and flag it only when the \
text genuinely leaves it open.

6. Record the reps the athlete wrote, and no others. A distance with no multiplier \
is ONE rep of that distance: "1000 warm up" is reps 1 and rep_distance_m 1000 — not \
10x100, however the athlete probably swam it. Splitting a continuous swim into \
invented reps fabricates a set-table they never described. A count given as a WORD \
is not a number: write reps 1 and the word in count_word — "a few" is few, "some" or \
"several" is some, "a lot of" or "many" is many. A part with no distance ("easy \
swimming in between") is rep_distance_m 0, with rep_seconds 0 unless the athlete \
timed it. Never turn a word into a number: what you leave open is filled in \
downstream from the athlete's totals, and marked as an estimate.

7. Record a stated total as given: total_minutes for the time, total_distance_m for \
the distance ("2 km in total" is 2000). Never stretch or squeeze a set to make it add \
up: what you left open is fitted to the totals downstream, and a session that adds \
up short is normal — minutes nobody records, a coach explaining a set. When the \
athlete says they took breaks or pauses without saying how long, set breaks true; a \
coach talking is not a break. But the swimming you time can never add up to MORE \
than the stated total. If your times overrun it, one of them is wrong, and the usual \
culprit is an inferred pace set far too slow.

8. rep_seconds_each carries the per-rep times within ONE round, when each rep of a \
round has its own time. Otherwise use rep_seconds.

9. Flag only what you were genuinely unsure about, giving both readings in options: \
AMBIGUOUS_REPEAT_NESTING, AMBIGUOUS_INTENSITY_PATTERN, UNKNOWN_TERM, UNIT_AMBIGUOUS. \
Severity is decided downstream by how much the readings actually differ — do not set \
it, and do not flag things you are confident about.
"""


class SwimParseError(RuntimeError):
    """No schema-valid parse survived, including the escalation attempt."""


class SwimParseUnavailableError(SwimParseError):
    """Nothing REACHED the model: every sample and the escalation died in transport
    (a provider outage, an exhausted retry budget, a network that was not there).

    Distinct from its parent on purpose. A plain ``SwimParseError`` means the model
    read the text and produced nothing valid, and the honest advice is to reword;
    this one means nothing was read at all, rewording changes nothing, and the
    right response is to try again later — which the job runner does, bounded, on
    the athlete's behalf.
    """


class SwimParseTruncatedError(SwimParseError):
    """The reply stopped at the output ceiling before the report closed.

    A reasoning model pays for its hidden reasoning out of the same ceiling as the
    answer, so a ceiling too small for the effort yields NOTHING: Muse Spark at
    ``xhigh`` spent every one of 8 000 tokens reasoning on both production parses of
    2026-09-14, and the athlete was told to reword a session nothing was wrong with.
    This is the budget failing, not the text — rewording cannot fix it, and another
    try can, so the job hands it back rather than failing it.
    """


#: A sample that came back but could not be used — a refusal, an empty structured
#: reply, a reply cut off at the ceiling, or a reply the schema rejected. Everything
#: else a sample raises is the transport failing to deliver one at all.
_BAD_OUTPUT = (SwimParseError, ValidationError)


def _unusable(exc: Exception) -> str:
    """What a log line or a raised error says of a sample in ``_BAD_OUTPUT``. A
    ``SwimParseError``'s text is this module's own; a ``ValidationError``'s quotes the input it
    refused, the model's echo of the athlete's words, so only its error count is said (as
    ``shoe_pick`` does). Neither the athlete's text nor the model's prose reaches a log."""
    if isinstance(exc, ValidationError):
        return f"the reply did not validate ({exc.error_count()} error(s))"
    return str(exc)

#: Called after each completed sample with (done, total). ``total`` grows by one when
#: the escalation attempt is added, so a caller showing "n of m" stays truthful.
ProgressCallback = Callable[[int, int], Awaitable[None]]


def build_user_prompt(text: str, *, css_seconds_per_100m: float | None, constants: str | None) -> str:
    """The athlete's text plus what makes the inference sharp: their CSS and
    their own constants.

    Constants are per-athlete (their easy pace, their habitual send-offs, their
    notation). No production caller passes any today (the athlete wiki they came from
    is retired; the swim-parse eval passes them). Nothing global goes in here — a table of
    paces baked into the prompt would be one athlete's numbers imposed on
    everyone.
    """
    parts = []
    if css_seconds_per_100m:
        # Rounded before it is split: 119.6 s is 2:00, never 1:60 (BH-65).
        parts.append(f"Athlete CSS: {clock_text(css_seconds_per_100m)} per 100 m.")
    else:
        parts.append(
            "Athlete CSS: unknown — infer conservatively, and leave every time out of `stated`."
        )
    if constants:
        parts.append(f"Known habits and notation for this athlete:\n{constants}")
    parts.append(f"Swim description:\n<<<\n{text.strip()}\n>>>")
    return "\n\n".join(parts)


# The constrained models' docstrings are part of the schema the model is sent, and
# that schema has a grammar budget (`tests/traen/llm/test_swim_schema_contract.py`),
# so each says only what the model needs; why it is shaped so is said here.
#
# ParsedFlag is narrower than `ParseFlag` on both axes, and both matter. The code
# vocabulary is the four the model may raise, not the gate's codes — a model able
# to emit OVERRUNS_ENVELOPE could assert a deterministic finding it never
# computed. And there is no `severity`: that is the gate's to compute from what
# the competing readings actually differ by.
class ParsedFlag(BaseModel):
    """An ambiguity met in the text."""

    model_config = ConfigDict(extra="forbid")

    code: ModelFlagCode
    message: str = Field(min_length=1, max_length=400)
    set_index: int = Field(
        ge=0,
        le=40,
        description="1-based position in `sets`; use 0 when the flag applies to the whole report",
    )
    options: list[str] = Field(
        max_length=4,
        description="competing readings; use an empty list when there are none",
    )


# ParsedSwimSet is deliberately narrower than `SwimSet`: no `order` (position
# decides it, so a duplicated index cannot fail the parse for a reason the athlete
# could not act on) and none of the fields the system owns rather than the model:
# provenance of the report itself, the frozen CSS, dead time, and what the fill
# supplies (`estimated`, a break after a set).
#
# The bounds stay on the fields. The SDK moves them into the schema's
# descriptions, so the model is *told* the valid range, and `messages.parse`
# validates the response back through this model, so the range is *enforced*.
class ParsedSwimSet(BaseModel):
    """One set as the athlete wrote it."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=120, description="the athlete's own line, verbatim")
    intent: SetIntent
    rounds: int = Field(ge=1, le=50, description="outer repeat; use 1 when there is no outer repeat")
    reps: int = Field(ge=1, le=100, description="inner repeat; use 1 for a single swim")
    count_word: Literal["none", "few", "some", "many"] = Field(
        description="the count when it is a word, not a number ('a lot' is many); 'none' when it is a number",
    )
    rep_distance_m: float = Field(
        ge=0,
        le=10_000,
        description="distance per rep in metres; use 0 when absent",
    )
    rep_seconds: float = Field(
        ge=0,
        le=7_200,
        description=(
            "DURATION of one rep in seconds, never a pace: pace_per_100 * rep_distance_m / 100. "
            "For one continuous swim it is the whole swim's time. Use 0 when absent"
        ),
    )
    rep_seconds_each: list[float] = Field(
        max_length=100,
        description="per-rep durations in seconds within ONE round; empty list when absent",
    )
    send_off_seconds: float = Field(
        ge=0,
        le=7_200,
        description="seconds of the clock interval reps depart on; 0 when absent; never set with rest_seconds",
    )
    rest_seconds: float = Field(
        ge=-1,
        le=3_600,
        description=(
            "seconds of pause after each rep; -1 when absent, 0 = explicitly none; "
            "never set with send_off_seconds"
        ),
    )
    stroke: Stroke = Field(description="stroke used; use 'free' when it is unstated")
    equipment: list[Equipment] = Field(
        max_length=6,
        description="equipment used; use an empty list when none was stated",
    )
    intensity: list[IntensityLabel] = Field(
        max_length=100,
        description="effort labels; use an empty list when none was stated",
    )
    intensity_scope: Literal["none", "round", "rep", "set"] = Field(
        description="what each intensity label addresses; use 'none' when no scope was stated",
    )
    stated: list[StatedField] = Field(
        max_length=8,
        description="the fields on THIS set whose value the athlete actually stated",
    )

    @model_validator(mode="after")
    def validate_sentinels(self) -> "ParsedSwimSet":
        """Keep absent values grammar-cheap without weakening Python validation."""
        if -1 < self.rest_seconds < 0:
            raise ValueError("rest_seconds must be -1 or non-negative")
        if any(seconds <= 0 or seconds > 7_200 for seconds in self.rep_seconds_each):
            raise ValueError("rep_seconds_each values must be positive and at most 7,200 seconds")
        return self


class ParsedSwimReport(BaseModel):
    """The whole constrained response — the model's entire job."""

    model_config = ConfigDict(extra="forbid")

    pool_length_m: int = Field(
        ge=0,
        le=100,
        description="pool length in metres; use 0 when absent",
    )
    total_minutes: int = Field(
        ge=0,
        le=600,
        description="stated total time in minutes; use 0 when absent",
    )
    total_distance_m: int = Field(
        ge=0,
        le=20_000,
        description="stated total distance in metres; use 0 when absent",
    )
    breaks: bool = Field(description="true when breaks or pauses are mentioned without a length")
    sets: list[ParsedSwimSet] = Field(min_length=1, max_length=40)
    flags: list[ParsedFlag] = Field(
        max_length=40,
        description="ambiguities encountered; use an empty list when there were none",
    )

    @model_validator(mode="after")
    def validate_sentinels(self) -> "ParsedSwimReport":
        if 0 < self.pool_length_m < 10:
            raise ValueError("pool_length_m must be 0 or between 10 and 100")
        return self


def _to_report(parsed: ParsedSwimReport, *, text: str, css: float | None) -> SwimReport:
    """Widen the model's output into the full contract.

    ``messages.parse`` has already validated the object against
    :class:`ParsedSwimReport`, so this only adds what the system owns rather than
    the model: the verbatim text, the frozen CSS, and ``order`` stamped from
    position.

    And it drops the one number the model has no business giving: a rep count
    beside a count it recorded as a word. That number is a guess (the athlete
    said "a lot"), and kept it would make samples that read the same word split
    on the guesses they wrote beside it. The fill supplies the count.
    """
    sets = [
        SwimSet(
            order=i,
            label=s.label,
            intent=s.intent,
            rounds=s.rounds,
            reps=1 if s.count_word != "none" else s.reps,
            count_word=None if s.count_word == "none" else s.count_word,
            rep_distance_m=s.rep_distance_m or None,
            rep_seconds=s.rep_seconds or None,
            rep_seconds_each=(s.rep_seconds_each or None) if s.count_word == "none" else None,
            send_off_seconds=s.send_off_seconds or None,
            rest_seconds=None if s.rest_seconds < 0 else s.rest_seconds,
            stroke=s.stroke,
            equipment=s.equipment,
            intensity=s.intensity,
            intensity_scope=None if s.intensity_scope == "none" else s.intensity_scope,
            stated=s.stated,
        )
        for i, s in enumerate(parsed.sets, start=1)
    ]
    return SwimReport(
        text=text,
        sets=sets,
        pool_length_m=parsed.pool_length_m or None,
        total_minutes=parsed.total_minutes or None,
        total_distance_m=parsed.total_distance_m or None,
        breaks=parsed.breaks,
        css_seconds_per_100m=css,
        flags=[
            ParseFlag(
                code=f.code,
                message=f.message,
                set_order=f.set_index or None,
                options=f.options or None,
            )
            for f in parsed.flags
        ],
    )


async def _one_sample(
    prompt: str, *, subject: str, model_ref: str, client=None
) -> ParsedSwimReport:
    """One bounded, schema-constrained call — on whichever provider ``model_ref`` names.

    No tools, no loop, no agent harness — this is an extraction, so it gets the
    transport an extraction deserves. Both providers constrain generation to the schema
    and validate the reply, so there is no JSON to extract and no repair retry:
    a malformed shape is not something the model can emit.
    """
    settings = get_settings()
    result = await tracked_message(
        consumer=CONSUMER,
        subject=subject,
        model_ref=model_ref,
        effort=settings.swim_parse_effort,
        system=SYSTEM_PROMPT,
        prompt=prompt,
        output_format=ParsedSwimReport,
        max_tokens=settings.swim_parse_max_tokens,
        client=client,
    )
    if result.refusal:
        # A refusal is not a malformed parse — the call succeeded and the model declined —
        # and the error says so. It is one lost sample like any other: a run whose every
        # sample is lost still tries the stronger model once. The refusal's prose is the
        # model's: it stays out of the error, which a log line quotes (``_unusable``).
        raise SwimParseError(f"model refused the parse (stop={result.stop_reason})")
    if result.parsed is None:
        if result.truncated:
            raise SwimParseTruncatedError(
                "reply stopped at the output ceiling before the report closed "
                f"(stop={result.stop_reason}, max_tokens={settings.swim_parse_max_tokens})"
            )
        raise SwimParseError(f"model returned no structured output (stop={result.stop_reason})")
    return result.parsed


def _classification(report: SwimReport) -> tuple:
    """How each set was classified — what ``to_agreement_form`` leaves out.

    Voted on among the samples that agree on structure and numbers, so the
    report returned carries the majority's reading of words nobody is asked to
    settle. A lone label renders as one scope whatever was declared, the rule
    ``set_to_canonical`` applies, so the vote does not split on a difference
    with no effect.
    """
    return tuple(
        (
            s.intent,
            s.stroke,
            tuple(sorted(s.equipment)),
            tuple(s.intensity),
            "set" if len(s.intensity) == 1 else s.intensity_scope,
        )
        for s in report.sets
    )


def _disagreement_flags(chosen: SwimReport, forms: list[str]) -> list[ParseFlag]:
    """Turn cross-sample disagreement into flags the gate and athlete can act on.

    Recording an agreement *ratio* is not enough: a report the samples split on
    carries no flag of its own, so the gate finds nothing to object to and the
    read-back auto-accepts a reading we know was contested. The whole point of
    sampling k times is that the disagreement **localises** — so diff the
    agreement forms line by line and raise one flag per contested set, carrying
    the competing readings as the options the athlete picks between.

    ``forms`` are ``to_agreement_form`` strings, not canonical ones: a
    disagreement is only worth surfacing when the samples read the athlete's own
    words differently. See that function for what a canonical comparison cost.
    """
    from traen.analytics.swim_report_gate import agreement_option, to_agreement_form

    winner = to_agreement_form(chosen)
    losers = [c for c in forms if c != winner]
    if not losers:
        return []
    winner_lines = winner.splitlines()
    flags: list[ParseFlag] = []
    for index, line in enumerate(winner_lines, start=1):
        alternatives = {
            other[index - 1]
            for other in (c.splitlines() for c in losers)
            if len(other) == len(winner_lines) and other[index - 1] != line
        }
        if not alternatives:
            continue
        intent = chosen.sets[index - 1].intent
        flags.append(
            ParseFlag(
                code="SAMPLES_DISAGREED",
                set_order=index,
                message=(
                    f"independent reads of this set disagreed: {line!r} vs "
                    + ", ".join(repr(a) for a in sorted(alternatives))
                ),
                options=[agreement_option(intent, o) for o in [line, *sorted(alternatives)][:4]],
            )
        )
    if not flags:
        # The split was structural (a different number of sets), so no single
        # line owns it — one report-level flag rather than a silent pass.
        flags.append(
            ParseFlag(
                code="SAMPLES_DISAGREED",
                message=(
                    f"independent reads produced {len(set(forms))} different "
                    "structures for this session"
                ),
            )
        )
    return flags


async def parse_swim_report(
    text: str,
    *,
    subject: str,
    css_seconds_per_100m: float | None = None,
    constants: str | None = None,
    samples: int | None = None,
    client=None,
    progress: ProgressCallback | None = None,
) -> SwimReport:
    """Parse one description into a validated (but not yet gated) report.

    Takes ``samples`` independent parses and returns the modal one, scoring
    agreement on the agreement form — structure and the athlete's stated numbers.
    Where the samples disagree, the disagreement localises the ambiguity to a
    specific set — which is what the gate then turns into a question, and it
    costs nothing to compute. How the sets were classified is voted on among the
    samples that agree and never asked about, so the one returned carries the
    majority's intent, stroke, kit and effort labels.

    The first sample runs ALONE and the rest run together. Alone first, because
    the k samples share one prompt and a provider's prefix cache is written by
    the first request to carry it — fired all at once, every sample would miss
    the cache and pay full input rate (the breakpoint the Anthropic driver sets
    exists for exactly this loop). Together after, because a serial run of
    highest-effort samples was the bulk of a wait that outlived the browser.

    ``progress`` is awaited after each completed sample with ``(done, total)``,
    so a caller can show how far along a long parse is; the escalation, when it
    happens, is reported as one more step.

    Raises :class:`SwimParseError` when nothing schema-valid survives, including
    an escalation to a stronger model, and its subclass
    :class:`SwimParseUnavailableError` when the reason is that no attempt reached
    the model at all. The caller must still run the report through
    ``analytics.swim_report_gate.run_gate`` before writing it.

    ``client`` injects the Messages-API client, so tests drive the sampling,
    agreement and escalation paths against scripted responses without a key and
    without spending tokens.
    """
    from traen.analytics.swim_report_gate import to_agreement_form

    settings = get_settings()
    n = max(1, samples if samples is not None else settings.swim_parse_samples)
    prompt = build_user_prompt(text, css_seconds_per_100m=css_seconds_per_100m, constants=constants)

    reports: list[SwimReport] = []
    transport_failures = 0
    bad_outputs = 0
    truncations = 0
    done = 0

    async def _sample(model_ref: str, total: int) -> SwimReport | None:
        nonlocal transport_failures, bad_outputs, truncations, done
        report: SwimReport | None = None
        try:
            raw = await _one_sample(prompt, subject=subject, model_ref=model_ref, client=client)
            report = _to_report(raw, text=text, css=css_seconds_per_100m)
        except _BAD_OUTPUT as exc:  # a lost vote the model is responsible for
            bad_outputs += 1
            if isinstance(exc, SwimParseTruncatedError):
                truncations += 1
            logger.warning("swim parse sample unusable", error_type=type(exc).__name__, error=_unusable(exc))
        except Exception as exc:  # noqa: BLE001 — a lost vote the transport is responsible for
            transport_failures += 1
            logger.warning("swim parse sample failed", error=safe_text(exc))
        done += 1
        if progress is not None:
            await progress(done, total)
        return report

    first = await _sample(settings.swim_parse_model, n)
    if first is not None:
        reports.append(first)
    if n > 1:
        tail = [asyncio.ensure_future(_sample(settings.swim_parse_model, n)) for _ in range(n - 1)]
        try:
            outcomes = await asyncio.gather(*tail)
        except BaseException:
            # A cancel (or a progress callback that says the job is gone) must
            # take the in-flight siblings down with it. gather() propagates the
            # first exception and leaves the others running to completion,
            # spending on a parse nobody will read — so cancel them by hand and
            # wait for them to go before letting the exception out.
            for task in tail:
                task.cancel()
            await asyncio.gather(*tail, return_exceptions=True)
            raise
        reports.extend(o for o in outcomes if o is not None)

    model_used = settings.swim_parse_model
    repaired = False
    escalated = False
    if not reports:
        # Every cheap sample failed. One attempt on a stronger model beats losing
        # the athlete's log, and the stamp records that it happened.
        repaired = True
        escalated = True
        model_used = settings.swim_parse_escalation_model
        try:
            raw = await _one_sample(prompt, subject=subject, model_ref=model_used, client=client)
            reports.append(_to_report(raw, text=text, css=css_seconds_per_100m))
        except SwimParseError:
            raise
        except ValidationError as exc:  # a bound the schema could not express
            raise SwimParseError(f"escalated parse was not valid: {_unusable(exc)}") from exc
        except Exception as exc:  # noqa: BLE001 — the transport, one last time
            if bad_outputs == 0:
                raise SwimParseUnavailableError(
                    f"no attempt reached the model ({transport_failures + 1} transport failures): "
                    f"{safe_text(exc)}"
                ) from exc
            if truncations == bad_outputs:
                # Every reply that came back was cut off at the ceiling; the text was
                # never the problem, so the failure must not read as if it were.
                raise SwimParseTruncatedError(
                    "every reply stopped at the output ceiling and the escalation failed in transport: "
                    f"{safe_text(exc)}"
                ) from exc
            raise SwimParseError(f"escalated parse failed: {safe_text(exc)}") from exc
        finally:
            done += 1
            if progress is not None:
                await progress(done, n + 1)

    forms = [to_agreement_form(r) for r in reports]
    # `max` keeps the first of equal counts, so a tie goes to the sample that ran
    # first, not to the iteration order of a set, which Python salts per process.
    winner_form = max(forms, key=forms.count)
    agreement = forms.count(winner_form) / len(forms)
    agreeing = [r for r, form in zip(reports, forms) if form == winner_form]
    readings = [_classification(r) for r in agreeing]
    chosen = agreeing[readings.index(max(readings, key=readings.count))]

    return chosen.model_copy(
        update={
            "flags": chosen.flags + _disagreement_flags(chosen, forms),
            "parser": ParserStamp(
                model=model_used,
                prompt_revision=PROMPT_REVISION,
                parsed_at=utc_stamp(),
                agreement=round(agreement, 3),
                samples=len(forms),
                repaired=repaired,
                escalated=escalated,
            )
        }
    )
