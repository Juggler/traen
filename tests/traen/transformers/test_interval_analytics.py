"""Tests for interval_analytics dataclasses and stream helper functions."""

from __future__ import annotations

import pytest

from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import BoutDetectorResult, WorkBout, detect_bouts
from traen.transformers.fit_parser import FitRecord
from traen.transformers.interval_analytics import (
    BoutAnalysis,
    BoutQuality,
    RecoveryAnalysis,
    Streams,
    _assess_bout_quality,
    _compute_bout_metrics,
    _compute_grade,
    _compute_recovery_metrics,
    _compute_set_aggregates,
    _extract_streams,
    _group_into_sets,
    _rolling_min,
    _window_mean,
    compute_interval_analytics,
)
from traen.transformers.threshold_resolver import ResolvedThresholds


def _rec(hr=None, power=None, speed=None, cadence=None, altitude=None, is_pause=False) -> FitRecord:
    return FitRecord(
        timestamp=None,
        hr=hr,
        power=power,
        speed=speed,
        cadence=cadence,
        position=None,
        altitude=altitude,
        is_pause=is_pause,
    )


# ---------------------------------------------------------------------------
# _extract_streams
# ---------------------------------------------------------------------------


class TestExtractStreams:
    def test_extracts_all_fields_correctly(self):
        records = [
            _rec(hr=140, power=200, speed=3.5, cadence=80, altitude=100.0),
            _rec(hr=145, power=210, speed=3.6, cadence=82, altitude=101.0),
            _rec(hr=150, power=220, speed=3.7, cadence=84, altitude=102.0),
        ]
        streams = _extract_streams(records)
        assert streams.hr == [140, 145, 150]
        assert streams.power == [200, 210, 220]
        assert streams.speed == [3.5, 3.6, 3.7]
        assert streams.cadence == [80, 82, 84]
        assert streams.altitude == [100.0, 101.0, 102.0]

    def test_preserves_none_values(self):
        records = [
            _rec(hr=140, power=None, speed=3.5, cadence=None, altitude=100.0),
            _rec(hr=None, power=210, speed=None, cadence=82, altitude=None),
        ]
        streams = _extract_streams(records)
        assert streams.hr == [140, None]
        assert streams.power == [None, 210]
        assert streams.speed == [3.5, None]
        assert streams.cadence == [None, 82]
        assert streams.altitude == [100.0, None]

    def test_empty_records(self):
        streams = _extract_streams([])
        assert streams.hr == []
        assert streams.power == []
        assert streams.speed == []
        assert streams.cadence == []
        assert streams.altitude == []

    def test_returns_streams_dataclass(self):
        records = [_rec(hr=130)]
        result = _extract_streams(records)
        assert isinstance(result, Streams)

    def test_pause_samples_are_missing_not_zero(self):
        """The gap-fill writes a device pause as HR 0 / power 0 / speed 0 rest
        samples; those are placeholders, not readings, and the windows here must
        skip them the way they skip any missing sample."""
        records = [
            _rec(hr=150, power=200, speed=3.5, cadence=80, altitude=100.0),
            _rec(hr=0, power=0, speed=0.0, cadence=0, altitude=100.0, is_pause=True),
            _rec(hr=152, power=210, speed=3.6, cadence=82, altitude=101.0),
        ]
        streams = _extract_streams(records)
        assert streams.hr == [150, None, 152]
        assert streams.power == [200, None, 210]
        assert streams.speed == [3.5, None, 3.6]
        assert streams.cadence == [80, None, 82]
        assert streams.altitude == [100.0, 100.0, 101.0]


# ---------------------------------------------------------------------------
# _window_mean
# ---------------------------------------------------------------------------


class TestWindowMean:
    def test_simple_mean_all_valid(self):
        data = [10, 20, 30, 40, 50]
        result = _window_mean(data, 0, 5)
        assert result == pytest.approx(30.0)

    def test_skips_nones(self):
        data = [10, None, 30, None, 50]
        result = _window_mean(data, 0, 5)
        # 3 valid out of 5 = 60%, mean of [10, 30, 50] = 30.0
        assert result == pytest.approx(30.0)

    def test_returns_none_below_60_percent_validity(self):
        # 2 valid out of 5 = 40% < 60%
        data = [10, None, None, None, 50]
        result = _window_mean(data, 0, 5)
        assert result is None

    def test_exactly_60_percent_boundary_is_valid(self):
        # 3 valid out of 5 = exactly 60%, should return a value
        data = [10, 20, 30, None, None]
        result = _window_mean(data, 0, 5)
        assert result == pytest.approx(20.0)

    def test_empty_window_returns_none(self):
        data = [10, 20, 30]
        result = _window_mean(data, 2, 2)
        assert result is None

    def test_clamps_out_of_bounds_start(self):
        data = [10, 20, 30]
        # start=-5 should clamp to 0
        result = _window_mean(data, -5, 3)
        assert result == pytest.approx(20.0)

    def test_clamps_out_of_bounds_end(self):
        data = [10, 20, 30]
        # end=100 should clamp to len(data)
        result = _window_mean(data, 0, 100)
        assert result == pytest.approx(20.0)

    def test_partial_window(self):
        data = [10, 20, 30, 40, 50]
        result = _window_mean(data, 1, 4)
        assert result == pytest.approx(30.0)

    def test_all_nones_returns_none(self):
        data = [None, None, None]
        result = _window_mean(data, 0, 3)
        assert result is None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_streams(duration, hr=155, power=None, speed=4.0, cadence=90, altitude=100.0):
    from traen.transformers.interval_analytics import Streams

    return Streams(
        hr=[hr] * duration,
        power=[power] * duration,
        speed=[speed] * duration,
        cadence=[cadence] * duration,
        altitude=[altitude] * duration,
    )


# ---------------------------------------------------------------------------
# _compute_grade
# ---------------------------------------------------------------------------


class TestComputeGrade:
    def test_flat_terrain_zero_grade_not_variable(self):
        # All same altitude → grade ≈ 0, not variable
        altitude = [100.0] * 120
        speed = [4.0] * 120
        grade, variable = _compute_grade(altitude, speed, 0, 120)
        assert grade == pytest.approx(0.0, abs=0.1)
        assert variable is False

    def test_uphill_positive_grade_not_variable(self):
        # Linear climb: altitude goes from 100 to 140 over 120s, speed 4.0 m/s
        # distance = 480m, elevation gain = 40m → grade = 40/480 * 100 ≈ 8.3%
        altitude = [100.0 + i * (40.0 / 119) for i in range(120)]
        speed = [4.0] * 120
        grade, variable = _compute_grade(altitude, speed, 0, 120)
        assert grade is not None
        assert grade > 0
        assert variable is False

    def test_rolling_hills_near_zero_avg_grade_variable(self):
        # 4 cycles of 30s up + 30s down = 240s total
        # Each 30s: alternating up/down with speed 4.0 m/s
        # altitude: goes up 10m over 30s, then back down 10m over 30s
        duration = 240
        altitude = []
        for cycle in range(4):
            # 30s uphill: from base to base+10
            base = 100.0
            for i in range(30):
                altitude.append(base + (i / 29) * 10.0)
            # 30s downhill: from base+10 back to base
            for i in range(30):
                altitude.append(base + 10.0 - (i / 29) * 10.0)
        speed = [4.0] * duration
        grade, variable = _compute_grade(altitude, speed, 0, duration)
        # avg grade should be near 0 (net elevation change ≈ 0)
        assert grade is not None
        assert abs(grade) < 3.0
        assert variable is True

    def test_missing_altitude_returns_none(self):
        altitude = [None] * 60
        speed = [4.0] * 60
        grade, variable = _compute_grade(altitude, speed, 0, 60)
        assert grade is None
        assert variable is False


# ---------------------------------------------------------------------------
# _assess_bout_quality
# ---------------------------------------------------------------------------


class TestAssessBoutQuality:
    def test_cycling_with_power_high_confidence(self):
        streams = _make_streams(60, hr=155, power=200, speed=8.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=streams.hr,
            output_stream=streams.power,
            output_source="power",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=250,
            start=0,
            end=60,
        )
        assert quality.output_confidence == "high"

    def test_cycling_speed_fallback_low_confidence(self):
        streams = _make_streams(60, hr=155, power=None, speed=8.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=streams.hr,
            output_stream=streams.speed,
            output_source="speed",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=None,
            start=0,
            end=60,
        )
        assert quality.output_confidence == "low"

    def test_running_hilly_low_confidence(self):
        streams = _make_streams(60, hr=155, speed=4.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=streams.hr,
            output_stream=streams.speed,
            output_source="speed",
            sport_type=SportType.RUN,
            avg_grade_pct=5.0,  # hilly
            grade_variable=False,
            ftp=None,
            start=0,
            end=60,
        )
        assert quality.output_confidence == "low"

    def test_running_flat_high_confidence(self):
        streams = _make_streams(60, hr=155, speed=4.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=streams.hr,
            output_stream=streams.speed,
            output_source="speed",
            sport_type=SportType.RUN,
            avg_grade_pct=1.0,  # flat
            grade_variable=False,
            ftp=None,
            start=0,
            end=60,
        )
        assert quality.output_confidence == "high"

    def test_hr_dropout_detected(self):
        # 15 consecutive None HR values in the middle
        hr = [155] * 10 + [None] * 15 + [155] * 35
        streams = _make_streams(60, hr=155, power=200, speed=8.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=hr,
            output_stream=streams.power,
            output_source="power",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=250,
            start=0,
            end=60,
        )
        assert "hr_dropout" in quality.artifacts

    def test_power_spike_detected(self):
        # Power > 2*FTP for 5 consecutive seconds
        ftp = 250
        power = [200] * 20 + [600] * 5 + [200] * 35  # 600 > 2*250=500
        quality = _assess_bout_quality(
            hr_stream=[155] * 60,
            output_stream=power,
            output_source="power",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=ftp,
            start=0,
            end=60,
        )
        assert "power_spike" in quality.artifacts

    def test_coasting_detected(self):
        # 25% of bout has power == 0 (> 20% threshold)
        power = [0] * 15 + [200] * 45  # 15/60 = 25%
        quality = _assess_bout_quality(
            hr_stream=[155] * 60,
            output_stream=power,
            output_source="power",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=250,
            start=0,
            end=60,
        )
        assert "coasting" in quality.artifacts

    def test_speed_spike_running_detected(self):
        # speed > 12.5 m/s for 5 consecutive seconds
        speed = [4.0] * 20 + [13.0] * 5 + [4.0] * 35
        quality = _assess_bout_quality(
            hr_stream=[155] * 60,
            output_stream=speed,
            output_source="speed",
            sport_type=SportType.RUN,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=None,
            start=0,
            end=60,
        )
        assert "speed_spike" in quality.artifacts

    def test_gps_noise_detected(self):
        # Alternating 2.0/8.0 speed — high CV
        speed = [2.0 if i % 2 == 0 else 8.0 for i in range(60)]
        quality = _assess_bout_quality(
            hr_stream=[155] * 60,
            output_stream=speed,
            output_source="speed",
            sport_type=SportType.RUN,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=None,
            start=0,
            end=60,
        )
        assert "gps_noise" in quality.artifacts

    def test_no_hr_hr_valid_false(self):
        # All None HR → hr_valid False
        streams = _make_streams(60, hr=155, power=200, speed=8.0, altitude=100.0)
        quality = _assess_bout_quality(
            hr_stream=[None] * 60,
            output_stream=streams.power,
            output_source="power",
            sport_type=SportType.BIKE,
            avg_grade_pct=1.0,
            grade_variable=False,
            ftp=250,
            start=0,
            end=60,
        )
        assert quality.hr_valid is False


# ---------------------------------------------------------------------------
# _compute_bout_metrics
# ---------------------------------------------------------------------------


def _make_quality(
    output_source="speed",
    output_confidence="high",
    hr_valid=True,
    output_valid=True,
    artifacts=None,
) -> BoutQuality:
    return BoutQuality(
        hr_valid=hr_valid,
        output_valid=output_valid,
        output_source=output_source,
        output_confidence=output_confidence,
        avg_grade_pct=1.0,
        grade_variable=False,
        artifacts=artifacts or [],
    )


def _make_padded_streams(
    total=300,
    start=50,
    end=170,
    hr=155,
    power=None,
    speed=4.0,
    cadence=180,
    altitude=100.0,
):
    """Build streams of `total` length with constant values. Bout occupies [start:end]."""
    return Streams(
        hr=[hr] * total,
        power=[power] * total,
        speed=[speed] * total,
        cadence=[cadence] * total,
        altitude=[altitude] * total,
    )


class TestBoutMetrics:
    def test_basic_running_bout(self):
        """120s steady running, constant data — verify key output fields."""
        streams = _make_padded_streams(total=300, start=50, end=170, hr=155, speed=4.0, cadence=180)
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=170, order=1, sport_type=SportType.RUN, quality=quality)

        assert bout.avg_speed == pytest.approx(4.0, abs=0.01)
        assert bout.avg_hr == 155
        assert bout.pre_hr == 155
        assert bout.end_hr == 155
        assert bout.delta_hr == 0
        assert bout.cv_output == pytest.approx(0.0, abs=0.1)
        assert bout.split_index_pct == pytest.approx(0.0, abs=0.1)
        assert bout.efficiency_index == pytest.approx(4.0 / 155, abs=0.001)
        assert bout.step_length_proxy == pytest.approx(60 * 4.0 / 180, abs=0.001)
        assert bout.torque_proxy is None

    def test_cycling_bout_with_power(self):
        """120s steady cycling with power=250, hr=155, cadence=90."""
        streams = _make_padded_streams(total=300, start=50, end=170, hr=155, power=250, speed=8.0, cadence=90)
        quality = _make_quality(output_source="power", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=170, order=1, sport_type=SportType.BIKE, quality=quality)

        assert bout.avg_power == 250
        assert bout.efficiency_index == pytest.approx(250 / 155, abs=0.01)
        import math

        expected_torque = 250 / (2 * math.pi * 90 / 60)
        assert bout.torque_proxy == pytest.approx(expected_torque, abs=0.5)
        assert bout.step_length_proxy is None

    def test_short_bout_no_hr_metrics(self):
        """25s bout — pre_hr, end_hr, delta_hr all None. avg_speed still computed."""
        streams = _make_padded_streams(total=300, start=50, end=75, hr=155, speed=4.0, cadence=180)
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=75, order=1, sport_type=SportType.RUN, quality=quality)

        assert bout.pre_hr is None
        assert bout.end_hr is None
        assert bout.delta_hr is None
        assert bout.avg_speed == pytest.approx(4.0, abs=0.01)

    def test_a_short_bout_with_valid_hr_carries_its_own_mean_and_peak(self):
        """A 21 s stride (survey finding M2): its mean and peak heart rate are measured like any
        bout's; only the windows around it need 30 s."""
        streams = _make_padded_streams(total=300, start=50, end=71, hr=150, speed=4.5, cadence=185)
        streams.hr[60] = 161
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=71, order=1, sport_type=SportType.RUN, quality=quality)
        assert (bout.avg_hr, bout.max_hr) == (151, 161)
        assert bout.delta_hr is None

    def test_a_short_bout_without_valid_hr_has_none(self):
        streams = _make_padded_streams(total=300, start=50, end=71, hr=150)
        quality = _make_quality(hr_valid=False)
        bout = _compute_bout_metrics(streams, start=50, end=71, order=1, sport_type=SportType.RUN, quality=quality)
        assert (bout.avg_hr, bout.max_hr) == (None, None)

    def test_cv_output_with_variation(self):
        """Speed alternates 3.5/4.5 every second → cv_output > 0."""
        total = 300
        speed = [3.5 if i % 2 == 0 else 4.5 for i in range(total)]
        streams = Streams(
            hr=[155] * total,
            power=[None] * total,
            speed=speed,
            cadence=[180] * total,
            altitude=[100.0] * total,
        )
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=170, order=1, sport_type=SportType.RUN, quality=quality)
        assert bout.cv_output is not None
        assert bout.cv_output > 0

    def test_split_index_with_fade(self):
        """First 60s at speed=4.5, second 60s at 3.5 → split_index_pct < -10."""
        total = 300
        start, end = 50, 170
        speed = [4.5 if i < start + 60 else 3.5 for i in range(total)]
        streams = Streams(
            hr=[155] * total,
            power=[None] * total,
            speed=speed,
            cadence=[180] * total,
            altitude=[100.0] * total,
        )
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=start, end=end, order=1, sport_type=SportType.RUN, quality=quality)
        assert bout.split_index_pct is not None
        assert bout.split_index_pct < -10

    def test_efficiency_index_requires_120s(self):
        """90s bout → efficiency_index is None."""
        streams = _make_padded_streams(total=300, start=50, end=140, hr=155, speed=4.0, cadence=180)
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=140, order=1, sport_type=SportType.RUN, quality=quality)
        assert bout.efficiency_index is None

    def test_cardiac_cost_drift_requires_240s(self):
        """200s bout → cardiac_cost_drift_pct is None."""
        streams = _make_padded_streams(total=400, start=50, end=250, hr=155, speed=4.0, cadence=180)
        quality = _make_quality(output_source="speed", output_confidence="high")
        bout = _compute_bout_metrics(streams, start=50, end=250, order=1, sport_type=SportType.RUN, quality=quality)
        assert bout.cardiac_cost_drift_pct is None

    def test_no_output_stream(self):
        """No speed or power → output fields all None."""
        streams = Streams(
            hr=[155] * 300,
            power=[None] * 300,
            speed=[None] * 300,
            cadence=[180] * 300,
            altitude=[100.0] * 300,
        )
        quality = _make_quality(output_source="none", output_confidence="none", output_valid=False)
        bout = _compute_bout_metrics(streams, start=50, end=170, order=1, sport_type=SportType.RUN, quality=quality)
        assert bout.cv_output is None
        assert bout.split_index_pct is None
        assert bout.efficiency_index is None
        assert bout.avg_speed is None


# ---------------------------------------------------------------------------
# _rolling_min and _compute_recovery_metrics
# ---------------------------------------------------------------------------


class TestRollingMin:
    def test_all_valid_constant(self):
        data = [100] * 10
        result = _rolling_min(data, window=5)
        assert result == 100

    def test_declining(self):
        # min window mean should be at the end
        data = [10, 9, 8, 7, 6, 5]
        result = _rolling_min(data, window=3)
        # window means: [9, 8, 7, 6] → min is 6
        assert result == 6

    def test_with_nones_sufficient_valid(self):
        # 3 out of 5 = 60% → valid
        data = [100, None, 100, None, 100]
        result = _rolling_min(data, window=5)
        assert result == 100

    def test_with_nones_insufficient_valid(self):
        # 2 out of 5 = 40% → invalid window
        data = [100, None, None, None, 100]
        result = _rolling_min(data, window=5)
        assert result is None

    def test_empty_data_returns_none(self):
        assert _rolling_min([], window=5) is None

    def test_data_shorter_than_window(self):
        data = [100, 90]
        result = _rolling_min(data, window=5)
        assert result is None


class TestRecoveryMetrics:
    def _make_recovery_streams(self, total: int, hr_func, speed: float = 4.0, power: int | None = None):
        """Build streams where HR varies by position."""
        return Streams(
            hr=[hr_func(i) for i in range(total)],
            power=[power] * total,
            speed=[speed] * total,
            cadence=[90] * total,
            altitude=[100.0] * total,
        )

    def test_basic_recovery(self):
        """90s recovery (start=100, end=190) with linearly declining HR."""
        total = 300

        # Work phase: HR ~175, then linearly declining during recovery
        def hr_func(i):
            if i < 100:
                return 175
            elif i < 190:
                # Linear decline from 175 to ~130
                return int(175 - (i - 100) * (45 / 90))
            else:
                return 130

        streams = self._make_recovery_streams(total, hr_func, speed=4.0)
        rec = _compute_recovery_metrics(
            streams=streams,
            start=100,
            end=190,
            order=1,
            preceding_work_duration=60,
            resting_hr=50,
        )

        assert rec.hr_peak is not None
        assert rec.hrr30 is not None
        assert rec.hrr60 is not None
        assert rec.hr_nadir is not None
        assert rec.avg_speed == pytest.approx(4.0, abs=0.01)
        assert rec.work_sec == 60
        assert rec.recovery_sec == 90

    def test_short_recovery_no_hrr60(self):
        """40s recovery → hrr30 exists, hrr60 is None."""
        streams = Streams(
            hr=[175] * 100 + [160] * 40 + [158] * 60,
            power=[None] * 200,
            speed=[4.0] * 200,
            cadence=[90] * 200,
            altitude=[100.0] * 200,
        )
        rec = _compute_recovery_metrics(
            streams=streams,
            start=100,
            end=140,
            order=1,
            preceding_work_duration=60,
            resting_hr=50,
        )
        assert rec.hrr30 is not None
        assert rec.hrr60 is None

    def test_very_short_recovery_no_hrr30(self):
        """20s recovery → both hrr30 and hrr60 None."""
        streams = Streams(
            hr=[175] * 100 + [165] * 20 + [160] * 80,
            power=[None] * 200,
            speed=[4.0] * 200,
            cadence=[90] * 200,
            altitude=[100.0] * 200,
        )
        rec = _compute_recovery_metrics(
            streams=streams,
            start=100,
            end=120,
            order=1,
            preceding_work_duration=60,
            resting_hr=50,
        )
        assert rec.hrr30 is None
        assert rec.hrr60 is None

    def test_recovered_fraction_no_resting_hr(self):
        """resting_hr=None → recovered_fraction is None."""
        streams = Streams(
            hr=[160] * 300,
            power=[None] * 300,
            speed=[4.0] * 300,
            cadence=[90] * 300,
            altitude=[100.0] * 300,
        )
        rec = _compute_recovery_metrics(
            streams=streams,
            start=100,
            end=190,
            order=1,
            preceding_work_duration=60,
            resting_hr=None,
        )
        assert rec.recovered_fraction is None

    def test_recovered_fraction_with_resting_hr(self):
        """Constant HR=160, resting_hr=50 → recovered_fraction ≈ 0."""
        streams = Streams(
            hr=[160] * 300,
            power=[None] * 300,
            speed=[4.0] * 300,
            cadence=[90] * 300,
            altitude=[100.0] * 300,
        )
        rec = _compute_recovery_metrics(
            streams=streams,
            start=100,
            end=190,
            order=1,
            preceding_work_duration=60,
            resting_hr=50,
        )
        # hr_peak ≈ 160, pre_hr_next ≈ 160, resting_hr=50
        # recovered_fraction = (160 - 160) / (160 - 50) = 0
        assert rec.recovered_fraction is not None
        assert rec.recovered_fraction == pytest.approx(0.0, abs=0.01)


# ---------------------------------------------------------------------------
# _group_into_sets
# ---------------------------------------------------------------------------


def _wb(start: int, end: int, domain: str = "near_threshold") -> WorkBout:
    return WorkBout(
        start_sec=start,
        end_sec=end,
        duration_seconds=end - start,
        avg_intensity=0.0,
        peak_intensity=0.0,
        dominant_band=domain,
    )


class TestSetGrouping:
    def test_single_set(self):
        """5 similar bouts (3min work, 2min rest) → 1 set with 5 bouts."""
        # Bouts at 0-180, 300-480, 600-780, 900-1080, 1200-1380
        # Recovery gaps: 120s each (2min)
        bouts = [
            _wb(0, 180),
            _wb(300, 480),
            _wb(600, 780),
            _wb(900, 1080),
            _wb(1200, 1380),
        ]
        result = _group_into_sets(bouts)
        assert len(result) == 1
        assert len(result[0]) == 5

    def test_split_on_long_recovery(self):
        """4x3min + 10min gap + 4x3min → 2 sets of 4."""
        # First block: bouts at 0-180, 300-480, 600-780, 900-1080 (2min rest)
        # Long gap: 10min (600s) rest after last bout
        # Second block: starting at 1080+600=1680
        bouts = [
            _wb(0, 180),
            _wb(300, 480),
            _wb(600, 780),
            _wb(900, 1080),
            # 600s gap (10min) — far above 3 * 120s median
            _wb(1680, 1860),
            _wb(1980, 2160),
            _wb(2280, 2460),
            _wb(2580, 2760),
        ]
        result = _group_into_sets(bouts)
        assert len(result) == 2
        assert len(result[0]) == 4
        assert len(result[1]) == 4

    def test_split_on_domain_shift(self):
        """4 threshold bouts then 4 severe bouts → 2 sets."""
        bouts = [
            _wb(0, 180, "near_threshold"),
            _wb(300, 480, "near_threshold"),
            _wb(600, 780, "near_threshold"),
            _wb(900, 1080, "near_threshold"),
            _wb(1200, 1380, "above_threshold"),
            _wb(1500, 1680, "above_threshold"),
            _wb(1800, 1980, "above_threshold"),
            _wb(2100, 2280, "above_threshold"),
        ]
        result = _group_into_sets(bouts)
        assert len(result) == 2
        assert len(result[0]) == 4
        assert len(result[1]) == 4

    def test_split_on_duration_change(self):
        """4x4min then 8x30s → 2 sets (30s is >50% different from 240s median)."""
        # 4x4min: 0-240, 360-600, 720-960, 1080-1320 (120s rest)
        # 8x30s: 1440-1470, 1530-1560, ... (60s rest)
        bouts = [
            _wb(0, 240),
            _wb(360, 600),
            _wb(720, 960),
            _wb(1080, 1320),
            _wb(1440, 1470),
            _wb(1530, 1560),
            _wb(1620, 1650),
            _wb(1710, 1740),
            _wb(1800, 1830),
            _wb(1890, 1920),
            _wb(1980, 2010),
            _wb(2070, 2100),
        ]
        result = _group_into_sets(bouts)
        assert len(result) == 2
        assert len(result[0]) == 4
        assert len(result[1]) == 8

    def test_single_bout_kept_in_adjacent(self):
        """3 bouts where a potential split would create a 1-bout set — no singletons."""
        # 2 threshold + 1 severe: if domain split fires, it would create a 1-bout set
        # Merge that singleton into the neighbor instead
        bouts = [
            _wb(0, 180, "near_threshold"),
            _wb(300, 480, "near_threshold"),
            _wb(600, 780, "above_threshold"),
        ]
        result = _group_into_sets(bouts)
        # No 1-bout sets in result
        for s in result:
            assert len(s) >= 2

    def test_two_bouts_one_set(self):
        """Minimum case: 2 bouts → always 1 set."""
        bouts = [_wb(0, 180), _wb(300, 480)]
        result = _group_into_sets(bouts)
        assert len(result) == 1
        assert len(result[0]) == 2


# ---------------------------------------------------------------------------
# _linear_slope and _compute_set_aggregates
# ---------------------------------------------------------------------------


def _make_bout_analysis(
    order, avg_output=250.0, pre_hr=140, efficiency_index=1.6, domain="near_threshold", output_source="power"
):
    return BoutAnalysis(
        order=order,
        start_sec=0,
        end_sec=120,
        duration_sec=120,
        distance_m=None,
        quality=BoutQuality(
            hr_valid=True,
            output_valid=True,
            output_source=output_source,
            output_confidence="high",
            avg_grade_pct=0.0,
            grade_variable=False,
        ),
        avg_speed=avg_output if output_source == "speed" else None,
        avg_power=int(avg_output) if output_source == "power" and avg_output else None,
        pre_hr=pre_hr,
        efficiency_index=efficiency_index,
    )


def _make_recovery_analysis(order, hrr30=30):
    return RecoveryAnalysis(
        order=order,
        start_sec=0,
        end_sec=60,
        duration_sec=60,
        hrr30=hrr30,
        work_sec=120,
        recovery_sec=60,
    )


class TestSetAggregates:
    def test_basic_aggregates_4_bouts(self):
        """4 identical bouts → cv ≈ 0, fade ≈ 0, pre_hr_creep_total = 0."""
        bouts = [_make_bout_analysis(i, avg_output=250.0, pre_hr=140) for i in range(1, 5)]
        recoveries = [_make_recovery_analysis(i) for i in range(1, 4)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.rep_count == 4
        assert result.dominant_band == "near_threshold"
        assert result.repeatability_cv is not None
        assert result.repeatability_cv == pytest.approx(0.0, abs=0.1)
        assert result.fade_pct is not None
        assert result.fade_pct == pytest.approx(0.0, abs=0.1)
        assert result.pre_hr_creep_total == 0
        assert result.time_above_90_hrmax_sec is None  # filled by caller

    def test_fade_detected(self):
        """4 bouts with declining output (260 → 230) → fade_pct ≈ -11.5."""
        outputs = [260.0, 250.0, 240.0, 230.0]
        bouts = [_make_bout_analysis(i + 1, avg_output=outputs[i]) for i in range(4)]
        recoveries = [_make_recovery_analysis(i) for i in range(1, 4)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.fade_pct is not None
        # (230 - 260) / 260 * 100 = -11.538...
        assert result.fade_pct == pytest.approx(-11.5, abs=0.2)

    def test_pre_hr_creep(self):
        """4 bouts with rising pre_hr (140 → 155) → creep_total=15, slope > 0."""
        pre_hrs = [140, 145, 150, 155]
        bouts = [_make_bout_analysis(i + 1, pre_hr=pre_hrs[i]) for i in range(4)]
        recoveries = [_make_recovery_analysis(i) for i in range(1, 4)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.pre_hr_creep_total == 15
        assert result.pre_hr_creep_slope is not None
        assert result.pre_hr_creep_slope > 0

    def test_efficiency_decline(self):
        """4 bouts with declining EI (1.8 → 1.5) → efficiency_decline_pct < -10."""
        eis = [1.8, 1.7, 1.6, 1.5]
        bouts = [_make_bout_analysis(i + 1, efficiency_index=eis[i]) for i in range(4)]
        recoveries = [_make_recovery_analysis(i) for i in range(1, 4)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.efficiency_decline_pct is not None
        assert result.efficiency_decline_pct < -10

    def test_hrr_slope_worsening(self):
        """3 recoveries with declining hrr30 (35, 30, 25) → hrr_slope < 0."""
        bouts = [_make_bout_analysis(i) for i in range(1, 5)]
        hrr30s = [35, 30, 25]
        recoveries = [_make_recovery_analysis(i + 1, hrr30=hrr30s[i]) for i in range(3)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.hrr_slope is not None
        assert result.hrr_slope < 0

    def test_two_bouts_limited_aggregates(self):
        """2 bouts → fade works, repeatability_cv is None, pre_hr_creep_slope is None."""
        bouts = [_make_bout_analysis(1, avg_output=260.0), _make_bout_analysis(2, avg_output=250.0)]
        recoveries = [_make_recovery_analysis(1)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.rep_count == 2
        assert result.fade_pct is not None  # needs only 2
        assert result.repeatability_cv is None  # needs 3
        assert result.pre_hr_creep_slope is None  # needs 3

    def test_no_hrmax(self):
        """hrmax=None → time_above_90_hrmax_sec is None."""
        bouts = [_make_bout_analysis(i) for i in range(1, 5)]
        recoveries = [_make_recovery_analysis(i) for i in range(1, 4)]
        result = _compute_set_aggregates(bouts, recoveries, "near_threshold")

        assert result.time_above_90_hrmax_sec is None


# ---------------------------------------------------------------------------
# compute_interval_analytics (top-level orchestrator)
# ---------------------------------------------------------------------------


def _make_interval_records(
    warmup_s: int = 300,
    reps: int = 5,
    work_s: int = 180,
    recovery_s: int = 120,
    cooldown_s: int = 300,
    work_hr: int = 170,
    recovery_hr: int = 130,
    work_power: int | None = None,
    work_speed: float = 4.5,
    recovery_speed: float = 2.5,
    cadence: int = 180,
) -> list[FitRecord]:
    """Build synthetic FitRecords for an interval session."""
    records = []
    # Warmup
    for _ in range(warmup_s):
        records.append(_rec(hr=120, speed=3.0, cadence=170, altitude=100.0, power=work_power))
    # Reps
    for rep in range(reps):
        for _ in range(work_s):
            records.append(
                _rec(
                    hr=work_hr,
                    speed=work_speed,
                    cadence=cadence,
                    altitude=100.0,
                    power=work_power,
                )
            )
        if rep < reps - 1:  # no recovery after last rep
            for _ in range(recovery_s):
                records.append(
                    _rec(
                        hr=recovery_hr,
                        speed=recovery_speed,
                        cadence=160,
                        altitude=100.0,
                        power=work_power // 3 if work_power else None,
                    )
                )
    # Cooldown
    for _ in range(cooldown_s):
        records.append(_rec(hr=110, speed=2.5, cadence=160, altitude=100.0, power=work_power))
    return records


class TestComputeIntervalAnalytics:
    def test_running_5x3min(self):
        """Standard running interval session → full analysis."""
        records = _make_interval_records(reps=5, work_s=180, recovery_s=120)
        thresholds = ResolvedThresholds(
            lower_boundary=3.2,
            upper_boundary=4.2,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        # Build bout result from the detector
        speed_stream = [r.speed for r in records if r.speed is not None]
        bout_result = detect_bouts(speed_stream, thresholds)
        athlete_metrics = {"resting_hr": 50, "max_hr": None, "ftp": None}

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics=athlete_metrics,
            sport_type=SportType.RUN,
        )
        assert result is not None
        assert len(result.sets) >= 1
        s = result.sets[0]
        assert s.aggregates.rep_count >= 3  # bout detector may merge/split
        assert len(s.bouts) >= 3
        assert len(s.recoveries) >= 2
        # Check bout fields are populated
        b = s.bouts[0]
        assert b.avg_speed is not None
        assert b.avg_hr is not None
        assert b.pre_hr is not None
        assert b.quality.output_source == "speed"
        assert b.quality.output_confidence == "high"
        # Check recovery fields
        r = s.recoveries[0]
        assert r.duration_sec > 0
        assert r.hr_peak is not None

    def test_cycling_with_power(self):
        """Cycling interval session with power data."""
        records = _make_interval_records(
            reps=4,
            work_s=300,
            recovery_s=180,
            work_power=280,
            work_speed=9.0,
            work_hr=165,
            recovery_speed=6.0,
            recovery_hr=125,
            cadence=90,
        )
        thresholds = ResolvedThresholds(
            lower_boundary=210,
            upper_boundary=280,
            metric="power",
            sport="bike",
            upper_source="ftp",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        power_stream = [r.power for r in records if r.power is not None]
        bout_result = detect_bouts(power_stream, thresholds)
        athlete_metrics = {"resting_hr": 48, "max_hr": 190, "ftp": 280}

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics=athlete_metrics,
            sport_type=SportType.BIKE,
        )
        assert result is not None
        b = result.sets[0].bouts[0]
        assert b.quality.output_source == "power"
        assert b.quality.output_confidence == "high"
        assert b.avg_power is not None
        assert b.torque_proxy is not None

    def test_swim_returns_none(self):
        """Swimming → returns None (v1 excluded)."""
        records = _make_interval_records(reps=3, work_s=60)
        bout_result = BoutDetectorResult(
            work_bouts=[_wb(300, 360), _wb(420, 480), _wb(540, 600)],
            structure="short_intervals",
        )
        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={},
            sport_type=SportType.SWIM,
        )
        assert result is None

    def test_single_bout_returns_none(self):
        """Single work bout → returns None."""
        records = _make_interval_records(reps=1, work_s=600)
        bout_result = BoutDetectorResult(
            work_bouts=[_wb(300, 900)],
            structure="continuous",
        )
        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={},
            sport_type=SportType.RUN,
        )
        assert result is None

    def test_continuous_structure_returns_none(self):
        """Continuous session → returns None (no intervals to analyze)."""
        records = _make_interval_records(reps=3, work_s=180, recovery_s=120)
        bout_result = BoutDetectorResult(
            work_bouts=[_wb(300, 480), _wb(600, 780), _wb(900, 1080)],
            structure="continuous",
        )
        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={},
            sport_type=SportType.RUN,
        )
        assert result is None

    def test_stochastic_structure_returns_none(self):
        """Stochastic session → returns None."""
        records = _make_interval_records(reps=3, work_s=180, recovery_s=120)
        bout_result = BoutDetectorResult(
            work_bouts=[_wb(300, 480), _wb(600, 780), _wb(900, 1080)],
            structure="stochastic",
        )
        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={},
            sport_type=SportType.RUN,
        )
        assert result is None

    def test_micro_bouts_filtered(self):
        """Bouts < 30s are excluded; if fewer than 2 remain, returns None."""
        records = _make_interval_records(reps=3, work_s=60)
        # Two micro-bouts (10s, 15s) and one real bout (60s) → only 1 qualifying → None
        bout_result = BoutDetectorResult(
            work_bouts=[_wb(300, 310), _wb(320, 335), _wb(400, 460)],
            structure="short_intervals",
        )
        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={},
            sport_type=SportType.RUN,
        )
        assert result is None

    def test_micro_bouts_excluded_from_sets(self):
        """With mix of micro and real bouts, only real bouts appear in sets."""
        records = _make_interval_records(reps=5, work_s=180, recovery_s=120)
        thresholds = ResolvedThresholds(
            lower_boundary=3.2,
            upper_boundary=4.2,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        speed_stream = [r.speed for r in records if r.speed is not None]
        bout_result = detect_bouts(speed_stream, thresholds)
        # Inject a micro-bout into the bout list
        from traen.transformers.bout_detector import WorkBout

        micro = WorkBout(
            start_sec=295,
            end_sec=305,
            duration_seconds=10,
            avg_intensity=0.0,
            peak_intensity=0.0,
            dominant_band="above_threshold",
        )
        bout_result.work_bouts.insert(0, micro)

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={"resting_hr": 50},
            sport_type=SportType.RUN,
        )
        assert result is not None
        # The micro-bout should not appear in any set
        all_durations = [b.duration_sec for s in result.sets for b in s.bouts]
        assert all(d >= 30 for d in all_durations)

    def test_to_dict_roundtrip(self):
        """Verify to_dict produces JSON-serializable output."""
        import json

        records = _make_interval_records(reps=3, work_s=120, recovery_s=90)
        thresholds = ResolvedThresholds(
            lower_boundary=3.2,
            upper_boundary=4.2,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        speed_stream = [r.speed for r in records if r.speed is not None]
        bout_result = detect_bouts(speed_stream, thresholds)
        athlete_metrics = {"resting_hr": 50}

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics=athlete_metrics,
            sport_type=SportType.RUN,
        )
        assert result is not None
        d = result.to_dict()
        # Must be JSON-serializable
        json_str = json.dumps(d)
        assert len(json_str) > 0
        # Check structure
        assert "sets" in d
        assert "bouts" in d["sets"][0]
        assert "recoveries" in d["sets"][0]
        assert "aggregates" in d["sets"][0]

    def _run_3x2min(self):
        records = _make_interval_records(
            reps=3,
            work_s=120,
            recovery_s=90,
            work_hr=175,
            recovery_hr=130,
        )
        thresholds = ResolvedThresholds(
            lower_boundary=3.2,
            upper_boundary=4.2,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        speed_stream = [r.speed for r in records if r.speed is not None]
        return records, thresholds, detect_bouts(speed_stream, thresholds)

    def test_time_above_90_hrmax(self):
        """With the sport's HRmax, time_above_90_hrmax_sec is computed from streams."""
        records, thresholds, bout_result = self._run_3x2min()
        # HRmax 190 → 90% = 171. Work HR is 175 > 171, so every work second counts.
        athlete_metrics = {"resting_hr": 50, "max_hr_run": 190}

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics=athlete_metrics,
            sport_type=SportType.RUN,
        )
        assert result is not None
        s = result.sets[0]
        assert s.aggregates.time_above_90_hrmax_sec == sum(b.duration_sec for b in s.bouts) > 0

    def test_time_above_90_hrmax_reads_the_sport_keyed_anchor_only(self):
        """The load dict carries one HR max per sport (`max_hr_run` / `max_hr_bike`,
        from HR_MAX_RUNNING / HR_MAX_CYCLING). A run must read the run value and
        nothing else: the bike value is another sport's ceiling, and the unkeyed
        `max_hr` the aggregate used to read was produced by nothing — which is why
        the field was null on every row."""
        records, thresholds, bout_result = self._run_3x2min()

        def time_above(metrics: dict) -> int | None:
            result = compute_interval_analytics(
                records=records,
                bout_result=bout_result,
                athlete_metrics=metrics,
                sport_type=SportType.RUN,
            )
            assert result is not None
            return result.sets[0].aggregates.time_above_90_hrmax_sec

        assert time_above({"resting_hr": 50}) is None
        assert time_above({"resting_hr": 50, "max_hr": 190}) is None
        assert time_above({"resting_hr": 50, "max_hr_bike": 190}) is None
        assert time_above({"resting_hr": 50, "max_hr_run": 190, "max_hr_bike": 150}) == 360
        # A ceiling the work never reaches counts nothing and stays None, not 0.
        assert time_above({"resting_hr": 50, "max_hr_run": 210}) is None

    def test_auto_pause_inside_a_recovery_is_missing_not_zero(self):
        """An auto-pause during a recovery is gap-filled as HR 0 / speed 0 rest
        samples so the stream stays positionally honest. Read as readings they
        made HRR30 = peak − 0 and dragged the nadir to zero (audit 2.15)."""
        records, thresholds, bout_result = self._run_3x2min()
        # The first recovery spans 420..510; the watch auto-paused for 15 s of it,
        # squarely over the 25-35 s window HRR30 reads.
        for i in range(445, 460):
            records[i] = _rec(hr=0, speed=0.0, cadence=0, altitude=100.0, is_pause=True)

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={"resting_hr": 50},
            sport_type=SportType.RUN,
        )
        assert result is not None
        rec = result.sets[0].recoveries[0]
        assert rec.hr_peak == 175
        assert rec.hrr30 is None, "the whole HRR30 window is paused: unknown, not 175"
        assert rec.hrr60 == 45
        assert rec.hr_nadir == 130
        assert rec.avg_speed == pytest.approx(2.5)


class TestPausedRideStreamAlignment:
    """Regression: on a ride with paused time the per-second stream is wall-clock
    (gap-filled with rest records) while lap durations are timer time. The manual-
    splits bout detector must align bouts to the stream via SplitResult.stream_offset_s,
    otherwise every bout window slides earlier by the paused duration and work/recovery
    power gets inverted (summary stays correct because it uses lap.avg_power directly).
    """

    def _bike_thresholds(self):
        return ResolvedThresholds(
            lower_boundary=210,
            upper_boundary=280,
            metric="power",
            sport="bike",
            upper_source="ftp",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )

    def _paused_ride(self):
        # Wall-clock stream: a 900s warm-up that INCLUDES a 300s pause (timer warm-up
        # is only 600s), then 4 x (480s @299W work, 120s @150W recovery), 600s cooldown.
        segments = [(160, 900)] + [(299, 480), (150, 120)] * 4 + [(150, 600)]
        records = []
        for power, secs in segments:
            records += [_rec(hr=150, power=power, cadence=90) for _ in range(secs)]
        stream = [r.power for r in records]

        # Manual splits carry TIMER durations (warm-up 600, not 900) but stream_offset_s
        # gives the true wall-clock start index (what the transformer derives from the
        # lap start timestamp).
        offsets = [0, 900, 1380, 1500, 1980, 2100, 2580, 2700, 3180, 3300]
        durations = [600, 480, 120, 480, 120, 480, 120, 480, 120, 600]
        types = [
            "warmup",
            "work",
            "recovery",
            "work",
            "recovery",
            "work",
            "recovery",
            "work",
            "recovery",
            "cooldown",
        ]
        powers = [160, 299, 150, 299, 150, 299, 150, 299, 150, 150]
        splits = [
            SplitResult(
                split_order=i,
                duration_seconds=dur,
                avg_power=pw,
                lap_trigger="manual",
                split_type=ty,
                stream_offset_s=off,
            )
            for i, (off, dur, ty, pw) in enumerate(zip(offsets, durations, types, powers))
        ]
        return records, stream, splits

    def test_work_recovery_not_inverted_on_paused_ride(self):
        records, stream, splits = self._paused_ride()
        th = self._bike_thresholds()
        bout_result = detect_bouts(stream, th, splits=splits)
        analysis = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={"ftp": 280, "resting_hr": 50, "max_hr": 190},
            sport_type=SportType.BIKE,
        )
        assert analysis is not None, "expected interval_analysis for a 4x8 interval ride"
        work_powers = [b.avg_power for s in analysis.sets for b in s.bouts]
        recovery_powers = [r.avg_power for s in analysis.sets for r in s.recoveries]
        # Work bouts must read the 299W segments, recoveries the 150W segments;
        # without alignment the windows slide and work reads ~212-262 while
        # recovery reads ~299 (the audited inversion).
        assert work_powers and all(p >= 290 for p in work_powers), (
            f"work bouts should read the 299W work segments, got {work_powers}"
        )
        assert recovery_powers and all(p <= 200 for p in recovery_powers), (
            f"recoveries should read the 150W recovery segments, got {recovery_powers}"
        )
        assert min(work_powers) > max(recovery_powers), (
            f"work power must exceed recovery power; got work={work_powers} rec={recovery_powers}"
        )


class TestTwoRepRide:
    """A 2x18 min sweet-spot ride with a 5 min spin gets its interval analysis: two reps, one
    recovery (WORKLOG D163). Before, its two bouts made it ``continuous`` and it had none."""

    def test_2x18_sweet_spot_has_two_reps(self):
        records = _make_interval_records(
            warmup_s=720,
            reps=2,
            work_s=1080,
            recovery_s=300,
            cooldown_s=300,
            work_power=264,
            work_speed=10.0,
            work_hr=163,
            recovery_speed=8.0,
            recovery_hr=142,
            cadence=85,
        )
        # The helper's warm-up and cool-down ride at the work power; make them easy.
        for record in records[:720] + records[-300:]:
            record.power = 160
        thresholds = ResolvedThresholds(
            lower_boundary=230,
            upper_boundary=300,
            metric="power",
            sport="bike",
            upper_source="ftp",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        bout_result = detect_bouts([r.power for r in records], thresholds)
        assert bout_result.structure == "long_intervals"

        result = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics={"resting_hr": 50, "ftp": 300},
            sport_type=SportType.BIKE,
        )
        assert result is not None
        bouts = [bout for interval_set in result.sets for bout in interval_set.bouts]
        assert len(bouts) == 2
        assert all(bout.duration_sec == pytest.approx(1080, abs=5) for bout in bouts)
        assert [len(interval_set.recoveries) for interval_set in result.sets] == [1]
