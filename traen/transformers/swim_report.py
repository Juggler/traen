"""Swim report → the artifacts a device sync would have produced.

Pure and DB-free, like every other transformer here. A confirmed
:class:`SwimReport` becomes:

- ``SplitResult[]`` — one per rep and one per rest interval, persisted by
  ``SyncService`` through the same generic loop Garmin laps use.
- ``interval_analysis`` — the exact ``IntervalAnalysis.to_dict()`` shape
  ``analytics/adherence.py`` reads, so a parsed swim scores interval adherence
  against its planned session like any run.
- no load: a swim's is the flat rate on its whole time (``traen/swim_load.py``). The
  structure's pace-weighted figure (:func:`pace_weighted_measure`) only weighs, for the
  gate, whether a doubtful reading is worth a question.

The frozen CSS in the report (``css_seconds_per_100m``) is what keeps this pure:
the threshold pipeline resolves it once at log time, and every replay through
``traen db retransform`` reproduces the same numbers offline.

Honesty is carried through to the bout level: ``BoutQuality.output_confidence``
is ``"high"`` for a stated pace and ``"low"`` for an inferred one, so consumers
that already read bout quality inherit the distinction with no new vocabulary.
"""

from __future__ import annotations

from dataclasses import dataclass

from traen.clock_text import clock_text
from traen.schemas.manual_activity import MAX_LOGGED_MINUTES
from traen.schemas.swim_report import IntensityLabel, SwimReport, SwimSet
from traen.transformers.base import SplitResult
from traen.transformers.interval_analytics import (
    BoutAnalysis,
    BoutQuality,
    IntervalAnalysis,
    IntervalSet,
    RecoveryAnalysis,
    SetAggregates,
    most_common_band,
)
from traen.tss import tss

# Effort label → speed as a fraction of CSS. Used when no time was given for a
# set: as a last-resort fallback here, when the parser left a written-out set
# untimed, and by the fill (`analytics/swim_fill.py`), which times the parts of a
# vague description the model could not (a part with no distance has no
# duration to estimate). The model's coaching judgment stays the primary path
# for a set it can time: it is distance-aware in a way this table is not (an
# "easy" 25 in a speed set is nowhere near easy-600 pace). Kept crude and
# visible rather than tuned, so nobody mistakes it for the real inference.
# Threshold, hard and race read at CSS (E-S162): Swim Smooth's hard work is at CSS,
# the parse prompt times "hard" repeats at CSS pace x 1.0, and no source defines a
# report's "race". Easy 0.667 and the 0.72 default are unsupported (E-S42) and move
# with the parse prompt, not here.
_LABEL_SPEED_RATIO: dict[IntensityLabel, float] = {
    "recovery": 0.62,
    "easy": 0.667,
    "moderate": 0.85,
    "threshold": 1.0,
    "race": 1.0,
    "hard": 1.0,
    "sprint": 1.20,
}
#: Each label's effort, easiest first: the dense order of the table's speeds, so labels
#: read at one speed share a rank (recovery < easy < moderate < threshold = hard = race <
#: sprint; E-S145, E-S162). The one order the gate's effort check and the fill read; a
#: check compares labels only across ranks.
EFFORT_RANK: dict[IntensityLabel, int] = {
    label: sorted(set(_LABEL_SPEED_RATIO.values())).index(ratio) for label, ratio in _LABEL_SPEED_RATIO.items()
}
_DEFAULT_SPEED_RATIO = 0.72  # no label at all — assume steady aerobic swimming
# Short reps are swum near sprint mechanics whatever the label says, off a push
# at speeds a longer rep never reaches (the gate's short-rep band reads this too).
SHORT_REP_M = 50.0
_SHORT_REP_BOOST = 1.12

# Wall rest is not free — the athlete is in the water between reps, and interval
# rest carries real physiological cost — but it is cheap. The two pace readings
# charge it at this ratio (`pace_weighted_measure`, `summary_pace_reading`).
REST_SPEED_RATIO = 0.30

# The exponent on a speed-to-CSS ratio where one stands for load: drag goes as v²,
# so the power a swimmer produces goes as v³ (E-S01; cubed since 2026-09-03,
# audit §6 item 6). It is NOT a swim's load any more (WORKLOG D146: the flat rate,
# `traen/swim_load.py`). Four readings remain, none a load: how an RPE reads as a
# fraction of CSS (`forecast/estimator.rpe_reading`), the volume gate's, planned
# (`forecast/estimator.swim_pace_weighted_reading`) and executed
# (`summary_pace_reading`), and the report gate's materiality measure
# (`pace_weighted_measure`).
SWIM_LOAD_EXPONENT = 3

# The fastest speed-to-CSS ratio the gate's measure will honour, matching the widest
# band the gate treats as physically possible (its inferred band plus equipment
# slack; `test_the_load_cap_matches_the_widest_plausible_band` keeps the two in
# step). The measure goes as IF³, so one impossible rep would swamp it. The bound
# states where `hours × IF³` is a physiological model at all — extrapolating it to
# 11× CSS is not conservative, it is meaningless.
MAX_PLAUSIBLE_SPEED_RATIO = 1.85
# Deck time lives in its own bucket instead of being smeared into the sets. It is
# no part of the gate's measure; it IS part of the swim's load, which is the flat
# rate on the whole stated time (`traen/swim_load.py`).


@dataclass(frozen=True)
class ResolvedRep:
    """One rep with its time settled and its provenance remembered."""

    set_order: int
    rep_index: int  # 1-based within the set
    distance_m: float | None
    duration_s: float
    rest_after_s: float
    intensity: IntensityLabel | None
    pace_is_stated: bool

    @property
    def speed_ms(self) -> float | None:
        if not self.distance_m or self.duration_s <= 0:
            return None
        return self.distance_m / self.duration_s


@dataclass(frozen=True)
class ResolvedSet:
    """A set with every rep's time settled — the unit both the gate and the
    artifact builders work from."""

    order: int
    label: str
    intent: str
    reps: list[ResolvedRep]

    @property
    def work_seconds(self) -> float:
        return sum(r.duration_s for r in self.reps)

    @property
    def rest_seconds(self) -> float:
        return sum(r.rest_after_s for r in self.reps)

    @property
    def block_seconds(self) -> float:
        return self.work_seconds + self.rest_seconds

    @property
    def distance_m(self) -> float:
        return sum(r.distance_m or 0.0 for r in self.reps)


# ── the time-attribution ladder ──────────────────────────────────────────────


def intensity_for(s: SwimSet, round_index: int, rep_index: int) -> IntensityLabel | None:
    """Which label applies to this rep, honouring the parser's declared scope.

    ``scope="rep"`` cycles the labels across the reps of each round;
    ``scope="round"`` gives every rep of round *n* the *n*-th label; ``"set"``
    applies one label throughout. Cycling rather than truncating means a 4-rep
    round with three labels still resolves — the gate decides whether that
    reading was worth questioning.
    """
    if not s.intensity:
        return None
    labels = s.intensity
    if s.intensity_scope == "set" or len(labels) == 1:
        return labels[0]
    if s.intensity_scope == "round":
        return labels[(round_index - 1) % len(labels)]
    return labels[(rep_index - 1) % len(labels)]


def fallback_rep_seconds(
    s: SwimSet, intensity: IntensityLabel | None, css_s_per_100: float | None
) -> float | None:
    """A rep's duration from its effort word against CSS, when no time was given.

    Reached here only if the model declined its job on a written-out set; the
    fill reaches it for the parts of a vague description nobody could time. The
    ratio table is documented as crude for exactly that reason.
    """
    if not s.rep_distance_m or css_s_per_100 is None:
        return None
    ratio = _LABEL_SPEED_RATIO.get(intensity, _DEFAULT_SPEED_RATIO) if intensity else _DEFAULT_SPEED_RATIO
    if s.rep_distance_m <= SHORT_REP_M:
        ratio *= _SHORT_REP_BOOST
    pace_s_per_100 = css_s_per_100 / ratio
    return pace_s_per_100 * s.rep_distance_m / 100.0


def _rep_times(s: SwimSet) -> list[float] | None:
    """Per-rep stated times, expanded to one entry per rep of the whole set."""
    if s.rep_seconds_each is None:
        return None
    each = s.rep_seconds_each
    if len(each) == s.total_reps:
        return list(each)
    # One entry per rep of a round — repeat it for every round.
    return [each[i] for _ in range(s.rounds) for i in range(s.reps)]


def resolve_set(s: SwimSet, css_s_per_100: float | None) -> ResolvedSet:
    """Settle every rep's work and rest time, independently of every other set.

    No set is ever stretched or squeezed here to make a session total come out —
    that is how a confident wrong number gets manufactured. The residual against
    the stated envelope is dead time, and it is reported as itself. A vague
    description is completed before it gets here, by the fill, whose numbers are
    marked as estimates in the report (``analytics/swim_fill.py``).
    """
    stated_each = _rep_times(s)
    reps: list[ResolvedRep] = []
    index = 0
    for round_index in range(1, s.rounds + 1):
        for rep_index in range(1, s.reps + 1):
            index += 1
            intensity = intensity_for(s, round_index, rep_index)

            # Rung 1 — a stated time, per rep or for the set.
            duration = None
            pace_stated = False
            if stated_each is not None:
                duration = stated_each[index - 1]
                # Per-rep times are how coach-INFERRED splits arrive too, so the
                # set says whether the athlete gave them. Assuming stated here
                # handed an estimate the tight band, high bout confidence, and
                # eligibility to anchor CSS.
                pace_stated = s.pace_is_stated
            elif s.rep_seconds is not None:
                duration = s.rep_seconds
                pace_stated = s.pace_is_stated

            # Rungs 3-4 — the parser's inference, or the crude fallback.
            if duration is None:
                duration = fallback_rep_seconds(s, intensity, css_s_per_100)
            if duration is None:
                continue  # nothing resolvable (open-ended set) — contributes no time

            # Rung 2 — a stated send-off fixes the block; rest is the remainder.
            if s.send_off_seconds is not None:
                rest = max(0.0, s.send_off_seconds - duration)
            elif s.rest_seconds is not None:
                rest = s.rest_seconds
            else:
                rest = 0.0
            # The final rep of a set is followed by the inter-set break, not by
            # its own send-off rest; counting it would double-charge the gap. The
            # break is unrecorded (dead time) unless the fill sized one from
            # breaks the athlete mentioned: then it is rest, and rest is charged.
            if index == s.total_reps:
                rest = s.break_after_seconds or 0.0

            reps.append(
                ResolvedRep(
                    set_order=s.order,
                    rep_index=index,
                    distance_m=s.rep_distance_m,
                    duration_s=float(duration),
                    rest_after_s=float(rest),
                    intensity=intensity,
                    pace_is_stated=pace_stated,
                )
            )

    return ResolvedSet(
        order=s.order,
        label=s.label,
        intent=s.intent,
        reps=reps,
    )


def resolve_report(report: SwimReport) -> list[ResolvedSet]:
    return [resolve_set(s, report.css_seconds_per_100m) for s in report.sets]


def swum_seconds(resolved: list[ResolvedSet]) -> float:
    """Total time in the water — work and wall rest together.

    This is the ENVELOPE the session occupies, and it is what the dead-time
    residual is measured against. It is *not* the numerator for a pace: see
    :func:`timed_swim`.
    """
    return sum(r.block_seconds for r in resolved)


def scored_seconds(logged_minutes: float, report: SwimReport, resolved: list[ResolvedSet]) -> float:
    """The seconds a described swim's load counts, for the transform and the confirm alike: the
    logged minutes, which are the stated total where there is one, and without one at least
    :func:`swum_seconds`, unless that is more than a log can hold: then the parse misread a
    count (100 reps for 10), and the logged minutes stand. For the load alone: no minutes
    and no severity read it."""
    logged = logged_minutes * 60.0
    if report.total_minutes is not None:
        return logged
    swum = swum_seconds(resolved)
    return max(logged, swum) if swum <= MAX_LOGGED_MINUTES * 60 else logged


def timed_swim(report: SwimReport, resolved: list[ResolvedSet]) -> tuple[float, float] | None:
    """The seconds and metres a parsed swim's average pace is taken over (``manual._swim_pace``):
    every rep of the report, and only when the athlete stated each one's time and distance
    (``ResolvedRep.pace_is_stated``, ``SwimSet.stated``); None when any metre is untimed.

    A rep's time is its swim alone: the rest at the wall after it, a send-off's remainder
    included, is never counted (2x100 @1:40 off 20 s rest is 1:40/100, not 1:50/100). A time the
    parse or the CSS fallback gave (:func:`resolve_set`'s rungs 3-4, the gate's
    ``PACE_NOT_STATED``) or a distance the athlete did not state is an estimate, and a part with no distance
    has metres nobody knows. A pace over the timed part alone would be that part's (a 16x25
    sprint beside an untimed 1,400 m easy), stored as the whole swim's and weighted by its whole
    distance, so the timed reps must be every metre of the sets and of a stated total.
    """
    measured = {s.order for s in report.sets if s.rep_distance_m and s.is_stated("rep_distance_m")}
    reps = [rep for rs in resolved for rep in rs.reps if rep.pace_is_stated and rep.set_order in measured]
    seconds, metres = sum(rep.duration_s for rep in reps), sum(rep.distance_m or 0.0 for rep in reps)
    whole = (report.distance_m, report.total_distance_m or report.distance_m)
    if len(measured) < len(report.sets) or seconds <= 0 or any(abs(metres - m) >= 0.5 for m in whole):
        return None
    return seconds, metres


# ── artifacts ────────────────────────────────────────────────────────────────


def _pace_label(distance_m: float | None, duration_s: float) -> str | None:
    """min:sec per KM — ``ActivitySplit.avg_pace``'s one unit, for a swim as for a run.

    The column is per km system-wide: the Garmin transformer writes a swim's laps and
    lengths that way, ``adherence._speed_from_pace`` turns a lap's pace back into speed
    per km, and ``title_generator`` converts a stored swim pace to per 100 m. This writer
    alone wrote per 100 m, the unit swimmers think in, so a reported swim's laps read ten
    times fast to the graded comparator and sat beside a watch swim's in a unit ten times
    apart (the pipeline bug hunt's BH-13). Per 100 m is the display's: the dashboard
    payload converts (``pages/dashboard/activity_detail.py``).
    """
    if not distance_m or duration_s <= 0:
        return None
    return clock_text(duration_s * 1000.0 / distance_m)


#: A parsed set's intent as its laps' ``split_type``, the device's lap vocabulary (``build_splits``).
_SPLIT_TYPE_FOR_INTENT: dict[str, str] = {"warmup": "warmup", "cooldown": "cooldown", "recovery": "recovery"}


def build_splits(resolved: list[ResolvedSet]) -> list[SplitResult]:
    """One split per rep, plus one per rest interval — the lap list a device
    would have written, so ``activity_splits`` looks the same either way: numbered from
    0 and a wall rest typed ``recovery``, as the device's laps are and its split
    classifier types a rest lap (BH-81; they were 1-based and typed ``rest``). A set's laps
    take its intent: a ``recovery`` set (an easy swim between work sets) is ``recovery``, as
    the classifier types a device's easy lap between work laps; ``work`` and ``technique``
    are ``work``, the sets :func:`build_interval_analysis` counts as bouts."""
    splits: list[SplitResult] = []
    for rs in resolved:
        split_type = _SPLIT_TYPE_FOR_INTENT.get(rs.intent, "work")
        for rep in rs.reps:
            splits.append(
                SplitResult(
                    split_order=len(splits),
                    duration_seconds=int(round(rep.duration_s)),
                    distance_meters=rep.distance_m,
                    avg_pace=_pace_label(rep.distance_m, rep.duration_s),
                    split_type=split_type,
                    lap_trigger="manual",
                )
            )
            if rep.rest_after_s > 0:
                splits.append(
                    SplitResult(
                        split_order=len(splits),
                        duration_seconds=int(round(rep.rest_after_s)),
                        split_type="recovery",
                        lap_trigger="manual",
                    )
                )
    return splits


def build_interval_analysis(resolved: list[ResolvedSet]) -> dict | None:
    """The detected-interval structure, in the shape the adherence comparator
    reads (``sets[].bouts[]`` + positional ``recoveries``).

    Intent — not rep count — decides what is a bout. A continuous warm-up or
    cool-down is not a work bout and would give the comparator a phantom rep to
    align against, so only ``work``/``technique`` sets are admitted. But a
    SINGLE-rep work set is still work: a 400 m time trial is one rep and is the
    entire point of a CSS test. Gating on rep count dropped exactly those
    efforts — the maximal swims — from the analysis while keeping the 4x50
    primers that preceded them, so the agent saw the warm-up and not the test.
    """
    sets: list[IntervalSet] = []
    clock = 0.0
    set_order = 0
    for rs in resolved:
        if rs.intent not in ("work", "technique"):
            clock += rs.block_seconds
            continue
        set_order += 1
        bouts: list[BoutAnalysis] = []
        recoveries: list[RecoveryAnalysis] = []
        for i, rep in enumerate(rs.reps, start=1):
            start = int(round(clock))
            end = int(round(clock + rep.duration_s))
            bouts.append(
                BoutAnalysis(
                    order=i,
                    start_sec=start,
                    end_sec=end,
                    duration_sec=int(round(rep.duration_s)),
                    distance_m=rep.distance_m,
                    quality=BoutQuality(
                        hr_valid=False,  # no strap underwater; never claim HR
                        output_valid=rep.speed_ms is not None,
                        output_source="speed" if rep.speed_ms is not None else "none",
                        # The honesty knob: a stated pace is measured, an inferred
                        # one is a coach's ballpark.
                        output_confidence="high" if rep.pace_is_stated else "low",
                        avg_grade_pct=None,
                        grade_variable=False,
                        artifacts=[] if rep.pace_is_stated else ["inferred_pace"],
                    ),
                    avg_speed=rep.speed_ms,
                )
            )
            clock += rep.duration_s
            if rep.rest_after_s > 0:
                recoveries.append(
                    RecoveryAnalysis(
                        order=i,
                        start_sec=int(round(clock)),
                        end_sec=int(round(clock + rep.rest_after_s)),
                        duration_sec=int(round(rep.rest_after_s)),
                        work_sec=int(round(rep.duration_s)),
                        recovery_sec=int(round(rep.rest_after_s)),
                    )
                )
                clock += rep.rest_after_s
        labels = [r.intensity for r in rs.reps if r.intensity]
        sets.append(
            IntervalSet(
                set_order=set_order,
                bouts=bouts,
                recoveries=recoveries,
                aggregates=SetAggregates(
                    rep_count=len(bouts),
                    dominant_band=most_common_band(labels) if labels else "unknown",
                ),
            )
        )
    if not sets:
        return None
    return IntervalAnalysis(sets=sets).to_dict()


def pace_weighted_measure(report: SwimReport, resolved: list[ResolvedSet]) -> float | None:
    """How much the structure's paces weigh, in TSS-like units: the gate's materiality
    measure, and never a swim's load (``traen/swim_load.py`` is).

    ``hours × IF^SWIM_LOAD_EXPONENT × 100`` with IF as a speed ratio against the report's
    frozen CSS (E-S01). The gate asks about a doubtful reading only when the two readings
    differ on it or in structure (``analytics/swim_report_gate.py``): a flat load would
    hide a misread pace entirely. None without a CSS to compare against.

    Every rep's intensity is bounded by ``MAX_PLAUSIBLE_SPEED_RATIO``: a parsed
    "2000 m in 2:30" is 11.7× CSS and would swamp every other set uncapped.
    """
    css = report.css_seconds_per_100m
    if css is None:
        return None
    css_speed = 100.0 / css
    total = 0.0
    for rs in resolved:
        for rep in rs.reps:
            speed = rep.speed_ms
            if speed is None or speed <= 0:
                continue
            intensity = min(speed / css_speed, MAX_PLAUSIBLE_SPEED_RATIO)
            total += tss(rep.duration_s / 3600.0, intensity, SWIM_LOAD_EXPONENT)
            if rep.rest_after_s > 0:
                total += tss(rep.rest_after_s / 3600.0, REST_SPEED_RATIO, SWIM_LOAD_EXPONENT)
    # `report.dead_time_seconds` is deliberately absent from this measure.
    return round(total, 1)


def recorded_swum_seconds(timer_s: float, moving_s: float | None) -> float:
    """A recorded swim's swum clock: its moving time when the summary holds one between zero and its
    timer, else its timer (E-S175). A pool watch runs its timer through every rest at the wall, and the
    moving time is the time between the walls, so the pace of a swim is its distance over this clock.
    Compared with the timer, never the elapsed time, which is the load's (``traen/swim_load.py``). The
    one definition the volume gate's reading (:func:`summary_pace_reading`) and a pool swim's stored
    pace and speed bound (``garmin._swum_seconds``) read."""
    return moving_s if moving_s is not None and 0 < moving_s < timer_s else timer_s


def summary_pace_reading(
    *, distance_m: float | None, timer_s: float, css_speed: float | None, moving_s: float | None = None
) -> float | None:
    """How much a recorded swim's pace weighs, from its summary: what the volume gate reads on
    an executed swim, so that a label never rests on the flat load nor on duration alone
    (E-S107). Never stored, shown or summed as a load (``traen/swim_load.py`` is the load).

    ``hours × (speed / CSS)^SWIM_LOAD_EXPONENT × 100`` (E-S01), the ratio capped at
    ``MAX_PLAUSIBLE_SPEED_RATIO``: over the moving time when it is shorter than the timer,
    the rest then at ``REST_SPEED_RATIO``, else over the timer. Elapsed time is not read: a
    pause is load, not intensity. None without a CSS or a distance.
    """
    if not css_speed or css_speed <= 0 or not distance_m or distance_m <= 0 or timer_s <= 0:
        return None
    swum_s = recorded_swum_seconds(timer_s, moving_s)
    ratio = min((distance_m / swum_s) / css_speed, MAX_PLAUSIBLE_SPEED_RATIO)
    reading = tss(swum_s / 3600.0, ratio, SWIM_LOAD_EXPONENT)
    reading += tss((timer_s - swum_s) / 3600.0, REST_SPEED_RATIO, SWIM_LOAD_EXPONENT)
    return round(reading, 1)
