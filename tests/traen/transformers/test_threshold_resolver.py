"""Tests for threshold resolver — Layer 1 of session intent pipeline."""

from __future__ import annotations

import pytest

from traen.transformers.threshold_resolver import reference_feature_thresholds, resolve_thresholds


class TestCyclingPowerPrimary:
    def test_ftp_resolves_power_thresholds(self):
        result = resolve_thresholds(
            sport="bike",
            athlete_metrics={"ftp": 260, "lthr_bike": 170},
        )
        assert result is not None
        assert result.metric == "power"
        assert result.upper_boundary == 260
        assert result.lower_boundary == pytest.approx(195)  # 260 * 0.75
        assert result.upper_source == "ftp"
        assert result.lower_source == "ftp_fraction_0.75"
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_individual_lt1_power_is_preferred(self):
        result = resolve_thresholds(
            sport="bike",
            athlete_metrics={"ftp": 260, "lt1_power": 180},
        )
        assert result is not None
        assert result.lower_boundary == 180
        assert result.lower_source == "lt1_power"
        assert result.lower_basis == "individual_first_threshold_anchor"

        reference = reference_feature_thresholds(result)
        assert reference.lower_boundary == pytest.approx(195)
        assert reference.lower_basis == "fixed_fraction_proxy"
        assert reference.upper_boundary == result.upper_boundary

    def test_inconsistent_lt1_power_falls_back_to_proxy(self):
        result = resolve_thresholds(
            sport="bike",
            athlete_metrics={"ftp": 260, "lt1_power": 270},
        )
        assert result is not None
        assert result.lower_boundary == pytest.approx(195)
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_lthr_bike_fallback_when_no_ftp(self):
        result = resolve_thresholds(
            sport="bike",
            athlete_metrics={"lthr_bike": 170},
        )
        assert result is not None
        assert result.metric == "heart_rate"
        assert result.upper_boundary == 170
        assert result.lower_boundary == pytest.approx(137.7)  # 170 * 0.81
        assert result.upper_source == "lthr_bike"
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_no_thresholds_returns_none(self):
        result = resolve_thresholds(sport="bike", athlete_metrics={})
        assert result is None


class TestRunningSpeedPrimary:
    def test_threshold_speed_resolves(self):
        # threshold_speed is stored in m/s (e.g. 3.704 ≈ 4:30/km)
        result = resolve_thresholds(
            sport="run",
            athlete_metrics={"threshold_speed": 3.704},
        )
        assert result is not None
        assert result.metric == "speed"
        assert result.upper_boundary == pytest.approx(3.704, rel=0.01)
        assert result.lower_boundary == pytest.approx(3.704 * 0.78, rel=0.01)
        assert result.upper_source == "threshold_speed"
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_individual_lt1_speed_is_preferred(self):
        result = resolve_thresholds(
            sport="run",
            athlete_metrics={"threshold_speed": 4.0, "lt1_speed": 3.1},
        )
        assert result is not None
        assert result.lower_boundary == 3.1
        assert result.lower_source == "lt1_speed"
        assert result.lower_basis == "individual_first_threshold_anchor"

    def test_lthr_run_fallback(self):
        result = resolve_thresholds(
            sport="run",
            athlete_metrics={"lthr_run": 175},
        )
        assert result is not None
        assert result.metric == "heart_rate"
        assert result.upper_boundary == 175
        assert result.lower_boundary == pytest.approx(148.75)
        assert result.upper_source == "lthr_run"
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_no_run_thresholds_returns_none(self):
        result = resolve_thresholds(sport="run", athlete_metrics={})
        assert result is None


class TestSwimming:
    def test_css_resolves(self):
        result = resolve_thresholds(
            sport="swim",
            athlete_metrics={"css": 1.3},
        )
        assert result is not None
        assert result.metric == "speed"
        assert result.upper_boundary == 1.3
        assert result.lower_boundary == pytest.approx(1.105)
        assert result.lower_basis == "fixed_fraction_proxy"

    def test_individual_lt1_swim_speed_is_preferred(self):
        result = resolve_thresholds(
            sport="swim",
            athlete_metrics={"css": 1.3, "lt1_swim_speed": 1.0},
        )
        assert result is not None
        assert result.lower_boundary == 1.0
        assert result.lower_source == "lt1_swim_speed"
        assert result.lower_basis == "individual_first_threshold_anchor"

    def test_no_css_returns_none(self):
        result = resolve_thresholds(sport="swim", athlete_metrics={})
        assert result is None


class TestRecordedChannels:
    """BH-18: an anchor is used only for a channel the session recorded, so a ride
    without a power meter is never classified on a stream of zeros."""

    def test_a_ride_without_power_resolves_on_hr_with_an_ftp_on_file(self):
        result = resolve_thresholds("bike", {"ftp": 250, "lthr_bike": 165}, channels={"heart_rate", "speed"})
        assert result is not None
        assert result.metric == "heart_rate"
        assert result.upper_source == "lthr_bike"
        assert result == resolve_thresholds("bike", {"lthr_bike": 165})

    def test_a_ride_with_power_keeps_the_ftp(self):
        result = resolve_thresholds("bike", {"ftp": 250, "lthr_bike": 165}, channels={"power", "heart_rate"})
        assert result is not None and result.metric == "power"

    def test_a_run_without_speed_resolves_on_hr(self):
        result = resolve_thresholds("run", {"threshold_speed": 4.0, "lthr_run": 172}, channels={"heart_rate"})
        assert result is not None
        assert result.metric == "heart_rate"
        assert result.upper_source == "lthr_run"

    def test_no_recorded_channel_for_any_anchor_resolves_nothing(self):
        assert resolve_thresholds("bike", {"ftp": 250, "lthr_bike": 165}, channels={"speed"}) is None
        assert resolve_thresholds("run", {"threshold_speed": 4.0, "lthr_run": 172}, channels=set()) is None

    def test_no_channel_set_means_every_anchor_is_usable(self):
        assert resolve_thresholds("bike", {"ftp": 250, "lthr_bike": 165}).metric == "power"
