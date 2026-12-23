"""Compare a planned session structure against actual interval execution.

Pure compute — no DB. A sync ``classify`` method takes already-loaded data
(planned ``session_structure`` + ``interval_analysis`` + resolved thresholds)
and returns a frozen :class:`IntervalAdherence` model.

The planned ``session_structure`` is the snake_case dump of a traen plan-file
prescription (``prescription.model_dump()``); ``flatten_plan`` reads those
snake_case keys.

Applicability gate, in the order it is applied:
- Sport is run, bike, or swim.
- ``interval_analysis`` is non-null — UNLESS the plan prescribes a graded
  ladder, which is judged on laps and needs none (the detector returns None
  whenever it isolated fewer than two work bouts, which is exactly what a
  graded test stopped low looks like).
- The plan is read as :func:`comparator_plan` reads it: an easy work step leading or
  trailing a plan's repeats is its warm-up or cool-down, not a rep (:func:`rep_plan`).
- Plan flattens to ≥1 work bout — a plan with none is ``steady_state_plan``.
- The plan PRESCRIBES REPETITIONS this comparator can count
  (:func:`prescribes_repetitions`) — a single continuous effort is
  ``continuous_prescription``.
- Then the evidence channel is chosen by what the plan prescribed:
  - a GRADED LADDER of stages (:func:`prescribes_graded_stages`) is compared
    against the activity's own LAPS; with no laps on file the answer is
    ``graded_stages_unmeasured``, never a verdict;
  - anything else is compared against ``interval_analysis``, which must
    contain ≥1 detected work bout (else ``no_work_bouts_detected``).

``applicable=False`` is not a hole in the record: those sessions are scored on
duration + zone discipline (executed time-in-zone — real intensity evidence)
by the execution assembler instead, and the reason travels with the result.

Which evidence a graded test is judged on, and why it is not the detected
bouts: ``interval_analysis`` holds only the bouts the INTENSITY classifier
called work (``transformers/interval_detector.classify_splits``, and since D306
``transformers/rep_finder``, whose reps stand above what surrounds them). On a graded
protocol the low rungs of the ladder are the prescribed work, and either drops them —
so the comparator was handed the top three stages of an eight-stage test and
reported five missed stages and a +67.6 % target deviation on a test executed
exactly as prescribed (issue #263). Physiological intensity classification must
not decide which prescribed stages existed, so on the graded path it decides
nothing: every lap is offered, in order, and the PLAN aligns them.

V2 upgrades over the original comparator:
- **Set-aware alignment**: planned and actual work bouts are paired by global
  sequence alignment (Needleman–Wunsch over duration/distance similarity)
  instead of index-by-index, so one skipped rep becomes a single MISSED gap
  and every later rep still pairs with its true counterpart.
- **Per-bout anchors** (audit 2.8): each work bout's numeric target is resolved
  against the anchor its prescription NAMES (``intensity_of``) — 85 % of
  ``lthr_run`` is 85 % of the athlete's run LTHR compared to the bout's heart
  rate, never 85 % of threshold speed compared to its pace, whatever other
  thresholds the athlete has. The same resolution the Garmin/Zwift push and the
  forecast estimator use (``traen.intensity_resolver``). A named anchor the
  athlete lacks yields NO target delta — duration and distance decide — never a
  wrong one. HR-anchored bouts stay gated (planned intensity ≤ 105 % and
  duration ≥ 120 s, since HR saturates above threshold and lags on short reps).
- **Swim**: CSS resolves as a speed threshold, so swim reps score exactly like
  run pace reps; distance delta is the outcome fallback for distance-mode reps.
  An offset rep ("+5s/100m" off CSS) is scored against the speed of CSS pace
  plus the offset.

**The watch's own steps** (WP15). A recording that carries them (``interval_analysis``'s
``watch_steps``: the transformer stores every step of a session run on the watch's interval
feature or a workout, and its active steps are the analysis's bouts) is paired on them, by this
rule. The plan's whole flattened sequence (warm-up, work, recovery and cool-down steps alike)
is aligned to the watch's whole step sequence by order and size (:func:`_align_bouts`); a pair
of different kinds (:data:`_STEP_KIND_FOR_INTENT`) is allowed only for a plan step outside a
repeat, at one unmatched step's extra cost (:data:`_ALIGN_KIND_COST`), and each work step of
the plan takes the watch step it pairs with, whatever the watch called it, while a rep of a
repeat is only ever one of the watch's active steps (an easy block authored as work before
strides is the plan's warm-up by :func:`rep_plan`, and pairs with the watch's warm-up, or with an
active step at the kind cost, without being a rep). That alignment stands when it pairs more of
the plan's work steps than pairing them with the watch's active steps alone does, or as many with
fewer extra reps; otherwise that pairing, today's rule, stands. Either way an active step no
work step took is an extra rep, and a warm-up, recovery or cool-down step nobody took is
nothing. A comparison's ``actual.order`` is then the step's place among the watch's steps,
which is how the segment map finds it again (``session_analysis.segments``). Without step data none of this runs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from traen.clock_text import clock_seconds, duration_text
from traen.enums import SportType
from traen.intensity_domains import band_at, domain_bands, zone_class
from traen.intensity_resolver import IntensityTarget, anchor_zone_key, canonical_of, kind_for, offset_resolvable
from traen.intensity_resolver import resolve as resolve_intensity
from traen.plan.test_protocols import CRITERION_TERMINATED_TEST_PROTOCOLS
from traen.rpe import authored_rpe, bout_rpe_range
from traen.schemas.interval_adherence import (
    ActualBout,
    AdherenceVerdict,
    BoutComparison,
    BoutOutcome,
    IntervalAdherence,
    PlannedBout,
    SetAdherence,
)
from traen.transformers.base import is_length_split
from traen.transformers.plan_flattener import flatten_plan

# Tolerance constants — module-level so tests / callers can verify and
# they can be moved to settings later if athlete-specific overrides
# become needed.
DURATION_TOLERANCE_PCT = 0.10  # ±10% of planned duration is "on target"
# ...or within this many seconds, whichever is wider. A recorded step or lap is whole timer
# seconds and either end may sit a second off (the segment map's LAP_MATCH_TOLERANCE_S is the
# same two seconds), so on a 20 s stride 10 % is finer than the recording can resolve: a 22 s
# stride read "over", which reads as over-intensity on a step with no intensity target. The
# planned side is rounded to whole seconds too (0.3333 min is 19.998 s, authored as 20 s).
DURATION_TOLERANCE_MIN_S = 2.0  # E-S131; a measurement heuristic, as is the 10 % above
TARGET_TOLERANCE_PCT = 0.05  # ±5% of resolved numeric target
DISTANCE_TOLERANCE_PCT = 0.10  # ±10% of planned distance (fallback outcome)

# Alignment (V2): gap = one unmatched bout (MISSED planned / EXTRA actual).
# A planned/actual pair beats two gaps only while its size dissimilarity is
# below 2 × gap — i.e. bouts more than ~80 % apart in duration/distance are
# left unmatched rather than force-paired.
_ALIGN_GAP_COST = 0.4
_ALIGN_NEUTRAL_COST = 0.3  # pair cost when neither duration nor distance compare
# Hard structural refusal, independent of the gap arithmetic above: a bout at
# more than double or less than half its planned size is not that bout, however
# the cost sums work out. Two MISSED rows say "we could not find these" — which
# is true and actionable; a forced pairing asserts an execution that did not
# happen, and reports its adherence.
_MAX_PAIR_SIZE_RATIO = 2.0
_ALIGN_REFUSE_PAIR = float("inf")

# The watch's own steps (the module docstring's last section). The watch step kinds a plan step
# of each intent is the same kind as: work is the watch's active step, a recovery its recovery
# or rest. A technique step, and the watch's ``other``, are the same kind as nothing.
_STEP_KIND_FOR_INTENT: dict[str, frozenset[str]] = {
    "work": frozenset({"active"}),
    "recovery": frozenset({"recovery", "rest"}),
    "warmup": frozenset({"warmup"}),
    "cooldown": frozenset({"cooldown"}),
}
# The watch step kind that is work: one no plan step took is an unprescribed rep (EXTRA).
_WORK_STEP_KIND = "active"
# The watch step kinds that recover from the step before them (``recovery_sec_after``).
_RECOVERY_STEP_KINDS = frozenset({"recovery", "rest"})
# What a pair of different kinds costs beyond its size: one unmatched step. Such a pair beats
# leaving both steps unpaired only while their sizes are within 40 % (2 x gap - this), and a pair
# of the same kind that fits as well wins over it. Only a plan step outside a repeat may take
# one: the watch's interval feature has no word for an easy block but warm-up and cool-down,
# while a repeat's reps are its active steps and its recoveries its rests, so a rep the athlete
# skipped is never "found" in the cool-down that followed.
_ALIGN_KIND_COST = _ALIGN_GAP_COST

# HR-anchored target gates: HR saturates near/above threshold and lags on
# short reps, so HR-based target deltas are only meaningful for sub-threshold
# prescriptions held long enough for HR to settle.
HR_TARGET_MAX_INTENSITY_PCT = 105.0
HR_TARGET_MIN_BOUT_SECONDS = 120.0

# The plan-side declaration that ONE continuous effort is itself the prescribed
# unit of work: a structured test. ``workout_type`` is a per-sport Literal and
# ``test_protocol_id`` is validated against the registry in
# ``traen.plan.test_protocols`` and required on a test workout at write time
# (``require_test_protocol_markers``), so this marker is fail-closed at the plan
# boundary — never inferred from a session's shape or its intensity.
_TEST_WORKOUT_TYPE = "test"

# A graded protocol needs at least this many prescribed stages before its
# ascending targets read as a LADDER rather than as a two-part effort (the
# CSS 400/200 shape, a durability pair). Three rungs is the smallest sequence
# that can be climbed, skipped in the middle, or stopped part-way up.
GRADED_LADDER_MIN_STAGES = 3

# The keys a lap carries into :func:`stage_evidence`. `ActivitySplit` (the ORM
# row) and `SplitResult` (the transformer dataclass) name these fields
# identically, so one reader serves both, and a caller may pass plain dicts.
_LAP_FIELDS = (
    "split_order",
    "duration_seconds",
    "distance_meters",
    "avg_power",
    "avg_hr",
    "avg_pace",
)

# Verdict score thresholds (out of 100).
_VERDICT_AS_PRESCRIBED = 90.0
_VERDICT_MOSTLY = 70.0
_VERDICT_PARTIAL = 40.0

# Score weights / penalties: the credit model, read too by the execution report's composite
# (``execution._intensity_score_interval`` / ``_structure_score``).
BOUT_CREDIT_ON_TARGET = 1.0
BOUT_CREDIT_DEVIATING = 0.5  # UNDER / OVER
EXTRA_REP_PENALTY = 5.0
EXTRA_REP_PENALTY_CAP = 20.0


def classify(
    sport: SportType,
    session_structure: list[dict[str, Any]],
    interval_analysis: dict[str, Any] | None,
    athlete_metrics: dict[str, Any] | None = None,
    general_info: dict[str, Any] | None = None,
    laps: list[dict[str, Any]] | None = None,
    zone_sets: dict[Any, Any] | None = None,
) -> IntervalAdherence:
    """Compare a session plan against its actual execution and classify per-bout deviation,
    per-set roll-up, and an overall adherence score.

    ``athlete_metrics`` is the threshold profile (``build_threshold_dict``
    keys: ftp, lthr_bike, lthr_run, threshold_speed, css) every bout's
    named anchor is resolved from; without it — or without the anchor a
    bout names — that bout gets no target delta.

    ``general_info`` is the prescription dump's ``general_info`` block —
    the same one ``match_source`` documents as carrying ``workout_type``
    and ``test_protocol_id``. It is read for two decisions, both about what
    the plan DECLARED: whether a session prescribing ONE continuous effort
    declared itself a test (:func:`prescribes_repetitions`), and which
    protocol a graded ladder is running (its stop criterion). Omitting it
    can only cost a real test its comparison and yield
    ``continuous_prescription`` — an honest under-claim — never a rep
    verdict on a session that prescribed none.

    ``laps`` is the activity's own recorded laps
    (:func:`stage_evidence` normalises `ActivitySplit` rows or
    `SplitResult` dataclasses into them). They are read ONLY when the plan
    prescribes a graded ladder, because that is the only case where the
    detected work bouts are the wrong evidence; omitting them for such a
    session yields ``graded_stages_unmeasured``, never a verdict built on
    the truncated set.

    ``zone_sets`` is the athlete's served zone sets on the day (the resolver's dict); a
    percent-targeted lead-in is read against them by :func:`prescribes_low_intensity`, against
    the defaults without them.
    """
    sport_value = sport.value

    if sport not in (SportType.RUN, SportType.BIKE, SportType.SWIM):
        return _not_applicable(sport_value, f"sport_unsupported:{sport_value}")

    declared_test = declares_test(general_info)
    all_planned = comparator_plan(
        flatten_plan(sport, session_structure), declared_test=declared_test, zone_sets=zone_sets
    )
    planned_work = [p for p in all_planned if p.intent == "work"]
    # Asked before the ``interval_analysis`` gate, and only for that reason:
    # a graded ladder is judged on laps, and the detector returns None
    # whenever it isolated fewer than two work bouts — which is what a
    # graded test stopped low looks like. Every other session keeps the
    # original gate order.
    graded = prescribes_graded_stages(planned_work, declared_test=declared_test)

    if interval_analysis is None and not graded:
        return _not_applicable(sport_value, "no_interval_analysis")

    if not planned_work:
        return _not_applicable(sport_value, "steady_state_plan")

    if not prescribes_repetitions(planned_work, declared_test=declared_test):
        return _not_applicable(
            sport_value,
            "continuous_prescription",
            _continuous_notes(planned_work[0], interval_analysis or {}),
        )

    # The metric each bout is compared on follows the anchor ITS
    # prescription names (see _compare_pair), so the session-level
    # target_metric is read back off the comparisons rather than decided
    # up front from the sport's primary threshold.
    profile = {k: v for k, v in (athlete_metrics or {}).items() if v is not None}

    if graded:
        lap_bouts = _lap_bouts(laps)
        if not lap_bouts:
            return _not_applicable(
                sport_value,
                "graded_stages_unmeasured",
                _graded_unmeasured_notes(planned_work, interval_analysis or {}),
            )
        # The WHOLE plan is the template, not just its work steps: a
        # warm-up lap belongs to the prescribed warm-up, so it is matched
        # there instead of being scored as an unprescribed repetition. The
        # stage rows are then read back off the alignment.
        comparisons = [
            c
            for c in _align_and_compare(all_planned, lap_bouts, profile)
            if c.planned is None or c.planned.intent == "work"
        ]
        comparisons = _apply_stopping_condition(comparisons, general_info)
        score = _graded_score(planned_work, comparisons)
        notes = _graded_notes(planned_work, comparisons, general_info)
    else:
        steps = _watch_steps(interval_analysis or {})
        if steps:
            paired = _pair_with_watch_steps(all_planned, planned_work, steps, profile)
            if paired is None:
                return _not_applicable(sport_value, "no_work_bouts_detected")
            comparisons = paired
        else:
            actuals = _extract_actual_bouts(interval_analysis or {})
            if not actuals:
                return _not_applicable(sport_value, "no_work_bouts_detected")
            comparisons = _align_and_compare(planned_work, actuals, profile)
        score = _score(planned_work, comparisons)
        notes = _summary_notes(planned_work, comparisons, score)

    target_metric = _session_target_metric(comparisons)
    sets = _roll_up_sets(planned_work, comparisons)
    verdict = _verdict(score)
    compared_on = {c.target_metric for c in comparisons if c.target_delta_pct is not None}
    if "heart_rate" in compared_on:
        notes.append("Targets compared via heart rate (prescription anchored on LTHR)")
    if len(compared_on) > 1:
        notes.append(f"Targets compared on more than one metric ({', '.join(sorted(compared_on))})")

    return IntervalAdherence(
        applicable=True,
        reason=None,
        sport=sport_value,
        verdict=verdict,
        adherence_score=round(score, 1),
        target_metric=target_metric,
        used_thresholds=target_metric is not None,
        bout_comparisons=comparisons,
        sets=sets,
        summary_notes=notes,
    )


def declares_test(general_info: dict[str, Any] | None) -> bool:
    """Whether the PLAN declares this session a structured test.

    Read off the prescription's ``general_info`` — ``workout_type: test`` or a
    ``test_protocol_id`` from the registry — never inferred from how hard or
    how long the effort looks. Both markers are enforced at write time
    (`plan_validate` is fail-closed and a test holds every protocol table to
    the registry), so a session that reaches here declaring a test is a
    session somebody deliberately authored as one.
    """
    gi = general_info or {}
    return gi.get("workout_type") == _TEST_WORKOUT_TYPE or gi.get("test_protocol_id") is not None


def prescribes_repetitions(planned_work: list[PlannedBout], *, declared_test: bool) -> bool:
    """Whether the plan prescribes efforts this comparator can COUNT.

    The comparator's unit of judgment is a prescribed repetition: a bounded
    effort that can be found, missed, or done twice. Its score is
    ``credit / planned_count`` with a penalty per unmatched actual bout, so it
    answers "how many of the prescribed reps happened, and how close to target
    were they". That question has to have been ASKED by the plan.

    A continuous prescription — one uninterrupted work step, no repeat, no
    sibling work step — asks no such question. Its rep count is 1 by accident of
    flattening, and the bouts a detector isolates inside it are segmentation of
    one effort (a hill, a junction, a headwind), not repetitions. Scoring them
    reported a normal easy run as ``0/1 planned reps; 1 missed; 4 extra`` →
    ``off_plan`` (issue #214, seen in 15 of 20 routine retrospectives).

    So the plan prescribes repetitions when any of these holds — each one a
    fact the plan STATES, in the Structured Authoring Contract's own terms:

    - **≥ 2 work bouts.** Several distinct efforts were authored, so their
      count and order are prescribed and a missing one is a real absence.
    - **A `repeat` node** (``set_id is not None``, i.e. ``repeat.count`` was
      authored). The contract's own repetition marker; ``count: 1`` still says
      "this is one rep of a set", so it is honoured.
    - **A declared test** (``declared_test``). The single effort IS the
      prescribed unit — a 20-minute FTP test, a 1609 m CS trial — so "found /
      not found, and at what output" is exactly the answer that matters, and a
      test the athlete skipped must still read as missed.

    A blanket ``len(planned_work) == 1`` exemption would have silenced that last
    family, which is why the declaration is consulted rather than the shape.
    """
    if len(planned_work) >= 2:
        return True
    if any(b.set_id is not None for b in planned_work):
        return True
    return declared_test


def prescribes_graded_stages(planned_work: list[PlannedBout], *, declared_test: bool) -> bool:
    """Whether the plan prescribes a GRADED LADDER — stages climbed bottom-up.

    A graded (incremental / step / ramp) protocol is not a set of repetitions.
    Its stages are rungs: each one is deliberately EASIER than the next, the
    bottom ones are deliberately easy, and the athlete climbs until the
    protocol's stop criterion fires. Both of those facts break the ordinary
    comparator — the first silently, through the evidence it is handed.

    The rule reads only what the plan STATES, in the Structured Authoring
    Contract's own fields, never how the session was executed:

    - **The plan DECLARES a test** (``declared_test``). The fail-closed marker
      the module already trusts: ``workout_type: test`` or a registry
      ``test_protocol_id``, both enforced at write time. A progression ride
      with rising blocks is an ascending ladder too, but nobody declared it a
      protocol and no stop criterion governs it, so it keeps the ordinary path.
    - **At least :data:`GRADED_LADDER_MIN_STAGES` work steps.**
    - **Every work step names a percent of the SAME anchor** — one ladder, one
      metric. ``threshold_pace``/``threshold_speed`` are one anchor
      (:func:`~traen.intensity_resolver.canonical_of`).
    - **Those percents strictly ascend.** This is the graded shape itself. An
      interval set repeats one percent, an over-under alternates, a
      descending-ladder finisher falls — none of them is a graded protocol,
      and none of them gets this treatment.

    A graded test authored WITHOUT per-stage percent targets (stages named only
    in prose, or carried as RPE) does not read as a ladder here, and keeps the
    ordinary path. That is deliberate: the ladder is a claim about the
    prescription, and the prescription has to make it.
    """
    if not declared_test:
        return False
    if len(planned_work) < GRADED_LADDER_MIN_STAGES:
        return False
    if any(b.intensity_percent is None or not b.intensity_of for b in planned_work):
        return False
    if len({canonical_of(b.intensity_of) for b in planned_work}) != 1:
        return False
    percents = [float(b.intensity_percent) for b in planned_work]  # type: ignore[arg-type]
    return all(lower < higher for lower, higher in zip(percents, percents[1:], strict=False))


def prescribes_low_intensity(bout: PlannedBout, zone_sets: dict[Any, Any] | None = None) -> bool:
    """Whether a step's own prescription puts it in the LOW domain of the three-zone model.

    Read only off what the step states, through the tables that already say it:

    - **a zone** (``Z2``, ``Endurance``, a sub-zone): its domain in its anchor's served zone
      system (:func:`traen.intensity_domains.zone_class`);
    - **a percent of an anchor**: the domain of the band that fraction falls in, in the
      athlete's own zone set for that anchor where ``zone_sets`` holds one, else the defaults
      (:func:`traen.intensity_domains.domain_bands`; by the defaults, low is under 88 % of
      threshold speed, 75 % of FTP and 90 % of LTHR);
    - **else an RPE**: its midpoint (a range reads its middle, 2-3 is 2.5; one value is itself)
      below the endurance levels' CR10 ceiling (:func:`traen.rpe.bout_rpe_range`, 3), so 2-3
      is low and 3 or 3-4 is not, as :func:`traen.rpe.bout_level` reads 3 as tempo.

    An offset target, an open step and a name the tables do not know read not-low: the step
    then keeps whatever role it had, which is fail-closed for :func:`rep_plan` (E-S132).
    """
    of = bout.intensity_of
    try:
        if of and bout.intensity_zone is not None:
            return zone_class(anchor_zone_key(of), bout.intensity_zone).domain == "low"
        if of and bout.intensity_percent is not None:
            bands = domain_bands(anchor_zone_key(of), zone_sets)
            return band_at(bands, float(bout.intensity_percent) / 100.0).domain == "low"
    except KeyError:
        return False
    if of and bout.intensity_offset is not None:
        return False
    rating = authored_rpe(bout.rpe_min, bout.rpe_max)
    if rating is None:
        return False
    endurance = bout_rpe_range("endurance")
    return endurance is not None and endurance[1] is not None and rating < endurance[1]


def rep_plan(all_planned: list[PlannedBout], zone_sets: dict[Any, Any] | None = None) -> list[PlannedBout]:
    """The flattened plan as the comparator counts its reps: a low-intensity work step that
    leads or trails a plan's repeats is the session's warm-up or cool-down, not a rep.

    The rule, when the plan holds a ``repeat`` with a work step in it: each work step OUTSIDE
    every repeat that comes before the first repeated work step, and is low intensity
    (:func:`prescribes_low_intensity`), reads as a ``warmup``; each such step after the last
    repeated work step reads as a ``cooldown``. The walk from either end stops at the first work
    step that is not one (a repeat's rep, or a step at tempo or above), so a tempo block before
    strides stays a rep, and so does an easy step between two repeats. Everything else is
    unchanged: a plan of repeats only, a plan whose first step is authored as a warm-up, a single
    continuous step (no repeat: ``continuous_prescription`` decides), several work steps with no
    repeat, and every recovery.

    Why: an "easy run + 6 strides" is authored as one long easy work step and a repeat of six;
    counted as reps it read "7/7 planned reps", made the easy block ``rep:1`` and the strides
    ``rep:2..7``, and signed the session ``7x`` so no other strides session compared with it.
    The easy block is the run the strides sit in, and the watch's own export already runs it as
    a warm-up step. A counting convention: no source defines it (E-S132). The copies keep their
    ``order``, so a comparison and the segment map find the authored step by it; only ``intent``
    changes.
    """
    repeated = [i for i, b in enumerate(all_planned) if b.intent == "work" and b.set_id is not None]
    if not repeated:
        return list(all_planned)
    out = list(all_planned)
    for indices, intent in (
        (range(repeated[0]), "warmup"),
        (range(len(all_planned) - 1, repeated[-1], -1), "cooldown"),
    ):
        for i in indices:
            bout = all_planned[i]
            if bout.intent != "work":
                continue
            if bout.set_id is not None or not prescribes_low_intensity(bout, zone_sets):
                break
            out[i] = bout.model_copy(update={"intent": intent})
    return out


def comparator_plan(
    all_planned: list[PlannedBout], *, declared_test: bool, zone_sets: dict[Any, Any] | None = None
) -> list[PlannedBout]:
    """The flattened plan the comparator aligns: a declared graded ladder as authored (every
    stage is a rung, the easy ones included), any other plan as :func:`rep_plan` reads it. Its
    work steps are the reps the comparator counts; the segment map numbers ``rep:N`` by them."""
    work = [b for b in all_planned if b.intent == "work"]
    if prescribes_graded_stages(work, declared_test=declared_test):
        return list(all_planned)
    return rep_plan(all_planned, zone_sets)


def stage_evidence(laps: Any) -> list[dict[str, Any]]:
    """Normalise an activity's laps into the dicts :meth:`classify` reads.

    Accepts ``ActivitySplit`` ORM rows, ``SplitResult`` transformer dataclasses
    (the two name these fields identically) or plain dicts, and returns them in
    the order given. **No LAP is filtered here** — not by intensity, not by
    the split classifier's label, not by duration. Deciding which laps were
    stages is the alignment's job, and it makes that decision against the plan.

    The one thing dropped is not a lap: a pool swim's ``length`` rows (#319)
    share the table and the sequence with the laps, and a graded swim ladder is
    judged on its intervals, not on every 25 m traversal inside them.
    """
    out: list[dict[str, Any]] = []
    for lap in laps or []:
        if isinstance(lap, dict):
            if is_length_split(lap.get("split_type")):
                continue
            out.append({key: lap.get(key) for key in _LAP_FIELDS})
        else:
            if is_length_split(getattr(lap, "split_type", None)):
                continue
            out.append({key: getattr(lap, key, None) for key in _LAP_FIELDS})
    return out


def planned_target(planned: PlannedBout, profile: dict[str, Any] | None) -> tuple[float, str] | None:
    """The absolute target a percent- or offset-mode prescription names, and its metric.

    Resolved against the anchor the prescription NAMES (``intensity_of``)
    through the exporter resolver — the resolution the Garmin/Zwift push and
    the forecast estimator use — so 85 % of ``lthr_run`` is 85 % of the
    athlete's run LTHR in bpm whatever other thresholds the athlete has (audit
    2.8). A swim offset ("+5s/100m" off CSS) resolves to the speed of CSS pace
    plus the offset. Returns ``(value, kind)`` with ``kind`` one of ``power`` /
    ``speed`` / ``heart_rate``, or None when the bout carries no percent or
    offset target, the athlete has no value for the named anchor, or an offset
    names an anchor that is not a speed (``offset_resolvable``): then there is
    no target to compare, never a wrong one.
    """
    point = planned.intensity_percent is not None or planned.intensity_offset is not None
    if not point or not planned.intensity_of or not profile:
        return None
    if planned.intensity_offset is not None and not offset_resolvable(planned.intensity_of):
        return None
    try:
        target = IntensityTarget(
            percent=planned.intensity_percent, offset=planned.intensity_offset, of=planned.intensity_of
        )
        resolved = resolve_intensity(target, profile, {})
    except (ValueError, KeyError):
        return None
    return float(resolved["value"]), str(resolved["kind"])


def adherence_to_dict(result: IntervalAdherence) -> dict[str, Any]:
    """Serialise an IntervalAdherence to the JSON-column dict shape.

    ``model_dump`` recurses through the nested bout/set models and keeps each
    number as its source held it (the schema's ``Number``); the str-Enum members
    serialise to their string values. This is exactly what is stored on
    ``ActivityResult.interval_adherence``.
    """
    return result.model_dump()


# -------------------- helpers --------------------


def _not_applicable(sport_value: str, reason: str, notes: list[str] | None = None) -> IntervalAdherence:
    return IntervalAdherence(
        applicable=False,
        reason=reason,
        sport=sport_value,
        verdict=None,
        adherence_score=None,
        target_metric=None,
        used_thresholds=False,
        bout_comparisons=[],
        sets=[],
        summary_notes=list(notes or []),
    )


def _prescribed_step(bout: PlannedBout) -> str:
    if bout.duration_seconds:
        return f"one work step of {duration_text(bout.duration_seconds)}"
    if bout.distance_meters:
        return f"one work step of {bout.distance_meters:g} m"
    return "one open-ended work step"


def _continuous_notes(bout: PlannedBout, interval_analysis: dict[str, Any]) -> list[str]:
    """The basis statement a continuous prescription is reported on.

    It says what the plan asked for, that rep adherence does not apply, and how
    many bouts the detector isolated — labelled as segmentation. It deliberately
    does NOT compare those bouts' total against the prescribed duration: the
    totals matching would establish nothing about whether the prescribed
    intensity was held, and stating it beside "continuous effort" invites
    exactly that reading.
    """
    detected = len(_extract_actual_bouts(interval_analysis))
    notes = [
        f"Continuous prescription: {_prescribed_step(bout)}, no prescribed repetitions — "
        "rep-count adherence does not apply.",
    ]
    if detected:
        notes.append(
            f"The detector isolated {detected} bout(s) inside it; that is segmentation of one "
            "continuous effort, not reps, and says nothing about whether the prescribed "
            "intensity was held."
        )
    notes.append("Judge this session on its duration and its executed time-in-zone.")
    return notes


def _extract_actual_bouts(interval_analysis: dict[str, Any]) -> list[ActualBout]:
    """Flatten ``interval_analysis["sets"][...]["bouts"][...]`` into
    a single ordered list of :class:`ActualBout`. Each bout's recovery
    duration is taken positionally from the same set's ``recoveries``
    list (recovery i follows bout i).
    """
    actuals: list[ActualBout] = []
    global_order = 0
    for set_dict in interval_analysis.get("sets", []) or []:
        set_order = set_dict.get("set_order", 0)
        bouts = set_dict.get("bouts", []) or []
        recoveries = set_dict.get("recoveries", []) or []
        for i, b in enumerate(bouts):
            global_order += 1
            recovery_sec = None
            if i < len(recoveries):
                rec = recoveries[i]
                if rec is not None:
                    recovery_sec = rec.get("duration_sec")
            actuals.append(
                ActualBout(
                    actual_set_order=set_order,
                    order=global_order,
                    duration_sec=int(b.get("duration_sec") or 0),
                    distance_m=b.get("distance_m"),
                    avg_speed=b.get("avg_speed"),
                    avg_power=b.get("avg_power"),
                    avg_hr=b.get("avg_hr"),
                    recovery_sec_after=recovery_sec,
                    start_sec=b.get("start_sec"),
                    end_sec=b.get("end_sec"),
                )
            )
    return actuals


def _watch_steps(interval_analysis: dict[str, Any]) -> list[tuple[str, ActualBout]]:
    """The watch's own steps the analysis stored (``watch_steps``), each with its kind, as the
    comparator's evidence, or ``[]`` without step data. ``order`` is the step's 1-based place
    among the steps; an active step's ``actual_set_order`` is the stored set holding its bout,
    and 0 for a step in no set (warm-up, recovery, cool-down); ``recovery_sec_after`` is the
    following step's duration when that step is a recovery or a rest."""
    steps = interval_analysis.get("watch_steps") or []
    set_of_bout = {
        bout.get("start_sec"): set_dict.get("set_order", 0)
        for set_dict in interval_analysis.get("sets", []) or []
        for bout in set_dict.get("bouts", []) or []
    }
    out: list[tuple[str, ActualBout]] = []
    for i, step in enumerate(steps):
        kind = str(step.get("kind"))
        following = steps[i + 1] if i + 1 < len(steps) else None
        recovery_sec = (
            following.get("duration_sec")
            if following is not None and following.get("kind") in _RECOVERY_STEP_KINDS
            else None
        )
        out.append(
            (
                kind,
                ActualBout(
                    actual_set_order=set_of_bout.get(step.get("start_sec"), 0) if kind == _WORK_STEP_KIND else 0,
                    order=i + 1,
                    duration_sec=int(step.get("duration_sec") or 0),
                    distance_m=step.get("distance_m"),
                    avg_speed=step.get("avg_speed"),
                    avg_power=step.get("avg_power"),
                    avg_hr=step.get("avg_hr"),
                    recovery_sec_after=recovery_sec,
                    start_sec=step.get("start_sec"),
                    end_sec=step.get("end_sec"),
                ),
            )
        )
    return out


def _paired_work(comparisons: list[BoutComparison]) -> int:
    """How many of the plan's work steps a pairing found a recorded counterpart for."""
    return sum(1 for c in comparisons if c.planned is not None and c.actual is not None)


def _extras(comparisons: list[BoutComparison]) -> int:
    """How many recorded active steps a pairing left as unprescribed reps."""
    return sum(1 for c in comparisons if c.planned is None)


def _whole_plan_comparisons(
    all_planned: list[PlannedBout],
    steps: list[tuple[str, ActualBout]],
    profile: dict[str, Any],
) -> list[BoutComparison]:
    """The plan's whole flattened sequence aligned to the watch's whole step sequence (the
    module docstring's last section), read back as the plan's work steps: each paired or
    MISSED, plus an EXTRA for every active step no plan step took. A pair whose plan step is not
    work, and a warm-up, recovery or cool-down step left unpaired, is no comparison."""
    kind_of = {bout.order: kind for kind, bout in steps}

    def cost(planned: PlannedBout, actual: ActualBout) -> float:
        if kind_of[actual.order] in _STEP_KIND_FOR_INTENT.get(planned.intent, frozenset()):
            return _pair_cost(planned, actual)
        if planned.set_id is not None:
            return _ALIGN_REFUSE_PAIR
        return _pair_cost(planned, actual) + _ALIGN_KIND_COST

    comparisons: list[BoutComparison] = []
    for planned, actual in _align_bouts(all_planned, [bout for _, bout in steps], cost=cost):
        if planned is not None and planned.intent == "work":
            comparisons.append(_compare_pair(planned, actual, profile) if actual is not None else _missed(planned))
        elif planned is None and actual is not None and kind_of[actual.order] == _WORK_STEP_KIND:
            comparisons.append(_extra(actual))
    return comparisons


def _pair_with_watch_steps(
    all_planned: list[PlannedBout],
    planned_work: list[PlannedBout],
    steps: list[tuple[str, ActualBout]],
    profile: dict[str, Any],
) -> list[BoutComparison] | None:
    """The comparisons for a recording that carries the watch's own steps, by the module
    docstring's rule: the whole-plan alignment when it finds more of the plan's work steps than
    pairing them with the active steps alone, or as many with fewer extra reps (an easy lead-in
    :func:`rep_plan` reads as the warm-up, run as an active step, is the plan's and no extra
    rep), else that pairing. None when the watch recorded no
    active step and the whole plan finds no work either: no work bouts were detected, as
    without step data."""
    active = [bout for kind, bout in steps if kind == _WORK_STEP_KIND]
    by_active = _align_and_compare(planned_work, active, profile)
    whole = _whole_plan_comparisons(all_planned, steps, profile)
    paired_whole, paired_active = _paired_work(whole), _paired_work(by_active)
    if paired_whole > paired_active or (paired_whole == paired_active and _extras(whole) < _extras(by_active)):
        return whole
    if not active:
        return None
    return by_active


def _speed_from_pace(pace: str | None) -> float | None:
    """A lap's ``"M:SS"`` pace per km as speed in m/s.

    The comparator's run/swim targets resolve to SPEED (``threshold_speed`` /
    ``css``), while a lap stores pace — so a graded pace ladder is uncomparable
    until this conversion happens. Returns None for anything unparseable rather
    than a wrong speed.
    """
    seconds = clock_seconds(pace)
    if not seconds:
        return None
    return 1000.0 / seconds


def _lap_bouts(laps: list[dict[str, Any]] | None) -> list[ActualBout]:
    """Every recorded lap as an ordered :class:`ActualBout` — the graded path's
    evidence.

    A lap with no duration is not measurement and is dropped; nothing else is.
    In particular the split classifier's ``split_type`` is not consulted: it is
    the label that dropped four stages of an eight-stage test before the
    comparator ever saw them (issue #263).
    """
    bouts: list[ActualBout] = []
    for lap in laps or []:
        duration = lap.get("duration_seconds")
        if not duration or int(duration) <= 0:
            continue
        bouts.append(
            ActualBout(
                actual_set_order=1,
                order=len(bouts) + 1,
                duration_sec=int(duration),
                distance_m=lap.get("distance_meters"),
                avg_speed=_speed_from_pace(lap.get("avg_pace")),
                avg_power=lap.get("avg_power"),
                avg_hr=lap.get("avg_hr"),
                recovery_sec_after=None,
            )
        )
    return bouts


def _declared_protocol(general_info: dict[str, Any] | None) -> str | None:
    value = (general_info or {}).get("test_protocol_id")
    return str(value) if value else None


def _apply_stopping_condition(
    comparisons: list[BoutComparison],
    general_info: dict[str, Any] | None,
) -> list[BoutComparison]:
    """Re-label the TRAILING unexecuted rungs of a criterion-terminated ladder.

    ``lt1_power_talk`` says "stop when the athlete reaches the Equivocal
    stage"; ``ftp_ramp`` says "continue to failure". The rungs above the point
    where that criterion fires were prescribed CONDITIONALLY, so reporting them
    as missed reps demands work the protocol never asked for. They become
    :attr:`BoutOutcome.NOT_REACHED` — still listed, still visibly unexecuted,
    but out of the score's denominator (:func:`_graded_score`).

    Three fences keep this from becoming a blanket exemption:

    - the DECLARED protocol must be in
      :data:`~traen.plan.test_protocols.CRITERION_TERMINATED_TEST_PROTOCOLS`
      (``lt1_swim_step``'s 7x200 m ladder states no criterion and is not);
    - at least one stage must have been EXECUTED — a test that never happened
      keeps every stage MISSED, which is what makes a skipped test visible;
    - only the trailing contiguous run converts. A gap in the middle of the
      ladder is a broken ladder, not a stop, and stays MISSED.
    """
    protocol = _declared_protocol(general_info)
    if protocol not in CRITERION_TERMINATED_TEST_PROTOCOLS:
        return comparisons
    if not any(c.planned is not None and c.actual is not None for c in comparisons):
        return comparisons

    out = list(comparisons)
    for i in range(len(out) - 1, -1, -1):
        if out[i].planned is None:  # an unmatched lap, not a rung
            continue
        if out[i].outcome != BoutOutcome.MISSED:
            break
        out[i] = out[i].model_copy(update={"outcome": BoutOutcome.NOT_REACHED})
    return out


def _graded_score(planned_work: list[PlannedBout], comparisons: list[BoutComparison]) -> float:
    """Credit over the stages the protocol actually ASKED for.

    Same per-stage credit as :func:`_score` (on target full, under/over half),
    but the denominator drops the rungs above the stop criterion, and an
    unmatched lap carries no penalty: how many times the athlete pressed the
    lap button is not a count of unprescribed repetitions.
    """
    not_reached = sum(1 for c in comparisons if c.outcome == BoutOutcome.NOT_REACHED)
    denominator = len(planned_work) - not_reached
    if denominator <= 0:
        return 0.0
    credit = 0.0
    for c in comparisons:
        if c.planned is None:
            continue
        if c.outcome == BoutOutcome.ON_TARGET:
            credit += BOUT_CREDIT_ON_TARGET
        elif c.outcome in (BoutOutcome.UNDER, BoutOutcome.OVER):
            credit += BOUT_CREDIT_DEVIATING
    return max(0.0, 100.0 * credit / denominator)


def _ladder_is_ascending(comparisons: list[BoutComparison], planned_work: list[PlannedBout]) -> bool:
    """Whether the EXECUTED stages rose, rung by rung, on the ladder's own metric.

    The one structural claim a graded protocol makes about its execution. Read
    on the metric the ladder's anchor resolves to (power / speed / heart rate),
    which needs no athlete threshold — so a reordered ladder is still caught
    for an athlete the comparator cannot resolve targets for. Unmeasured stages
    are skipped rather than assumed.
    """
    try:
        metric = kind_for(canonical_of(planned_work[0].intensity_of) or "")
    except KeyError:
        return True
    values = [
        v
        for c in comparisons
        if c.planned is not None and c.actual is not None
        and (v := _actual_target_value(c.actual, metric)) is not None
    ]
    return all(lower < higher for lower, higher in zip(values, values[1:], strict=False))


def _graded_unmeasured_notes(
    planned_work: list[PlannedBout],
    interval_analysis: dict[str, Any],
) -> list[str]:
    """The refusal a graded ladder gets when no lap evidence reached it.

    It names what is missing rather than scoring the detected bouts: those are
    whatever the intensity classifier called work, which on a graded protocol
    is its top rungs and nothing else.
    """
    detected = len(_extract_actual_bouts(interval_analysis))
    notes = [
        f"Graded protocol: {len(planned_work)} prescribed stages, and no per-lap record of this "
        "activity — stage adherence cannot be determined.",
    ]
    if detected:
        notes.append(
            f"The detector isolated {detected} work bout(s), which is the part of the ladder that "
            "cleared the generic work-intensity threshold, not the stages the plan prescribed."
        )
    notes.append("Judge this session on its duration and its executed time-in-zone.")
    return notes


def _graded_notes(
    planned_work: list[PlannedBout],
    comparisons: list[BoutComparison],
    general_info: dict[str, Any] | None,
) -> list[str]:
    """What the coach is told about a graded test — in stages, never in reps."""
    stages = [c for c in comparisons if c.planned is not None]
    executed = sum(1 for c in stages if c.actual is not None)
    missed = sum(1 for c in stages if c.outcome == BoutOutcome.MISSED)
    not_reached = sum(1 for c in stages if c.outcome == BoutOutcome.NOT_REACHED)
    unmatched_laps = sum(1 for c in comparisons if c.planned is None)

    notes = [f"Graded protocol: {executed} of {len(planned_work)} prescribed stage(s) executed"]

    if not_reached:
        protocol = _declared_protocol(general_info) or "this protocol"
        notes.append(
            f"{protocol} stops at its own criterion — the {not_reached} higher stage(s) were not "
            "reached, and are not counted as missed."
        )
    if missed:
        notes.append(f"{missed} prescribed stage(s) missed")
    if unmatched_laps:
        notes.append(
            f"{unmatched_laps} recorded lap(s) matched no prescribed step, and count against nothing "
            "— how the athlete lapped is not a count of unprescribed repetitions."
        )
    if executed and not _ladder_is_ascending(comparisons, planned_work):
        notes.append(
            "The executed stages did not rise in order — the ladder was not climbed as prescribed."
        )

    target_deltas = [c.target_delta_pct for c in stages if c.target_delta_pct is not None]
    if target_deltas:
        avg = sum(target_deltas) / len(target_deltas)
        notes.append(f"Avg target deviation: {avg * 100:+.1f}%")
    elif executed:
        anchor = planned_work[0].intensity_of or "its anchor"
        notes.append(
            f"No stage target resolved (no {anchor} on file) — stages compared on duration only, "
            "which says nothing about the intensity held."
        )
    return notes


def _pair_cost(planned: PlannedBout, actual: ActualBout) -> float:
    """Size dissimilarity of a candidate pair — relative duration difference,
    else relative distance difference, else a neutral cost (mildly favouring
    the pairing over two gaps).

    Bouts more than :data:`_MAX_PAIR_SIZE_RATIO` apart in size are refused
    outright rather than left to the gap arithmetic. The ceiling that emerges
    from ``2 x _ALIGN_GAP_COST`` is one-sided — a relative difference is
    measured against the PLANNED size, so a bout at a quarter of plan scores
    0.75 and pairs, while one at twice plan scores 1.00 and does not. That
    asymmetry reported a 50 m rep as the athlete's execution of a planned 200 m
    maximal. Nothing about a factor-of-four size difference is the same bout,
    in either direction, so the guard is expressed as a ratio.
    """
    for planned_size, actual_size in (
        (planned.duration_seconds, actual.duration_sec),
        (planned.distance_meters, actual.distance_m),
    ):
        if planned_size and actual_size:
            ratio = actual_size / planned_size
            if not (1 / _MAX_PAIR_SIZE_RATIO <= ratio <= _MAX_PAIR_SIZE_RATIO):
                return _ALIGN_REFUSE_PAIR
            return abs(actual_size - planned_size) / planned_size
    return _ALIGN_NEUTRAL_COST


def _align_bouts(
    planned_work: list[PlannedBout],
    actuals: list[ActualBout],
    *,
    cost: Callable[[PlannedBout, ActualBout], float] = _pair_cost,
) -> list[tuple[PlannedBout | None, ActualBout | None]]:
    """Order-preserving global alignment (Needleman–Wunsch) of planned vs
    actual work bouts. Cost: ``cost`` per pair (:func:`_pair_cost`, unless the
    whole-plan alignment adds its kind cost), ``_ALIGN_GAP_COST`` per unmatched
    bout. A mid-set skipped rep aligns as one (planned, None) gap and the
    remaining reps re-pair with their true counterparts — the V1 index-by-index
    cascade is gone.

    Tie-breaking during traceback prefers a planned gap, then an actual gap,
    then a pair — so with identical bouts the unmatched rep lands at the END
    of the sequence (matching the V1 "trailing missed/extra" convention).
    """
    n, m = len(planned_work), len(actuals)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = i * _ALIGN_GAP_COST
    for j in range(1, m + 1):
        dp[0][j] = j * _ALIGN_GAP_COST
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dp[i][j] = min(
                dp[i - 1][j - 1] + cost(planned_work[i - 1], actuals[j - 1]),
                dp[i - 1][j] + _ALIGN_GAP_COST,
                dp[i][j - 1] + _ALIGN_GAP_COST,
            )

    aligned: list[tuple[PlannedBout | None, ActualBout | None]] = []
    i, j = n, m
    eps = 1e-9
    while i > 0 or j > 0:
        if i > 0 and dp[i][j] >= dp[i - 1][j] + _ALIGN_GAP_COST - eps:
            aligned.append((planned_work[i - 1], None))
            i -= 1
        elif j > 0 and dp[i][j] >= dp[i][j - 1] + _ALIGN_GAP_COST - eps:
            aligned.append((None, actuals[j - 1]))
            j -= 1
        else:
            aligned.append((planned_work[i - 1], actuals[j - 1]))
            i -= 1
            j -= 1
    aligned.reverse()
    return aligned


def _align_and_compare(
    planned_work: list[PlannedBout],
    actuals: list[ActualBout],
    profile: dict[str, Any],
) -> list[BoutComparison]:
    """Compare aligned planned/actual bouts; unmatched planned bouts become
    ``MISSED``, unmatched actual bouts become ``EXTRA`` (no target metric —
    nothing was compared)."""
    comparisons: list[BoutComparison] = []
    for planned, actual in _align_bouts(planned_work, actuals):
        if planned is not None and actual is not None:
            comparisons.append(_compare_pair(planned, actual, profile))
        elif planned is not None:
            comparisons.append(_missed(planned))
        elif actual is not None:
            comparisons.append(_extra(actual))
    return comparisons


def _missed(planned: PlannedBout) -> BoutComparison:
    """A planned bout no recorded bout paired with."""
    return BoutComparison(
        outcome=BoutOutcome.MISSED,
        planned=planned,
        actual=None,
        duration_delta_pct=None,
        distance_delta_pct=None,
        target_delta_pct=None,
        target_metric=None,
        within_tolerance=False,
    )


def _extra(actual: ActualBout) -> BoutComparison:
    """A recorded bout no planned bout paired with: nothing was compared."""
    return BoutComparison(
        outcome=BoutOutcome.EXTRA,
        planned=None,
        actual=actual,
        duration_delta_pct=None,
        distance_delta_pct=None,
        target_delta_pct=None,
        target_metric=None,
        within_tolerance=False,
    )


def _session_target_metric(comparisons: list[BoutComparison]) -> str | None:
    """The metric the session's targets were compared on: the one every
    compared bout used, or the most common when a plan mixes anchors (ties
    break alphabetically, so the answer is deterministic). None when no bout
    got a numeric comparison."""
    counts = Counter(c.target_metric for c in comparisons if c.target_delta_pct is not None)
    if not counts:
        return None
    return max(sorted(counts), key=counts.__getitem__)


def _hr_target_usable(planned: PlannedBout, actual: ActualBout) -> bool:
    """HR-anchored targets only compare meaningfully for sub-threshold
    prescriptions held long enough for HR to settle — above ~105 % HR
    saturates, and short reps end before HR catches up. A rep prescribed by
    distance is judged on its recorded length, so a short bout's lagging HR
    (filled for display) never decides a verdict."""
    if planned.intensity_percent is not None and planned.intensity_percent > HR_TARGET_MAX_INTENSITY_PCT:
        return False
    if planned.duration_seconds is not None and planned.duration_seconds < HR_TARGET_MIN_BOUT_SECONDS:
        return False
    if actual.duration_sec is not None and actual.duration_sec < HR_TARGET_MIN_BOUT_SECONDS:
        return False
    return True


def _actual_target_value(actual: ActualBout, target_metric: str) -> float | None:
    if target_metric == "power":
        return actual.avg_power
    if target_metric == "speed":
        return actual.avg_speed
    if target_metric == "heart_rate":
        return actual.avg_hr
    return None


def _compare_pair(
    planned: PlannedBout,
    actual: ActualBout,
    profile: dict[str, Any],
) -> BoutComparison:
    duration_delta = None
    duration_tolerance = DURATION_TOLERANCE_PCT
    if planned.duration_seconds and actual.duration_sec:
        planned_s = float(round(planned.duration_seconds)) or float(planned.duration_seconds)
        duration_delta = (actual.duration_sec - planned_s) / planned_s
        duration_tolerance = max(DURATION_TOLERANCE_PCT, DURATION_TOLERANCE_MIN_S / planned_s)

    distance_delta = None
    if planned.distance_meters and actual.distance_m:
        distance_delta = (actual.distance_m - planned.distance_meters) / planned.distance_meters

    # The target is the anchor THIS bout names, compared to the actual value of
    # THAT metric (audit 2.8). No named anchor on file -> no target delta.
    target_delta = None
    target_metric = None
    resolved = planned_target(planned, profile)
    if resolved is not None:
        planned_value, kind = resolved
        if kind != "heart_rate" or _hr_target_usable(planned, actual):
            actual_value = _actual_target_value(actual, kind)
            if planned_value and actual_value:
                target_delta = (actual_value - planned_value) / planned_value
                target_metric = kind

    outcome = _decide_outcome(duration_delta, distance_delta, target_delta, duration_tolerance=duration_tolerance)
    within_tolerance = outcome == BoutOutcome.ON_TARGET

    return BoutComparison(
        outcome=outcome,
        planned=planned,
        actual=actual,
        duration_delta_pct=duration_delta,
        distance_delta_pct=distance_delta,
        target_delta_pct=target_delta,
        target_metric=target_metric,
        within_tolerance=within_tolerance,
    )


def _decide_outcome(
    duration_delta: float | None,
    distance_delta: float | None,
    target_delta: float | None,
    *,
    duration_tolerance: float = DURATION_TOLERANCE_PCT,
) -> BoutOutcome:
    """``duration_tolerance`` is the relative band a duration is on target within: the wider of
    :data:`DURATION_TOLERANCE_PCT` and :data:`DURATION_TOLERANCE_MIN_S` of the planned step.

    Priority:
    1. If we have a numeric target delta (from athlete thresholds), it
       drives the outcome — that's the most physiologically meaningful
       signal.
    2. Otherwise fall back to duration delta (longer = ``OVER``,
       shorter = ``UNDER``), on target within ``duration_tolerance``.
    3. Then distance delta (distance-mode reps — swim/run — with no planned
       duration): further = ``OVER``, shorter = ``UNDER``.
    4. With no signal: default to ``ON_TARGET`` (no evidence of deviation —
       better than false-flagging).
    """
    if target_delta is not None:
        if abs(target_delta) <= TARGET_TOLERANCE_PCT:
            return BoutOutcome.ON_TARGET
        return BoutOutcome.UNDER if target_delta < 0 else BoutOutcome.OVER

    if duration_delta is not None:
        if abs(duration_delta) <= duration_tolerance + 1e-9:
            return BoutOutcome.ON_TARGET
        return BoutOutcome.OVER if duration_delta > 0 else BoutOutcome.UNDER

    if distance_delta is not None:
        if abs(distance_delta) <= DISTANCE_TOLERANCE_PCT:
            return BoutOutcome.ON_TARGET
        return BoutOutcome.OVER if distance_delta > 0 else BoutOutcome.UNDER

    return BoutOutcome.ON_TARGET


def _roll_up_sets(
    planned_work: list[PlannedBout],
    comparisons: list[BoutComparison],
) -> list[SetAdherence]:
    planned_count_by_set: dict[int | None, int] = {}
    for p in planned_work:
        planned_count_by_set[p.set_id] = planned_count_by_set.get(p.set_id, 0) + 1

    by_set: dict[int | None, list[BoutComparison]] = {}
    for c in comparisons:
        sid = c.planned.set_id if c.planned is not None else None
        by_set.setdefault(sid, []).append(c)

    sets: list[SetAdherence] = []
    for sid in sorted(by_set.keys(), key=lambda x: (x is None, x or 0)):
        comps = by_set[sid]
        # The set's reps done are its PAIRED reps: an extra has no planned rep and sits in the
        # ``None`` bucket beside the top-level reps, so counting it there read "3 of 2" over a
        # top-level set whose reps were all missed, and rule 5 never saw the miss (survey A-4).
        # Extras are counted apart, in ``extra_count``.
        actual_count = sum(1 for c in comps if c.actual is not None and c.planned is not None)
        on_target = sum(1 for c in comps if c.outcome == BoutOutcome.ON_TARGET)
        under = sum(1 for c in comps if c.outcome == BoutOutcome.UNDER)
        over = sum(1 for c in comps if c.outcome == BoutOutcome.OVER)
        missed = sum(1 for c in comps if c.outcome == BoutOutcome.MISSED)
        extra = sum(1 for c in comps if c.outcome == BoutOutcome.EXTRA)
        not_reached = sum(1 for c in comps if c.outcome == BoutOutcome.NOT_REACHED)

        dur_deltas = [c.duration_delta_pct for c in comps if c.duration_delta_pct is not None]
        tgt_deltas = [c.target_delta_pct for c in comps if c.target_delta_pct is not None]
        mean_dur = sum(dur_deltas) / len(dur_deltas) if dur_deltas else None
        mean_tgt = sum(tgt_deltas) / len(tgt_deltas) if tgt_deltas else None

        sets.append(
            SetAdherence(
                set_id=sid,
                planned_count=planned_count_by_set.get(sid, 0),
                actual_count=actual_count,
                on_target_count=on_target,
                under_count=under,
                over_count=over,
                missed_count=missed,
                extra_count=extra,
                mean_duration_delta_pct=mean_dur,
                mean_target_delta_pct=mean_tgt,
                not_reached_count=not_reached,
            )
        )
    return sets


def _score(
    planned_work: list[PlannedBout],
    comparisons: list[BoutComparison],
) -> float:
    planned_count = len(planned_work)
    if planned_count == 0:
        return 0.0
    credit = 0.0
    extras = 0
    for c in comparisons:
        if c.planned is None:
            extras += 1
        elif c.outcome == BoutOutcome.ON_TARGET:
            credit += BOUT_CREDIT_ON_TARGET
        elif c.outcome in (BoutOutcome.UNDER, BoutOutcome.OVER):
            credit += BOUT_CREDIT_DEVIATING
        # MISSED contributes 0
    base = 100.0 * credit / planned_count
    penalty = min(EXTRA_REP_PENALTY * extras, EXTRA_REP_PENALTY_CAP)
    return max(0.0, base - penalty)


def _verdict(score: float) -> AdherenceVerdict:
    if score >= _VERDICT_AS_PRESCRIBED:
        return AdherenceVerdict.AS_PRESCRIBED
    if score >= _VERDICT_MOSTLY:
        return AdherenceVerdict.MOSTLY
    if score >= _VERDICT_PARTIAL:
        return AdherenceVerdict.PARTIAL
    return AdherenceVerdict.OFF_PLAN


def _summary_notes(
    planned_work: list[PlannedBout],
    comparisons: list[BoutComparison],
    score: float,
) -> list[str]:
    notes: list[str] = []
    planned_count = len(planned_work)
    matched = sum(1 for c in comparisons if c.planned is not None and c.actual is not None)
    extras = sum(1 for c in comparisons if c.planned is None)
    missed = sum(1 for c in comparisons if c.outcome == BoutOutcome.MISSED)

    notes.append(f"Completed {matched}/{planned_count} planned reps")
    if missed:
        notes.append(f"{missed} planned rep(s) missed")
    if extras:
        notes.append(f"{extras} extra rep(s) beyond plan")

    target_deltas = [c.target_delta_pct for c in comparisons if c.target_delta_pct is not None]
    if target_deltas:
        avg = sum(target_deltas) / len(target_deltas)
        notes.append(f"Avg target deviation: {avg * 100:+.1f}%")

    return notes
