"""Tests for the interval-adherence comparator (traen.analytics.adherence).

Pure compute: a planned ``session_structure`` (snake_case — the
``prescription.model_dump()`` shape) + an ``interval_analysis`` dict + the
optional threshold profile → an IntervalAdherence result. Ported/adapted from
tests/services/test_interval_adherence.py, with the segment/repeat fixtures
switched to **snake_case** keys (``time_minutes``, ``distance_meters``,
``cadence_spm``/``cadence_rpm``) so they double as the end-to-end regression
guard that the comparator reads the flattener's snake_case keys.
"""

from __future__ import annotations

import pytest

from traen.analytics.adherence import (
    adherence_to_dict,
    classify,
    declares_test,
    prescribes_repetitions,
)
from traen.enums import SportType
from traen.schemas.interval_adherence import AdherenceVerdict, BoutOutcome
from traen.transformers.plan_flattener import flatten_plan

# -------------------- helpers (snake_case dump shape) --------------------


def _segment(
    *,
    name,
    intent,
    time_minutes=None,
    distance_meters=None,
    intensity_zone=None,
    intensity_percent=None,
    intensity_of=None,
    cadence_key="cadence_spm",
    cadence_min=None,
    cadence_max=None,
    recovery_style=None,
) -> dict:
    intensity = None
    if intensity_zone or intensity_percent is not None or intensity_of:
        intensity = {"zone": intensity_zone, "percent": intensity_percent, "of": intensity_of, "offset": None}
    cadence = None
    if cadence_min is not None or cadence_max is not None:
        cadence = {"min": cadence_min, "max": cadence_max}
    targets = None
    if intensity or cadence:
        targets = {"intensity": intensity, "rpe": None, cadence_key: cadence}
    pre = None
    if time_minutes is not None or distance_meters is not None:
        mode = "time" if time_minutes is not None else "distance"
        pre = {"mode": mode, "time_minutes": time_minutes, "distance_meters": distance_meters, "open_instruction": None}
    rec = None
    if recovery_style:
        rec = {"style": recovery_style, "guidance": None}
    return {
        "type": "segment",
        "name": name,
        "description": None,
        "activity": None,
        "intent": intent,
        "prescription": pre,
        "targets": targets,
        "recovery": rec,
        "children": None,
        "repeat": None,
        "progression": None,
        "block_summary": None,
    }


def _repeat(*, name, count, children, intent="work") -> dict:
    return {
        "type": "repeat",
        "name": name,
        "description": None,
        "activity": None,
        "intent": intent,
        "prescription": None,
        "targets": None,
        "recovery": None,
        "children": children,
        "repeat": {"count": count, "label": None},
        "progression": None,
        "block_summary": None,
    }


def _bout(order, duration_sec, *, avg_speed=None, avg_power=None, avg_hr=None, distance_m=None) -> dict:
    """Build a BoutAnalysis-shaped dict (matching IntervalAnalysis.to_dict)."""
    return {
        "order": order,
        "start_sec": (order - 1) * 1000,
        "end_sec": (order - 1) * 1000 + duration_sec,
        "duration_sec": duration_sec,
        "distance_m": distance_m,
        "avg_speed": avg_speed,
        "avg_power": avg_power,
        "max_power": avg_power,
        "avg_cadence": None,
        "avg_hr": avg_hr,
    }


def _recovery(order, duration_sec) -> dict:
    return {
        "order": order,
        "duration_sec": duration_sec,
        "recovery_sec": duration_sec,
    }


def _interval_analysis(sets) -> dict:
    return {"sets": sets}


def _set(set_order, bouts, recoveries):
    return {
        "set_order": set_order,
        "bouts": bouts,
        "recoveries": recoveries,
    }


# Reusable plan: 5x800m at threshold pace, 2-min jog recovery
def _five_x_800_plan() -> list[dict]:
    return [
        _segment(name="WU", intent="warmup", time_minutes=15),
        _repeat(
            name="5x800m",
            count=5,
            children=[
                _segment(
                    name="800m hard",
                    intent="work",
                    distance_meters=800,
                    intensity_zone="Z4",
                    intensity_percent=100,
                    intensity_of="threshold_pace",
                ),
                _segment(name="2min jog", intent="recovery", time_minutes=2, recovery_style="jog"),
            ],
        ),
        _segment(name="CD", intent="cooldown", time_minutes=10),
    ]


_RUN_THRESHOLD_SPEED = 4.0


# -------------------- tests --------------------


class TestApplicability:
    def test_strength_session_marks_not_applicable(self):
        result = classify(
            sport=SportType.STRENGTH,
            session_structure=[_segment(name="x", intent="work", time_minutes=10)],
            interval_analysis=_interval_analysis([_set(1, [_bout(1, 600)], [])]),
        )
        assert result.applicable is False
        assert result.reason == "sport_unsupported:strength"
        assert result.verdict is None
        assert result.adherence_score is None

    def test_swim_session_is_applicable(self):
        """Swim passed the sport gate in V2 — CSS scores it like run pace."""
        result = classify(
            sport=SportType.SWIM,
            session_structure=[
                _repeat(
                    name="4x100",
                    count=4,
                    children=[_segment(name="100 m", intent="work", distance_meters=100)],
                )
            ],
            interval_analysis=_interval_analysis(
                [_set(1, [_bout(i, 100, distance_m=100) for i in range(1, 5)], [])]
            ),
        )
        assert result.applicable is True

    def test_no_interval_analysis_marks_not_applicable(self):
        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=None,
        )
        assert result.applicable is False
        assert result.reason == "no_interval_analysis"

    def test_steady_state_plan_marks_not_applicable(self):
        steady = [
            _segment(name="WU", intent="warmup", time_minutes=10),
            _segment(name="Easy", intent="recovery", time_minutes=60, intensity_zone="Z1"),
        ]
        result = classify(
            sport=SportType.RUN,
            session_structure=steady,
            interval_analysis=_interval_analysis([_set(1, [_bout(1, 600)], [])]),
        )
        assert result.applicable is False
        assert result.reason == "steady_state_plan"


class TestContinuousPrescriptionVsRepetitions:
    """Issue #214. A continuous easy session read ``applicable=True``,
    ``adherence_score=0.0``, ``off_plan`` — "Completed 0/1 planned reps; 1
    missed; 4 extra" — because the detector segmented one effort into four
    bouts and every ``intent == "work"`` segment passed the old gate.

    The rule now: a plan is comparable when it prescribes repetitions this
    comparator can COUNT — ≥2 work steps, a ``repeat`` node, or a session the
    plan DECLARES a test. Everything else is a continuous prescription, judged
    on duration + executed time-in-zone by the execution assembler.
    """

    # ---- the defect ------------------------------------------------------

    def test_issue_214_synthetic_reproduction(self):
        """The issue's own database-free repro, verbatim. Against `main` this
        returns (True, 0.0, off_plan)."""
        plan = [
            {
                "type": "segment",
                "intent": "work",
                "prescription": {"time_minutes": 20},
                "targets": {"rpe": {"min": 2, "max": 3}},
            }
        ]
        detected = {"sets": [{"set_order": 0, "bouts": [{"duration_sec": 300} for _ in range(4)]}]}

        result = classify(SportType.RUN, plan, detected)

        assert result.applicable is False
        assert result.reason == "continuous_prescription"
        assert result.adherence_score is None
        assert result.verdict is None
        assert result.bout_comparisons == []
        assert result.sets == []

    def test_fragmented_continuous_easy_states_its_basis(self):
        """A normal authored easy run — warm-up, one continuous Z2 work step,
        cool-down — split by the detector into four bouts. The refusal has to
        SAY why, and must not turn the matching totals into an intensity claim.
        """
        plan = [
            _segment(name="WU", intent="warmup", time_minutes=10),
            _segment(name="Easy 40'", intent="work", time_minutes=40, intensity_zone="Z2"),
            _segment(name="CD", intent="cooldown", time_minutes=5),
        ]
        ia = _interval_analysis([_set(1, [_bout(i, 600, avg_hr=132) for i in range(1, 5)], [])])

        result = classify(sport=SportType.RUN, session_structure=plan, interval_analysis=ia)

        assert (result.applicable, result.reason) == (False, "continuous_prescription")
        joined = " ".join(result.summary_notes)
        assert "Continuous prescription" in joined
        assert "40 min" in joined
        assert "4 bout(s)" in joined
        assert "segmentation" in joined
        assert "time-in-zone" in joined
        # No rep bookkeeping anywhere in the honest answer.
        assert not any("planned rep" in n or "extra rep" in n for n in result.summary_notes)

    # ---- what must NOT be silenced ---------------------------------------

    def test_a_genuinely_missed_interval_is_still_reported(self):
        """4 of 5 planned 800s executed: the fifth is MISSED and the score says
        so. The fix must not buy its honesty by muting real absences."""
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, [_recovery(i, 120) for i in range(1, 4)])])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
        )

        assert result.applicable is True
        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.MISSED) == 1
        assert result.adherence_score == 80.0
        assert result.verdict is AdherenceVerdict.MOSTLY
        assert any("1 planned rep(s) missed" in n for n in result.summary_notes)

    def test_a_declared_single_segment_test_executed_is_evaluated(self):
        """A 20-minute threshold test: ONE work step, no repeat, no sibling
        work — structurally the continuous shape. The plan declares it a test,
        so it is still compared, and a clean execution scores as prescribed."""
        plan = [
            _segment(name="WU", intent="warmup", time_minutes=15),
            _segment(
                name="20 min test",
                intent="work",
                time_minutes=20,
                intensity_percent=100,
                intensity_of="threshold_pace",
            ),
            _segment(name="CD", intent="cooldown", time_minutes=10),
        ]
        ia = _interval_analysis([_set(1, [_bout(1, 1200, avg_speed=4.0, distance_m=4800)], [])])

        result = classify(
            sport=SportType.RUN,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
            general_info={"workout_type": "test", "test_protocol_id": "threshold_pace_20min"},
        )

        assert result.applicable is True
        assert result.reason is None
        assert [c.outcome for c in result.bout_comparisons] == [BoutOutcome.ON_TARGET]
        assert result.verdict is AdherenceVerdict.AS_PRESCRIBED

    def test_a_declared_single_segment_test_not_executed_still_reads_missed(self):
        """The same test, but the maximal effort is nowhere in the file — only
        three short blips. This is the case a blanket ``len(work) == 1``
        exemption would have hidden: a skipped test must stay visible."""
        plan = [
            _segment(name="WU", intent="warmup", time_minutes=15),
            _segment(name="20 min test", intent="work", time_minutes=20),
            _segment(name="CD", intent="cooldown", time_minutes=10),
        ]
        ia = _interval_analysis([_set(1, [_bout(i, 120) for i in range(1, 4)], [])])

        result = classify(
            sport=SportType.RUN,
            session_structure=plan,
            interval_analysis=ia,
            general_info={"workout_type": "test", "test_protocol_id": "threshold_pace_20min"},
        )

        assert result.applicable is True
        assert BoutOutcome.MISSED in [c.outcome for c in result.bout_comparisons]
        assert result.verdict is AdherenceVerdict.OFF_PLAN

    def test_a_test_protocol_id_alone_declares_the_test(self):
        """`workout_type` and `test_protocol_id` are independently sufficient —
        either one is a deliberate authoring act, and validation requires the
        protocol id on a test workout anyway."""
        plan = [_segment(name="1609 m trial", intent="work", distance_meters=1609)]
        ia = _interval_analysis([_set(1, [_bout(1, 330, distance_m=1609)], [])])

        result = classify(
            sport=SportType.RUN,
            session_structure=plan,
            interval_analysis=ia,
            general_info={"workout_type": "speed", "test_protocol_id": "cs_multi_trial_1609m"},
        )

        assert result.applicable is True

    def test_a_repeat_of_one_is_still_a_prescribed_repetition(self):
        """``repeat: {count: 1}`` is the contract's repetition marker used with
        a count of one — an authored statement, not the flattener's accident,
        so it keeps its comparison without any declaration."""
        plan = [
            _repeat(
                name="1x20min",
                count=1,
                children=[_segment(name="20 min", intent="work", time_minutes=20)],
            )
        ]
        ia = _interval_analysis([_set(1, [_bout(1, 1200)], [])])

        result = classify(sport=SportType.RUN, session_structure=plan, interval_analysis=ia)

        assert result.applicable is True
        assert [c.outcome for c in result.bout_comparisons] == [BoutOutcome.ON_TARGET]

    def test_two_work_steps_are_countable_without_any_declaration(self):
        """The CSS 400/200 shape: two authored efforts, so their count is a
        prescribed fact even with no repeat and no targets."""
        plan = [
            _segment(name="400 m maximal", intent="work", distance_meters=400),
            _segment(name="rest", intent="recovery", time_minutes=2),
            _segment(name="200 m maximal", intent="work", distance_meters=200),
        ]
        ia = _interval_analysis(
            [_set(1, [_bout(1, 330, distance_m=400), _bout(2, 150, distance_m=200)], [])]
        )

        result = classify(sport=SportType.SWIM, session_structure=plan, interval_analysis=ia)

        assert result.applicable is True
        assert len([c for c in result.bout_comparisons if c.planned is not None]) == 2

    def test_an_undeclared_continuous_tempo_is_not_scored_on_reps_either(self):
        """The rule is about the plan's SHAPE, not the effort's ease: a single
        continuous threshold block the detector split is refused for the same
        reason an easy run is. Intensity is judged on time-in-zone, which has
        the evidence; rep counting does not."""
        plan = [
            _segment(name="WU", intent="warmup", time_minutes=15),
            _segment(
                name="30' threshold",
                intent="work",
                time_minutes=30,
                intensity_percent=98,
                intensity_of="threshold_pace",
            ),
        ]
        ia = _interval_analysis([_set(1, [_bout(i, 600, avg_speed=3.95) for i in range(1, 4)], [])])

        result = classify(
            sport=SportType.RUN,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
        )

        assert (result.applicable, result.reason) == (False, "continuous_prescription")

    def test_the_predicate_is_directly_exercised(self):
        """The rule itself, off the flattener, so a later reader can see the
        three sufficient conditions in one place."""
        single = flatten_plan(
            SportType.RUN, [_segment(name="Easy", intent="work", time_minutes=40)]
        )
        assert prescribes_repetitions(single, declared_test=False) is False
        assert prescribes_repetitions(single, declared_test=True) is True

        pair = flatten_plan(
            SportType.RUN,
            [
                _segment(name="a", intent="work", time_minutes=10),
                _segment(name="b", intent="work", time_minutes=10),
            ],
        )
        assert prescribes_repetitions(pair, declared_test=False) is True

        repeated = flatten_plan(
            SportType.RUN,
            [_repeat(name="1x", count=1, children=[_segment(name="a", intent="work", time_minutes=10)])],
        )
        assert prescribes_repetitions(repeated, declared_test=False) is True

        assert declares_test(None) is False
        assert declares_test({"workout_type": "easy"}) is False
        assert declares_test({"workout_type": "test"}) is True
        assert declares_test({"workout_type": "easy", "test_protocol_id": "ftp_20min"}) is True


class TestPerfectExecution:
    def test_5x800m_all_on_target_no_thresholds(self):
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 6)]
        recs = [_recovery(i, 120) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
        )

        assert result.applicable is True
        assert result.adherence_score >= 90
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED
        assert len(result.bout_comparisons) == 5
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)

    def test_5x800m_with_thresholds_resolves_target_metric(self):
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 6)]
        recs = [_recovery(i, 120) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
        )

        assert result.applicable is True
        assert result.used_thresholds is True
        assert result.target_metric == "speed"
        for c in result.bout_comparisons:
            assert c.target_delta_pct is not None
            assert abs(c.target_delta_pct) < 1e-6


class TestMissedAndExtraReps:
    def test_4_of_5_reps_completed(self):
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 5)]
        recs = [_recovery(i, 120) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
        )
        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.MISSED) == 1
        assert outcomes.count(BoutOutcome.ON_TARGET) == 4
        assert 50 < result.adherence_score < 90

    def test_6_reps_when_5_planned(self):
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 7)]
        recs = [_recovery(i, 120) for i in range(1, 6)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
        )
        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.EXTRA) == 1
        assert outcomes.count(BoutOutcome.ON_TARGET) == 5


class TestIntensityDeviation:
    def test_all_reps_under_target_with_thresholds(self):
        slow_speed = _RUN_THRESHOLD_SPEED * 0.92  # 8% under
        actual_dur = round(800.0 / slow_speed)
        bouts = [_bout(i, actual_dur, avg_speed=slow_speed, distance_m=800) for i in range(1, 6)]
        recs = [_recovery(i, 120) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
        )
        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.UNDER) == 5
        assert result.verdict in (AdherenceVerdict.PARTIAL, AdherenceVerdict.MOSTLY)


class TestBikePowerComparison:
    def test_bike_5x5min_at_95_ftp_perfect(self):
        ftp = 250
        target_watts = round(ftp * 0.95)  # 238

        plan = [
            _segment(name="WU", intent="warmup", time_minutes=10),
            _repeat(
                name="5x5min",
                count=5,
                children=[
                    _segment(
                        name="5min @95%",
                        intent="work",
                        time_minutes=5,
                        intensity_zone="Z4",
                        intensity_percent=95,
                        intensity_of="ftp",
                        cadence_key="cadence_rpm",
                        cadence_min=85,
                        cadence_max=95,
                    ),
                    _segment(name="3min easy", intent="recovery", time_minutes=3, recovery_style="easy_spin"),
                ],
            ),
            _segment(name="CD", intent="cooldown", time_minutes=10),
        ]

        bouts = [_bout(i, 300, avg_power=target_watts, avg_speed=8.0, distance_m=2400) for i in range(1, 6)]
        recs = [_recovery(i, 180) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"ftp": ftp, "lthr_bike": 160},
        )
        assert result.applicable is True
        assert result.target_metric == "power"
        assert result.used_thresholds is True
        assert result.adherence_score >= 90
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)


class TestRollups:
    def test_per_set_summary_counts(self):
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 5)]
        recs = [_recovery(i, 120) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
        )
        plan_set = next((s for s in result.sets if s.set_id is not None), None)
        assert plan_set is not None
        assert plan_set.planned_count == 5
        assert plan_set.actual_count == 4
        assert plan_set.missed_count == 1
        assert plan_set.on_target_count == 4
        assert plan_set.extra_count == 0


class TestCompoundNesting:
    """A compound set — repeat-within-repeat — must flatten to the right number
    of work bouts and group each round's inner set on its own set_id, so the
    comparator can roll up per-set even with nested structure."""

    def _compound_plan(self) -> list[dict]:
        # 2 rounds of (2x400m @ threshold / 90 s jog) + 200 m float between rounds
        inner = _repeat(
            name="2x400m",
            count=2,
            children=[
                _segment(
                    name="400m",
                    intent="work",
                    distance_meters=400,
                    intensity_zone="Z4",
                    intensity_percent=100,
                    intensity_of="threshold_pace",
                ),
                _segment(name="90s jog", intent="recovery", time_minutes=1.5, recovery_style="jog"),
            ],
        )
        between = _segment(name="200 float", intent="recovery", distance_meters=200, recovery_style="jog")
        outer = _repeat(name="2 rounds", count=2, children=[inner, between])
        return [
            _segment(name="WU", intent="warmup", time_minutes=15),
            outer,
            _segment(name="CD", intent="cooldown", time_minutes=10),
        ]

    def test_compound_run_set_flattens_and_rolls_up(self):
        plan = self._compound_plan()
        # 2 rounds executed -> 2 actual sets of 2 bouts each (positional align).
        r1 = [_bout(i, 100, avg_speed=4.0, distance_m=400) for i in (1, 2)]
        r2 = [_bout(i, 100, avg_speed=4.0, distance_m=400) for i in (3, 4)]
        ia = _interval_analysis(
            [
                _set(1, r1, [_recovery(1, 90)]),
                _set(2, r2, [_recovery(1, 90)]),
            ]
        )
        result = classify(sport=SportType.RUN, session_structure=plan, interval_analysis=ia)

        assert result.applicable is True
        assert len(result.bout_comparisons) == 4  # 2 rounds x 2 reps
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED

        # Each round's inner set is its own plan set (distinct set_id), 2 reps each.
        plan_sets = [s for s in result.sets if s.set_id is not None]
        assert len(plan_sets) == 2
        assert all(s.planned_count == 2 for s in plan_sets)


class TestSetAwareAlignment:
    """V2 DP alignment: a skipped rep mid-session must NOT cascade every
    later bout into mispairs (the V1 index-by-index flaw)."""

    def _two_set_plan(self) -> list[dict]:
        # Set 1: 3 × 4min hard; Set 2: 4 × 1min fast.
        return [
            _segment(name="WU", intent="warmup", time_minutes=15),
            _repeat(
                name="3x4min",
                count=3,
                children=[
                    _segment(name="4min hard", intent="work", time_minutes=4),
                    _segment(name="2min jog", intent="recovery", time_minutes=2, recovery_style="jog"),
                ],
            ),
            _repeat(
                name="4x1min",
                count=4,
                children=[
                    _segment(name="1min fast", intent="work", time_minutes=1),
                    _segment(name="1min jog", intent="recovery", time_minutes=1, recovery_style="jog"),
                ],
            ),
        ]

    def test_mid_set_skip_does_not_cascade(self):
        # Athlete skipped ONE 4-minute rep but completed all four 1-minute reps.
        bouts = [_bout(i, 240) for i in (1, 2)] + [_bout(i, 60) for i in (3, 4, 5, 6)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(sport=SportType.RUN, session_structure=self._two_set_plan(), interval_analysis=ia)

        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.MISSED) == 1
        assert outcomes.count(BoutOutcome.ON_TARGET) == 6
        assert BoutOutcome.UNDER not in outcomes  # V1 mispaired 4min-vs-1min here

        # The miss lands in set 1 (the 4-minute set); set 2 rolls up clean.
        by_planned_count = {s.planned_count: s for s in result.sets if s.set_id is not None}
        assert by_planned_count[3].missed_count == 1
        assert by_planned_count[3].actual_count == 2
        assert by_planned_count[4].missed_count == 0
        assert by_planned_count[4].actual_count == 4

    def test_wildly_dissimilar_bout_prefers_gap_pair(self):
        # 1 planned 4-minute rep vs 1 detected 30-second blip: pairing them
        # (rel dev 87.5%) costs more than missed+extra — leave both unmatched.
        plan = [
            _repeat(
                name="1x4min",
                count=1,
                children=[_segment(name="4min", intent="work", time_minutes=4)],
            ),
        ]
        ia = _interval_analysis([_set(1, [_bout(1, 30)], [])])
        result = classify(sport=SportType.RUN, session_structure=plan, interval_analysis=ia)
        outcomes = sorted(c.outcome for c in result.bout_comparisons)
        assert outcomes == [BoutOutcome.EXTRA, BoutOutcome.MISSED]

    def test_a_quarter_size_bout_is_not_an_execution_of_the_planned_one(self):
        """A CSS test whose maximal efforts the detector never found. The 50 m
        primers are the only actual bouts, and the planned 200 m used to pair
        with one of them — relative difference is measured against the PLANNED
        size, so a quarter-size bout scored 0.75 and slipped under the 2x-gap
        ceiling while a double-size one scored 1.00 and did not.

        Two MISSED rows are the honest answer: "these were not found" is true
        and actionable, where a forced pairing asserts an execution that never
        happened and then reports its adherence."""
        plan = [
            _segment(name="400 m maximal", intent="work", distance_meters=400),
            _segment(name="200 m maximal", intent="work", distance_meters=200),
            _repeat(
                name="3x50",
                count=3,
                children=[_segment(name="50 m", intent="work", distance_meters=50)],
            ),
        ]
        ia = _interval_analysis([_set(1, [_bout(i, 45, distance_m=50) for i in range(1, 4)], [])])
        result = classify(sport=SportType.SWIM, session_structure=plan, interval_analysis=ia)
        by_name = {c.planned.name: c.outcome for c in result.bout_comparisons if c.planned}
        assert by_name["400 m maximal"] == BoutOutcome.MISSED
        assert by_name["200 m maximal"] == BoutOutcome.MISSED
        assert BoutOutcome.MISSED not in [
            c.outcome for c in result.bout_comparisons if c.planned and c.planned.name == "50 m"
        ]


class TestHrAnchoredTargets:
    """Audit 2.8: a bout prescribed as a percent of ``lthr_run`` is compared to
    its heart rate against that LTHR — even when the athlete ALSO has a
    threshold speed, which the comparator used to substitute silently (85 % of
    ``lthr_run`` became 85 % of threshold speed against the bout's pace)."""

    _LTHR = 165.0

    def _profile(self) -> dict:
        # Both anchors on file: the prescription's choice must win.
        return {"lthr_run": self._LTHR, "threshold_speed": _RUN_THRESHOLD_SPEED}

    def _plan(self, *, percent=95.0, minutes=5.0) -> list[dict]:
        return [
            _repeat(
                name="3xrep",
                count=3,
                children=[
                    _segment(
                        name="rep",
                        intent="work",
                        time_minutes=minutes,
                        intensity_percent=percent,
                        intensity_of="lthr_run",
                    ),
                    _segment(name="jog", intent="recovery", time_minutes=2, recovery_style="jog"),
                ],
            ),
        ]

    def test_a_run_at_85pct_of_lthr_run_is_compared_to_its_heart_rate(self):
        """The finding's own case. The bouts ran at 3.9 m/s — 15 % ABOVE 85 %
        of threshold speed, which the old comparator would have reported as
        OVER — with a heart rate right on 85 % of LTHR."""
        target_hr = round(self._LTHR * 0.85)  # 140
        bouts = [_bout(i, 300, avg_hr=target_hr, avg_speed=3.9, distance_m=1170) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(percent=85.0),
            interval_analysis=ia,
            athlete_metrics=self._profile(),
        )
        assert result.target_metric == "heart_rate"
        assert result.used_thresholds is True
        for c in result.bout_comparisons:
            assert c.target_metric == "heart_rate"
            assert c.target_delta_pct is not None and abs(c.target_delta_pct) < 0.01
            assert c.outcome == BoutOutcome.ON_TARGET
        assert any("heart rate" in n for n in result.summary_notes)

    def test_the_same_prescription_against_a_speed_only_actual_has_no_target_delta(self):
        """No heart rate on the bouts: the named anchor cannot be compared, so
        nothing is — duration decides. It must NOT fall back to comparing the
        pace against 85 % of threshold speed (which would read OVER here)."""
        bouts = [_bout(i, 300, avg_speed=3.9, distance_m=1170) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(percent=85.0),
            interval_analysis=ia,
            athlete_metrics=self._profile(),
        )
        assert result.target_metric is None
        assert result.used_thresholds is False
        assert all(c.target_delta_pct is None for c in result.bout_comparisons)
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)  # 300 s of 5 min

    def test_a_named_anchor_the_athlete_lacks_yields_no_target_delta(self):
        """Only a threshold speed on file: 85 % of ``lthr_run`` has no value, so
        there is no target — never a wrong one from the other anchor."""
        bouts = [_bout(i, 330, avg_hr=140, avg_speed=3.9) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(percent=85.0),
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
        )
        assert result.target_metric is None and result.used_thresholds is False
        assert all(c.target_delta_pct is None for c in result.bout_comparisons)
        # 330 s against a planned 300 s: +10 % is the duration tolerance edge.
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)

    def test_hr_targets_drive_outcomes(self):
        target_hr = round(self._LTHR * 0.95)  # 157
        bouts = [_bout(i, 300, avg_hr=target_hr) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(),
            interval_analysis=ia,
            athlete_metrics=self._profile(),
        )
        assert result.target_metric == "heart_rate"
        assert result.used_thresholds is True
        for c in result.bout_comparisons:
            assert c.target_delta_pct is not None
            assert c.outcome == BoutOutcome.ON_TARGET
        assert any("heart rate" in n for n in result.summary_notes)

    def test_hr_target_skipped_above_threshold_intensity(self):
        # 120% prescriptions: HR saturates — no HR target delta, duration drives.
        bouts = [_bout(i, 300, avg_hr=170) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(percent=120.0),
            interval_analysis=ia,
            athlete_metrics=self._profile(),
        )
        assert all(c.target_delta_pct is None for c in result.bout_comparisons)
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)

    def test_hr_target_skipped_for_short_reps(self):
        # 1-minute reps: HR lag — no HR target delta.
        bouts = [_bout(i, 60, avg_hr=150) for i in range(1, 4)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN,
            session_structure=self._plan(minutes=1.0),
            interval_analysis=ia,
            athlete_metrics=self._profile(),
        )
        assert all(c.target_delta_pct is None for c in result.bout_comparisons)

    def test_a_plan_mixing_anchors_reports_the_dominant_metric_and_says_so(self):
        """Two work bouts on LTHR, one on threshold pace: each is compared on
        its own anchor; the session-level metric is the dominant one and the
        notes name the mix."""
        plan = [
            _segment(name="hr rep", intent="work", time_minutes=5, intensity_percent=85, intensity_of="lthr_run"),
            _segment(name="hr rep", intent="work", time_minutes=5, intensity_percent=85, intensity_of="lthr_run"),
            _segment(
                name="pace rep", intent="work", time_minutes=5, intensity_percent=100, intensity_of="threshold_pace"
            ),
        ]
        bouts = [
            _bout(1, 300, avg_hr=140, avg_speed=3.5),
            _bout(2, 300, avg_hr=140, avg_speed=3.5),
            _bout(3, 300, avg_hr=168, avg_speed=4.0),
        ]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.RUN, session_structure=plan, interval_analysis=ia, athlete_metrics=self._profile()
        )
        metrics = [c.target_metric for c in result.bout_comparisons]
        assert metrics == ["heart_rate", "heart_rate", "speed"]
        assert result.target_metric == "heart_rate"
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)
        assert any("more than one metric" in n for n in result.summary_notes)


class TestSwimScoring:
    _CSS = 1.25  # m/s

    def _swim_plan(self) -> list[dict]:
        return [
            _segment(name="WU", intent="warmup", distance_meters=300),
            _repeat(
                name="8x100",
                count=8,
                children=[
                    _segment(
                        name="100 @ CSS",
                        intent="work",
                        distance_meters=100,
                        intensity_percent=100,
                        intensity_of="css",
                    ),
                    _segment(name="rest", intent="recovery", recovery_style="wall_rest"),
                ],
            ),
        ]

    def test_swim_css_targets_on_target(self):
        bouts = [_bout(i, 80, avg_speed=self._CSS, distance_m=100) for i in range(1, 9)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(
            sport=SportType.SWIM,
            session_structure=self._swim_plan(),
            interval_analysis=ia,
            athlete_metrics={"css": self._CSS},
        )
        assert result.applicable is True
        assert result.target_metric == "speed"
        assert result.adherence_score >= 90
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)

    def test_swim_distance_fallback_flags_short_rep(self):
        # No thresholds: distance delta is the outcome fallback — a 50 m rep
        # against a planned 100 m reads UNDER.
        bouts = [_bout(i, 80, distance_m=100) for i in range(1, 8)] + [_bout(8, 40, distance_m=50)]
        ia = _interval_analysis([_set(1, bouts, [])])
        result = classify(sport=SportType.SWIM, session_structure=self._swim_plan(), interval_analysis=ia)
        outcomes = [c.outcome for c in result.bout_comparisons]
        assert outcomes.count(BoutOutcome.ON_TARGET) == 7
        assert outcomes.count(BoutOutcome.UNDER) == 1
        under = next(c for c in result.bout_comparisons if c.outcome == BoutOutcome.UNDER)
        assert under.distance_delta_pct == -0.5


class TestSerialization:
    def test_adherence_to_dict_matches_column_shape(self):
        """adherence_to_dict produces the JSON-column dict: enums as strings,
        nested bouts/sets recursed."""
        bouts = [_bout(i, 200, avg_speed=4.0, distance_m=800) for i in range(1, 6)]
        recs = [_recovery(i, 120) for i in range(1, 5)]
        ia = _interval_analysis([_set(1, bouts, recs)])

        result = classify(
            sport=SportType.RUN,
            session_structure=_five_x_800_plan(),
            interval_analysis=ia,
            athlete_metrics={"threshold_speed": _RUN_THRESHOLD_SPEED},
        )
        payload = adherence_to_dict(result)

        assert payload["applicable"] is True
        assert payload["sport"] == "run"
        assert payload["verdict"] == "as_prescribed"  # str, not enum
        assert payload["used_thresholds"] is True
        assert payload["target_metric"] == "speed"
        assert payload["adherence_score"] >= 90
        assert len(payload["bout_comparisons"]) == 5
        assert all(c["outcome"] == "on_target" for c in payload["bout_comparisons"])


class TestSwimOffsetScoring:
    """W3d: the offset mode ("+5s/100m" off CSS), the authoring contract's preferred
    swim target, resolves to a speed against CSS: CSS pace / (CSS pace + offset).
    Before, the comparator saw no target on it and fell back to distance."""

    _CSS = 1.0  # m/s: 1:40 per 100 m
    _TARGET = 100 / 105  # m/s: 1:45 per 100 m

    def _offset_rep(self) -> dict:
        seg = _segment(name="100 @ CSS+5", intent="work", distance_meters=100, intensity_of="css")
        seg["targets"]["intensity"] = {"zone": None, "percent": None, "of": "css", "offset": "+5s/100m"}
        return seg

    def _plan(self) -> list[dict]:
        return [
            _segment(name="WU", intent="warmup", distance_meters=300),
            _repeat(
                name="8x100",
                count=8,
                children=[self._offset_rep(), _segment(name="rest", intent="recovery", recovery_style="wall_rest")],
            ),
        ]

    def test_planned_target_resolves_an_offset_to_a_speed(self):
        from traen.analytics.adherence import planned_target

        (bout,) = flatten_plan(SportType.SWIM, [self._offset_rep()])
        value, kind = planned_target(bout, {"css": self._CSS})
        assert kind == "speed"
        assert value == pytest.approx(self._TARGET)
        assert planned_target(bout, {"threshold_speed": 4.0}) is None  # no CSS: no target, never a wrong one

    def test_an_offset_on_a_power_anchor_is_no_target(self):
        """Phase 1 review P1-04: an offset is a pace band. Against an FTP it used to score
        every rep against 18.5 W; now the rep has no target to compare, never a wrong one."""
        from traen.analytics.adherence import planned_target

        rep = self._offset_rep()
        rep["targets"]["intensity"]["of"] = "ftp"
        (bout,) = flatten_plan(SportType.SWIM, [rep])
        assert bout.intensity_offset == "+5s/100m" and bout.intensity_of == "ftp"
        assert planned_target(bout, {"ftp": 250.0}) is None

    def test_offset_reps_swum_at_their_pace_are_on_target(self):
        bouts = [_bout(i, 105, avg_speed=self._TARGET, distance_m=100) for i in range(1, 9)]
        result = classify(
            sport=SportType.SWIM,
            session_structure=self._plan(),
            interval_analysis=_interval_analysis([_set(1, bouts, [])]),
            athlete_metrics={"css": self._CSS},
        )
        assert result.target_metric == "speed"
        assert all(c.target_metric == "speed" for c in result.bout_comparisons)
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)

    def test_offset_reps_swum_well_slower_read_under(self):
        slow = self._TARGET * 0.85
        bouts = [_bout(i, 124, avg_speed=slow, distance_m=100) for i in range(1, 9)]
        result = classify(
            sport=SportType.SWIM,
            session_structure=self._plan(),
            interval_analysis=_interval_analysis([_set(1, bouts, [])]),
            athlete_metrics={"css": self._CSS},
        )
        assert all(c.outcome == BoutOutcome.UNDER for c in result.bout_comparisons)
        assert all(c.target_delta_pct == pytest.approx(-0.15) for c in result.bout_comparisons)


# ── a set's actual count is its paired reps (T3, survey A-4) ──────────────────


def _planned(order: int, set_id: int | None):
    from traen.schemas.interval_adherence import PlannedBout

    return PlannedBout(order=order, set_id=set_id, intent="work", name="rep", duration_seconds=600.0,
                       distance_meters=None, intensity_zone=None, intensity_percent=None, intensity_of=None,
                       rpe_min=None, rpe_max=None, cadence_min=None, cadence_max=None, recovery_seconds_after=None,
                       recovery_style=None)


def _actual(order: int):
    from traen.schemas.interval_adherence import ActualBout

    return ActualBout(actual_set_order=1, order=order, duration_sec=60, distance_m=None, avg_speed=None,
                      avg_power=300, avg_hr=None, recovery_sec_after=None)


def _compared(outcome: BoutOutcome, planned=None, actual=None):
    from traen.schemas.interval_adherence import BoutComparison

    return BoutComparison(outcome=outcome, planned=planned, actual=actual, duration_delta_pct=None,
                          distance_delta_pct=None, target_delta_pct=None, target_metric=None,
                          within_tolerance=outcome is BoutOutcome.ON_TARGET)


def test_extras_never_count_as_a_top_level_sets_reps():
    """2 x 10 min at threshold, both missed, three unplanned surges: 0 of 2, the surges apart, and
    the session reads modified (rule 5) outside rule 0's band (here 24 % long). The surges counted
    as the set's reps: "3 of 2", and no rule saw the missed set."""
    from traen.analytics.adherence import _roll_up_sets
    from traen.analytics.execution import _classify_completed
    from traen.schemas.execution import ExecutionStatus, SetView

    plan = [_planned(1, None), _planned(2, None)]
    comparisons = [_compared(BoutOutcome.MISSED, planned=p) for p in plan] + [
        _compared(BoutOutcome.EXTRA, actual=_actual(n)) for n in (1, 2, 3)]
    (top,) = _roll_up_sets(plan, comparisons)
    assert (top.planned_count, top.actual_count, top.missed_count, top.extra_count) == (2, 0, 2, 3)
    view = SetView(set_id=None, planned_count=top.planned_count, actual_count=top.actual_count,
                   missed_count=top.missed_count, extra_count=top.extra_count)
    status = _classify_completed(sport="bike", planned_min=40, actual_min=49.6, plan=plan, actual_distance_km=None,
                                 data_tier="full", sets=[view], adherence_reason=None, strength=None)
    assert status is ExecutionStatus.MODIFIED


def test_a_fully_paired_repeat_counts_its_pairs_and_the_extras_sit_apart():
    from traen.analytics.adherence import _roll_up_sets

    plan = [_planned(n, 1) for n in (1, 2, 3, 4)]
    comparisons = [_compared(BoutOutcome.ON_TARGET, planned=p, actual=_actual(p.order)) for p in plan] + [
        _compared(BoutOutcome.EXTRA, actual=_actual(n)) for n in (5, 6)]
    by_set = {s.set_id: s for s in _roll_up_sets(plan, comparisons)}
    assert (by_set[1].planned_count, by_set[1].actual_count, by_set[1].extra_count) == (4, 4, 0)
    assert (by_set[None].planned_count, by_set[None].actual_count, by_set[None].extra_count) == (0, 0, 2)
