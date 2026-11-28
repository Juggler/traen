"""Tests for intensity histogram integration in GarminTransformer."""

import pytest

from tests.traen.transformers.fit_factory import make_bike_fit_data, make_run_fit_data
from traen.enums import SportType
from traen.transformers.garmin import GarminTransformer


@pytest.fixture
def transformer():
    return GarminTransformer()


@pytest.fixture
def athlete_metrics():
    return {"lthr": 172, "ftp": 250, "resting_hr": 48, "threshold_speed": 3.7}


class TestBikeHistogramIntegration:
    def test_bike_produces_power_histogram(self, transformer, athlete_metrics):
        fit = make_bike_fit_data(duration_s=60, avg_power=200, power_variance=0)
        normalized = {
            "activity_type": SportType.BIKE,
            "started_at": fit.records[0].timestamp,
            "duration_minutes": 1,
            "distance_km": 0.5,
            "avg_hr": 140,
            "max_hr": 150,
            "avg_power": 200,
            "avg_pace": None,
            "conditions": None,
        }
        computed = transformer.compute(normalized, athlete_metrics, fit)

        hist = computed["intensity_histogram"]
        assert hist is not None
        assert hist["metric"] == "power"
        assert hist["unit"] == "watts"
        assert hist["bin_width"] == 5
        assert "200" in hist["bins"]
        assert sum(hist["bins"].values()) == 60  # 60 seconds of data


class TestRunHistogramIntegration:
    def test_run_produces_speed_histogram(self, transformer, athlete_metrics):
        fit = make_run_fit_data(duration_s=60, distance_m=222.0, hr_variance=0)
        # distance_m / duration_s = 3.7 m/s constant speed
        normalized = {
            "activity_type": SportType.RUN,
            "started_at": fit.records[0].timestamp,
            "duration_minutes": 1,
            "distance_km": 0.222,
            "avg_hr": 145,
            "max_hr": 150,
            "avg_power": None,
            "avg_pace": "4:30",
            "conditions": None,
        }
        computed = transformer.compute(normalized, athlete_metrics, fit)

        hist = computed["intensity_histogram"]
        assert hist is not None
        assert hist["metric"] == "speed"
        assert hist["unit"] == "m/s"
        assert sum(hist["bins"].values()) == 60


class TestSwimSkipsHistogram:
    def test_swim_has_no_histogram(self, transformer, athlete_metrics):
        fit = make_run_fit_data(duration_s=60)
        normalized = {
            "activity_type": SportType.SWIM,
            "started_at": fit.records[0].timestamp,
            "duration_minutes": 1,
            "distance_km": 0.1,
            "avg_hr": 130,
            "max_hr": 140,
            "avg_power": None,
            "avg_pace": None,
            "conditions": None,
        }
        computed = transformer.compute(normalized, athlete_metrics, fit)

        assert computed["intensity_histogram"] is None


class TestNoFitDataSkipsHistogram:
    def test_no_fit_data_returns_none(self, transformer, athlete_metrics):
        normalized = {
            "activity_type": SportType.BIKE,
            "started_at": "2026-03-19T08:00:00+00:00",
            "duration_minutes": 60,
            "distance_km": 30.0,
            "avg_hr": 140,
            "max_hr": 160,
            "avg_power": 200,
            "avg_pace": None,
            "conditions": None,
        }
        computed = transformer.compute(normalized, athlete_metrics, fit_data=None)

        assert computed.get("intensity_histogram") is None
