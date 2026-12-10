"""Tests for domain classifier + session labeler — Layers 3+4 of session intent pipeline."""

from __future__ import annotations

import inspect

import pytest

from tests.traen.transformers.test_garmin_transformer import _fit, _raw
from traen.transformers.bout_detector import BoutDetectorResult, WorkBout
from traen.transformers.domain_classifier import (
    _ZONE_DIST_CONFIDENCE,
    SessionIntent,
    classify_session,
    classify_summary_average,
    work_portion_intensity_ratio,
)
from traen.transformers.garmin import GarminTransformer
from traen.transformers.threshold_resolver import ResolvedThresholds, hr_thresholds


def _make_bout(
    duration: int,
    dominant: str,
    band_time: dict[str, float] | None = None,
    avg_intensity: float = 200,
    peak_intensity: float = 250,
) -> WorkBout:
    if band_time is None:
        band_time = {
            "easy": 0,
            "tempo": 0,
            "near_threshold": 0,
            "above_threshold": 0,
            "sprint": 0,
        }
        band_time[dominant] = float(duration)
    return WorkBout(
        start_sec=0,
        end_sec=duration,
        duration_seconds=duration,
        avg_intensity=avg_intensity,
        peak_intensity=peak_intensity,
        dominant_band=dominant,
        band_time=band_time,
    )


def _make_result(bouts: list[WorkBout], structure: str = "continuous") -> BoutDetectorResult:
    return BoutDetectorResult(work_bouts=bouts, structure=structure)


class TestPrimaryLabel:
    def test_recovery(self):
        result = _make_result([_make_bout(1800, "easy")])
        intent = classify_session(
            result,
            total_duration_s=1800,
            load_score=20.0,
        )
        assert intent.primary == "recovery"

    def test_endurance(self):
        result = _make_result([_make_bout(5400, "easy")])
        intent = classify_session(
            result,
            total_duration_s=5400,
            load_score=50.0,
        )
        assert intent.primary == "endurance"

    def test_tempo(self):
        result = _make_result([_make_bout(1200, "tempo")], structure="continuous")
        intent = classify_session(result)
        assert intent.primary == "tempo"

    def test_threshold(self):
        result = _make_result(
            [_make_bout(600, "near_threshold") for _ in range(4)],
            structure="long_intervals",
        )
        intent = classify_session(result)
        assert intent.primary == "threshold"

    def test_vo2max(self):
        result = _make_result(
            [_make_bout(120, "above_threshold") for _ in range(8)],
            structure="short_intervals",
        )
        intent = classify_session(result)
        assert intent.primary == "vo2max"

    def test_sprint(self):
        # 10 × 20s = 200s total sprint — meets the ≥3 min primary threshold
        result = _make_result(
            [_make_bout(20, "sprint") for _ in range(10)],
            structure="sprint_repeats",
        )
        intent = classify_session(result)
        assert intent.primary == "sprint"

    def test_no_race_label_exists_to_be_asked_for(self):
        """`primary` never reads `race`: the device file cannot say a session was a
        competition, and the former `is_race=True` override was a branch no caller
        ever took (gap 19's census). A race is recorded on the macro's RaceResult,
        never inferred here — so there is no parameter left to pass."""
        import inspect

        assert "is_race" not in inspect.signature(classify_session).parameters
        result = _make_result([_make_bout(1200, "above_threshold")])
        assert classify_session(result).primary != "race"

    def test_mixed_when_close_scores(self):
        # severe=20min (score=70), threshold=26min (score=65): ratio=65/70≈0.929 ≥ 0.90
        # both domains ≥ 10min so second_has_enough_time passes
        bouts = [
            _make_bout(1560, "near_threshold"),
            _make_bout(1200, "above_threshold"),
        ]
        result = _make_result(bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.primary == "mixed"

    def test_no_bouts_unclassified_fallback(self):
        result = _make_result([])
        intent = classify_session(result, intensity_ratio=0.72)
        assert intent.primary == "unclassified"


class TestSecondaryLabel:
    def test_secondary_present_when_significant(self):
        bouts = [
            _make_bout(1200, "near_threshold"),
            _make_bout(300, "above_threshold"),
        ]
        result = _make_result(bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.secondary is not None

    def test_secondary_null_when_negligible(self):
        bouts = [_make_bout(1200, "above_threshold"), _make_bout(10, "tempo")]
        result = _make_result(bouts, structure="continuous")
        intent = classify_session(result)
        assert intent.secondary is None


class TestConfidence:
    def test_stochastic_capped(self):
        result = _make_result(
            [_make_bout(600, "near_threshold")],
            structure="stochastic",
        )
        intent = classify_session(result)
        assert intent.confidence <= 0.5

    def test_summary_only_capped(self):
        intent = classify_summary_average(
            150, hr_thresholds("run", 170), zones=None, total_duration_s=3300, load_score=50.0, intensity_ratio=0.88
        )
        assert intent.confidence <= 0.4
        # One fixed, named value — it used to be written `min(0.4, 0.35)`, which
        # read as a cap and was a constant.
        assert intent.confidence == _ZONE_DIST_CONFIDENCE == 0.35
        assert intent.label_source == "zone_distribution"

    @pytest.mark.parametrize(("avg_hr", "primary"), [(187, "tempo"), (188, "threshold")])
    def test_a_summary_ride_is_classed_on_the_bike_hr_table(self, avg_hr, primary):
        """Friel's bike table at LTHR 200: Z3 (tempo) runs from 90 % to under 94 % of LTHR, so
        187 bpm (93.5 %) is tempo and 188 bpm (94 %, Z4) threshold."""
        intent = classify_summary_average(
            avg_hr, hr_thresholds("bike", 200), zones=None, total_duration_s=3600, load_score=80.0,
            intensity_ratio=None,
        )
        assert intent.primary == primary

    def test_hr_fallback_reduces_confidence(self):
        result = _make_result([_make_bout(600, "near_threshold")])
        full = classify_session(result)
        hr_only = classify_session(result, is_hr_fallback=True)
        assert hr_only.confidence <= full.confidence - 0.10


class TestStrainFlag:
    def test_the_label_reads_no_drift(self):
        """WORKLOG D238 (E-S223, E-S224): one session's HR drift is no verdict, so the classifier
        takes no decoupling and the strain flag never reads one (``high_hr_drift`` is retired)."""
        assert "hr_pace_decoupling" not in inspect.signature(classify_session).parameters
        result = _make_result([_make_bout(600, "near_threshold")])
        with pytest.raises(TypeError):
            classify_session(result, hr_pace_decoupling=7.0)
        assert classify_session(result).strain is None

    def test_above_threshold_avg(self):
        result = _make_result([_make_bout(600, "near_threshold")])
        intent = classify_session(result, intensity_ratio=1.08)
        assert intent.strain == "above_threshold_avg"

    def test_above_threshold_avg_is_the_only_strain_and_starts_above_1_05(self):
        result = _make_result([_make_bout(600, "near_threshold")])
        assert classify_session(result, intensity_ratio=1.05).strain is None
        assert classify_session(result, intensity_ratio=1.051).strain == "above_threshold_avg"

    def test_a_3_h_ride_drifting_8_pct_stores_no_strain_label(self):
        """The science pre-review's test (D238): a 3 h steady ride at 140 bpm whose power fades
        200 -> 184 W stores its 8.00 % decoupling (its first 10 min left out, 85 min a half) and no
        strain label. Under the retired rule it read ``high_hr_drift``."""
        transformer = GarminTransformer()
        fit_data = _fit("cycling", [(5700, 140, 8.3, 200), (5100, 140, 8.3, 184)])
        computed = transformer.compute(
            transformer.normalize(_raw("cycling", fit_data, 140)), {"ftp": 250, "lthr_bike": 165, "resting_hr": 48},
            fit_data,
        )
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] == pytest.approx(8.0, abs=0.005)
        assert computed["session_intent"]["strain"] is None

    def test_no_strain(self):
        result = _make_result([_make_bout(600, "near_threshold")])
        intent = classify_session(result)
        assert intent.strain is None


class TestDomainSummary:
    def test_intensity_band_summary_in_output(self):
        bouts = [
            _make_bout(600, "near_threshold"),
            _make_bout(120, "above_threshold"),
        ]
        result = _make_result(bouts)
        intent = classify_session(result)
        assert "near_threshold" in intent.intensity_band_summary
        assert "above_threshold" in intent.intensity_band_summary
        assert intent.intensity_band_summary["near_threshold"] == pytest.approx(10.0, abs=0.1)
        assert intent.intensity_band_summary["above_threshold"] == pytest.approx(2.0, abs=0.1)


class TestVolumeGate:
    def test_long_easy_ride_is_endurance(self):
        """90-min Z2 ride with low IR should be endurance, not recovery."""
        result = _make_result([_make_bout(5400, "easy")])
        intent = classify_session(
            result,
            total_duration_s=5400,
            intensity_ratio=0.58,
            load_score=48.0,
        )
        assert intent.primary == "endurance"

    def test_short_easy_ride_low_load_is_recovery(self):
        """30-min easy spin with low load is recovery."""
        result = _make_result([_make_bout(1800, "easy")])
        intent = classify_session(
            result,
            total_duration_s=1800,
            intensity_ratio=0.55,
            load_score=20.0,
        )
        assert intent.primary == "recovery"

    def test_medium_ride_high_load_is_endurance(self):
        """55-min easy ride with TSS 45 is endurance (fails load gate)."""
        result = _make_result([_make_bout(3300, "easy")])
        intent = classify_session(
            result,
            total_duration_s=3300,
            intensity_ratio=0.62,
            load_score=45.0,
        )
        assert intent.primary == "endurance"

    def test_easy_ride_with_tempo_block_is_endurance(self):
        """Easy ride with 10min above LT1 is endurance (fails above-LT1 gate)."""
        bouts = [
            _make_bout(3000, "easy"),
            _make_bout(600, "tempo"),
        ]
        result = _make_result(bouts)
        intent = classify_session(
            result,
            total_duration_s=3600,
            intensity_ratio=0.60,
            load_score=35.0,
        )
        assert intent.primary == "endurance"

    def test_a_short_easy_session_is_recovery_and_no_drift_reaches_the_label(self):
        """Recovery is decided by intensity, duration and load; HR drift is no condition
        (session stimulus W4a, decision D4), and since D238 the classifier takes no drift at all
        (:class:`TestStrainFlag`): a 40-min easy run is recovery, with no strain."""
        result = _make_result([_make_bout(2400, "easy")])
        intent = classify_session(result, total_duration_s=2400, intensity_ratio=0.60, load_score=25.0)
        assert intent.primary == "recovery"
        assert intent.strain is None

    def test_the_volume_gate_decides_on_the_same_three_conditions(self):
        """The trivial-bout path (too little work to read a band) decides recovery on
        the same three conditions, with no drift condition."""
        result = _make_result([])
        intent = classify_session(result, total_duration_s=1800, load_score=20.0)
        assert intent.primary == "recovery"
        assert intent.label_source == "volume_gate"
        assert intent.strain is None

    def test_recovery_still_needs_all_three_other_conditions(self):
        """Duration over 60 min, load over 40 or 5+ minutes above the lower boundary
        each keep an easy session endurance."""
        easy = _make_result([_make_bout(2400, "easy")])
        assert classify_session(easy, total_duration_s=3700, load_score=25.0).primary == "endurance"
        assert classify_session(easy, total_duration_s=2400, load_score=41.0).primary == "endurance"
        mixed = _make_result([_make_bout(2100, "easy"), _make_bout(300, "endurance")])
        assert classify_session(mixed, total_duration_s=2400, load_score=25.0).primary == "endurance"


class TestMinDomainThresholds:
    def test_brief_severe_surge_ignored_for_primary(self):
        """30s severe surge on an easy ride should not make it vo2max."""
        bouts = [
            _make_bout(3600, "easy"),
            _make_bout(30, "above_threshold"),
        ]
        result = _make_result(bouts)
        intent = classify_session(
            result,
            total_duration_s=3630,
            load_score=50.0,
        )
        assert intent.primary == "endurance"

    def test_brief_surge_ignored_for_secondary(self):
        """60s of heavy work is too little for secondary label."""
        bouts = [
            _make_bout(1200, "near_threshold"),
            _make_bout(60, "tempo"),
        ]
        result = _make_result(bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.secondary is None

    def test_sufficient_secondary_kept(self):
        """3min of severe work qualifies as secondary."""
        bouts = [
            _make_bout(1200, "near_threshold"),
            _make_bout(180, "above_threshold"),
        ]
        result = _make_result(bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.secondary == "vo2max"


class TestMixedGuard:
    def test_endurance_not_mixed_with_minor_lower_heavy_work(self):
        """50 min easy + 5 min at the lower heavy boundary stays endurance.

        The lower heavy band has a 1.2x weight multiplier, so without the time
        guard a 5-minute bout can push the ratio close enough to trigger mixed.
        With _MIXED_MIN_SECOND_MINUTES=10 this is correctly rejected.
        """
        bouts = [
            WorkBout(
                start_sec=0,
                end_sec=3000,
                duration_seconds=3000,
                avg_intensity=180,
                peak_intensity=200,
                dominant_band="easy",
                band_time={
                    "easy": 3000.0,
                    "endurance": 0.0,
                    "tempo": 0.0,
                    "near_threshold": 0.0,
                    "above_threshold": 0.0,
                    "sprint": 0.0,
                },
            ),
            WorkBout(
                start_sec=3000,
                end_sec=3300,
                duration_seconds=300,
                avg_intensity=210,
                peak_intensity=230,
                dominant_band="endurance",
                band_time={
                    "easy": 0.0,
                    "endurance": 300.0,
                    "tempo": 0.0,
                    "near_threshold": 0.0,
                    "above_threshold": 0.0,
                    "sprint": 0.0,
                },
            ),
        ]
        result = BoutDetectorResult(work_bouts=bouts, structure="continuous")
        intent = classify_session(result, total_duration_s=3300, load_score=45.0)
        assert intent.primary == "endurance", f"Expected 'endurance' but got '{intent.primary}'"

    def test_still_mixed_when_truly_mixed(self):
        """26 min threshold + 20 min severe: both domains ≥ 10 min and scores close enough.

        severe=20min → score=70, threshold=26min → score=65, ratio≈0.929 ≥ 0.90.
        Both qualify for time gate (>= 10 min), so mixed label is correct.
        """
        bouts = [
            WorkBout(
                start_sec=0,
                end_sec=1560,
                duration_seconds=1560,
                avg_intensity=260,
                peak_intensity=290,
                dominant_band="near_threshold",
                band_time={
                    "easy": 0.0,
                    "endurance": 0.0,
                    "tempo": 0.0,
                    "near_threshold": 1560.0,
                    "above_threshold": 0.0,
                    "sprint": 0.0,
                },
            ),
            WorkBout(
                start_sec=1560,
                end_sec=2760,
                duration_seconds=1200,
                avg_intensity=300,
                peak_intensity=340,
                dominant_band="above_threshold",
                band_time={
                    "easy": 0.0,
                    "endurance": 0.0,
                    "tempo": 0.0,
                    "near_threshold": 0.0,
                    "above_threshold": 1200.0,
                    "sprint": 0.0,
                },
            ),
        ]
        result = BoutDetectorResult(work_bouts=bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.primary == "mixed"

    def test_not_mixed_when_second_domain_under_10min(self):
        """30 min threshold + 8 min severe: ratio could be close but time gate blocks mixed.

        severe=8min → score=28, threshold=30min → score=75. threshold is top.
        ratio=28/75≈0.373, well below 0.90 — but even if ratio were close, the
        8-min severe is under the 10-min time gate.
        This tests that a dominant threshold session with a small severe block
        stays labeled as the primary domain, not mixed.
        """
        bouts = [
            WorkBout(
                start_sec=0,
                end_sec=1800,
                duration_seconds=1800,
                avg_intensity=260,
                peak_intensity=290,
                dominant_band="near_threshold",
                band_time={
                    "easy": 0.0,
                    "endurance": 0.0,
                    "tempo": 0.0,
                    "near_threshold": 1800.0,
                    "above_threshold": 0.0,
                    "sprint": 0.0,
                },
            ),
            WorkBout(
                start_sec=1800,
                end_sec=2280,
                duration_seconds=480,
                avg_intensity=310,
                peak_intensity=360,
                dominant_band="above_threshold",
                band_time={
                    "easy": 0.0,
                    "endurance": 0.0,
                    "tempo": 0.0,
                    "near_threshold": 0.0,
                    "above_threshold": 480.0,
                    "sprint": 0.0,
                },
            ),
        ]
        result = BoutDetectorResult(work_bouts=bouts, structure="long_intervals")
        intent = classify_session(result)
        assert intent.primary != "mixed", f"Expected non-mixed but got '{intent.primary}'"


class TestLabelSource:
    def test_band_verdicts_say_so(self):
        intent = classify_session(_make_result([_make_bout(1200, "tempo")]))
        assert intent.label_source == "bands"
        assert intent.to_dict()["label_source"] == "bands"

    def test_volume_gate_verdicts_say_so(self):
        """Too little deliberate work to read a band: duration and load label the session,
        and label_source says the gate answered — not the bands it never read."""
        trivial = _make_result([_make_bout(60, "tempo")])  # 1 min of work in an hour
        intent = classify_session(trivial, total_duration_s=3600, load_score=60.0)
        assert intent.primary == "endurance"
        assert intent.label_source == "volume_gate"
        nothing = classify_session(_make_result([]))
        assert nothing.primary == "unclassified"
        assert nothing.label_source == "volume_gate"

    def test_payload_carries_the_work_portion_only_when_attached(self):
        bare = SessionIntent(primary="tempo", secondary=None, structure="continuous", confidence=0.8, strain=None)
        assert "work_intensity_ratio" not in bare.to_dict()
        assert "label_source" not in bare.to_dict()
        attached = SessionIntent(
            primary="tempo",
            secondary=None,
            structure="continuous",
            confidence=0.8,
            strain=None,
            work_intensity_ratio=0.91,
            work_intensity_basis="avg_power/ftp",
            work_portion_s=2400,
        )
        payload = attached.to_dict()
        assert payload["work_intensity_ratio"] == 0.91
        assert payload["work_intensity_basis"] == "avg_power/ftp"
        assert payload["work_portion_s"] == 2400


def _power_thresholds(ftp: float = 250.0) -> ResolvedThresholds:
    return ResolvedThresholds(
        lower_boundary=ftp * 0.75,
        upper_boundary=ftp,
        metric="power",
        sport="bike",
        upper_source="ftp",
        lower_source="ftp_fraction_0.75",
        lower_basis="fixed_fraction_proxy",
    )


class TestWorkPortionIntensityRatio:
    def test_strips_warmup_and_cooldown_and_names_its_basis(self):
        stream = [100] * 300 + [250] * 1200 + [80] * 120  # warm-up, main set, cool-down
        bouts = BoutDetectorResult(work_bouts=[], structure="continuous", warmup_seconds=300, cooldown_seconds=120)
        work = work_portion_intensity_ratio(
            stream, observed=[True] * len(stream), bout_result=bouts, thresholds=_power_thresholds()
        )
        assert work is not None
        assert work.ratio == 1.0  # 250 W / 250 W over the main set only
        assert work.basis == "avg_power/ftp"
        assert work.samples == 1200

    def test_pause_fill_and_sensor_gaps_do_not_drag_the_mean_down(self):
        # Ten seconds of pause-fill (0, unobserved) inside a 200 W main set.
        stream = [200] * 100 + [0] * 10 + [200] * 100
        observed = [True] * 100 + [False] * 10 + [True] * 100
        bouts = BoutDetectorResult(work_bouts=[], structure="continuous")
        work = work_portion_intensity_ratio(
            stream, observed=observed, bout_result=bouts, thresholds=_power_thresholds()
        )
        assert work is not None and work.ratio == 0.8 and work.samples == 200
        # A genuine observed 0 W coast stays in.
        coasting = work_portion_intensity_ratio(
            stream, observed=[True] * 210, bout_result=bouts, thresholds=_power_thresholds()
        )
        assert coasting is not None and coasting.ratio < 0.8

    def test_nothing_observed_is_none(self):
        bouts = BoutDetectorResult(work_bouts=[], structure="continuous", warmup_seconds=50)
        assert (
            work_portion_intensity_ratio(
                [0] * 50, observed=[False] * 50, bout_result=bouts, thresholds=_power_thresholds()
            )
            is None
        )
        assert work_portion_intensity_ratio([], observed=[], bout_result=bouts, thresholds=_power_thresholds()) is None

    def test_hr_basis_names_the_sport_anchor(self):
        hr_thresholds = ResolvedThresholds(
            lower_boundary=170 * 0.85,
            upper_boundary=170,
            metric="heart_rate",
            sport="run",
            upper_source="lthr_run",
            lower_source="lthr_run_fraction_0.85",
            lower_basis="fixed_fraction_proxy",
        )
        bouts = BoutDetectorResult(work_bouts=[], structure="continuous")
        work = work_portion_intensity_ratio(
            [153] * 600, observed=[True] * 600, bout_result=bouts, thresholds=hr_thresholds
        )
        assert work is not None and work.basis == "avg_hr/lthr_run" and work.ratio == 0.9
