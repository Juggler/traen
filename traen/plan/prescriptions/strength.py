"""Pydantic models for strength session prescriptions in plan files.

Ported from app/schemas/sessions/strength.py. Serialization is snake_case
throughout (no camelCase alias_generator) — see prescriptions/__init__.py
for the full design rationale.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.enums import SportType
from traen.schemas.plan_vocabulary import KEY_SESSION_LINK_DESC, KeySessionLink
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

_PLAN_CONFIG = ConfigDict(
    extra="forbid",
    populate_by_name=True,
)


class StrengthRepsRange(BaseModel):
    model_config = _PLAN_CONFIG

    min: int | None = None
    max: int | None = None


class StrengthDose(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["reps", "time"]
    sets: int | None = None
    reps: StrengthRepsRange | None = None
    seconds: float | None = None
    tempo: str | None = None
    rest_after_item_seconds: float | None = None
    side: Literal["bilateral", "each_side", "alternating"]


class StrengthEffortTarget(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["rpe", "rir"]
    min: float | None = None
    max: float | None = None
    note: str | None = None


class StrengthLoadPrescription(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["kg", "lb", "bodyweight", "assisted"]
    min: float | None = None
    max: float | None = None
    note: str | None = None


class StrengthBlockItem(BaseModel):
    model_config = _PLAN_CONFIG

    type: Literal["exercise", "note"]
    title: str
    subtitle: str | None = None
    instructions: str | None = None
    cue: str | None = None
    equipment: list[str] | None = None
    program_exercise_id: str | None = None
    prescription_id: str | None = None
    garmin_category: str | None = None
    garmin_exercise_name: str | None = None
    dose: StrengthDose | None = None
    load_prescription: StrengthLoadPrescription | None = None
    effort_target: StrengthEffortTarget | None = None
    stop_condition: str | None = None
    regression: str | None = None
    priority: Literal["must_do", "nice_to_have"]


class StrengthBlockFormat(BaseModel):
    model_config = _PLAN_CONFIG

    kind: Literal["straight_sets", "circuit", "flow", "superset", "cooldown"]
    rounds: int | None = None
    rest_between_rounds_seconds: float | None = None


class StrengthBlock(BaseModel):
    model_config = _PLAN_CONFIG

    block_type: Literal["warmup", "main", "accessory", "finisher", "cooldown"]
    title: str
    summary: str | None = None
    format: StrengthBlockFormat
    items: list[StrengthBlockItem]


class StrengthGeneralInfo(BaseModel):
    model_config = _PLAN_CONFIG

    title: str
    purpose: str
    workout_type: Literal[
        "full_body",
        "upper",
        "lower",
        "push",
        "pull",
        "hypertrophy",
        "strength",
        "power",
        "endurance",
        "mobility",
        "rehab",
        "mixed",
    ]
    estimated_duration_minutes: float
    equipment_needed: list[str]
    difficulty: int = Field(ge=1, le=10)
    estimated_tss: float | None = Field(default=None, ge=0)
    key_session: KeySessionLink | None = Field(default=None, description=KEY_SESSION_LINK_DESC)


class StrengthProgramContext(BaseModel):
    model_config = _PLAN_CONFIG

    program_id: str
    slot_key: Literal["A", "B", "C", "microdose", "primer"]
    week_number: int
    prescription_ids: list[str]


class StrengthSession(BaseModel):
    model_config = _PLAN_CONFIG

    description: str
    general_info: StrengthGeneralInfo
    program_context: StrengthProgramContext | None = None
    blocks: list[StrengthBlock]


def resolve_strength_tss(general_info: "StrengthGeneralInfo | dict") -> float:
    """The strength session's load number: the authored ``estimated_tss`` when
    set, else ``duration_h × DURATION_FALLBACK_TSS_PER_HOUR[STRENGTH]``, the rate a
    recorded strength session with no heart-rate anchor scores (E-S94).

    Accepts either the model or its snake_case dump (the forecast estimator and
    the completion bridge both call this — one source of truth for the number).
    Computed at read time: a write stores only an authored ``estimated_tss``, so a
    strength session stored without one follows the table. Rows written before
    2026-11-21 may hold the old frozen 40/h default; they keep it, also through a
    copy that echoes it back (rewriting them is a production write).
    """
    if isinstance(general_info, StrengthGeneralInfo):
        tss = general_info.estimated_tss
        minutes = general_info.estimated_duration_minutes
    else:
        tss = general_info.get("estimated_tss")
        minutes = general_info.get("estimated_duration_minutes") or 0.0
    if tss is not None:
        return float(tss)
    return max(0.0, float(minutes) / 60.0 * DURATION_FALLBACK_TSS_PER_HOUR[SportType.STRENGTH])


#: The strength load ``put_sessions`` froze into every prescription that stated none until
#: issue 829: ``round(minutes / 60 × this, 1)``. A legacy value only, never a live rate (the
#: live one is ``tss.DURATION_FALLBACK_TSS_PER_HOUR[STRENGTH]``, E-S94).
LEGACY_FROZEN_STRENGTH_TSS_PER_HOUR = 40.0

#: When the code that stopped freezing it merged: #854, 2026-11-21 11:14:18 +01:00 (commit
#: 441fd29). A load set on a plan row before this may be the frozen default; one set later is
#: only what its author stated, so an equal number there is authored. The deploy followed
#: the merge by minutes; a load set in between by the old code reads as authored, the safe
#: side (it keeps the number it shows).
LEGACY_FROZEN_UNTIL = dt.datetime(2026, 11, 21, 10, 14, 18, tzinfo=dt.timezone.utc)


def matches_legacy_default(tss: float | None, minutes: float | None) -> bool:
    """Whether ``tss`` equals the pre-829 default on ``minutes``, the arithmetic alone. A stored
    past or done row holding it stays as stored (``coach/write/put.py::keep_legacy_strength_tss``)."""
    if tss is None or minutes is None:
        return False
    return float(tss) == round(float(minutes) / 60.0 * LEGACY_FROZEN_STRENGTH_TSS_PER_HOUR, 1)


def is_legacy_frozen_tss(tss: float | None, minutes: float | None, set_at: str | dt.datetime | None) -> bool:
    """Whether a plan row's ``tss`` is the pre-829 frozen default, not an authored load: it
    matches the default (:func:`matches_legacy_default`) when set on its row before
    :data:`LEGACY_FROZEN_UNTIL`. ``set_at`` is when that value was set on the row (ISO text, or
    a datetime: ``sync/manual.py::_strength_load_set_at`` reads it from the revision history); a
    row without one predates the history and counts as before."""
    if not matches_legacy_default(tss, minutes):
        return False
    if set_at is None:
        return True
    when = set_at if isinstance(set_at, dt.datetime) else dt.datetime.fromisoformat(set_at)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when < LEGACY_FROZEN_UNTIL


def executed_strength_tss(general_info: "StrengthGeneralInfo | dict", set_at: str | dt.datetime | None) -> float:
    """The load a tick of this planned strength session freezes (``sync/manual.py::_planned_load``):
    :func:`resolve_strength_tss`, except that a legacy frozen default set before 829
    (:func:`is_legacy_frozen_tss`; ``set_at`` is when the value was set) counts as no
    authored load, so a session done scores the live rate (the 11-23 read survey: past ticks kept
    40/h; ``traen db refreeze-strength`` re-freezes them)."""
    if isinstance(general_info, StrengthGeneralInfo):
        tss, minutes = general_info.estimated_tss, general_info.estimated_duration_minutes
    else:
        tss, minutes = general_info.get("estimated_tss"), general_info.get("estimated_duration_minutes")
    if is_legacy_frozen_tss(tss, minutes, set_at):
        return resolve_strength_tss({"estimated_duration_minutes": minutes})
    return resolve_strength_tss(general_info)


# ─── Structural duration estimate ────────────────────────────────────────────
#
# Strength is the one sport whose planned minutes are NOT derived from the
# structure: `derive_duration_into` (traen/coach/derived.py) recomputes run, bike
# and swim from their flattened bouts and leaves strength/other alone, because a
# `blocks` tree carries no time axis. So `estimated_duration_minutes` on a
# strength session is whatever the authoring agent typed — and agents typed it
# systematically LOW. They count the seconds under the bar and forget that the
# rest between sets and the walk-and-reload between exercises is most of the
# clock: eight exercises at four sets is over an hour of standing around before
# a single rep is lifted.
#
# The model below is deliberately CRUDE and stated in whole numbers, because its
# job is not to predict the session — it is to make the author's own arithmetic
# visible to them. Four charges, nothing else:
#
#   work        the time under tension the dose DECLARES: a timed set costs its
#               `dose.seconds`; a rep set that declares both `dose.reps` and a
#               `dose.tempo` costs reps x the tempo's seconds-per-rep. A dose
#               that declares neither is costed a DEFAULT (doubled for
#               `each_side`, which is two bouts of work, not one)
#   set-up      a flat charge per set — unrack, get into position, re-set. Never
#               declared by anything in the tree; always this estimator's guess
#   rest        the declared `dose.rest_after_item_seconds` between two sets of
#               the same exercise, or a default where the author declared none
#   transition  a flat minute BETWEEN exercises — racking, walking, loading
#
# Every constant is a floor rather than a mean, so the estimate under-reads a
# real session slightly. That asymmetry is on purpose: this number is only ever
# used to accuse an author of underestimating, and it should never be the
# optimistic side of that argument.
#
# TWO totals come out, and the difference between them is the whole point
# (issue #261). `minutes` is the estimate — declared facts PLUS the defaults and
# allowances above. `declared_minutes` is the structural MINIMUM: only the work
# and rest the tree actually states. The first is a judgment about gym friction;
# the second is arithmetic on the author's own numbers, and it is the only one a
# hard refusal may be argued from on the under side. The estimate used to charge
# a flat minute for a set of five reps at a declared 1-0-1-0 — six times the
# declared work — and then refuse the write for "needing" the difference.

#: Time under tension charged to a set of reps whose dose declares no `tempo`
#: (or no `reps`): five to twelve reps at an ordinary cadence. A DEFAULT, not a
#: reading — the structure did not say, and this is the estimator guessing.
STRENGTH_REP_SET_WORK_SECONDS: float = 40.0

#: Unrack, get into position, chalk, re-set, put it down. Charged on EVERY set,
#: timed or repped, declared or not, because no field in the tree declares it —
#: it is pure friction and it is always this estimator's own guess. Read the
#: declared timing without it and the model would under-read a well-declared
#: session badly enough to start refusing it from the OTHER side, which is the
#: trade this fix exists to avoid making.
STRENGTH_SET_SETUP_SECONDS: float = 20.0

#: The floor a single rep may be costed at, however fast the declared tempo. A
#: tempo of "0-0-0-0" or "X-0-X-0" reads as zero seconds of work; a rep still
#: takes about a second, and without this floor a degenerate tempo string would
#: be a way to author unlimited free work.
STRENGTH_MIN_REP_SECONDS: float = 1.0

#: Rest charged between two sets of the same exercise when the author declared
#: none. Endurance-athlete strength work rests 60-180 s between sets and this is
#: the middle of it. Declaring `dose.rest_after_item_seconds` REPLACES the
#: default — which is the whole nudge: the way to be charged your own rest is to
#: prescribe it, and a prescribed rest is a fact the athlete and the Garmin
#: export both get, so shrinking the number is a real coaching decision rather
#: than a way to win an argument with the estimator.
STRENGTH_DEFAULT_REST_SECONDS: float = 90.0

#: Rack the bar, change the plates, walk to the next station, re-set. Charged
#: once BETWEEN exercises (n-1 times), never after the last one — the tail
#: already ends the session.
STRENGTH_TRANSITION_SECONDS: float = 60.0

#: Formats whose items ROTATE — the athlete cycles the list and repeats it,
#: rather than finishing each exercise before starting the next. Their between-
#: set gap is the block's `rest_between_rounds_seconds`, charged once per round
#: gap; charging it per item per round would over-count a six-station circuit by
#: the better part of ten minutes and manufacture false accusations.
_ROTATING_FORMATS = frozenset({"circuit", "superset", "flow"})


class StrengthDurationEstimate(BaseModel):
    """A structure-derived floor for how long a strength session takes.

    ``undeclared_rest`` names what was charged the default instead of a
    prescription: an exercise title for a multi-set item with no
    ``dose.rest_after_item_seconds``, and ``"<block title> (between rounds)"``
    for a multi-round rotating block with no ``rest_between_rounds_seconds``.
    ``undeclared_timing`` names the same thing for WORK: an exercise whose dose
    states neither ``seconds`` nor a ``reps``/``tempo`` pair, so its time under
    tension was charged :data:`STRENGTH_REP_SET_WORK_SECONDS` instead of read.
    """

    model_config = _PLAN_CONFIG

    minutes: float = Field(ge=0)
    #: The DEFENSIBLE STRUCTURAL MINIMUM: the part of ``minutes`` that rests on
    #: nothing but declared facts — declared time under tension plus declared
    #: rest. It excludes every charge this estimator invents (the default work
    #: seconds, the per-set set-up, the default rest, the transitions), so it can
    #: never exceed what the tree actually says, and it is therefore the only
    #: total a hard "this session does not fit" refusal may be argued from.
    declared_minutes: float = Field(ge=0)
    #: Time under tension — declared where declared, defaulted where not.
    work_minutes: float = Field(ge=0)
    #: The per-set set-up allowance. Always heuristic; never declared.
    setup_minutes: float = Field(ge=0)
    rest_minutes: float = Field(ge=0)
    transition_minutes: float = Field(ge=0)
    exercise_count: int = Field(ge=0)
    set_count: int = Field(ge=0)
    undeclared_rest: list[str] = Field(default_factory=list)
    undeclared_timing: list[str] = Field(default_factory=list)
    #: Exercises carrying no `dose` at all. These are charged one floor minute so
    #: the total stays a floor, but the charge is a FABRICATION, not a reading —
    #: the structure simply does not say how long they take. Any caller about to
    #: argue that a session is SHORTER than its authored duration must check this
    #: is zero first: a warm-up of undosed mobility items is real work loosely
    #: expressed, and accusing its author of padding the clock would be arguing
    #: from a number the tree never supplied. The reverse direction is safe —
    #: under-costing can only ever understate a shortfall.
    undosed_exercise_count: int = Field(default=0, ge=0)


def _positive_int(*candidates: object, default: int = 1) -> int:
    """First candidate that reads as a positive int, else ``default``."""
    for value in candidates:
        if value is None:
            continue
        try:
            parsed = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if parsed > 0:
            return parsed
    return default


def _declared_reps(dose: dict) -> int | None:
    """The rep count this dose commits to, or None.

    ``min`` is the commitment — a range of 8-12 promises eight — and ``max``
    stands in only when it is the single number the author gave.
    """
    reps = dose.get("reps")
    if not isinstance(reps, dict):
        return None
    for key in ("min", "max"):
        value = reps.get(key)
        if value is None:
            continue
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None
    return None


def _tempo_seconds_per_rep(tempo: object) -> float | None:
    """Seconds one rep takes at this declared tempo, or None if it does not read
    as one.

    The served notation is the conventional three or four phases —
    eccentric-pause-concentric-pause, ``"3-0-1-0"`` — with ``X`` for "as fast as
    possible". ``X`` is charged NOTHING and the per-rep floor
    (:data:`STRENGTH_MIN_REP_SECONDS`) is what keeps the total honest, so a
    fast-concentric prescription can never cost less than a rep takes.

    Anything else — prose, two phases, an empty phase (which is how a leading
    minus sign reads) — is not a declaration this estimator will read, and the
    caller falls back to the default rather than guessing at what was meant.
    """
    if not isinstance(tempo, str):
        return None
    parts = [part.strip() for part in re.split(r"[-/:]", tempo.strip())]
    if not 3 <= len(parts) <= 4 or not all(parts):
        return None
    total = 0.0
    for part in parts:
        if part.lower() == "x":
            continue
        try:
            value = float(part)
        except ValueError:
            return None
        if value < 0:
            return None
        total += value
    return max(total, STRENGTH_MIN_REP_SECONDS)


def _set_work_seconds(dose: dict) -> tuple[float, bool]:
    """(seconds of time under tension in ONE set, whether the dose DECLARED it).

    Declared means the tree states the number rather than this estimator
    guessing it: a timed set's own ``seconds``, or a rep set's ``reps`` count at
    its own ``tempo``. Those two are the SAME fact expressed two ways and must
    cost the same — five reps at ``1-0-1-0`` is ten seconds however it is
    written, and charging the rep form a flat minute for it is what let one
    declaration be refused while its timed twin was accepted (issue #261).

    Everything else falls back to :data:`STRENGTH_REP_SET_WORK_SECONDS`, which
    is a default and is reported as one.
    """
    work: float | None = None
    if dose.get("mode") == "time":
        seconds = dose.get("seconds")
        if seconds is not None:
            try:
                parsed = float(seconds)
            except (TypeError, ValueError):
                parsed = 0.0
            if parsed > 0:
                work = parsed
    else:
        reps = _declared_reps(dose)
        per_rep = _tempo_seconds_per_rep(dose.get("tempo"))
        if reps is not None and per_rep is not None:
            work = reps * per_rep
    declared = work is not None
    if work is None:
        work = STRENGTH_REP_SET_WORK_SECONDS
    # `each_side` prescribes the reps PER SIDE, so the set is worked twice.
    # `alternating` is one bout of alternating reps and is charged once.
    return (work * 2.0 if dose.get("side") == "each_side" else work), declared


def _set_setup_seconds(dose: dict) -> float:
    """The set-up allowance for ONE set — doubled for `each_side`, which is set
    up twice. Never declared by anything in the tree."""
    if dose.get("side") == "each_side":
        return STRENGTH_SET_SETUP_SECONDS * 2.0
    return STRENGTH_SET_SETUP_SECONDS


def _rest_between_sets(dose: dict) -> tuple[float, bool]:
    """(seconds of rest between two sets, whether the author declared it)."""
    declared = dose.get("rest_after_item_seconds")
    if declared is None:
        return STRENGTH_DEFAULT_REST_SECONDS, False
    try:
        return max(0.0, float(declared)), True
    except (TypeError, ValueError):
        return STRENGTH_DEFAULT_REST_SECONDS, False


def estimate_strength_duration(
    prescription: "StrengthSession | dict",
) -> StrengthDurationEstimate:
    """Cost the session's ``blocks`` tree in work + set-up + rest + transitions,
    keeping the DECLARED part of that total separately.

    Accepts the model or its snake_case dump (validation holds the model; the
    write path holds the raw dict) — one source of truth for the number.
    ``note`` items and empty blocks cost nothing; a session with no exercise at
    all returns an all-zero estimate, which the callers read as "nothing to
    time" rather than as "zero minutes".
    """
    if isinstance(prescription, StrengthSession):
        blocks = prescription.model_dump().get("blocks") or []
    else:
        blocks = prescription.get("blocks") or []

    work_seconds = 0.0
    declared_work_seconds = 0.0
    setup_seconds = 0.0
    rest_seconds = 0.0
    declared_rest_seconds = 0.0
    exercise_count = 0
    undosed_count = 0
    set_count = 0
    undeclared: list[str] = []
    untimed: list[str] = []

    def _title(item: dict) -> str:
        return item.get("title") or "(untitled exercise)"

    for block in blocks:
        if not isinstance(block, dict):
            continue
        fmt = block.get("format") or {}
        items = [
            item
            for item in (block.get("items") or [])
            if isinstance(item, dict) and (item.get("type") or "exercise") == "exercise"
        ]
        if not items:
            continue
        exercise_count += len(items)
        undosed_count += sum(1 for item in items if not item.get("dose"))

        if fmt.get("kind") in _ROTATING_FORMATS:
            rounds = _positive_int(fmt.get("rounds"))
            round_work = 0.0
            round_declared_work = 0.0
            round_setup = 0.0
            round_rest = 0.0
            round_declared_rest = 0.0
            for item in items:
                dose = item.get("dose") or {}
                sets = _positive_int(dose.get("sets"))
                work, timed = _set_work_seconds(dose)
                round_work += sets * work
                if timed:
                    round_declared_work += sets * work
                else:
                    untimed.append(_title(item))
                round_setup += sets * _set_setup_seconds(dose)
                gap, declared = _rest_between_sets(dose)
                round_rest += max(0, sets - 1) * gap
                if declared:
                    round_declared_rest += max(0, sets - 1) * gap
                elif sets > 1:
                    undeclared.append(_title(item))
                set_count += rounds * sets
            work_seconds += rounds * round_work
            declared_work_seconds += rounds * round_declared_work
            setup_seconds += rounds * round_setup
            rest_seconds += rounds * round_rest
            declared_rest_seconds += rounds * round_declared_rest
            between = fmt.get("rest_between_rounds_seconds")
            if between is None:
                if rounds > 1:
                    undeclared.append(f"{block.get('title') or '(untitled block)'} (between rounds)")
                between = STRENGTH_DEFAULT_REST_SECONDS
            else:
                declared_rest_seconds += max(0, rounds - 1) * max(0.0, float(between))
            rest_seconds += max(0, rounds - 1) * max(0.0, float(between))
            continue

        for item in items:
            dose = item.get("dose") or {}
            # A straight-sets item with no `sets` inherits the block's `rounds`
            # when it declares one — the same fallback the Garmin bridge uses.
            sets = _positive_int(dose.get("sets"), fmt.get("rounds"))
            work, timed = _set_work_seconds(dose)
            work_seconds += sets * work
            if timed:
                declared_work_seconds += sets * work
            else:
                untimed.append(_title(item))
            setup_seconds += sets * _set_setup_seconds(dose)
            gap, declared = _rest_between_sets(dose)
            rest_seconds += max(0, sets - 1) * gap
            if declared:
                declared_rest_seconds += max(0, sets - 1) * gap
            elif sets > 1:
                undeclared.append(_title(item))
            set_count += sets

    transition_seconds = STRENGTH_TRANSITION_SECONDS * max(0, exercise_count - 1)
    total = work_seconds + setup_seconds + rest_seconds + transition_seconds
    return StrengthDurationEstimate(
        minutes=round(total / 60.0, 1),
        declared_minutes=round((declared_work_seconds + declared_rest_seconds) / 60.0, 1),
        work_minutes=round(work_seconds / 60.0, 1),
        setup_minutes=round(setup_seconds / 60.0, 1),
        rest_minutes=round(rest_seconds / 60.0, 1),
        transition_minutes=round(transition_seconds / 60.0, 1),
        exercise_count=exercise_count,
        set_count=set_count,
        undeclared_rest=undeclared,
        undeclared_timing=list(dict.fromkeys(untimed)),
        undosed_exercise_count=undosed_count,
    )
