"""Issue #263 — a graded test is judged on its stages, not on the bouts an
intensity classifier kept.

The defect: `classify_splits` labels a lap `work` only when its dominant zone
sits above a generic work-intensity threshold, and `_detect_from_manual_splits`
builds bouts from `work` laps only. On a graded protocol the LOW rungs are the
prescribed work, so a perfectly executed eight-stage LT1 test reached the
comparator as three bouts and came back `off_plan`, 18.8, "Completed 3/8
planned reps", five missed and +67.6 % target deviation.

These tests drive the REAL split classifier (to pin that the classifier itself
is unchanged and still keeps only three of the eight stages) and the REAL
comparator, and they cover the whole acceptance surface: the reproduction, the
honest refusal when no lap evidence exists, the protocol stop criterion, the
protocol WITHOUT one, a test never executed, a mid-ladder skip, a reordered
ladder, a uniform intensity offset that must not shift the alignment, and the
single-effort / interval behaviour issue #214 pinned.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from traen.analytics.adherence import (
    GRADED_LADDER_MIN_STAGES,
    classify,
    prescribes_graded_stages,
    stage_evidence,
)
from traen.db.models import ZoneMetricType, ZoneSport
from traen.enums import SportType
from traen.plan.test_protocols import CRITERION_TERMINATED_TEST_PROTOCOLS
from traen.schemas.interval_adherence import AdherenceVerdict, BoutOutcome
from traen.transformers.base import SplitResult
from traen.transformers.interval_detector import classify_splits
from traen.transformers.plan_flattener import flatten_plan
from traen.zone_defaults import get_defaults

# The issue's fixture: FTP 300 W and the standard Coggan power-zone boundaries
# (55 / 75 / 90 / 105 / 120 % of FTP) read from the app's own defaults table,
# never hand-typed here.
FTP = 300.0
STAGE_SECONDS = 240
STAGE_PCTS = (45, 52, 59, 66, 73, 80, 87, 93)
WARMUP_SECONDS = 600
EASY_WATTS = 120

_TALK_TEST = {"workout_type": "test", "test_protocol_id": "lt1_power_talk"}
_SWIM_STEP = {"workout_type": "test", "test_protocol_id": "lt1_swim_step"}


# -------------------- fixtures: the plan side --------------------


def _segment(*, name, intent, minutes=None, percent=None, of="ftp") -> dict:
    targets = None
    if percent is not None:
        targets = {
            "intensity": {"zone": None, "percent": percent, "of": of, "offset": None},
            "rpe": None,
            "cadence_rpm": None,
        }
    prescription = None
    if minutes is not None:
        prescription = {
            "mode": "time",
            "time_minutes": minutes,
            "distance_meters": None,
            "open_instruction": None,
        }
    return {
        "type": "segment",
        "name": name,
        "description": None,
        "activity": None,
        "intent": intent,
        "prescription": prescription,
        "targets": targets,
        "recovery": None,
        "children": None,
        "repeat": None,
        "progression": None,
        "block_summary": None,
    }


def _graded_plan(percents=STAGE_PCTS, *, of="ftp") -> list[dict]:
    """Warm-up, N four-minute stages at ascending % of one anchor, cool-down."""
    steps = [_segment(name="WU", intent="warmup", minutes=WARMUP_SECONDS / 60)]
    steps += [
        _segment(name=f"Stage {i + 1}", intent="work", minutes=STAGE_SECONDS / 60, percent=pct, of=of)
        for i, pct in enumerate(percents)
    ]
    steps.append(_segment(name="CD", intent="cooldown", minutes=WARMUP_SECONDS / 60))
    return steps


# -------------------- fixtures: the evidence side --------------------


@dataclass
class _ZoneSet:
    """The duck-typed shape `classify_splits` documents (sport, metric_type,
    threshold_value, zones)."""

    sport: ZoneSport
    metric_type: ZoneMetricType
    threshold_value: float
    zones: list


def _bike_power_zones() -> list:
    return [
        _ZoneSet(
            sport=ZoneSport.BIKE,
            metric_type=ZoneMetricType.POWER,
            threshold_value=FTP,
            zones=get_defaults("bike", "power"),
        )
    ]


def _ride(stage_percents, *, warmup=True, cooldown=True, extra_warmup_laps=0) -> list[SplitResult]:
    """A manually lapped ride, run through the REAL split classifier."""
    splits: list[SplitResult] = []
    for _ in range(1 + extra_warmup_laps if warmup else 0):
        splits.append(
            SplitResult(
                split_order=len(splits) + 1,
                duration_seconds=WARMUP_SECONDS // (1 + extra_warmup_laps),
                avg_power=EASY_WATTS,
                lap_trigger="manual",
            )
        )
    for pct in stage_percents:
        splits.append(
            SplitResult(
                split_order=len(splits) + 1,
                duration_seconds=STAGE_SECONDS,
                avg_power=int(round(FTP * pct / 100.0)),
                lap_trigger="manual",
            )
        )
    if cooldown:
        splits.append(
            SplitResult(
                split_order=len(splits) + 1,
                duration_seconds=WARMUP_SECONDS,
                avg_power=EASY_WATTS,
                lap_trigger="manual",
            )
        )
    return classify_splits(splits, SportType.BIKE, _bike_power_zones())


def _detected_from(splits: list[SplitResult]) -> dict:
    """`interval_analysis` as the production pipeline builds it: the detector's
    work-only lap selection (`bout_detector._detect_from_manual_splits`), which
    is exactly the truncation this issue is about."""
    bouts = [
        {
            "order": i + 1,
            "start_sec": 0,
            "end_sec": s.duration_seconds,
            "duration_sec": s.duration_seconds,
            "distance_m": None,
            "avg_speed": None,
            "avg_power": s.avg_power,
            "max_power": s.avg_power,
            "avg_cadence": None,
            "avg_hr": None,
        }
        for i, s in enumerate(s for s in splits if s.split_type == "work")
    ]
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": []}]}


def _classify(splits, *, plan=None, general_info=None, metrics=None, with_laps=True):
    return classify(
        sport=SportType.BIKE,
        session_structure=plan if plan is not None else _graded_plan(),
        interval_analysis=_detected_from(splits),
        athlete_metrics={"ftp": FTP} if metrics is None else metrics,
        general_info=_TALK_TEST if general_info is None else general_info,
        laps=stage_evidence(splits) if with_laps else None,
    )


def _outcomes(result) -> list[str]:
    return [c.outcome.value for c in result.bout_comparisons]


# -------------------- the defect --------------------


class TestIssue263GradedStages:
    def test_the_classifier_still_drops_five_of_the_eight_stages(self):
        """The premise, pinned: this fix does NOT change the intensity
        classifier, and it must not be read as having changed it. Four rungs
        come back `unclassified`, one `recovery`, three `work` — so the
        detector's work-only selection hands the comparator three bouts."""
        splits = _ride(STAGE_PCTS)
        stages = splits[1:-1]
        assert [s.split_type for s in stages] == [
            "unclassified",
            "unclassified",
            "unclassified",
            "unclassified",
            "recovery",
            "work",
            "work",
            "work",
        ]
        assert len(_detected_from(splits)["sets"][0]["bouts"]) == 3

    def test_issue_263_synthetic_reproduction(self):
        """The issue's own reproduction. Against `main` this is
        (True, 18.8, off_plan) with five MISSED stages and +67.6 % deviation —
        on a test where every stage matched its prescribed power and duration."""
        result = _classify(_ride(STAGE_PCTS))

        assert result.applicable is True
        assert result.reason is None
        assert result.adherence_score == 100.0
        assert result.verdict is AdherenceVerdict.AS_PRESCRIBED
        assert _outcomes(result) == [BoutOutcome.ON_TARGET.value] * 8
        assert result.sets[0].missed_count == 0
        assert result.sets[0].actual_count == 8

        joined = " ".join(result.summary_notes)
        assert "8 of 8 prescribed stage(s) executed" in joined
        assert "missed" not in joined
        assert "planned rep" not in joined  # a stage is not a rep
        assert "+67.6%" not in joined

    def test_every_stage_target_is_compared_on_its_own_rung(self):
        """Not merely "no longer missed": each stage is compared against ITS
        prescribed watts, so the +77.8 % / +67.3 % / +57.6 % deltas the top
        three rungs collected against the bottom three rungs' targets are
        gone."""
        result = _classify(_ride(STAGE_PCTS))

        assert result.target_metric == "power"
        assert result.used_thresholds is True
        for comparison, percent in zip(result.bout_comparisons, STAGE_PCTS, strict=True):
            assert comparison.actual.avg_power == pytest.approx(FTP * percent / 100.0, abs=1)
            assert comparison.target_delta_pct == pytest.approx(0.0, abs=0.005)


# -------------------- what must not be silenced --------------------


class TestGradedStagesStillDetectRealDeviation:
    def test_a_test_that_never_happened_still_reads_missed(self):
        """A warm-up and a cool-down and nothing else. Every stage MISSED, the
        verdict `off_plan` — the control that keeps a skipped test visible."""
        result = _classify(_ride([]))

        assert result.applicable is True
        assert _outcomes(result) == [BoutOutcome.MISSED.value] * 8
        assert result.verdict is AdherenceVerdict.OFF_PLAN
        assert result.adherence_score == 0.0
        assert any("8 prescribed stage(s) missed" in n for n in result.summary_notes)

    def test_a_protocol_without_a_stopping_condition_reports_missed_stages(self):
        """`lt1_swim_step`'s 7x200 m ladder states no stop criterion, so a
        ladder abandoned part-way up really did leave prescribed work undone.
        This is what stops the fix being a blanket exemption for tests."""
        result = _classify(_ride(STAGE_PCTS[:5]), general_info=_SWIM_STEP)

        assert _outcomes(result)[5:] == [BoutOutcome.MISSED.value] * 3
        assert result.sets[0].missed_count == 3
        assert result.sets[0].not_reached_count == 0
        assert result.verdict is AdherenceVerdict.PARTIAL
        assert any("3 prescribed stage(s) missed" in n for n in result.summary_notes)

    def test_a_reordered_ladder_is_reported(self):
        """Stages 3 and 4 swapped: both read off target AND the ladder-order
        note fires, which is the claim a graded protocol makes about its own
        execution."""
        result = _classify(_ride([45, 52, 66, 59, 73, 80, 87, 93]))

        assert result.verdict is not AdherenceVerdict.AS_PRESCRIBED
        assert _outcomes(result)[2:4] == [BoutOutcome.OVER.value, BoutOutcome.UNDER.value]
        assert any("did not rise in order" in n for n in result.summary_notes)

    def test_a_skipped_middle_rung_is_not_read_as_prescribed(self):
        """Stage 3 never ridden. Every later stage is compared against a lower
        rung's target and reads OVER, so the session cannot come back clean."""
        result = _classify(_ride([45, 52, 66, 73, 80, 87, 93]))

        assert result.verdict is not AdherenceVerdict.AS_PRESCRIBED
        assert result.adherence_score < 70.0
        assert _outcomes(result).count(BoutOutcome.OVER.value) == 5

    def test_a_uniform_intensity_offset_does_not_shift_the_alignment(self):
        """Every stage ridden 10 % hard. That is eight OVER stages, never
        "stage 1 missed plus one extra lap" — the alignment must not slide the
        ladder up a rung to make the numbers fit."""
        result = _classify(_ride([pct * 1.10 for pct in STAGE_PCTS]))

        assert _outcomes(result) == [BoutOutcome.OVER.value] * 8
        assert result.sets[0].missed_count == 0
        assert result.sets[0].extra_count == 0
        assert result.verdict is AdherenceVerdict.PARTIAL


# -------------------- the stopping condition --------------------


class TestStoppingCondition:
    def test_stages_above_the_stop_criterion_are_not_missed(self):
        """`lt1_power_talk` says "stop when the athlete reaches the Equivocal
        stage". Five rungs climbed, three never asked for: NOT_REACHED, out of
        the denominator, and the note names the protocol."""
        result = _classify(_ride(STAGE_PCTS[:5]))

        assert _outcomes(result) == [BoutOutcome.ON_TARGET.value] * 5 + [
            BoutOutcome.NOT_REACHED.value
        ] * 3
        assert result.sets[0].not_reached_count == 3
        assert result.sets[0].missed_count == 0
        assert result.adherence_score == 100.0
        assert result.verdict is AdherenceVerdict.AS_PRESCRIBED

        joined = " ".join(result.summary_notes)
        assert "lt1_power_talk stops at its own criterion" in joined
        assert "not counted as missed" in joined
        assert "5 of 8 prescribed stage(s) executed" in joined

    def test_the_stop_relief_needs_at_least_one_executed_stage(self):
        """A criterion cannot fire on a ladder nobody climbed: with zero stages
        executed nothing converts, so a skipped `lt1_power_talk` stays MISSED."""
        result = _classify(_ride([]))
        assert BoutOutcome.NOT_REACHED.value not in _outcomes(result)

    def test_only_the_trailing_run_converts(self):
        """A gap in the MIDDLE of the ladder is a broken ladder, not a stop.

        Stage lengths rise here so the alignment can tell the rungs apart: the
        athlete rode stages 1, 2 and 5 and skipped 3 and 4. Those two stay
        MISSED — the top rung WAS reached, so nothing was stopped at.
        """
        percents = (50, 60, 70, 80, 90)
        lengths = (240, 300, 360, 420, 480)
        plan = [_segment(name="WU", intent="warmup", minutes=10)]
        plan += [
            _segment(name=f"Stage {i + 1}", intent="work", minutes=sec / 60, percent=pct)
            for i, (pct, sec) in enumerate(zip(percents, lengths, strict=True))
        ]
        laps = [{"duration_seconds": 600, "avg_power": EASY_WATTS}]
        laps += [
            {"duration_seconds": sec, "avg_power": int(round(FTP * pct / 100.0))}
            for pct, sec in ((50, 240), (60, 300), (90, 480))
        ]

        result = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=None,
            athlete_metrics={"ftp": FTP},
            general_info=_TALK_TEST,
            laps=stage_evidence(laps),
        )

        assert _outcomes(result) == [
            BoutOutcome.ON_TARGET.value,
            BoutOutcome.ON_TARGET.value,
            BoutOutcome.MISSED.value,
            BoutOutcome.MISSED.value,
            BoutOutcome.ON_TARGET.value,
        ]
        assert result.sets[0].not_reached_count == 0
        assert result.verdict is not AdherenceVerdict.AS_PRESCRIBED
        assert any("2 prescribed stage(s) missed" in n for n in result.summary_notes)

    def test_the_criterion_set_names_only_authorable_protocols(self):
        """Membership is a fact about the protocol, so it has to name protocols
        that can actually be prescribed — and it must NOT name the graded ladder
        that states no criterion."""
        from typing import get_args

        from traen.plan import test_protocols

        canonical = set()
        for name in ("BikeTestProtocolId", "RunTestProtocolId", "SwimTestProtocolId"):
            canonical |= set(get_args(getattr(test_protocols, name)))
        assert CRITERION_TERMINATED_TEST_PROTOCOLS <= canonical
        assert "lt1_swim_step" not in CRITERION_TERMINATED_TEST_PROTOCOLS
        assert "ftp_20min" not in CRITERION_TERMINATED_TEST_PROTOCOLS


# -------------------- evidence availability --------------------


class TestStageEvidence:
    def test_a_graded_ladder_without_laps_is_refused_not_scored(self):
        """The issue's second acceptable answer: say the comparator cannot
        determine protocol adherence. What it must NEVER do is score the
        intensity-filtered bouts, which is where 18.8 / off_plan came from."""
        result = _classify(_ride(STAGE_PCTS), with_laps=False)

        assert (result.applicable, result.reason) == (False, "graded_stages_unmeasured")
        assert result.adherence_score is None
        assert result.verdict is None
        assert result.bout_comparisons == []

        joined = " ".join(result.summary_notes)
        assert "stage adherence cannot be determined" in joined
        assert "cleared the generic work-intensity threshold" in joined
        assert "time-in-zone" in joined
        assert "missed" not in joined

    def test_a_graded_ladder_needs_no_interval_analysis_at_all(self):
        """The detector returns None whenever it isolated fewer than two work
        bouts — which is exactly what a graded test stopped low looks like. The
        laps still decide."""
        result = classify(
            sport=SportType.BIKE,
            session_structure=_graded_plan(),
            interval_analysis=None,
            athlete_metrics={"ftp": FTP},
            general_info=_TALK_TEST,
            laps=stage_evidence(_ride(STAGE_PCTS[:3])),
        )

        assert result.applicable is True
        assert _outcomes(result)[:3] == [BoutOutcome.ON_TARGET.value] * 3

    def test_the_warm_up_lap_is_matched_to_the_warm_up_not_scored_as_a_stage(self):
        """The whole plan is the template, so a warm-up lap belongs to the
        prescribed warm-up. Nothing is filtered by the classifier's labels —
        the alignment decides, against the plan."""
        result = _classify(_ride(STAGE_PCTS))
        assert result.sets[0].extra_count == 0
        assert len(result.bout_comparisons) == 8

    def test_an_unprescribed_lap_is_reported_but_not_scored_as_an_extra_rep(self):
        """A second warm-up lap the plan never asked for. How many times the
        athlete pressed the lap button is not a count of unprescribed
        repetitions, so it costs no score."""
        result = _classify(_ride(STAGE_PCTS, extra_warmup_laps=1))

        assert result.adherence_score == 100.0
        assert result.verdict is AdherenceVerdict.AS_PRESCRIBED
        assert any("matched no prescribed step" in n for n in result.summary_notes)
        assert not any("missed" in n for n in result.summary_notes)

    def test_stage_evidence_reads_orm_rows_dataclasses_and_dicts_alike(self):
        """`ActivitySplit` and `SplitResult` name these fields identically, and
        nothing is dropped on the way in — not by intensity, not by label."""
        splits = _ride(STAGE_PCTS)
        laps = stage_evidence(splits)

        assert len(laps) == len(splits)
        assert stage_evidence([lap for lap in laps]) == laps
        assert laps[1]["avg_power"] == int(round(FTP * STAGE_PCTS[0] / 100.0))

    def test_a_pace_ladder_is_compared_on_speed(self):
        """A lap stores pace ("M:SS" per km) while a run target resolves to
        speed, so the graded path converts. Without it a run ladder would be
        uncomparable and silently fall back to duration."""
        percents = (70, 80, 90)
        speeds = [4.0 * pct / 100.0 for pct in percents]
        laps = [{"duration_seconds": WARMUP_SECONDS, "avg_pace": "6:00"}]
        laps += [
            {"duration_seconds": STAGE_SECONDS, "avg_pace": f"{int(1000 / s) // 60}:{int(1000 / s) % 60:02d}"}
            for s in speeds
        ]

        result = classify(
            sport=SportType.RUN,
            session_structure=_graded_plan(percents, of="threshold_pace"),
            interval_analysis=None,
            athlete_metrics={"threshold_speed": 4.0},
            general_info={"workout_type": "test", "test_protocol_id": "lt1_pace_talk"},
            laps=stage_evidence(laps),
        )

        assert result.target_metric == "speed"
        assert _outcomes(result) == [BoutOutcome.ON_TARGET.value] * 3

    def test_no_anchor_on_file_says_so_instead_of_claiming_intensity(self):
        """With no FTP nothing resolves, so the stages are compared on duration
        — real evidence about the ladder's shape, and none at all about the
        watts held. The note has to say which."""
        result = _classify(_ride(STAGE_PCTS), metrics={})

        assert result.used_thresholds is False
        assert result.target_metric is None
        assert any("stages compared on duration only" in n for n in result.summary_notes)


# -------------------- the predicate, and what it leaves alone --------------------


class TestGradedLadderPredicate:
    def _work(self, structure, sport=SportType.BIKE):
        return [b for b in flatten_plan(sport, structure) if b.intent == "work"]

    def test_an_ascending_declared_ladder_is_graded(self):
        work = self._work(_graded_plan())
        assert prescribes_graded_stages(work, declared_test=True) is True

    def test_an_undeclared_ascending_progression_is_not(self):
        """A progression ride rises too, but nobody declared it a protocol and
        no stop criterion governs it, so it keeps the ordinary path."""
        work = self._work(_graded_plan())
        assert prescribes_graded_stages(work, declared_test=False) is False

    def test_equal_repeated_and_descending_targets_are_not_ladders(self):
        equal = self._work(_graded_plan((80, 80, 80)))
        descending = self._work(_graded_plan((90, 80, 70)))
        over_under = self._work(_graded_plan((105, 85, 105, 85)))
        assert prescribes_graded_stages(equal, declared_test=True) is False
        assert prescribes_graded_stages(descending, declared_test=True) is False
        assert prescribes_graded_stages(over_under, declared_test=True) is False

    def test_two_rungs_are_not_a_ladder(self):
        assert GRADED_LADDER_MIN_STAGES == 3
        assert prescribes_graded_stages(self._work(_graded_plan((60, 80))), declared_test=True) is False

    def test_stages_must_share_one_anchor(self):
        mixed = self._work(
            [
                _segment(name="a", intent="work", minutes=4, percent=60, of="ftp"),
                _segment(name="b", intent="work", minutes=4, percent=70, of="lthr_bike"),
                _segment(name="c", intent="work", minutes=4, percent=80, of="ftp"),
            ]
        )
        assert prescribes_graded_stages(mixed, declared_test=True) is False

    def test_threshold_pace_and_threshold_speed_are_one_anchor(self):
        aliased = self._work(
            [
                _segment(name="a", intent="work", minutes=4, percent=70, of="threshold_pace"),
                _segment(name="b", intent="work", minutes=4, percent=80, of="threshold_speed"),
                _segment(name="c", intent="work", minutes=4, percent=90, of="threshold_pace"),
            ],
            sport=SportType.RUN,
        )
        assert prescribes_graded_stages(aliased, declared_test=True) is True

    def test_a_ladder_without_percent_targets_keeps_the_ordinary_path(self):
        """The ladder is a claim about the prescription; the prescription has
        to make it. Stages named only in prose are not a ladder here."""
        prose = self._work(
            [_segment(name=f"Stage {i}", intent="work", minutes=4) for i in range(1, 5)]
        )
        assert prescribes_graded_stages(prose, declared_test=True) is False


class TestUnchangedBehaviour:
    """Issue #214's pinned families must be exactly as they were: the graded
    path is a NEW branch, not a change to the comparator's ordinary answers."""

    _SINGLE_EFFORT_TESTS = (
        ("ftp_20min", 20.0),
        ("cp_multi_trial_5min", 5.0),
        ("threshold_pace_30min", 30.0),
    )

    @pytest.mark.parametrize(("protocol", "minutes"), _SINGLE_EFFORT_TESTS)
    def test_a_declared_single_effort_test_is_still_compared(self, protocol, minutes):
        plan = [
            _segment(name="WU", intent="warmup", minutes=15),
            _segment(name="test", intent="work", minutes=minutes, percent=100),
        ]
        seconds = int(minutes * 60)
        ia = {
            "sets": [
                {
                    "set_order": 1,
                    "bouts": [{"duration_sec": seconds, "avg_power": FTP}],
                    "recoveries": [],
                }
            ]
        }

        result = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"ftp": FTP},
            general_info={"workout_type": "test", "test_protocol_id": protocol},
            laps=stage_evidence(_ride(STAGE_PCTS)),  # present, and irrelevant
        )

        assert result.applicable is True
        assert _outcomes(result) == [BoutOutcome.ON_TARGET.value]
        assert result.verdict is AdherenceVerdict.AS_PRESCRIBED

    def test_a_declared_single_effort_test_skipped_still_reads_missed(self):
        plan = [_segment(name="20 min test", intent="work", minutes=20, percent=100)]
        ia = {
            "sets": [
                {
                    "set_order": 1,
                    "bouts": [{"duration_sec": 120, "avg_power": 150} for _ in range(3)],
                    "recoveries": [],
                }
            ]
        }

        result = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"ftp": FTP},
            general_info={"workout_type": "test", "test_protocol_id": "ftp_20min"},
        )

        assert BoutOutcome.MISSED.value in _outcomes(result)
        assert result.verdict is AdherenceVerdict.OFF_PLAN

    def test_an_ordinary_interval_session_is_untouched_by_lap_evidence(self):
        """Same repeated target on every rep, so not a ladder: the detected
        bouts stay the evidence even when laps are supplied."""
        plan = [
            _segment(name="WU", intent="warmup", minutes=15),
            _segment(name="a", intent="work", minutes=4, percent=100),
            _segment(name="b", intent="work", minutes=4, percent=100),
            _segment(name="c", intent="work", minutes=4, percent=100),
        ]
        ia = {
            "sets": [
                {
                    "set_order": 1,
                    "bouts": [{"duration_sec": 240, "avg_power": FTP} for _ in range(3)],
                    "recoveries": [],
                }
            ]
        }

        with_laps = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"ftp": FTP},
            general_info={"workout_type": "threshold"},
            laps=stage_evidence(_ride(STAGE_PCTS)),
        )
        without = classify(
            sport=SportType.BIKE,
            session_structure=plan,
            interval_analysis=ia,
            athlete_metrics={"ftp": FTP},
            general_info={"workout_type": "threshold"},
        )

        assert with_laps == without
        assert _outcomes(with_laps) == [BoutOutcome.ON_TARGET.value] * 3

    def test_the_ordinary_refusals_keep_their_reasons(self):
        interval_plan = [
            _segment(name="a", intent="work", minutes=4, percent=100),
            _segment(name="b", intent="work", minutes=4, percent=100),
        ]
        no_analysis = classify(SportType.BIKE, interval_plan, None)
        empty_analysis = classify(SportType.BIKE, interval_plan, {"sets": []})
        steady = classify(
            SportType.BIKE,
            [_segment(name="easy", intent="recovery", minutes=60)],
            {"sets": []},
        )

        assert no_analysis.reason == "no_interval_analysis"
        assert empty_analysis.reason == "no_work_bouts_detected"
        assert steady.reason == "steady_state_plan"


def test_stage_evidence_drops_pool_lengths_but_never_a_lap():
    """A pool swim's length rows share the sequence with its laps (#319). The
    graded ladder is judged on laps, so the lengths are the ONE thing dropped
    on the way in — and every lap is still offered, whatever its label."""
    laps = _ride(STAGE_PCTS)
    lengths = [
        SplitResult(
            split_order=len(laps) + i + 1, duration_seconds=30, distance_meters=25.0,
            split_type="length" if i % 3 else "length_idle", stroke_count=20,
        )
        for i in range(6)
    ]
    assert stage_evidence(laps + lengths) == stage_evidence(laps)
    assert len(stage_evidence(laps + lengths)) == len(laps)
    as_dicts = [
        {"split_order": s.split_order, "duration_seconds": s.duration_seconds, "split_type": s.split_type}
        for s in lengths
    ]
    assert stage_evidence(as_dicts) == []
