"""Data structures for the interval-adherence comparator.

Plain frozen-dataclass containers. Used to compare planned interval structure
(from a plan-file prescription's ``session_structure``) against actual
execution (from ``ActivityResult.interval_analysis``).

Ported from app/schemas/interval_adherence.py. ``PlannedBout`` is the minimal
closure also consumed by traen/transformers/plan_flattener.py; the rest of the
containers back traen/analytics/adherence.py.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field


class BoutOutcome(str, enum.Enum):
    ON_TARGET = "on_target"  # actual within tolerance of planned
    UNDER = "under"  # below planned target (slower / lower power / shorter)
    OVER = "over"  # above planned target (faster / higher power / longer)
    MISSED = "missed"  # planned but no matching actual bout
    EXTRA = "extra"  # actual bout with no planned counterpart
    # A graded protocol's higher stage the athlete never reached, on a protocol
    # that STOPS at a criterion (issue #263). Prescribed, absent from the file,
    # and NOT missed: the plan asked the athlete to climb until the criterion
    # fired, so the rungs above it were conditional. Only the TRAILING run of a
    # graded ladder can carry it, only when at least one stage was executed, and
    # only when `traen.plan.test_protocols.CRITERION_TERMINATED_TEST_PROTOCOLS`
    # names the declared protocol — everything else stays MISSED.
    NOT_REACHED = "not_reached"


class AdherenceVerdict(str, enum.Enum):
    AS_PRESCRIBED = "as_prescribed"  # rep count + targets all on
    MOSTLY = "mostly"  # minor deviations; bulk of work delivered
    PARTIAL = "partial"  # significant deviation, some stimulus delivered
    OFF_PLAN = "off_plan"  # very different from plan


@dataclass(frozen=True)
class PlannedBout:
    """A single work/recovery step extracted from a session plan,
    after expanding ``repeat`` blocks into a flat ordered list.

    ``set_id`` groups bouts that came from the same ``repeat`` (or `None`
    for top-level / steady-state bouts). Useful for per-set roll-ups.

    Recovery between work bouts is captured on the preceding work bout
    (``recovery_seconds_after`` / ``recovery_style``) rather than as
    standalone PlannedBouts, so alignment can ignore recovery siblings.
    """

    order: int
    set_id: int | None
    intent: str  # "warmup" | "work" | "recovery" | "cooldown" | "technique"
    name: str

    duration_seconds: float | None
    distance_meters: float | None

    intensity_zone: str | None
    intensity_percent: float | None
    intensity_of: str | None  # "ftp" | "threshold_pace" | "lthr_run" | "lthr_bike" | "css"

    rpe_min: int | None
    rpe_max: int | None

    cadence_min: float | None
    cadence_max: float | None

    recovery_seconds_after: float | None
    recovery_style: str | None

    is_progression: bool = False  # this bout is part of a progression block (per-rep targets vary)

    # The swim offset mode ("+5s/100m" off ``intensity_of``, normally css): the
    # authoring contract's preferred swim target. Exactly one of zone / percent /
    # offset is set on a targeted bout. A fraction only against a known CSS
    # (``intensity_resolver.intensity_fraction``).
    intensity_offset: str | None = None

    # A distance step inside a swim repeat with a send-off: its share of one iteration's
    # send-off, in seconds (``plan_flattener.send_off_shares``). Planned timing only
    # (``forecast.estimator.bout_duration_hours``): the bout's own duration stays None, so
    # adherence still compares the swim, not the clock.
    send_off_share_seconds: float | None = None

    # The step's own ``activity`` (``run``, ``jog``, ``rest``, ``easy_swim``, …) and, on a
    # recovery step, its own ``recovery.style`` (``recovery_style`` above is the style of the
    # recovery AFTER this bout). The status ladder reads a rest in place off the rest step
    # itself (``execution._rests_in_place``): a swim writes its rests as ``rest`` steps with no
    # style, and a rest between two repeats follows no work bout of its own.
    activity: str | None = None
    own_recovery_style: str | None = None


@dataclass(frozen=True)
class ActualBout:
    """Normalized view of one actual work bout pulled from
    ``ActivityResult.interval_analysis``.
    """

    actual_set_order: int  # which IntervalSet it came from (1-indexed)
    order: int  # ordinal among work bouts in the activity
    duration_sec: int
    distance_m: float | None
    avg_speed: float | None  # m/s
    avg_power: int | None  # watts
    avg_hr: int | None  # bpm
    recovery_sec_after: float | None  # duration of the following RecoveryAnalysis (None if last bout)
    # Where the bout sits in the activity, seconds from its first record (the stored
    # stream's bins are those seconds // step_s). None on a bout read from laps.
    start_sec: int | None = None
    end_sec: int | None = None


@dataclass(frozen=True)
class BoutComparison:
    """One aligned planned-vs-actual pair, or a solo planned (MISSED)
    or actual (EXTRA) when the rep counts don't match.
    """

    outcome: BoutOutcome
    planned: PlannedBout | None  # None when outcome == EXTRA
    actual: ActualBout | None  # None when outcome == MISSED
    duration_delta_pct: float | None  # (actual - planned) / planned, when both have duration
    distance_delta_pct: float | None  # (actual - planned) / planned, when both have distance
    target_delta_pct: float | None  # vs resolved numeric target; None if unresolvable
    target_metric: str | None  # "power" | "speed" | "heart_rate" — what was compared
    within_tolerance: bool  # both duration and target (when present) inside tolerance


@dataclass(frozen=True)
class SetAdherence:
    """Per-set roll-up of bout comparisons. ``set_id`` matches
    ``PlannedBout.set_id``; ``None`` collects the top-level reps and the EXTRA bouts that
    had no planned counterpart. ``actual_count`` is the set's paired reps; extras are
    ``extra_count`` alone.
    """

    set_id: int | None
    planned_count: int
    actual_count: int
    on_target_count: int
    under_count: int
    over_count: int
    missed_count: int
    extra_count: int
    mean_duration_delta_pct: float | None
    mean_target_delta_pct: float | None
    #: Graded stages above the protocol's stop criterion — prescribed, not
    #: executed, and deliberately not counted as missed (see
    #: :class:`BoutOutcome`). Zero for every non-graded session.
    not_reached_count: int = 0


@dataclass(frozen=True)
class IntervalAdherence:
    """Top-level result of comparing a planned session structure against
    its actual execution. Applicable only to run/bike sessions with
    structured interval plans and detected work bouts.
    """

    applicable: bool
    reason: str | None  # why ``applicable=False`` (e.g. "no_interval_analysis")
    sport: str  # the session's sport ("run"/"bike"/...)
    verdict: AdherenceVerdict | None  # None when not applicable
    adherence_score: float | None  # 0–100; None when not applicable
    target_metric: str | None  # "power" | "speed" | "heart_rate" — None if no numeric comparison done
    used_thresholds: bool  # True when athlete thresholds enabled numeric comparison
    bout_comparisons: list[BoutComparison] = field(default_factory=list)
    sets: list[SetAdherence] = field(default_factory=list)
    summary_notes: list[str] = field(default_factory=list)
