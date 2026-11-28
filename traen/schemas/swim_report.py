"""The swim report — an athlete's written set description as structured data.

Watch data in a pool is unreliable (missed walls, invented laps, optical HR
through water), but the athlete read the important numbers off the pace clock.
This is the contract that turns their description into the same artifacts a
device sync produces.

Three ideas carry the whole design:

**Provenance per field, not per session.** Each set records which of its numbers
the athlete actually stated; everything else the parse fills is a coaching
estimate. Only a stated work pace may ever anchor a threshold.

**An intensity-weighted error budget.** Being 14 % wrong about an easy warm-up
pace moves under 4 % of the session's pace-weighted measure; being wrong about a
threshold set's pace moves a third of it and re-prices the athlete's zones. So the inferred rung is
allowed to be approximate, and the stated rung is not allowed to be invented.

**Dead time is real and unrecoverable.** A coached swim contains minutes nobody
records — the coach explaining the set, the walk to find paddles. It is reported
as itself (``dead_time_seconds``) and never smeared into the sets to make a
total come out right.

**A vague description is filled, and says so.** When the athlete leaves a count
to a word, a part without a distance, or breaks without a length, the parse
records what is missing (``count_word``, a ``None`` distance, ``breaks``) and the
deterministic fill (``analytics/swim_fill.py``) completes the sets against the
stated totals. Every number it supplies is named in the set's ``estimated``,
and ``fill_version`` says which rules supplied them.

Design: ``wiki/data-pipeline.md``, "Swim reports"; the original spec is
``b5ff3d60:wiki/history/design-specs/2026-07-27-swim-report-parsing-design.md``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Which fields the athlete actually stated. Everything else the parse fills is a
# coaching estimate.
#
# This was a three-way stated/derived/inferred map keyed by field name. Two
# things killed that: nothing downstream ever asked for more than the binary
# (the gate's band, the bout's confidence, the threshold rule all ask only "did
# the athlete say this?"), and as a 7-field object of nullable enums it was the
# single largest contributor to a constrained-decoding grammar the API refused
# to compile. One array of a closed vocabulary says the same thing.
StatedField = Literal[
    "rep_distance_m",
    "rep_seconds",
    "rep_seconds_each",
    "send_off_seconds",
    "rest_seconds",
    "intensity",
    "equipment",
    "stroke",
]

# What the athlete was doing. Mirrors the plan schema's swim `activity`
# vocabulary so a parsed set and a planned step speak the same language.
Stroke = Literal["free", "back", "breast", "fly", "im", "kick", "pull", "drill", "mixed"]

Equipment = Literal["paddles", "pull_buoy", "fins", "board", "snorkel", "band", "parachute"]

# Coarse effort labels, as athletes actually write them. Deliberately not zones:
# "easy/moderate/hard" is what appears on a whiteboard.
IntensityLabel = Literal["recovery", "easy", "moderate", "hard", "sprint", "threshold", "race"]

SetIntent = Literal["warmup", "work", "recovery", "cooldown", "technique"]

# A count the athlete gave as a word ("a few", "some", "a lot of"). The fill turns
# it into a number by one fixed table (`swim_fill.COUNT_FOR_WORD`).
CountWord = Literal["few", "some", "many"]

# The numbers the fill can supply on a set. Disjoint from `stated` by validation:
# a number is the athlete's, the parse's estimate, or the fill's, never two.
EstimatedField = Literal[
    "reps",
    "rep_distance_m",
    "rep_seconds",
    "rep_seconds_each",
    "rest_seconds",
    "break_after_seconds",
]

Severity = Literal["blocking", "ask", "info"]

# Flag vocabulary. Model-raised codes report an ambiguity the text genuinely
# carries; gate-raised codes are deterministic findings over the parsed numbers.
# What the MODEL may raise: an ambiguity the text genuinely carries. Kept as its
# own alias so the constrained schema offers these four and not the gate's
# vocabulary — a model that could emit OVERRUNS_ENVELOPE could assert a
# deterministic finding it never computed.
ModelFlagCode = Literal[
    "AMBIGUOUS_REPEAT_NESTING",
    "AMBIGUOUS_INTENSITY_PATTERN",
    "UNKNOWN_TERM",
    "UNIT_AMBIGUOUS",
]

FlagCode = Literal[
    # raised by the model (see ModelFlagCode)
    "AMBIGUOUS_REPEAT_NESTING",
    "AMBIGUOUS_INTENSITY_PATTERN",
    "UNKNOWN_TERM",
    "UNIT_AMBIGUOUS",
    # raised by the gate
    "SAMPLES_DISAGREED",
    "PACE_NOT_STATED",
    "REST_NOT_STATED",
    "DISTANCE_NOT_POOL_MULTIPLE",
    "SEND_OFF_BELOW_WORK",
    "PACE_IMPLAUSIBLE",
    "INTENSITY_NOT_MONOTONE",
    "OVERRUNS_ENVELOPE",
    "LARGE_DEAD_TIME",
    "TOTAL_UNSTATED",
    "TOTAL_DISTANCE_UNMET",
    "CANONICAL_ROUNDTRIP_FAILED",
]


class ParseFlag(BaseModel):
    """One finding about the parse — an ambiguity the model met, or a check the
    gate failed.

    ``severity`` is assigned by the gate, never by the model: an ambiguity earns
    the athlete's attention only when the competing readings actually differ in
    the pace-weighted measure or in structure. See ``analytics/swim_report_gate.py``.
    """

    model_config = ConfigDict(extra="forbid")

    code: FlagCode
    message: str = Field(min_length=1, max_length=400)
    set_order: int | None = None
    severity: Severity = "info"
    # Competing readings the athlete can pick between, for an ambiguity flag.
    options: list[str] | None = Field(default=None, max_length=4)


class SwimSet(BaseModel):
    """One line of the athlete's description.

    The two repeat dimensions are deliberately explicit. ``3x4x25`` is ambiguous
    in isolation, and which factor is the round and which is the rep changes the
    set-table and the adherence alignment even when it leaves load untouched —
    so the parser commits to a reading and the gate decides whether it is worth
    asking about.
    """

    model_config = ConfigDict(extra="forbid")

    order: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=120)  # the athlete's own line
    intent: SetIntent
    rounds: int = Field(default=1, ge=1, le=50)  # outer repeat
    reps: int = Field(default=1, ge=1, le=100)  # inner repeat
    rep_distance_m: float | None = Field(default=None, gt=0, le=10_000)
    rep_seconds: float | None = Field(default=None, gt=0, le=7_200)
    send_off_seconds: float | None = Field(default=None, gt=0, le=7_200)
    rest_seconds: float | None = Field(default=None, ge=0, le=3_600)
    stroke: Stroke = "free"
    equipment: list[Equipment] = Field(default_factory=list, max_length=6)
    # One label per rep (or per round — see `intensity_scope`); empty when the
    # athlete said nothing about effort.
    intensity: list[IntensityLabel] = Field(default_factory=list, max_length=100)
    intensity_scope: Literal["round", "rep", "set"] | None = None
    # Per-rep times when the athlete gave each one ("25 @0:23 / 0:21 / 0:19").
    # Length must match whichever dimension `intensity_scope` addresses.
    rep_seconds_each: list[float] | None = Field(default=None, max_length=100)
    stated: list[StatedField] = Field(default_factory=list, max_length=8)
    note: str | None = Field(default=None, max_length=200)
    # The count as the athlete gave it when it was a word; `reps` then holds the
    # fill's number for it (1 before the fill). None: the count was a number.
    count_word: CountWord | None = None
    # Rest after the set's last rep: this set's share of breaks the athlete
    # mentioned without a length. Only the fill writes it.
    break_after_seconds: float | None = Field(default=None, gt=0, le=18_000)
    # The numbers on this set the fill supplied (`analytics/swim_fill.py`).
    estimated: list[EstimatedField] = Field(default_factory=list, max_length=6)

    def is_stated(self, field: str) -> bool:
        """Did the athlete say this, or did the parse estimate it?"""
        return field in self.stated

    def is_estimated(self, field: str) -> bool:
        """Did the fill supply this number to meet the athlete's totals?"""
        return field in self.estimated

    @property
    def pace_is_stated(self) -> bool:
        """Whichever way the time was given, was it the athlete's number?

        ``rep_seconds_each`` is how coach-inferred per-rep times arrive (the
        0:23/0:21/0:19 of a 25s speed set the athlete never timed), so it must be
        asked about separately — treating it as measured would give an estimate a
        stated pace's tight band, high bout confidence, and eligibility to anchor
        CSS.
        """
        if self.rep_seconds_each is not None:
            return self.is_stated("rep_seconds_each")
        return self.is_stated("rep_seconds")

    @property
    def total_reps(self) -> int:
        return self.rounds * self.reps

    @property
    def distance_m(self) -> float:
        return (self.rep_distance_m or 0.0) * self.total_reps

    @model_validator(mode="after")
    def check_shape(self) -> "SwimSet":
        if overlap := set(self.estimated) & set(self.stated):
            # A stated number the fill claims would be reset by the next fill.
            raise ValueError(f"a field cannot be both stated and estimated: {sorted(overlap)}")
        if self.rep_seconds_each is not None:
            if not self.rep_seconds_each:
                raise ValueError("rep_seconds_each must not be empty when present")
            if any(v <= 0 for v in self.rep_seconds_each):
                raise ValueError("rep_seconds_each values must be positive")
            if len(self.rep_seconds_each) not in (self.reps, self.total_reps):
                raise ValueError(
                    "rep_seconds_each must have one entry per rep "
                    f"({self.reps}) or per total rep ({self.total_reps}), "
                    f"got {len(self.rep_seconds_each)}"
                )
        if self.intensity and self.intensity_scope is None:
            # Infer rather than reject. The label count almost always settles it,
            # and throwing away an otherwise-good parse over a missing field the
            # data implies is the gate over-reaching — it exists to bound the
            # model's judgment, not to fail it on a formality.
            count = len(self.intensity)
            if count == 1:
                self.intensity_scope = "set"
            elif count == self.reps:
                self.intensity_scope = "rep"
            elif count == self.rounds:
                self.intensity_scope = "round"
            else:
                self.intensity_scope = "rep"  # cycles across reps
        return self


class ParserStamp(BaseModel):
    """What produced this parse — so a regression can be traced to a model or a
    prompt revision rather than guessed at."""

    model_config = ConfigDict(extra="forbid")

    model: str
    prompt_revision: int = 1
    parsed_at: str  # ISO-8601 UTC
    # Fraction of independent samples that agreed on the agreement form — the
    # structure and the athlete's stated numbers (k-sample agreement). 1.0 =
    # unanimous. None when only one sample was taken.
    agreement: float | None = Field(default=None, ge=0.0, le=1.0)
    samples: int = Field(default=1, ge=1, le=9)
    repaired: bool = False  # a schema-repair retry was needed
    escalated: bool = False  # the primary tier failed and a larger model was used


class SwimReport(BaseModel):
    """The athlete's verbatim description plus the structure parsed out of it.

    Frozen into ``RawActivity.raw_data`` at log time — never re-parsed. An LLM
    call inside the transformer would make ``traen db retransform``
    non-deterministic and billable; the *structure* is frozen and the laps and
    sets re-derive from it. The load does not read it: it is the flat rate on
    the whole stated time (``traen/swim_load.py``).
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4_000)  # verbatim, never rewritten
    sets: list[SwimSet] = Field(min_length=1, max_length=40)
    pool_length_m: int | None = Field(default=None, ge=10, le=100)
    total_minutes: int | None = Field(default=None, gt=0, le=600)  # stated envelope
    total_distance_m: int | None = Field(default=None, gt=0, le=20_000)  # stated distance
    # The athlete mentioned breaks or pauses without saying how long.
    breaks: bool = False
    # The fill rules (`swim_fill.FILL_VERSION`) that supplied this report's
    # estimated numbers; None when it supplied none.
    fill_version: int | None = Field(default=None, ge=1)
    # The residual between the stated envelope and the swimming: no set's time.
    # It is inside the stated total, so it counts in the swim's load like every
    # other minute of it (`traen/swim_load.py`). With no total there is none, and
    # the load counts at least the swimming (`swim_report.scored_seconds`).
    dead_time_seconds: int = Field(default=0, ge=0, le=18_000)
    # CSS in seconds per 100 m, resolved through the threshold pipeline at log
    # time and frozen here so the transformer stays pure and DB-free.
    css_seconds_per_100m: float | None = Field(default=None, gt=20, le=300)
    flags: list[ParseFlag] = Field(default_factory=list, max_length=40)
    parser: ParserStamp | None = None
    confirmed: bool = False

    @property
    def distance_m(self) -> float:
        return sum(s.distance_m for s in self.sets)

    @model_validator(mode="after")
    def check_orders(self) -> "SwimReport":
        orders = [s.order for s in self.sets]
        if orders != sorted(orders) or len(set(orders)) != len(orders):
            raise ValueError("set orders must be unique and ascending")
        return self
