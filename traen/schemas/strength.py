"""Validated strength-execution payloads shared by REST, MCP, and analytics.

The plan prescription remains the source of truth for what should happen.  These
models record only what the athlete confirmed happened, preserving the plan
coordinates and stable exercise identity needed for an exact comparison.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

StrengthSetStatus = Literal["as_prescribed", "done", "skipped"]
StrengthLoadUnit = Literal["kg", "lb", "bodyweight", "assisted"]
StrengthLoadSemantics = Literal[
    "external",
    "added_to_bodyweight",
    "bodyweight",
    "assistance",
]
#: What an exercise trains (``analytics.strength_catalogue``).
BodyPart = Literal["lower", "upper", "core", "other"]
#: What a set behind the rep max rests on (``analytics.strength_max``). ``tested``: lifted all out, by the athlete's
#: word. ``stated``: the athlete said how many reps were left. ``planned``: the plan's effort for a set that went as
#: planned, which nobody observed.
MaxBasis = Literal["tested", "stated", "planned"]
StrengthSetOutcome = Literal[
    "pending",
    "on_target",
    "under",
    "over",
    "adjusted",
    "skipped",
    "extra",
]


class StrengthSetEffort(BaseModel):
    """Optional athlete-rated effort for one set.

    Set effort is useful progression context, but is deliberately not inferred
    and does not drive health or injury warnings.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["rpe", "rir"] = Field(
        description="Effort scale used for this set: RPE or repetitions in reserve."
    )
    value: float = Field(
        ge=0,
        le=10,
        multiple_of=0.5,
        description="Athlete-reported set effort in 0.5 increments; never infer it.",
    )


class StrengthSetActual(BaseModel):
    """One performed, skipped, or explicitly-as-prescribed strength set.

    ``block_index``/``item_index`` are zero-based plan coordinates;
    ``set_index`` is one-based for athlete-facing set numbering.  For
    ``each_side`` work, ``actual_reps`` means reps *per side*.  For
    ``alternating`` work it means total alternating reps.
    """

    model_config = ConfigDict(extra="forbid")

    block_index: int = Field(ge=0, description="Zero-based block index in the plan prescription.")
    item_index: int = Field(ge=0, description="Zero-based item index inside the strength block.")
    set_index: int = Field(ge=1, description="One-based set number for this exercise.")
    title: str = Field(
        min_length=1,
        max_length=120,
        description="Exercise label copied from the plan or stated by the athlete.",
    )
    program_exercise_id: str | None = Field(
        default=None,
        max_length=120,
        description=(
            "Stable exercise identity across sessions when the strength program provides one. "
            "Required for trustworthy progression trends."
        ),
    )
    prescription_id: str | None = Field(
        default=None,
        max_length=120,
        description="Stable prescription identity when program_exercise_id is unavailable.",
    )
    mode: Literal["reps", "time"] = Field(description="Whether the set was measured in reps or seconds.")
    actual_reps: int | None = Field(
        default=None,
        ge=0,
        le=1000,
        description=(
            "Exact reps completed. For each_side this is reps per side; for alternating it is total reps."
        ),
    )
    actual_seconds: float | None = Field(
        default=None,
        gt=0,
        le=3600,
        description="Exact seconds completed for a time-based set.",
    )
    actual_load: float | None = Field(
        default=None,
        ge=0,
        le=2000,
        description=(
            "Total external, added, or assistance load for one rep in load_unit. "
            "For paired implements, report their combined load."
        ),
    )
    load_unit: StrengthLoadUnit = Field(
        description="Load unit/mode inherited from the prescription or explicitly reported."
    )
    load_semantics: StrengthLoadSemantics = Field(
        description=(
            "Meaning of actual_load: external load, load added to bodyweight, unweighted "
            "bodyweight, or assistance amount."
        )
    )
    actual_effort: StrengthSetEffort | None = Field(
        default=None,
        description="Optional athlete-reported RPE or RIR for this set.",
    )
    side: Literal["bilateral", "each_side", "alternating"] = Field(
        description="How repetitions are counted, copied from the prescription."
    )
    status: StrengthSetStatus = Field(
        description=(
            "as_prescribed confirms the target without inventing exact range values; "
            "done records exact actuals; skipped records no work."
        )
    )
    notes: str | None = Field(
        default=None,
        max_length=500,
        description="Optional brief athlete note about this set.",
    )

    @model_validator(mode="after")
    def validate_actual_shape(self) -> "StrengthSetActual":
        """Make ambiguous set records impossible at the input boundary."""
        if self.status == "done":
            if self.mode == "reps" and self.actual_reps is None:
                raise ValueError("a done reps set requires actual_reps")
            if self.mode == "time" and self.actual_seconds is None:
                raise ValueError("a done time set requires actual_seconds")
        elif any(v is not None for v in (self.actual_reps, self.actual_seconds, self.actual_load)):
            raise ValueError("as_prescribed/skipped sets cannot carry invented exact actuals")

        if self.mode == "reps" and self.actual_seconds is not None:
            raise ValueError("a reps set cannot carry actual_seconds")
        if self.mode == "time" and self.actual_reps is not None:
            raise ValueError("a time set cannot carry actual_reps")

        allowed = {
            "kg": {"external"},
            "lb": {"external"},
            "bodyweight": {"bodyweight", "added_to_bodyweight"},
            "assisted": {"assistance"},
        }[self.load_unit]
        if self.load_semantics not in allowed:
            raise ValueError(f"{self.load_unit} is incompatible with {self.load_semantics}")
        if self.load_semantics == "bodyweight" and self.actual_load is not None:
            raise ValueError("unweighted bodyweight sets do not carry actual_load")
        return self


def validate_unique_strength_set_coordinates(values: list[StrengthSetActual]) -> None:
    """Reject ambiguous replace-payloads at every strength write boundary."""
    keys = [(value.block_index, value.item_index, value.set_index) for value in values]
    if len(keys) != len(set(keys)):
        raise ValueError("strength set coordinates must be unique")


#: A set the athlete did: performed, or done as prescribed. A skipped set is not done (WORKLOG D40).
#: Every count of the sets done reads this: the strength summary's ``logged_set_count``, which the
#: status ladder judges a session by (``traen.analytics.strength_execution``), and
#: :func:`performed_set_count`, which the completion rule ranks two hand logs of one session by
#: (``traen.plan.completion``).
PERFORMED: frozenset[StrengthSetStatus] = frozenset({"done", "as_prescribed"})


def valid_actuals(raw_actuals: list[dict[str, Any]] | None) -> list[StrengthSetActual]:
    """A stored set log's entries that still validate, in order; the query snapshot's ``strength_sets`` reads
    an unplanned log through it (WORKLOG D257)."""
    actuals: list[StrengthSetActual] = []
    for value in raw_actuals or []:
        try:
            actuals.append(StrengthSetActual.model_validate(value))
        except ValidationError:
            # Stored JSON can outlive a boundary revision. Keep the plan/read
            # surface available and ignore only the malformed historical row.
            continue
    return actuals


def performed_set_count(raw_actuals: list[dict[str, Any]] | None) -> int:
    """How many of a stored set log's entries were done (:data:`PERFORMED`); a malformed entry
    counts for nothing, as ``strength_execution.build_strength_execution`` reads it."""
    return sum(actual.status in PERFORMED for actual in valid_actuals(raw_actuals))


class StrengthCompletionLog(BaseModel):
    """The editable strength-specific portion of a dashboard completion.

    ``rpe``, ``feel`` and ``notes`` read as the post-session record's patch does: a field left
    out is untouched, and an explicit null clears it. ``model_fields_set`` tells them apart.
    """

    model_config = ConfigDict(extra="forbid")

    duration_minutes: int | None = Field(
        default=None,
        gt=0,
        le=600,
        description="Actual session duration; omit to retain the planned duration.",
    )
    rpe: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description=(
            "Global post-session RPE, 1-10 (traen.rpe's scale, not Borg CR10). Combined with "
            "duration for the modeled load; distinct from optional per-set effort."
        ),
    )
    feel: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Optional overall feel rating from 1 to 5.",
    )
    notes: str | None = Field(
        default=None,
        max_length=2000,
        description="Optional athlete notes for the whole strength session.",
    )
    sets: list[StrengthSetActual] = Field(
        default_factory=list,
        max_length=300,
        description="Complete current set log; an empty list preserves binary completion.",
    )

    @model_validator(mode="after")
    def unique_set_coordinates(self) -> "StrengthCompletionLog":
        validate_unique_strength_set_coordinates(self.sets)
        return self


class StrengthSetComparison(BaseModel):
    """One planned set row joined to its optional executed counterpart."""

    model_config = ConfigDict(extra="forbid")

    block_index: int = Field(ge=0)
    item_index: int = Field(ge=0)
    set_index: int = Field(ge=1)
    title: str
    program_exercise_id: str | None = None
    prescription_id: str | None = None
    mode: Literal["reps", "time"]
    target_reps_min: int | None = None
    target_reps_max: int | None = None
    target_seconds: float | None = None
    target_load_min: float | None = None
    target_load_max: float | None = None
    load_unit: StrengthLoadUnit
    load_semantics: StrengthLoadSemantics
    side: Literal["bilateral", "each_side", "alternating"]
    #: Whether the plan marks its exercise ``must_do``: the sets a session's status is judged on (E-S308).
    required: bool = True
    target_effort: StrengthSetEffort | None = None
    #: The middle of the planned effort as reps left (RPE as 10 less them): the rep max reads it
    #: (``analytics.strength_max.reps_left``), no screen does.
    target_reps_left: float | None = Field(default=None, exclude=True)
    #: The planned effort's own bounds as reps left, low then high: what the reps left stated are set beside
    #: (``analytics.key_part``), since the middle of 1-3 would make every honest 3 read as easy.
    target_reps_left_range: tuple[float, float] | None = Field(default=None, exclude=True)
    outcome: StrengthSetOutcome = "pending"
    actual: StrengthSetActual | None = None


class StrengthSetStart(BaseModel):
    """What one planned set's form starts from (``analytics.strength_suggestion``): offered, never recorded."""

    model_config = ConfigDict(extra="forbid")

    set_index: int = Field(ge=1)
    reps: int | None = None
    seconds: float | None = None
    load: float | None = None


class StrengthExerciseExecution(BaseModel):
    """Execution roll-up for one stable exercise inside a session."""

    model_config = ConfigDict(extra="forbid")

    block_index: int = Field(ge=0)
    item_index: int = Field(ge=0)
    title: str
    program_exercise_id: str | None = None
    prescription_id: str | None = None
    planned_set_count: int = 0
    #: The sets done on this exercise, a set beyond the plan (``outcome == "extra"``) included,
    #: so it can exceed ``planned_set_count``; the session summary's counts are over the plan's.
    logged_set_count: int = 0
    on_target_count: int = 0
    skipped_count: int = 0
    volume_load: float | None = None
    load_unit: Literal["kg", "lb"] | None = None
    top_set_label: str | None = None
    sets: list[StrengthSetComparison] = Field(default_factory=list)


class StrengthExecutionSummary(BaseModel):
    """Honest session-level strength comparison, without an opaque score."""

    model_config = ConfigDict(extra="forbid")

    planned_set_count: int = 0
    #: ``logged_set_count``, ``as_prescribed_count`` and ``exact_set_count`` are over the planned
    #: sets: done as prescribed plus done exactly is the logged count. A set beyond the plan is in
    #: the statement ("N extra recorded") and on its exercise's row.
    logged_set_count: int = 0
    #: Of the planned and the logged sets, those of ``must_do`` exercises; the rest are optional.
    required_set_count: int = 0
    required_logged_count: int = 0
    as_prescribed_count: int = 0
    exact_set_count: int = 0
    skipped_count: int = 0
    on_target_count: int = 0
    duration_minutes: int | None = None
    session_rpe: int | None = None
    feel: int | None = None
    notes: str | None = None
    statement: str
    exercises: list[StrengthExerciseExecution] = Field(default_factory=list)

    @property
    def judged(self) -> tuple[int, int]:
        """The sets done and planned a session's status is read from: the required ones, or every set of a
        session whose exercises are all optional (E-S308)."""
        if self.required_set_count:
            return self.required_logged_count, self.required_set_count
        return self.logged_set_count, self.planned_set_count

    @property
    def optional(self) -> tuple[int, int]:
        """The optional sets done and planned, beside required ones; (0, 0) where :attr:`judged` counts them."""
        if not self.required_set_count:
            return 0, 0
        return self.logged_set_count - self.required_logged_count, self.planned_set_count - self.required_set_count
