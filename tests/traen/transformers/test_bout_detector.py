"""Tests for bout detector — Layer 2 of session intent pipeline."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import (
    AEROBIC_MERGE_CLIMB_GRADE_PCT,
    AEROBIC_MERGE_CLIMBING_BOUTS,
    AEROBIC_MERGE_MAX_TEMPO_SHARE,
    _Masks,
    _one_aerobic_effort,
    _Terrain,
    band_cuts,
    classify_band,
    detect_bouts,
)
from traen.transformers.threshold_resolver import ResolvedThresholds


def _make_thresholds(
    lower_boundary: float,
    upper_boundary: float,
    metric: str = "power",
) -> ResolvedThresholds:
    return ResolvedThresholds(
        lower_boundary=lower_boundary,
        upper_boundary=upper_boundary,
        metric=metric,
        sport="bike",
        upper_source="ftp",
        lower_source="test_fraction_proxy",
        lower_basis="fixed_fraction_proxy",
    )


class TestBoutDetection:
    def test_simple_intervals_detected(self):
        """8x2min @ severe with 2min recovery between."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # 5min warmup below LT1
        for _ in range(8):
            stream.extend([300] * 120)  # severe
            stream.extend([120] * 120)  # recovery
        stream.extend([130] * 300)  # 5min cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 8
        assert result.structure == "short_intervals"
        for bout in result.work_bouts:
            assert bout.dominant_band == "above_threshold"
            assert bout.duration_seconds == pytest.approx(120, abs=5)

    def test_continuous_threshold_session(self):
        """20min continuous @ threshold."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # 5min warmup
        stream.extend([255] * 1200)  # 20min @ ~LT2
        stream.extend([130] * 300)  # 5min cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) >= 1
        assert result.structure == "continuous"
        assert result.work_bouts[0].dominant_band == "near_threshold"

    def test_long_intervals(self):
        """4x5min @ threshold with 2min rest."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        for _ in range(4):
            stream.extend([258] * 300)  # 5min @ threshold
            stream.extend([120] * 120)  # 2min recovery
        stream.extend([130] * 300)  # cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 4
        assert result.structure == "long_intervals"

    def test_pure_endurance_no_bouts(self):
        """Steady easy ride — produces a single easy-domain bout."""
        lt1, lt2 = 195, 260
        stream = [150] * 3600  # 60min below LT1

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 1
        assert result.work_bouts[0].dominant_band == "easy"
        assert result.structure == "continuous"

    def test_sprint_repeats(self):
        """10x10s sprints with 2min rest."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        for _ in range(10):
            stream.extend([400] * 10)  # 10s sprint (>LT2 + 20%)
            stream.extend([100] * 120)  # 2min recovery
        stream.extend([130] * 300)  # cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 10
        assert result.structure == "sprint_repeats"

    def test_manual_laps_used_as_boundaries(self):
        """Manual-lap splits guide bout detection."""
        lt1, lt2 = 195, 260
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120, split_type="warmup", lap_trigger="manual"),
            SplitResult(split_order=1, duration_seconds=300, avg_hr=None, split_type="work", lap_trigger="manual"),
            SplitResult(split_order=2, duration_seconds=120, avg_hr=None, split_type="recovery", lap_trigger="manual"),
            SplitResult(split_order=3, duration_seconds=300, avg_hr=None, split_type="work", lap_trigger="manual"),
            SplitResult(split_order=4, duration_seconds=300, avg_hr=120, split_type="cooldown", lap_trigger="manual"),
        ]
        stream = [150] * 300 + [270] * 300 + [120] * 120 + [270] * 300 + [130] * 300

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds, splits=splits)

        assert len(result.work_bouts) == 2
        for bout in result.work_bouts:
            assert bout.dominant_band == "near_threshold"

    def _css_test_swim(self, trigger: str) -> list[SplitResult]:
        """A real CSS test: 300 WU, 4x50 primers off 15 s, 100 easy, then the
        two maximal efforts (400 and 200) with a 200 easy between, 300 CD."""
        laps = [("warmup", 390)]
        for _ in range(4):
            laps += [("work", 45), ("rest", 15)]
        laps += [("work", 120), ("work", 330), ("work", 270), ("work", 160), ("cooldown", 360)]
        return [
            SplitResult(split_order=i, duration_seconds=seconds, split_type=split_type, lap_trigger=trigger)
            for i, (split_type, seconds) in enumerate(laps)
        ]

    def _swim_thresholds(self) -> ResolvedThresholds:
        return ResolvedThresholds(
            lower_boundary=1.0,
            upper_boundary=1.18,
            metric="speed",
            sport="swim",
            upper_source="css",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )

    @pytest.mark.parametrize("trigger", ["auto_distance", "unknown", "manual"])
    def test_swim_always_trusts_its_laps(self, trigger):
        """A watch counts lengths and rest reliably; per-second swim speed is the
        least trustworthy stream this app ingests. Gating lap-based detection on
        `lap_trigger == "manual"` meant a pool swim whose laps were exactly right
        had its structure guessed from that stream instead — and the two maximal
        efforts of a CSS test, each its own lap, never became bouts at all."""
        splits = self._css_test_swim(trigger)
        # A stream that says nothing useful, which is the realistic swim case.
        stream = [1.05] * sum(s.duration_seconds for s in splits)

        result = detect_bouts(stream, self._swim_thresholds(), splits=splits, sport_type=SportType.SWIM)

        # Four primers, the easy 100, both maximal efforts, and the easy 200.
        assert len(result.work_bouts) == 8
        durations = [b.duration_seconds for b in result.work_bouts]
        assert 330 in durations, "the 400 m maximal effort must survive as its own bout"
        assert 160 in durations, "the 200 m maximal effort must survive as its own bout"

    def test_a_swim_without_typed_laps_is_continuous_not_invented(self):
        """No laps means no athlete-supplied structure. Falling back to the
        stream would reinstate exactly the signal the swim branch exists to
        avoid, so a swim with nothing to read is reported as continuous."""
        stream = [1.05] * 600 + [1.3] * 120 + [1.05] * 600
        result = detect_bouts(stream, self._swim_thresholds(), splits=None, sport_type=SportType.SWIM)
        assert result.work_bouts == [] or result.structure == "continuous"

    def test_non_swim_still_requires_manual_laps(self):
        """The inversion is swim-only. On a bike or a run the stream is the
        better signal and an auto-lap is a distance marker, not an intent."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, split_type="work", lap_trigger="auto_distance"),
            SplitResult(split_order=1, duration_seconds=300, split_type="work", lap_trigger="auto_distance"),
        ]
        stream = [300] * 120 + [120] * 120 + [300] * 120 + [120] * 240
        result = detect_bouts(stream, _make_thresholds(195, 260), splits=splits, sport_type=SportType.BIKE)
        # Stream-derived: two hard efforts, not the two 5-minute auto-laps.
        assert [b.duration_seconds for b in result.work_bouts] != [300, 300]

    def test_swim_bad_data_returns_empty(self):
        """Swim with no stream returns empty result."""
        thresholds = ResolvedThresholds(
            lower_boundary=1.1,
            upper_boundary=1.3,
            metric="speed",
            sport="swim",
            upper_source="css",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        result = detect_bouts([], thresholds)
        assert len(result.work_bouts) == 0
        assert result.structure == "continuous"

    def test_warmup_capped_at_20_minutes(self):
        """Long sub-LT1 warmup should be capped, not strip the whole ride."""
        lt1, lt2 = 195, 260
        # 30min below LT1 then 10min @ threshold then 5min cooldown
        stream = [150] * 1800 + [255] * 600 + [130] * 300
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) >= 1
        assert result.warmup_seconds <= 1200

    def test_continuous_z2_ride_produces_easy_bout(self):
        """A 90-min Z2 ride should produce an easy-domain bout, not empty."""
        lt1, lt2 = 195, 260
        stream = [170] * 5400  # 90min steady below LT1
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 1
        assert result.work_bouts[0].dominant_band == "easy"
        assert result.work_bouts[0].duration_seconds >= 4000
        assert result.structure == "continuous"

    def test_short_easy_ride_produces_easy_bout(self):
        """A 30-min Z1 spin should also produce an easy-domain bout."""
        lt1, lt2 = 195, 260
        stream = [130] * 1800  # 30min well below LT1
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 1
        assert result.work_bouts[0].dominant_band == "easy"
        assert result.work_bouts[0].duration_seconds >= 1500
        assert result.structure == "continuous"

    def test_warmup_cooldown_stripped(self):
        """Warmup and cooldown are not included in work bouts."""
        lt1, lt2 = 195, 260
        warmup = [min(150, 100 + i * 0.08) for i in range(600)]
        work = [255] * 600
        cooldown = [130] * 600

        stream = warmup + work + cooldown
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        total_work_time = sum(b.duration_seconds for b in result.work_bouts)
        assert total_work_time == pytest.approx(600, abs=60)

    def test_varied_intervals_not_stochastic(self):
        """4 intervals of different lengths should not be stochastic."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        for dur in [420, 300, 600, 300]:  # 7, 5, 10, 5 min — CV ~0.39
            stream.extend([255] * dur)  # threshold
            stream.extend([120] * 180)  # 3min recovery
        stream.extend([130] * 300)  # cooldown
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert result.structure != "stochastic"
        assert result.structure == "long_intervals"

    def test_three_bouts_never_stochastic(self):
        """3 bouts should never trigger stochastic regardless of CV."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        # Very different durations: 60s, 600s, 60s — high CV
        stream.extend([270] * 60 + [120] * 60)
        stream.extend([270] * 600 + [120] * 60)
        stream.extend([270] * 60)
        stream.extend([130] * 300)  # cooldown
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert result.structure != "stochastic"

    def test_z2_ride_with_brief_spikes_is_easy_bout(self):
        """A Z2 ride with brief power spikes above LT1 should be one easy bout."""
        lt1, lt2 = 239, 319
        # 90min ride mostly at ~170W with scattered <30s spikes above LT1
        stream = [170] * 5400
        # Insert brief spikes (< 30 consecutive seconds each)
        for offset in [500, 1500, 2500, 3500, 4500]:
            for j in range(20):  # 20s spikes
                stream[offset + j] = 260
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert len(result.work_bouts) == 1
        assert result.work_bouts[0].dominant_band == "easy"
        assert result.structure == "continuous"

    def test_single_warmup_split_falls_back_to_stream(self):
        """Single split labeled 'warmup' should fall back to stream detection."""
        lt1, lt2 = 195, 260
        # 90min Z2 ride — single split classified as warmup by interval_detector
        stream = [170] * 5400
        splits = [
            SplitResult(
                split_order=0,
                duration_seconds=5400,
                avg_hr=130,
                split_type="warmup",
                lap_trigger="manual",
            ),
        ]
        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds, splits=splits)

        assert len(result.work_bouts) == 1
        assert result.work_bouts[0].dominant_band == "easy"
        assert result.work_bouts[0].duration_seconds >= 5000
        assert result.structure == "continuous"


class TestSustainedCrossingStrip:
    """The warm-up ends at the first SUSTAINED crossing of the lower boundary and
    the cool-down begins after the last, not at the first / last sample above
    it: one spike at second 3 used to cancel a 15-minute warm-up (audit 2.15),
    which then fed the whole warm-up into the work-portion intensity ratio."""

    def test_one_spike_at_second_3_does_not_cancel_the_warmup(self):
        lt1, lt2 = 195, 260
        stream = [150] * 900 + [255] * 1200 + [130] * 300
        stream[3], stream[4] = 420, 390  # a two-second surge while clipping in
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 900
        assert result.cooldown_seconds == 300
        assert [(b.start_sec, b.end_sec) for b in result.work_bouts] == [(900, 2100)]

    def test_a_spike_in_the_cooldown_does_not_extend_the_work(self):
        lt1, lt2 = 195, 260
        stream = [150] * 300 + [255] * 1200 + [130] * 900
        stream[-4] = 300  # one hard pedal stroke on the way home
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 300
        assert result.cooldown_seconds == 900
        assert result.work_bouts[-1].end_sec == 1500

    def test_a_brief_crossing_below_the_upper_anchor_is_not_work(self):
        """Twenty seconds at tempo inside a warm-up is a surge, not the session."""
        lt1, lt2 = 195, 260
        stream = [150] * 900 + [255] * 1200 + [130] * 300
        for i in range(200, 220):
            stream[i] = 230
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 900

    def test_sprint_openers_still_end_the_warmup(self):
        """Ten-second sprints never sustain 30 s above the lower boundary; they hold
        at least five seconds at/above the upper anchor, which is a bout, not a spike."""
        lt1, lt2 = 195, 260
        stream = [150] * 300
        for _ in range(10):
            stream.extend([400] * 10 + [100] * 120)
        stream.extend([130] * 300)
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 300
        assert result.cooldown_seconds == 420
        assert len(result.work_bouts) == 10
        assert result.structure == "sprint_repeats"

    def test_micro_intervals_still_end_the_warmup(self):
        """20/40 s at 110 % of the upper anchor: 20 s is under the sustained bar but
        every rep holds 20 s at/above the upper anchor."""
        lt1, lt2 = 195, 260
        stream = [150] * 600 + ([286] * 20 + [120] * 40) * 10 + [130] * 300
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 600
        assert result.cooldown_seconds == 340
        assert len(result.work_bouts) == 10
        assert result.structure == "micro_intervals"

    def test_no_work_crossing_at_all_strips_nothing(self):
        """A Z2 ride with only spikes is one easy bout over the WHOLE ride, not one
        that begins at the first spike."""
        lt1, lt2 = 239, 319
        stream = [170] * 5400
        for offset in (500, 1500, 2500, 3500, 4500):
            for j in range(20):
                stream[offset + j] = 260
        result = detect_bouts(stream, _make_thresholds(lt1, lt2))

        assert result.warmup_seconds == 0
        assert result.cooldown_seconds == 0
        assert [(b.start_sec, b.end_sec, b.dominant_band) for b in result.work_bouts] == [(0, 5400, "easy")]


class TestStochasticGuard:
    """Verify _MIN_BOUTS_FOR_STOCHASTIC = 7 prevents false positives."""

    def test_6_bouts_high_cv_not_stochastic(self):
        """6 bouts with high CV should NOT trigger stochastic (below min count)."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        # 6 bouts with varying durations (high CV): 30s, 180s, 45s, 200s, 60s, 150s
        for dur in [30, 180, 45, 200, 60, 150]:
            stream.extend([300] * dur)  # work above LT2
            stream.extend([120] * 60)  # recovery
        stream.extend([150] * 300)  # cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert result.structure != "stochastic"

    def test_8_bouts_high_cv_is_stochastic(self):
        """8 bouts with high CV should trigger stochastic (above min count)."""
        lt1, lt2 = 195, 260
        stream = []
        stream.extend([150] * 300)  # warmup
        # 8 bouts with very different durations to ensure CV > 0.7
        for dur in [10, 300, 15, 250, 10, 280, 12, 300]:
            stream.extend([300] * dur)  # work above LT2
            stream.extend([120] * 60)  # recovery
        stream.extend([150] * 300)  # cooldown

        thresholds = _make_thresholds(lt1, lt2)
        result = detect_bouts(stream, thresholds)

        assert result.structure == "stochastic"


class TestPausedSession:
    """Verify that gap-filled pauses produce separate bouts."""

    def test_paused_track_workout_produces_separate_bouts(self):
        """5x60s reps with 45s pauses (gap-filled to rest) → 5 bouts."""
        from tests.traen.transformers.fit_factory import make_paused_run_fit_data
        from traen.transformers.fit_parser import _fill_timestamp_gaps

        fit_data = make_paused_run_fit_data(
            reps=5,
            rep_duration_s=60,
            pause_duration_s=45,
            work_hr=175,
            work_speed=5.0,
        )
        # Simulate what parse_fit does: fill the gaps
        filled = _fill_timestamp_gaps(fit_data.records)

        # Build an HR-based intent stream (aligned, None → 0)
        intent_stream = [r.hr if r.hr is not None else 0 for r in filled]

        # Thresholds: lower_boundary=140, upper_boundary=165 — work HR of 175 is above LT2
        thresholds = _make_thresholds(lower_boundary=140, upper_boundary=165, metric="heart_rate")
        result = detect_bouts(intent_stream, thresholds)

        assert len(result.work_bouts) == 5
        for bout in result.work_bouts:
            assert bout.duration_seconds == pytest.approx(60, abs=2)

    def test_paused_workout_without_gap_fill_merges_incorrectly(self):
        """Without gap-filling, the same workout merges into fewer bouts."""
        from tests.traen.transformers.fit_factory import make_paused_run_fit_data

        fit_data = make_paused_run_fit_data(
            reps=5,
            rep_duration_s=60,
            pause_duration_s=45,
            work_hr=175,
            work_speed=5.0,
        )
        # NO gap-filling — raw records
        intent_stream = [r.hr if r.hr is not None else 0 for r in fit_data.records]

        thresholds = _make_thresholds(lower_boundary=140, upper_boundary=165, metric="heart_rate")
        result = detect_bouts(intent_stream, thresholds)

        # Without gaps, all reps are continuous above LT1 → merged
        assert len(result.work_bouts) < 5

    def test_with_the_masks_a_paused_standing_rest_still_separates_the_reps(self):
        """The transform hands the detector its pause and reading masks (BH-46, in part).
        A pause-filled rest still counts toward the recovery that ends a bout — the athlete
        stopped — so five reps with 45 s auto-paused rests stay five bouts, each its 60
        timer seconds. Removing the pause seconds from the segmentation (the plan's mask)
        would merge them into one: the decision this pins."""
        stream: list[int] = []
        paused: list[bool] = []
        for rep in range(5):
            stream += [175] * 60
            paused += [False] * 60
            if rep < 4:
                stream += [0] * 45
                paused += [True] * 45
        observed = [not gap for gap in paused]
        thresholds = _make_thresholds(lower_boundary=140, upper_boundary=165, metric="heart_rate")

        result = detect_bouts(stream, thresholds, paused=paused, observed=observed)

        assert len(result.work_bouts) == 5
        assert [bout.duration_seconds for bout in result.work_bouts] == [60] * 5

    def test_a_short_pause_inside_a_rep_is_no_sample_and_no_timer_time(self):
        """A 20 s auto-pause inside a 100 s rep is too short to end it; the bout keeps its
        wall-clock bounds but reads its 100 recorded seconds: no easy band, no lowered mean."""
        stream = [150] * 300 + [300] * 50 + [0] * 20 + [300] * 50 + [130] * 300
        paused = [False] * 350 + [True] * 20 + [False] * 350
        observed = [not gap for gap in paused]

        (bout,) = detect_bouts(stream, _make_thresholds(195, 260), paused=paused, observed=observed).work_bouts

        assert (bout.start_sec, bout.end_sec) == (300, 420)
        assert bout.duration_seconds == 100
        assert bout.band_time["easy"] == 0
        assert bout.avg_intensity == 300


class TestSecondsWithoutAReading:
    """The transform's ``observed`` mask: a second with no reading that is not a pause — a
    strap or power-meter dropout, or a hole the watch never filled (WP1's missing sample,
    timer time with every reading None) — is unknown, not 0. It is no intensity sample,
    and the segmentation passes over it instead of reading it as a rest."""

    LT1, LT2 = 195, 260

    def test_a_dropout_inside_a_steady_effort_neither_splits_it_nor_reads_as_easy(self):
        stream = [150] * 300 + [230] * 1500 + [0] * 120 + [230] * 1500 + [140] * 300
        observed = [True] * 1800 + [False] * 120 + [True] * 1800
        thresholds = _make_thresholds(self.LT1, self.LT2)

        (bout,) = detect_bouts(stream, thresholds, observed=observed).work_bouts

        assert (bout.start_sec, bout.end_sec) == (300, 3420)
        assert bout.duration_seconds == 3120  # the timer ran through the dropout
        assert bout.band_time["easy"] == 0
        assert sum(bout.band_time.values()) == 3000  # the readings, and no other second
        assert bout.avg_intensity == 230
        # Read as 0 W, the same two minutes were a rest that split the effort in two.
        split = detect_bouts(stream, thresholds)
        assert len(split.work_bouts) == 2
        assert split.structure == "continuous"  # a stop, not a recovery: no two reps (D163)

    def test_a_dropout_inside_a_rest_leaves_the_rest_its_readings(self):
        """Five 3 min reps whose 2 min rests each lost their middle 40 s: 80 s of readings
        below the lower boundary remain, more than the gap that ends a bout."""
        stream, observed = [150] * 300, [True] * 300
        for rep in range(5):
            stream += [300] * 180
            observed += [True] * 180
            if rep < 4:
                stream += [120] * 40 + [0] * 40 + [120] * 40
                observed += [True] * 40 + [False] * 40 + [True] * 40
        stream += [130] * 300
        observed += [True] * 300

        result = detect_bouts(stream, _make_thresholds(self.LT1, self.LT2), observed=observed)

        assert len(result.work_bouts) == 5
        assert [bout.duration_seconds for bout in result.work_bouts] == [180] * 5

    def test_a_pause_is_a_rest_and_a_dropout_is_not(self):
        """Three 3 min reps: a minute of pause-fill after the first, a minute without a
        reading after the second. The pause separates reps 1 and 2; the dropout joins 2 and
        3 into one bout whose timer time includes it."""
        rep = [300] * 180
        stream = [150] * 300 + rep + [0] * 60 + rep + [0] * 60 + rep + [130] * 300
        paused = [False] * 480 + [True] * 60 + [False] * 720
        observed = [True] * 480 + [False] * 60 + [True] * 180 + [False] * 60 + [True] * 480

        result = detect_bouts(stream, _make_thresholds(self.LT1, self.LT2), paused=paused, observed=observed)

        assert [(b.start_sec, b.end_sec, b.duration_seconds) for b in result.work_bouts] == [
            (300, 480, 180),
            (540, 960, 420),
        ]
        assert result.work_bouts[1].band_time["above_threshold"] == 360

    def test_a_bout_begins_at_its_first_reading(self):
        """A strap still dry for the first 25 min, longer than the warm-up the detector
        strips: the effort's bout starts at its first reading, not on the unread minutes."""
        stream = [0] * 1500 + [230] * 1200 + [140] * 300
        observed = [False] * 1500 + [True] * 1500

        (bout,) = detect_bouts(stream, _make_thresholds(self.LT1, self.LT2), observed=observed).work_bouts

        assert (bout.start_sec, bout.end_sec, bout.duration_seconds) == (1500, 2700, 1200)

    def test_an_easy_session_s_one_bout_begins_at_its_first_reading(self):
        stream = [0] * 600 + [150] * 1800
        observed = [False] * 600 + [True] * 1800

        (bout,) = detect_bouts(stream, _make_thresholds(self.LT1, self.LT2), observed=observed).work_bouts

        assert (bout.start_sec, bout.end_sec, bout.duration_seconds) == (600, 2400, 1800)
        assert bout.dominant_band == "easy"

    def test_a_stream_without_a_reading_has_no_bout(self):
        """A pool swim's records carry no speed: read off the stream, nothing was measured."""
        result = detect_bouts([0] * 600, _make_thresholds(self.LT1, self.LT2), observed=[False] * 600)

        assert result.work_bouts == []

    def test_a_mask_must_match_the_stream(self):
        with pytest.raises(ValueError, match="observed"):
            detect_bouts([200] * 100, _make_thresholds(self.LT1, self.LT2), observed=[True] * 99)


class TestTwoReps:
    """Two bouts are two reps, not one effort the detector split, when the recovery between them is
    at least 10 % of the work or both sit at the upper anchor or above (WORKLOG D163). Before, every
    two-bout session was ``continuous``: a 2x18 min sweet-spot ride had no interval analysis.
    Synthetic streams: FTP 300 W, LT1 230 W."""

    lt1, ftp = 230, 300

    def _ride(self, rep_w: int, rep_s: int, rest_w: int, rest_s: int) -> list[int]:
        return [160] * 720 + [rep_w] * rep_s + [rest_w] * rest_s + [rep_w] * rep_s + [150] * 300

    def test_2x18_sweet_spot_with_a_5_min_spin_is_two_reps(self):
        stream = self._ride(rep_w=264, rep_s=1080, rest_w=165, rest_s=300)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "long_intervals"

    def test_2x20_at_threshold_with_a_2_min_spin_is_two_reps_by_its_band(self):
        stream = self._ride(rep_w=300, rep_s=1200, rest_w=150, rest_s=120)  # 5 % rest
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "long_intervals"

    def test_2x20_at_tempo_with_exactly_10_percent_spin_is_two_reps(self):
        stream = self._ride(rep_w=264, rep_s=1200, rest_w=150, rest_s=240)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "long_intervals"

    def test_2x20_sweet_spot_with_a_2_min_spin_stays_one_effort(self):
        """The documented gap (D163): 5 % rest at tempo band reads as one effort."""
        stream = self._ride(rep_w=264, rep_s=1200, rest_w=150, rest_s=120)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_a_tempo_effort_with_a_45_s_stop_stays_one_effort(self):
        stream = self._ride(rep_w=255, rep_s=1200, rest_w=0, rest_s=45)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_a_tempo_effort_with_a_3_min_stop_stays_one_effort(self):
        stream = self._ride(rep_w=255, rep_s=1200, rest_w=0, rest_s=180)  # 7.5 %
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "continuous"

    def test_a_lopsided_pair_stays_one_effort(self):
        stream = [160] * 600 + [264] * 2400 + [150] * 300 + [264] * 300 + [150] * 300
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "continuous"

    def test_an_endurance_ride_with_a_15_min_cafe_stop_stays_one_effort(self):
        """Endurance bouts split by a long stop: 15/105 = 14 % rest, still one effort (the rest
        clause asks for tempo or above; the science pre-review's probe)."""
        stream = [195] * 3600 + [0] * 900 + [195] * 2700
        result = detect_bouts(stream, _make_thresholds(180, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_an_easy_run_with_a_5_min_stop_stays_one_effort(self):
        lower, threshold = 2.9, 3.8  # m/s
        stream = [3.1] * 1200 + [0.0] * 300 + [3.1] * 1200
        thresholds = ResolvedThresholds(
            lower_boundary=lower,
            upper_boundary=threshold,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        result = detect_bouts(stream, thresholds)
        assert len(result.work_bouts) == 2
        assert {bout.dominant_band for bout in result.work_bouts} == {"endurance"}
        assert result.structure == "continuous"

    def test_a_tempo_ride_with_a_90_s_coasting_descent_stays_one_effort(self):
        stream = [160] * 600 + [255] * 1800 + [0] * 90 + [255] * 1710 + [150] * 300
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "continuous"

    def test_2x20_at_0_92_ftp_with_a_2_min_spin_is_two_reps(self):
        stream = self._ride(rep_w=276, rep_s=1200, rest_w=150, rest_s=120)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "long_intervals"

    def test_an_ftp_test_split_by_a_45_s_stop_stays_one_effort(self):
        """A stop is no recovery: a declared 20 min test with a stop stays one effort, so its
        adherence is not scored as two reps against one planned (the design review)."""
        stream = self._ride(rep_w=300, rep_s=600, rest_w=0, rest_s=45)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_a_marathon_pace_run_with_a_paused_10_min_stop_stays_one_effort(self):
        """12.5 % rest at tempo, but paused: a stop, not a recovery."""
        thresholds = ResolvedThresholds(
            lower_boundary=2.9,
            upper_boundary=3.8,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        stream = [3.4] * 2400 + [0.0] * 600 + [3.4] * 2400
        paused = [False] * 2400 + [True] * 600 + [False] * 2400
        result = detect_bouts(stream, thresholds, paused=paused, observed=[not p for p in paused])
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_two_reps_with_a_standing_rest_stay_one_effort(self):
        """The documented gap: a standing rest is no ridden or run recovery."""
        stream = self._ride(rep_w=264, rep_s=1080, rest_w=0, rest_s=300)
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp))
        assert result.structure == "continuous"

    def test_on_heart_rate_two_bouts_stay_one_effort(self):
        """On heart rate a low-reading artefact could make the recovery, so the rule reads only
        power and speed."""
        stream = [120] * 720 + [165] * 1080 + [130] * 300 + [165] * 1080 + [115] * 300
        result = detect_bouts(stream, _make_thresholds(150, 172, metric="heart_rate"))
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_a_threshold_run_with_an_unpaused_stop_in_gps_jitter_stays_one_effort(self):
        """A standing stop that is not paused still carries 0.1 to 0.5 m/s of GPS jitter: no
        recovery (the code review)."""
        thresholds = ResolvedThresholds(
            lower_boundary=2.9,
            upper_boundary=3.8,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        jitter = [0.1, 0.3, 0.5, 0.2] * 30  # 2 min
        stream = [2.5] * 600 + [3.8] * 1200 + jitter + [3.8] * 1200 + [2.5] * 300
        result = detect_bouts(stream, thresholds)
        assert len(result.work_bouts) == 2
        assert result.structure == "continuous"

    def test_2x18_on_pressed_laps_is_two_reps(self):
        """Pressed laps read the same rule as the stream (the code review)."""
        shape = [
            ("warmup", 720, 160),
            ("work", 1080, 264),
            ("recovery", 300, 165),
            ("work", 1080, 264),
            ("cooldown", 300, 150),
        ]
        stream, splits = [], []
        for order, (kind, seconds, watts) in enumerate(shape):
            splits.append(
                SplitResult(
                    split_order=order, duration_seconds=seconds, avg_hr=150, split_type=kind, lap_trigger="manual"
                )
            )
            stream += [watts] * seconds
        result = detect_bouts(stream, _make_thresholds(self.lt1, self.ftp), splits=splits, sport_type=SportType.BIKE)
        assert len(result.work_bouts) == 2
        assert result.structure == "long_intervals"


class TestAerobicMerge:
    """Three or more bouts on a power or speed stream, none of them at tempo or above, are one
    continuous effort (WORKLOG D239, ``bout_detector._one_aerobic_effort``): the seconds at tempo or
    above stay under 10 % of the work window's readings, and a run needs its grade channel to show
    no hill reps (under 25 % of the bouts' graded moving seconds, and under 25 % of the gaps', at +3 %
    or steeper, E-S163). Heart rate
    keeps today's structure. The science pre-review's tests, on synthetic streams: a run at a
    threshold speed of 4.0 m/s (lower boundary 3.12), a ride at FTP 300 W (lower boundary 180 W)."""

    _RUN = ResolvedThresholds(
        lower_boundary=3.12,
        upper_boundary=4.0,
        metric="speed",
        sport="run",
        upper_source="threshold_speed",
        lower_source="test_fraction_proxy",
        lower_basis="fixed_fraction_proxy",
    )

    @staticmethod
    def _straddling_run() -> list[float]:
        """70 min of easy running whose pace straddles the lower boundary: 200 s at 3.2 m/s
        (endurance), then a 40 s dip to 3.0 m/s (easy), every 4 min."""
        stream: list[float] = []
        while len(stream) < 4200:
            stream += [3.2] * 200 + [3.0] * 40
        return stream[:4200]

    @staticmethod
    def _hill_reps() -> tuple[list[float], list[float]]:
        """15 min warm-up at 3.2 m/s on the flat; 8 x 90 s up a +6 % hill at 3.0 m/s (0.75 of
        threshold speed: below the lower boundary on raw speed) with a 120 s jog down at 3.25 m/s
        (-6 %); a 10 min cool-down at 3.2 on the flat. The stream and its grade per second."""
        stream = [3.2] * 900
        grade = [0.0] * 900
        for _ in range(8):
            stream += [3.0] * 90 + [3.25] * 120
            grade += [6.0] * 90 + [-6.0] * 120
        stream += [3.2] * 600
        grade += [0.0] * 600
        return stream, grade

    def test_a_straddling_easy_run_reads_continuous_on_its_grade_channel(self):
        stream = self._straddling_run()
        before = detect_bouts(stream, self._RUN)
        assert len(before.work_bouts) >= 3
        assert before.structure != "continuous"  # without a grade channel: today's structure
        result = detect_bouts(stream, self._RUN, grade=[0.4] * len(stream))
        assert result.structure == "continuous"
        (bout,) = result.work_bouts
        assert (bout.start_sec, bout.end_sec) == (0, len(stream))
        assert bout.dominant_band == "endurance"

    def test_strides_with_their_jog_back_keep_the_structure(self):
        """The same run with 6 x 20 s strides at 1.15 of threshold speed, each with a 60 s easy jog
        before it: each stride is a bout at the top band, so the session is not one effort."""
        stream = self._straddling_run()
        for _ in range(6):
            stream += [3.0] * 60 + [4.6] * 20
        stream += [3.0] * 300
        result = detect_bouts(stream, self._RUN, grade=[0.0] * len(stream))
        assert result.structure != "continuous"
        assert sum(bout.dominant_band not in ("easy", "endurance") for bout in result.work_bouts) == 6

    def test_hill_reps_on_raw_speed_keep_their_structure(self):
        """Every bout reads endurance on raw speed (the reps run below the lower boundary), so only
        the grade channel sees the reps: they are the gaps between the bouts, all at +6 %."""
        stream, grade = self._hill_reps()
        result = detect_bouts(stream, self._RUN, grade=grade)
        assert len(result.work_bouts) >= 3
        assert {bout.dominant_band for bout in result.work_bouts} == {"endurance"}
        assert result.structure != "continuous"
        # The same stream on the flat would merge: the grade is the instrument that refuses it.
        assert detect_bouts(stream, self._RUN, grade=[0.0] * len(stream)).structure == "continuous"

    @staticmethod
    def _hills_in_a_longer_run(minutes: int, reps: int, rep_s: int) -> tuple[list[float], list[float]]:
        """15 min at 3.2 m/s on the flat; ``reps`` x ``rep_s`` up a +6 % hill at 3.0 m/s (below the
        lower boundary) with a 120 s jog down at 3.25 m/s (-6 %); 3.2 on the flat to ``minutes``."""
        stream = [3.2] * 900
        grade = [0.0] * 900
        for _ in range(reps):
            stream += [3.0] * rep_s + [3.25] * 120
            grade += [6.0] * rep_s + [-6.0] * 120
        rest = minutes * 60 - len(stream)
        return stream + [3.2] * rest, grade + [0.0] * rest

    @pytest.mark.parametrize(("minutes", "reps", "rep_s"), [(66, 6, 60), (72, 8, 60), (85, 6, 90), (40, 6, 30),
                                                            (40, 6, 45)])
    def test_hill_reps_in_a_longer_run_keep_their_structure(self, minutes, reps, rep_s):
        """The code review's cases: the climbing seconds are 7.5 to 11 % of the work window here, so
        one share over the whole window (at most 10 % merged) let the 66-min run and the 30 s reps
        merge, and its bar loosened as the run grew around its reps. Read on the gaps alone, where
        the slow uphill reps land, every graded second climbs."""
        stream, grade = self._hills_in_a_longer_run(minutes, reps, rep_s)
        result = detect_bouts(stream, self._RUN, grade=grade)
        assert len(result.work_bouts) >= 3
        assert {bout.dominant_band for bout in result.work_bouts} == {"endurance"}
        assert result.structure != "continuous"

    def test_hill_reps_run_above_the_lower_boundary_keep_their_structure(self):
        """45 min easy at 3.0 m/s on the flat (below the lower boundary), 6 x 60 s up a +6 % hill at
        3.3 m/s (above it: endurance) with a 120 s jog down at 2.8 m/s (-6 %), 15 min easy: the reps
        are the bouts and the jog-downs the gaps. 360 of the work window's 3,660 moving seconds climb
        (under 10 %), so the whole-window share let it merge; every bout second climbs."""
        stream, grade = [3.0] * 2700, [0.0] * 2700
        for _ in range(6):
            stream += [3.3] * 60 + [2.8] * 120
            grade += [6.0] * 60 + [-6.0] * 120
        stream += [3.0] * 900
        grade += [0.0] * 900
        result = detect_bouts(stream, self._RUN, grade=grade)
        assert [(bout.end_sec - bout.start_sec, bout.dominant_band) for bout in result.work_bouts] == [
            (60, "endurance")] * 6
        assert result.structure != "continuous"
        assert detect_bouts(stream, self._RUN, grade=[0.0] * len(stream)).structure == "continuous"

    @pytest.mark.parametrize("easy_minutes", [20, 30])
    def test_fast_hill_reps_inside_an_easy_run_above_the_line_keep_their_structure(self, easy_minutes):
        """Easy pace above the lower boundary (3.2 m/s on the flat) before and after 6 x 60 s up a
        +6 % hill at 3.4 m/s with a 90 s jog down at 3.0 m/s (-6 %, below it): the first and last
        bouts hold the long flat running, so the bouts' share of climbing falls under 25 %. Six bouts
        that each climb on most of their seconds are reps (``AEROBIC_MERGE_CLIMBING_BOUTS``)."""
        stream, grade = [3.2] * (easy_minutes * 60), [0.0] * (easy_minutes * 60)
        for _ in range(6):
            stream += [3.4] * 60 + [3.0] * 90
            grade += [6.0] * 60 + [-6.0] * 90
        stream += [3.2] * (easy_minutes * 60)
        grade += [0.0] * (easy_minutes * 60)
        result = detect_bouts(stream, self._RUN, grade=grade)
        assert len(result.work_bouts) >= 3
        assert {bout.dominant_band for bout in result.work_bouts} == {"endurance"}
        assert result.structure != "continuous"
        assert detect_bouts(stream, self._RUN, grade=[0.0] * len(stream)).structure == "continuous"

    def test_a_rolling_run_whose_every_slow_down_is_uphill_keeps_its_structure(self):
        """The straddling run on rolling ground, each 40 s dip below the lower boundary up a +4 %
        rise: the grade cannot tell it from short hill reps, so it keeps its structure, the safe
        direction (no decoupling figure, as before D239)."""
        stream = self._straddling_run()
        grade: list[float | None] = []
        while len(grade) < len(stream):
            grade += [0.0] * 200 + [4.0] * 40
        result = detect_bouts(stream, self._RUN, grade=grade[: len(stream)])
        assert len(result.work_bouts) >= 3
        assert result.structure != "continuous"

    def test_a_run_whose_grade_covers_under_half_its_moving_seconds_keeps_its_structure(self):
        stream = self._straddling_run()
        grade = [0.0 if i < 2000 else None for i in range(len(stream))]
        assert detect_bouts(stream, self._RUN, grade=grade).structure != "continuous"

    def test_a_straddling_run_on_heart_rate_keeps_todays_structure(self):
        """On heart rate the merge does not apply (the band lags the work and holds the drift)."""
        hr = ResolvedThresholds(
            lower_boundary=149,
            upper_boundary=175,
            metric="heart_rate",
            sport="run",
            upper_source="lthr_run",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        stream: list[float] = []
        while len(stream) < 4200:
            stream += [152] * 200 + [145] * 40
        result = detect_bouts(stream, hr, grade=[0.0] * len(stream))
        assert len(result.work_bouts) >= 3
        assert result.structure == "long_intervals"

    def test_a_straddling_endurance_ride_reads_continuous_without_a_grade(self):
        """A ride needs no grade: its power carries the terrain."""
        stream: list[float] = []
        while len(stream) < 5400:
            stream += [195] * 300 + [170] * 60
        result = detect_bouts(stream, _make_thresholds(180, 300))
        assert result.structure == "continuous"
        assert len(result.work_bouts) == 1

    def test_a_tempo_finish_inside_an_endurance_bout_keeps_the_structure(self):
        """A 12 min tempo finish run on from a 25 min endurance bout leaves that bout endurance by
        its seconds; the tempo seconds (12 % of the work window's readings) refuse the merge."""
        stream: list[float] = []
        for _ in range(10):
            stream += [195] * 300 + [170] * 60
        stream += [195] * 1500 + [250] * 720 + [140] * 300
        result = detect_bouts(stream, _make_thresholds(180, 300))
        assert len(result.work_bouts) >= 3
        assert result.work_bouts[-1].dominant_band == "endurance"
        assert result.structure != "continuous"
        # Five minutes of it (under 10 %) merge.
        short = stream[:3600] + [195] * 1500 + [250] * 300 + [140] * 300
        assert detect_bouts(short, _make_thresholds(180, 300)).structure == "continuous"

    def test_reps_at_tempo_keep_their_structure(self):
        stream = [150] * 600
        for _ in range(4):
            stream += [255] * 480 + [150] * 120
        result = detect_bouts(stream, _make_thresholds(180, 300))
        assert result.structure == "long_intervals"

    def test_d163s_two_bout_cases_are_unchanged(self):
        """The merge reads three bouts or more: 2 x 18 min sweet spot with a 5 min spin is still two
        reps, and an endurance ride with a café stop still one effort of two bouts."""
        sweet_spot = [160] * 720 + [264] * 1080 + [165] * 300 + [264] * 1080 + [150] * 300
        result = detect_bouts(sweet_spot, _make_thresholds(230, 300))
        assert (len(result.work_bouts), result.structure) == (2, "long_intervals")
        cafe = [195] * 3600 + [0] * 900 + [195] * 2700
        result = detect_bouts(cafe, _make_thresholds(180, 300))
        assert (len(result.work_bouts), result.structure) == (2, "continuous")

    def test_a_swim_on_its_stream_keeps_its_structure(self):
        swim = ResolvedThresholds(
            lower_boundary=1.0,
            upper_boundary=1.3,
            metric="speed",
            sport="swim",
            upper_source="css",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        stream: list[float] = []
        while len(stream) < 2400:
            stream += [1.05] * 200 + [0.9] * 40
        assert detect_bouts(stream, swim).structure != "continuous"

    @staticmethod
    def _bars(spans, stream, thresholds, *, sport: str, grade=None) -> bool:
        """The merge's bars read on endurance bouts over ``spans``, the work window the whole stream."""
        bouts = [SimpleNamespace(start_sec=a, end_sec=b, dominant_band="endurance") for a, b in spans]
        return _one_aerobic_effort(bouts, stream, 0, len(stream), band_cuts(thresholds), _Masks(),
                                   _Terrain(sport=sport, grade=grade))

    @pytest.mark.parametrize(("tempo_s", "merges"), [(99, True), (100, False)])
    def test_the_tempo_bar_sits_at_10_pct_of_the_readings(self, tempo_s, merges):
        """The science post-review's boundary: 9.9 % of 1,000 readings at tempo merge, 10.0 % refuse."""
        thresholds = _make_thresholds(180, 300)
        assert classify_band(250, band_cuts(thresholds)) == "tempo"
        assert AEROBIC_MERGE_MAX_TEMPO_SHARE == 0.10
        stream = [195.0] * (1000 - tempo_s) + [250.0] * tempo_s
        spans = [(0, 300), (350, 650), (700, 1000)]
        assert self._bars(spans, stream, thresholds, sport="bike") is merges

    @pytest.mark.parametrize(("climbing", "merges"), [(2, True), (3, False)])
    def test_three_climbing_bouts_are_reps_and_two_are_not(self, climbing, merges):
        """Long flat first and last bouts dilute the bouts' share (300 of 2,300 graded seconds climb,
        under 25 %), so only the count of bouts that each climb refuses the merge."""
        assert AEROBIC_MERGE_CLIMBING_BOUTS == 3
        spans = [(0, 1000), (1050, 1150), (1200, 1300), (1350, 1450), (1500, 2500)]
        grade = [0.0] * 2500
        for a, b in spans[1:1 + climbing]:
            grade[a:b] = [6.0] * (b - a)
        assert self._bars(spans, [3.2] * 2500, self._RUN, sport="run", grade=grade) is merges

    @pytest.mark.parametrize(("speed", "grade_pct", "merges"), [(3.40, 3.0, False), (3.48, 2.5, True)])
    def test_threshold_effort_reps_under_3_pct_read_endurance_a_recorded_gap(self, speed, grade_pct, merges):
        """Reps at threshold effort run at about 0.85 of threshold speed at +3 % and 0.87 at +2.5 %
        (Minetti's fit, E-S163), both endurance on raw speed: at +3 % the grade refuses the merge; at
        +2.5 % nothing counts them and the session merges (the gap ``AEROBIC_MERGE_CLIMB_GRADE_PCT``
        records)."""
        assert AEROBIC_MERGE_CLIMB_GRADE_PCT == 3.0
        cuts = band_cuts(self._RUN)
        assert classify_band(speed, cuts) == "endurance"
        stream, grade, spans = [3.0] * 600, [0.0] * 600, []
        for _ in range(5):
            spans.append((len(stream), len(stream) + 240))
            stream += [speed] * 240 + [3.0] * 120
            grade += [grade_pct] * 240 + [0.0] * 120
        assert self._bars(spans, stream, self._RUN, sport="run", grade=grade) is merges

    def test_a_grade_must_match_the_stream(self):
        with pytest.raises(ValueError, match="grade"):
            detect_bouts([3.2] * 100, self._RUN, grade=[0.0] * 99)
