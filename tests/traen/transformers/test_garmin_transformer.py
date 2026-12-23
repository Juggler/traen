import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from tests.traen.transformers.fit_factory import make_bike_fit_data, make_run_fit_data
from traen.enums import LoadBasis, SportType
from traen.swim_load import swim_load
from traen.transformers.base import LENGTH_IDLE_SPLIT_TYPE, LENGTH_SPLIT_TYPE, lap_splits, length_splits
from traen.transformers.bout_detector import BoutDetectorResult
from traen.transformers.domain_classifier import DECOUPLING_MIN_PAIRS_PER_HALF
from traen.transformers.fit_parser import FitData, FitLap, FitLength, FitRecord, FitSession
from traen.transformers.garmin import (
    DECOUPLING_MAX_TAIL_S,
    DECOUPLING_MIN_WARMUP_S,
    DECOUPLING_TAIL_FRACTION,
    DECOUPLING_TAIL_HR_DROP_BPM,
    DECOUPLING_TAIL_HR_LOOKBACK_S,
    DECOUPLING_TAIL_WINDOW_S,
    GarminTransformer,
    _aerobic_decoupling,
    _build_splits_from_laps,
    _compute_hr_load_score,
    _compute_weighted_power,
    _decoupling_tail,
    _record_power,
)


@pytest.fixture
def transformer():
    return GarminTransformer()


@pytest.fixture
def sample_garmin_run():
    return {
        "activityId": 12345,
        "activityName": "Morning Run",
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        "averageHR": 145.0,
        "maxHR": 165.0,
    }


@pytest.fixture
def sample_garmin_bike():
    return {
        "activityId": 200,
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
        "distance": 30000.0,
        "averageHR": 140.0,
        "maxHR": 160.0,
        "avgPower": 200.0,
    }


@pytest.fixture
def athlete_metrics():
    return {"lthr": 172, "ftp": 250, "resting_hr": 48}


# --- Normalize ---


def test_normalize_returns_sport_type_enum(transformer, sample_garmin_run):
    result = transformer.normalize(sample_garmin_run)
    assert result["activity_type"] == SportType.RUN


@pytest.mark.parametrize(("seconds", "minutes"), [(3629, 60), (3630, 61), (150, 3), (90, 2), (89, 1)])
def test_normalize_rounds_the_stored_minutes_half_up(transformer, sample_garmin_run, seconds, minutes):
    """Should 10: half to even stored 60:30 as 60 min, which the 60 min recovery cap reads."""
    assert transformer.normalize({**sample_garmin_run, "duration": float(seconds)})["duration_minutes"] == minutes


def test_normalize_bike(transformer, sample_garmin_bike):
    result = transformer.normalize(sample_garmin_bike)
    assert result["activity_type"] == SportType.BIKE
    assert result["avg_power"] == 200


def _raw_of_type(type_key: str) -> dict:
    return {
        "activityType": {"typeKey": type_key},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 1800.0,
        "distance": 5000.0,
    }


@pytest.mark.parametrize(
    "type_key", ["treadmill_running", "indoor_cycling", "virtual_ride", "lap_swimming", "strength_training"]
)
def test_normalize_marks_every_not_outdoor_type_indoor(transformer, type_key):
    """`conditions` used to name two type keys and missed all 510 Zwift `virtual_ride` rows."""
    assert transformer.normalize(_raw_of_type(type_key))["conditions"] == {"indoor": True}


@pytest.mark.parametrize("type_key", ["running", "cycling", "trail_running", "open_water_swimming", "unseen_type"])
def test_normalize_outdoor_types_carry_no_conditions(transformer, type_key):
    assert transformer.normalize(_raw_of_type(type_key))["conditions"] is None


def test_normalize_conditions_agree_with_the_environment_reader(transformer):
    """The stored column and every reader decide from ONE set (`NOT_OUTDOOR_TYPE_KEYS`):
    a type the transform stores as indoor is exactly a type the environment reader
    resolves as NOT_OUTDOOR, whatever the weather payload says."""
    from traen.analytics.environment import ConditionsState, resolve_activity_conditions
    from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS

    for type_key in sorted(NOT_OUTDOOR_TYPE_KEYS) + ["running", "cycling", "open_water_swimming"]:
        stored_indoor = transformer.normalize(_raw_of_type(type_key))["conditions"] == {"indoor": True}
        reader = resolve_activity_conditions(
            type_key=type_key, provider="garmin", weather={"temp_c": 21.0}, has_gps=True
        )
        assert stored_indoor == (reader.state is ConditionsState.NOT_OUTDOOR), type_key


# --- Compute with FIT data ---


def test_compute_weighted_power_from_fit(transformer, sample_garmin_bike, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_bike)
    fit_data = make_bike_fit_data(avg_power=200, power_variance=30)
    computed = transformer.compute(normalized, athlete_metrics, fit_data)

    assert computed["weighted_power"] is not None
    # Weighted power should be >= avg power due to variability penalty
    assert computed["weighted_power"] >= 200


def test_compute_load_score_power_based(transformer, sample_garmin_bike, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_bike)
    fit_data = make_bike_fit_data(avg_power=200, power_variance=10)
    computed = transformer.compute(normalized, athlete_metrics, fit_data)

    assert computed["load_score"] is not None
    assert computed["load_score"] > 0
    assert computed["intensity_ratio"] is not None


def test_compute_load_score_hr_based(transformer, sample_garmin_run, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_run)
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600)
    computed = transformer.compute(normalized, athlete_metrics, fit_data)

    assert computed["load_score"] is not None
    assert computed["load_score"] > 0


def test_hr_load_calibration_1hr_at_lthr(transformer, athlete_metrics):
    """1 hour at LTHR should yield ~100 Load Score (HR load calibration)."""
    lthr = athlete_metrics["lthr"]  # 172
    fit_data = make_run_fit_data(avg_hr=lthr, hr_variance=0, duration_s=3600)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": lthr,
        "max_hr": lthr,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }
    computed = transformer.compute(normalized, athlete_metrics, fit_data)
    assert computed["load_score"] == pytest.approx(100.0, abs=1.0)


def test_hr_load_easy_run_lower_than_threshold(transformer, athlete_metrics):
    """An easy Z2 run should produce Load Score well below 100."""
    lthr = athlete_metrics["lthr"]
    easy_hr = int(lthr * 0.82)
    fit_data = make_run_fit_data(avg_hr=easy_hr, hr_variance=2, duration_s=3600)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": easy_hr,
        "max_hr": easy_hr + 2,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }
    computed = transformer.compute(normalized, athlete_metrics, fit_data)
    assert computed["load_score"] is not None
    assert 20 < computed["load_score"] < 80


def test_hr_load_fallback_without_resting_hr(transformer):
    """When resting_hr missing, estimate as 0.5 * LTHR, still produce valid Load Score."""
    metrics = {"lthr": 172, "ftp": 250}  # no resting_hr
    lthr = metrics["lthr"]
    fit_data = make_run_fit_data(avg_hr=lthr, hr_variance=0, duration_s=3600)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": lthr,
        "max_hr": lthr,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }
    computed = transformer.compute(normalized, metrics, fit_data)
    assert computed["load_score"] == pytest.approx(100.0, abs=1.0)


def test_run_uses_run_lthr_when_bike_lthr_also_exists(transformer):
    metrics = {"lthr_bike": 170, "lthr_run": 175, "resting_hr": 50}
    fit_data = make_run_fit_data(avg_hr=170, hr_variance=0, duration_s=3600)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": 170,
        "max_hr": 170,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }
    computed = transformer.compute(normalized, metrics, fit_data)
    assert computed["load_score"] == pytest.approx(88.9, abs=0.1)
    assert computed["intensity_ratio"] == pytest.approx(170 / 175, abs=0.001)


def test_legitimate_sprint_power_is_not_clamped_to_ftp():
    assert _compute_weighted_power([800] * 30) == 800


def test_compute_zone_distribution_from_hr_stream(transformer, sample_garmin_run, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_run)
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600)
    computed = transformer.compute(normalized, athlete_metrics, fit_data)

    zones = computed["zone_distribution"]
    assert zones is not None
    # All time should be accounted for (roughly 60 minutes)
    total_minutes = sum(zones.values())
    assert total_minutes == pytest.approx(60.0, abs=1.0)


def test_run_selects_run_zone_set_not_first_hr_set(transformer, sample_garmin_run):
    from types import SimpleNamespace

    from traen.db.models import ZoneMetricType, ZoneSport

    bike = SimpleNamespace(
        sport=ZoneSport.BIKE,
        metric_type=ZoneMetricType.HEART_RATE,
        zones=[{"name": "BIKE", "lower": 0.0, "upper": None}],
    )
    run = SimpleNamespace(
        sport=ZoneSport.RUN,
        metric_type=ZoneMetricType.HEART_RATE,
        zones=[{"name": "RUN", "lower": 0.0, "upper": None}],
    )
    computed = transformer.compute(
        transformer.normalize(sample_garmin_run),
        {"lthr_bike": 170, "lthr_run": 175, "resting_hr": 50},
        fit_data=None,
        zone_sets=[bike, run],
    )
    assert computed["zone_distribution"] == {"RUN": 60.0}


def _hr_set(sport, zones):
    from types import SimpleNamespace

    from traen.db.models import ZoneMetricType

    return SimpleNamespace(sport=sport, metric_type=ZoneMetricType.HEART_RATE, threshold_value=1.0, zones=zones)


_FRIEL_RUN_HR = [
    {"name": "Z1", "lower": 0.0, "upper": 0.85}, {"name": "Z2", "lower": 0.85, "upper": 0.90},
    {"name": "Z3", "lower": 0.90, "upper": 0.95}, {"name": "Z4", "lower": 0.95, "upper": 1.0},
    {"name": "Z5a", "lower": 1.0, "upper": 1.03}, {"name": "Z5b", "lower": 1.03, "upper": 1.06},
    {"name": "Z5c", "lower": 1.06, "upper": None},
]


def test_a_hike_reads_no_sports_zones(transformer):
    """D-12, E-S158: a hike with the athlete's run and bike HR sets on file borrows neither. It
    gets no zone minutes, and its laps (easy, hard, easy by a run's zones) are all unclassified."""
    from traen.db.models import ZoneSport

    start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
    records, laps = [], []
    for hr in (120, 165, 120):
        laps.append(FitLap(start=start + timedelta(seconds=len(records)), duration_s=600, distance_m=800.0,
                           avg_hr=hr, max_hr=hr + 5, avg_power=None, avg_cadence=None, trigger="manual"))
        records += [FitRecord(timestamp=start + timedelta(seconds=len(records) + i), hr=hr, power=None,
                              speed=1.3, cadence=None, position=None, altitude=None) for i in range(600)]
    fit_data = FitData(records=records, laps=laps,
                       session=FitSession(sport="hiking", total_time_s=1800, total_distance_m=2400.0))
    sets = [_hr_set(ZoneSport.RUN, _FRIEL_RUN_HR), _hr_set(ZoneSport.BIKE, _FRIEL_RUN_HR)]
    metrics = {"lthr_run": 170, "lthr_bike": 165, "resting_hr": 50}
    computed = transformer.compute(transformer.normalize(_raw("hiking", fit_data, 135)), metrics, fit_data,
                                   zone_sets=sets)
    assert computed["zone_distribution"] is None
    assert [split.split_type for split in computed["splits"]] == ["unclassified"] * 3
    assert all(split.zone_hr is None for split in computed["splits"])


def _fit(sport: str, segments: list[tuple[int, int, float, int | None]]) -> FitData:
    """Per-second records from ``(seconds, hr, speed, power)`` segments; no laps,
    so the transformer builds fallback splits and the bout detector reads the
    stream."""
    start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
    records: list[FitRecord] = []
    for seconds, hr, speed, power in segments:
        for _ in range(seconds):
            records.append(
                FitRecord(
                    timestamp=start + timedelta(seconds=len(records)),
                    hr=hr,
                    power=power,
                    speed=speed,
                    cadence=None,
                    position=None,
                    altitude=None,
                )
            )
    distance = sum(seconds * speed for seconds, _hr, speed, _power in segments)
    session = FitSession(sport=sport, total_time_s=len(records), total_distance_m=distance)
    return FitData(records=records, laps=[], session=session)


def _raw(type_key: str, fit_data: FitData, avg_hr: int) -> dict:
    return {
        "activityType": {"typeKey": type_key},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": float(len(fit_data.records)),
        "distance": fit_data.session.total_distance_m,
        "averageHR": float(avg_hr),
        "maxHR": float(avg_hr + 20),
    }


class TestAerobicDecoupling:
    """Audit 2.10: `hr_pace_decoupling` is Friel's (EF1 - EF2) / EF1 on a continuous run
    (EF = speed / HR) and a continuous ride (EF = power / HR), over the bout detector's
    work portion — never a structured session, a swim, or a ride without power."""

    # threshold speed 4.0 m/s -> the detector's lower boundary is 3.12 m/s.
    _RUN = {"threshold_speed": 4.0, "lthr_run": 172, "resting_hr": 48}
    # FTP 250 W -> lower boundary 187.5 W.
    _BIKE = {"ftp": 250, "lthr_bike": 165, "resting_hr": 48}

    def _compute(self, transformer, type_key, fit_data, metrics, avg_hr):
        return transformer.compute(transformer.normalize(_raw(type_key, fit_data, avg_hr)), metrics, fit_data)

    def test_a_structured_run_stores_no_decoupling(self, transformer):
        reps = [(180, 170, 4.6, None), (120, 130, 2.0, None)] * 5
        fit_data = _fit("running", [(600, 120, 2.5, None), *reps, (600, 125, 2.5, None)])
        computed = self._compute(transformer, "running", fit_data, self._RUN, 150)
        assert computed["session_intent"]["structure"] != "continuous"
        assert computed["hr_pace_decoupling"] is None
        assert "decoupling_basis" not in computed["session_intent"]  # no figure, no basis

    def test_a_steady_run_excludes_the_warm_up(self, transformer):
        """10 min easy below the lower anchor, then 40 min steady with HR
        drifting 150 -> 153 at constant pace: 1 - 150/153 = 1.96 % on the work
        portion. The whole-session figure would put the warm-up's low HR and
        slow pace into the first half and read something else entirely."""
        fit_data = _fit("running", [(600, 120, 2.5, None), (1200, 150, 3.6, None), (1200, 153, 3.6, None)])
        computed = self._compute(transformer, "running", fit_data, self._RUN, 145)
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] == pytest.approx(100 * (1 - 150 / 153), abs=0.01)
        assert computed["session_intent"]["decoupling_basis"] == "speed_hr"

    @pytest.mark.parametrize(
        ("ef_ratio", "stored"), [(0.95, 5.0), (0.90, 10.0), (1 / 0.95, -5.26)],
    )
    @pytest.mark.parametrize("sport", ["running", "cycling"])
    def test_both_sports_store_friels_decoupling(self, transformer, sport, ef_ratio, stored):
        """E-S160: halves with EF2/EF1 = 0.95 store 5.00 on a run as on a ride (a run stored the
        cost ratio EF1/EF2 - 1 = 5.26 before), 0.90 stores 10.00, and a higher second-half EF
        a negative figure. Constant HR; the output changes between the halves. No warm-up is
        detected, so the first 10 min leave the work portion and the halves are 30 min each."""
        if sport == "running":
            halves = [(2400, 150, 3.6, None), (1800, 150, 3.6 * ef_ratio, None)]
            metrics, basis = self._RUN, "speed_hr"
        else:
            halves = [(2400, 140, 8.3, 200), (1800, 140, 8.3, 200 * ef_ratio)]
            metrics, basis = self._BIKE, "power_hr"
        computed = self._compute(transformer, sport, _fit(sport, halves), metrics, 150)
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] == pytest.approx(stored, abs=0.005)
        assert computed["session_intent"]["decoupling_basis"] == basis

    def test_a_ride_with_power_stores_power_hr_drift(self, transformer):
        """Constant 200 W and speed, HR 140 -> 147: Pw:Hr falls by 4.76 %
        (1 - 140/147). HR:speed over the same ride would say 5.0 % — the two
        conventions are told apart by the number itself. No warm-up is detected, so the first
        10 min leave the work portion."""
        fit_data = _fit("cycling", [(2400, 140, 8.3, 200), (1800, 147, 8.3, 200)])
        computed = self._compute(transformer, "cycling", fit_data, self._BIKE, 143)
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] == pytest.approx(100 * (1 - 140 / 147), abs=0.01)
        # The basis is written beside the figure — the only thing that tells a
        # reader this ride's number from a pre-change whole-session one.
        assert computed["session_intent"]["decoupling_basis"] == "power_hr"

    @staticmethod
    def _bouts(*, warmup_s: int) -> BoutDetectorResult:
        return BoutDetectorResult(work_bouts=[], structure="continuous", warmup_seconds=warmup_s)

    @staticmethod
    def _paused(records: list[FitRecord], at: int, seconds: int) -> list[FitRecord]:
        """``records`` with ``seconds`` pause-filled samples inserted before record ``at``."""
        pause = replace(records[at], hr=None, power=None, speed=0.0, is_pause=True)
        return records[:at] + [pause] * seconds + records[at:]

    @staticmethod
    def _standing_start(seconds: int, *, speed: float, power: int | None) -> list[FitRecord]:
        """A steady effort from a standing start: output ramps to its level over 10 s, HR rises
        90 -> 148 bpm with a 45 s time constant, and nothing drifts after (science post-review
        probe, 2026-11-29)."""
        start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
        return [
            FitRecord(timestamp=start + timedelta(seconds=t), hr=round(148 - 58 * math.exp(-t / 45)),
                      power=None if power is None else round(power * min(1.0, (t + 1) / 10)),
                      speed=speed * min(1.0, (t + 1) / 10), cadence=None, position=None, altitude=None)
            for t in range(seconds)
        ]

    @pytest.mark.parametrize(
        ("type_key", "seconds", "speed", "power", "metrics"),
        [("running", 3000, 3.4, None, _RUN), ("cycling", 3600, 8.3, 200, _BIKE)],
    )
    def test_a_standing_start_stores_no_drift(self, transformer, type_key, seconds, speed, power, metrics):
        """E-S186: a 50 min run and a 60 min ride that start from a standstill and never drift.
        The detector marks a warm-up of a few seconds on such a start; read from there, the HR
        ramp went into the first half and stored 0.97 % on the run and 0.81 % on the ride."""
        records = self._standing_start(seconds, speed=speed, power=power)
        session = FitSession(sport=type_key, total_time_s=seconds, total_distance_m=sum(r.speed for r in records))
        fit_data = FitData(records=records, laps=[], session=session)
        computed = self._compute(transformer, type_key, fit_data, metrics, 145)
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] is not None
        assert abs(computed["hr_pace_decoupling"]) <= 0.1

    @pytest.mark.parametrize(("pairs", "stored"), [(1199, False), (1200, True)])
    def test_a_steady_run_needs_1200_pairs_in_each_half(self, pairs, stored):
        """E-S186: a 10 min warm-up, then a steady run whose HR drifts 150 -> 153 at constant pace.
        At 1,199 valid pairs per half there is no figure; at 1,200 (20 min per half) there is."""
        assert DECOUPLING_MIN_PAIRS_PER_HALF == 1200
        fit_data = _fit("running", [(600, 120, 2.5, None), (pairs, 150, 3.6, None), (pairs, 153, 3.6, None)])
        figure = _aerobic_decoupling(fit_data.records, sport_type=SportType.RUN, bout_result=self._bouts(warmup_s=600))
        if stored:
            assert figure == pytest.approx(100 * (1 - 150 / 153), abs=0.01)
        else:
            assert figure is None

    def test_a_heart_rate_dropout_in_one_half_takes_a_50_min_runs_figure_away(self):
        """A 50 min steady run with no detected warm-up: its first 10 min leave the work portion,
        and the 40 min left are 1,200 pairs per half, exactly the floor. HR missing on 10 % of the
        second half (2 min) leaves that half 1,080 pairs: no figure. The floor counts pairs, not
        timer seconds."""
        whole = _fit("running", [(1800, 150, 3.6, None), (1200, 153, 3.6, None)])
        holed = _fit("running", [(1800, 150, 3.6, None), (600, 153, 3.6, None), (120, None, 3.6, None),
                                 (480, 153, 3.6, None)])
        bouts = self._bouts(warmup_s=0)
        assert _aerobic_decoupling(whole.records, sport_type=SportType.RUN, bout_result=bouts) is not None
        assert _aerobic_decoupling(holed.records, sport_type=SportType.RUN, bout_result=bouts) is None

    def test_halves_at_ef_1_000_and_0_950_store_5_00(self):
        """Friel's (EF1 - EF2) / EF1 x 100: 150 W at 150 bpm (EF 1.000), then 152 W at 160 bpm
        (EF 0.950), store exactly 5.00."""
        fit_data = _fit("cycling", [(600, 110, 6.0, 100), (1500, 150, 8.3, 150), (1500, 160, 8.3, 152)])
        figure = _aerobic_decoupling(fit_data.records, sport_type=SportType.BIKE, bout_result=self._bouts(warmup_s=600))
        assert figure == 5.0

    def test_a_constant_ef_trace_stores_0_00(self):
        """HR climbs 140 -> 150 bpm and the power follows it watt for beat: the EF never moves, so
        neither does the figure."""
        start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
        records = [
            FitRecord(timestamp=start + timedelta(seconds=t), hr=hr, power=hr, speed=8.3, cadence=None,
                      position=None, altitude=None)
            for t in range(3000)
            for hr in [140 + 10 * t // 3000]
        ]
        figure = _aerobic_decoupling(records, sport_type=SportType.BIKE, bout_result=self._bouts(warmup_s=60))
        assert figure == 0.0

    def test_a_drift_that_rounds_to_nothing_stores_a_positive_zero(self):
        """A second half a hair more efficient rounds to zero: the stored figure is 0.0, never -0.0
        (the pinned steady ride stored -0.0 once its warm-up ramp left the work portion)."""
        fit_data = _fit("cycling", [(600, 110, 6.0, 100), (1500, 150, 8.3, 200), (1500, 150, 8.3, 200.001)])
        figure = _aerobic_decoupling(fit_data.records, sport_type=SportType.BIKE, bout_result=self._bouts(warmup_s=600))
        assert figure == 0.0 and math.copysign(1.0, figure) == 1.0

    @pytest.mark.parametrize("warmup_s", [0, 1, 120, 599, 600])
    def test_a_warm_up_under_10_minutes_is_extended_to_10(self, warmup_s):
        """An opening 10 min at a low HR for the same pace (a start's ramp), then 40 min at a
        steady HR. Whether the detector found no warm-up or one shorter than 10 min, those 10 min
        leave the work portion and the run reads no drift; read in from a 1 s warm-up, they put
        the low HR into the first half and stored 8 % (EF 1 - 138/150)."""
        assert DECOUPLING_MIN_WARMUP_S == 600
        fit_data = _fit("running", [(600, 120, 3.6, None), (2400, 150, 3.6, None)])
        bouts = self._bouts(warmup_s=warmup_s)
        assert _aerobic_decoupling(fit_data.records, sport_type=SportType.RUN, bout_result=bouts) == 0.0

    @pytest.mark.parametrize("warmup_s", [720, 900])
    def test_a_warm_up_over_10_minutes_keeps_its_own_boundary(self, warmup_s):
        """A detected 12 or 15 min warm-up, then 40 min whose HR drifts 150 -> 153: the work
        portion starts where the warm-up ends and loses nothing more (another 10 min off would
        leave each half 900 pairs, under the floor)."""
        fit_data = _fit("running", [(warmup_s, 120, 2.5, None), (1200, 150, 3.6, None), (1200, 153, 3.6, None)])
        bouts = self._bouts(warmup_s=warmup_s)
        figure = _aerobic_decoupling(fit_data.records, sport_type=SportType.RUN, bout_result=bouts)
        assert figure == pytest.approx(100 * (1 - 150 / 153), abs=0.01)

    @pytest.mark.parametrize("warmup_s", [0, 420])
    def test_a_pause_inside_the_warm_up_does_not_shorten_it(self, warmup_s):
        """A 2 min device pause 5 min into a run: 10 low-HR timer minutes, then 40 at a steady HR.
        The detector's boundary counts the stream's seconds, pause-fill included (420 s for 5 min
        moving and the pause); the warm-up left out counts timer seconds, so all 10 low-HR minutes
        leave and the run reads no drift. Counted on the stream, 2 low-HR minutes stayed in."""
        fit_data = _fit("running", [(600, 120, 3.6, None), (2400, 150, 3.6, None)])
        records = self._paused(fit_data.records, at=300, seconds=120)
        assert _aerobic_decoupling(records, sport_type=SportType.RUN, bout_result=self._bouts(warmup_s=warmup_s)) == 0.0

    @pytest.mark.parametrize(("seconds", "paused", "stored"), [(2999, 0, False), (3000, 0, True), (3000, 60, True)])
    def test_without_a_warm_up_a_figure_needs_50_timer_minutes(self, seconds, paused, stored):
        """No warm-up detected: 10 timer minutes leave, then 20 paired minutes per half. 2,999 timer
        seconds of steady paired work store nothing and 3,000 store a figure, a pause in the middle
        adding stream seconds but no timer second."""
        records = _fit("running", [(seconds, 150, 3.6, None)]).records
        if paused:
            records = self._paused(records, at=1800, seconds=paused)
        figure = _aerobic_decoupling(records, sport_type=SportType.RUN, bout_result=self._bouts(warmup_s=0))
        assert (figure == 0.0) if stored else (figure is None)

    def test_a_ride_with_8_pct_drift_stores_its_figure_over_40_paired_minutes_and_no_strain(self, transformer):
        """A 30 min ride at 150 bpm whose power falls 230 -> 211.6 W (8 % Pw:Hr drift) is under 40 min
        of paired work: no figure is stored. The same drift over 70 min (its first 10 min left out)
        stores 8.00. Neither carries a strain label: the drift label is retired (D239)."""
        short = _fit("cycling", [(900, 150, 8.3, 230), (900, 150, 8.3, 211.6)])
        computed = self._compute(transformer, "cycling", short, self._BIKE, 150)
        assert computed["session_intent"]["structure"] == "continuous"
        assert computed["hr_pace_decoupling"] is None
        assert computed["session_intent"]["strain"] is None
        long = _fit("cycling", [(2400, 150, 8.3, 230), (1800, 150, 8.3, 211.6)])
        computed = self._compute(transformer, "cycling", long, self._BIKE, 150)
        assert computed["hr_pace_decoupling"] == pytest.approx(8.0, abs=0.005)
        assert computed["session_intent"]["strain"] is None

    def test_a_ride_without_a_power_stream_stores_no_decoupling(self, transformer):
        fit_data = _fit("cycling", [(1800, 140, 8.3, None), (1800, 147, 8.3, None)])
        computed = self._compute(transformer, "cycling", fit_data, self._BIKE, 143)
        assert computed["hr_pace_decoupling"] is None
        assert "decoupling_basis" not in computed["session_intent"]

    def test_a_swim_stores_no_decoupling(self, transformer):
        fit_data = _fit("swimming", [(1200, 135, 1.2, None), (1200, 145, 1.2, None)])
        computed = self._compute(transformer, "lap_swimming", fit_data, {"css": 1.3, "resting_hr": 48}, 140)
        assert computed["hr_pace_decoupling"] is None

    @pytest.mark.parametrize(("second_half", "stored"), [
        ((156, 3.90), False),  # sped up, and heart rate with it
        ((144, 3.30), False),  # eased off, and heart rate with it
        ((150, 3.30), True),  # the pace faded at a held heart rate: that is the drift
        ((148, 3.31), True),  # and at one that eased by two beats
        ((153, 3.75), True),  # 4 % faster is a pace held
    ])
    def test_a_pace_changed_on_purpose_stores_no_decoupling(self, second_half, stored):
        """Heart rate rises less than in proportion to output, so a run that speeds up reads a negative
        drift it never had."""
        hr, speed = second_half
        records = _fit("running", [(2100, 150, 3.6, None), (1500, hr, speed, None)]).records
        figure = _aerobic_decoupling(records, sport_type=SportType.RUN, bout_result=self._bouts(warmup_s=600))
        assert (figure is not None) == stored

    @pytest.mark.parametrize(("closing_hr", "faded"), [(150, True), (132, False)])
    def test_a_late_fade_is_no_cool_down(self, transformer, closing_hr, faded):
        """90 min at one pace, then 18 min a seventh slower. At a held heart rate that is the drift the
        figure is for; where heart rate fell with it, it is a cool-down and goes."""
        fit_data = _fit("running", [(5400, 150, 3.2, None), (1080, closing_hr, 2.75, None)])
        computed = self._compute(transformer, "running", fit_data, self._RUN, 149)
        assert computed["session_intent"]["structure"] == "continuous"
        assert (computed["hr_pace_decoupling"] > 3) if faded else (computed["hr_pace_decoupling"] == 0.0)

    def test_a_ride_before_the_first_ftp_has_its_reps_and_no_label(self, transformer):
        reps = [(300, 150, 8.3, 240), (180, 130, 8.3, 130)] * 4
        fit_data = _fit("cycling", [(900, 120, 8.3, 150), *reps, (600, 120, 8.3, 130)])
        computed = self._compute(transformer, "cycling", fit_data, {"resting_hr": 48}, 140)
        assert (computed["session_intent"]["primary"], computed["session_intent"]["structure"]) == (
            "unclassified", "long_intervals")
        bouts = [bout for group in computed["interval_analysis"]["sets"] for bout in group["bouts"]]
        assert [(bout["start_sec"], bout["avg_power"]) for bout in bouts] == [(900 + 480 * i, 240) for i in range(4)]

    def test_a_session_without_a_threshold_stores_no_decoupling(self, transformer):
        fit_data = _fit("running", [(1200, 150, 3.6, None), (1200, 153, 3.6, None)])
        computed = self._compute(transformer, "running", fit_data, {"resting_hr": 48}, 151)
        assert computed["hr_pace_decoupling"] is None


def _records(seconds: int, hr, power, speed: float = 8.3, *, altitude=None) -> list[FitRecord]:
    """``seconds`` per-second records whose HR and power are functions of the second (or constants)."""
    start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
    return [
        FitRecord(timestamp=start + timedelta(seconds=t), hr=hr(t) if callable(hr) else hr,
                  power=power(t) if callable(power) else power, speed=speed(t) if callable(speed) else speed,
                  cadence=None, position=None, altitude=altitude(t) if callable(altitude) else altitude)
        for t in range(seconds)
    ]


def _figure(records: list[FitRecord], sport: SportType = SportType.BIKE) -> float | None:
    bouts = BoutDetectorResult(work_bouts=[], structure="continuous", warmup_seconds=0)
    return _aerobic_decoupling(records, sport_type=sport, bout_result=bouts)


class TestDecouplingTail:
    """A cool-down the detector did not strip leaves the decoupling (WORKLOG D239, E-S227): the
    trailing moving seconds whose trailing 60 s mean output is under 0.85 of the work's median, at
    most 20 min, when HR falls with the output by 3 bpm or more. Synthetic rides (the detector's work window is the
    whole ride, as on one held wholly below the lower anchor)."""

    @staticmethod
    def _recovery_ride(tail_s: int, tail_w: float, *, hr_falls: bool = True) -> list[FitRecord]:
        """60 min at 179 W with HR drifting 125 -> 131 bpm, then ``tail_s`` at ``tail_w``, HR
        falling 3 bpm a minute (or held at 131)."""
        def hr(t: int) -> int:
            if t < 3600:
                return round(125 + 6 * t / 3600)
            return round(131 - 3 * (t - 3600) / 60) if hr_falls else 131

        return _records(3600 + tail_s, hr, lambda t: 179 if t < 3600 else tail_w)

    def test_the_constants(self):
        assert (DECOUPLING_TAIL_FRACTION, DECOUPLING_TAIL_WINDOW_S, DECOUPLING_MAX_TAIL_S) == (0.85, 60, 1200)
        assert (DECOUPLING_TAIL_HR_LOOKBACK_S, DECOUPLING_TAIL_HR_DROP_BPM) == (600, 3.0)

    def test_a_zwift_recovery_rides_cool_down_leaves_the_figure(self):
        """The science pre-review's ride: 60 min at 179 W with drift, then 5 min at 121 W with HR
        falling. The figure equals the ride's without its last 5 min, within 60 s of samples (the
        trailing window keeps the cool-down's first 27 s: 2.57 against 2.00 cut at the cool-down);
        read into the second half, the cool-down stored 6.89."""
        records = self._recovery_ride(300, 121)
        figure = _figure(records)
        assert figure in {_figure(records[: 3600 + k]) for k in range(-60, 61)}
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:], _record_power) == 300 - 27
        assert (figure, _figure_without_the_tail_rule(records)) == (2.57, 6.89)

    def test_a_tail_at_88_pct_of_the_median_is_kept(self):
        records = self._recovery_ride(300, 0.88 * 179)
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:], _record_power) == 0
        assert _figure(records) == _figure_without_the_tail_rule(records)

    def test_a_25_min_tail_at_60_pct_loses_exactly_20_min(self):
        records = self._recovery_ride(1500, 0.60 * 179)
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:], _record_power) == DECOUPLING_MAX_TAIL_S
        assert _figure(records) == _figure_without_the_tail_rule(records[:-DECOUPLING_MAX_TAIL_S])

    def test_a_fade_at_held_hr_is_the_decoupling_itself_and_stays(self):
        """Output falling while HR holds is decoupling by definition (E-S160): no tail goes."""
        records = self._recovery_ride(300, 121, hr_falls=False)
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:], _record_power) == 0
        assert _figure(records) == _figure_without_the_tail_rule(records)

    def test_the_window_is_trailing(self):
        """50 min at 200 W, then 5 min at 100 W with HR falling: a second's trailing 60 s mean is
        under 170 W (0.85 of the 200 W median) from the cool-down's 19th second, so 282 of its 300
        seconds go. A centred window would cross the line 29 s earlier and take 311."""
        records = _records(3300, lambda t: 140 if t < 3000 else 130, lambda t: 200 if t < 3000 else 100)
        assert _decoupling_tail(records, _record_power) == 282

    def test_a_late_fade_with_hr_down_1_bpm_keeps_its_tail(self):
        """50 min at 200 W and HR 140, then 5 min at 100 W with HR at 139: the output's tail is the
        same 282 s as above, but its HR is about 1 bpm under the 10 min before it, under the 3 bpm
        margin, so it stays; at 130 bpm it goes."""
        power = lambda t: 200 if t < 3000 else 100  # noqa: E731
        assert _decoupling_tail(_records(3300, lambda t: 140 if t < 3000 else 139, power), _record_power) == 0
        assert _decoupling_tail(_records(3300, lambda t: 140 if t < 3000 else 130, power), _record_power) == 282

    @pytest.mark.parametrize(("tail_hr", "dropped"), [(137.1, 0), (137.0, 282)])
    def test_the_hr_margin_is_3_bpm(self, tail_hr, dropped):
        """The science post-review's boundary: HR 2.9 bpm under the 10 min before keeps the tail,
        3.0 drops it. HR steps at the tail's first second (the cool-down's 19th, the trailing window's
        lag), so the lookback holds 140 bpm alone."""
        records = _records(3300, lambda t: 140 if t < 3018 else tail_hr, lambda t: 200 if t < 3000 else 100)
        assert _decoupling_tail(records, _record_power) == dropped

    def test_a_40_min_spin_home_stays_whole(self):
        """60 min at 179 W, then 40 min at 107 W, HR easing 131 -> 110 over 5 min and holding: the
        lookback before the last 20 min is the same spin, its HR no higher, so nothing goes (the
        recorded limit in ``_decoupling_tail``'s docstring)."""
        def hr(t: int) -> float:
            if t < 3600:
                return round(125 + 6 * t / 3600)
            return max(110, round(131 - 21 * (t - 3600) / 300))

        records = _records(3600 + 2400, hr, lambda t: 179 if t < 3600 else 107)
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:], _record_power) == 0
        assert _figure(records) == _figure_without_the_tail_rule(records)

    def test_a_tail_needs_hr_on_both_sides(self):
        records = _records(3300, None, lambda t: 200 if t < 3000 else 100)
        assert _decoupling_tail(records, _record_power) == 0

    def test_a_detected_cool_down_leaves_nothing_more(self):
        """When the detector stripped the cool-down, the work ends at the work's output: a no-op."""
        records = self._recovery_ride(300, 121)
        bouts = BoutDetectorResult(work_bouts=[], structure="continuous", cooldown_seconds=300)
        stripped = _aerobic_decoupling(records, sport_type=SportType.BIKE, bout_result=bouts)
        assert _decoupling_tail(records[DECOUPLING_MIN_WARMUP_S:3600], _record_power) == 0
        assert stripped == _figure_without_the_tail_rule(records[:3600])


def _figure_without_the_tail_rule(records: list[FitRecord]) -> float | None:
    """The figure with the tail rule off (its fraction at 0: no output is below it)."""
    import traen.transformers.garmin as garmin

    kept = garmin.DECOUPLING_TAIL_FRACTION
    garmin.DECOUPLING_TAIL_FRACTION = 0.0
    try:
        return _figure(records)
    finally:
        garmin.DECOUPLING_TAIL_FRACTION = kept


class TestStraddlingAndHillRunsEndToEnd:
    """An easy run whose pace straddles the lower boundary, and hill reps, through the transformer: the
    reps are read on level speed, from the grade derived from altitude over distance. Threshold
    speed 4.0 m/s (lower boundary 3.12), LTHR 172."""

    _RUN = {"threshold_speed": 4.0, "lthr_run": 172, "resting_hr": 48}

    @staticmethod
    def _compute(transformer, records: list[FitRecord]) -> dict:
        session = FitSession(sport="running", total_time_s=len(records),
                             total_distance_m=sum(r.speed or 0 for r in records))
        fit_data = FitData(records=records, laps=[], session=session)
        return transformer.compute(transformer.normalize(_raw("running", fit_data, 143)),
                                   TestStraddlingAndHillRunsEndToEnd._RUN, fit_data)

    @staticmethod
    def _straddling(*, altitude) -> list[FitRecord]:
        """70 min easy, 200 s at 3.2 m/s and a 40 s dip to 3.0 every 4 min, HR 140 -> 146."""
        return _records(4200, lambda t: round(140 + 6 * t / 4200), None,
                        speed=lambda t: 3.2 if t % 240 < 200 else 3.0, altitude=altitude)

    def test_a_straddling_easy_run_reads_continuous_and_carries_a_figure(self, transformer):
        for altitude in (50.0, None):  # with or without a grade to read
            computed = self._compute(transformer, self._straddling(altitude=altitude))
            assert computed["session_intent"]["structure"] == "continuous"
            assert computed["hr_pace_decoupling"] is not None
            assert computed["session_intent"]["decoupling_basis"] == "speed_hr"

    def test_a_hill_rep_run_does_not_read_continuous(self, transformer):
        """8 x 90 s up a +6 % hill at 0.75 of threshold speed, HR 0.95 of LTHR, jog down at 3.25 m/s;
        a 15 min warm-up and 10 min cool-down on the flat at 3.2. On raw speed the reps are the
        slowest stretches; on level speed they are the eight reps."""
        shape = [(900, 3.2, 0.0, 140)]
        for _ in range(8):
            shape += [(90, 3.0, 6.0, 163), (120, 3.25, -6.0, 140)]
        shape.append((600, 3.2, 0.0, 138))
        speed, grade, hr = [], [], []
        for seconds, v, g, beat in shape:
            speed += [v] * seconds
            grade += [g] * seconds
            hr += [beat] * seconds
        altitude = [100.0]
        for v, g in zip(speed, grade):
            altitude.append(altitude[-1] + v * g / 100)
        records = _records(len(speed), lambda t: hr[t], None, speed=lambda t: speed[t],
                           altitude=lambda t: altitude[t])
        computed = self._compute(transformer, records)
        assert computed["session_intent"]["structure"] == "short_intervals"
        assert [bout["duration_sec"] for group in computed["interval_analysis"]["sets"] for bout in group["bouts"]
                ] == [pytest.approx(90, abs=10)] * 8
        assert computed["hr_pace_decoupling"] is None


@pytest.mark.parametrize(
    "metrics, source",
    [
        pytest.param({"threshold_speed": 4.0, "lthr_run": 172, "resting_hr": 48}, "threshold_speed", id="speed"),
        pytest.param({"lthr_run": 172, "resting_hr": 48}, "lthr_run", id="lthr-only"),
    ],
)
def test_a_steady_run_stores_the_fields_rule_6b_reads(transformer, metrics, source):
    """The status ladder's rule 6b, with no interval analysis stored, reads a run as reps done
    as one effort only from two stored fields the stream path alone writes: ``structure`` and
    ``upper_boundary_source`` (``execution._reps_done_as_one_effort``). A steady FIT run stores
    ``continuous`` on the anchor the detector read, threshold speed when it is on file and the
    run LTHR when it is the only anchor, and no interval analysis."""
    fit_data = _fit("running", [(600, 120, 2.5, None), (1200, 150, 3.6, None), (1200, 153, 3.6, None)])
    result = transformer.transform(_raw("running", fit_data, 145), metrics, fit_data)
    assert result.data_tier == "full"
    assert result.session_intent["structure"] == "continuous"
    assert result.session_intent["upper_boundary_source"] == source
    assert result.interval_analysis is None


def test_compute_splits_from_laps(transformer, sample_garmin_run, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_run)
    fit_data = make_run_fit_data(num_laps=10)
    computed = transformer.compute(normalized, athlete_metrics, fit_data)

    splits = computed["splits"]
    assert len(splits) == 10
    assert all(hasattr(s, "split_order") for s in splits)
    assert splits[0].split_order == 0
    assert splits[9].split_order == 9


def test_a_lap_hr_its_recorded_seconds_rule_out_reads_the_recorded_figures(
    transformer, sample_garmin_run, athlete_metrics
):
    """A lap's own message can state an average its recorded seconds rule out (the watch summed a
    different stream, or counted missing seconds as 0 bpm). Outside their lowest and highest
    reading, the lap takes the recorded average and maximum, a missing second being no reading,
    when the recorded heart rate covers at least 80 % of the lap; otherwise, and whenever the lap's
    figure is possible, the lap keeps it."""
    fit = make_run_fit_data(duration_s=1800, num_laps=3, avg_hr=150, hr_variance=5)
    fit.laps[0].avg_hr, fit.laps[0].max_hr = 95, 110  # no recorded second reads that low
    for record in fit.records[600:660]:  # a tenth of the second lap unread ...
        record.hr = None
    fit.laps[1].avg_hr = 135  # ... and its average counted it as 0 bpm
    for record in fit.records[1200:1400]:  # a third of the last lap unread: too little to stand for it
        record.hr = None
    fit.laps[2].avg_hr = 100

    def recorded(start, end):
        beats = [r.hr for r in fit.records[start:end] if r.hr]
        return round(sum(beats) / len(beats)), max(beats)

    computed = transformer.compute(transformer.normalize(sample_garmin_run), athlete_metrics, fit)
    laps = lap_splits(computed["splits"])
    assert (laps[0].avg_hr, laps[0].max_hr) == recorded(0, 600)
    assert (laps[1].avg_hr, laps[1].max_hr) == recorded(600, 1200)
    assert (laps[2].avg_hr, laps[2].max_hr) == (100, fit.laps[2].max_hr)


def test_a_possible_lap_hr_is_kept_as_the_lap_states_it(transformer, sample_garmin_run, athlete_metrics):
    fit = make_run_fit_data(duration_s=1200, num_laps=2, avg_hr=150, hr_variance=5)
    fit.laps[0].avg_hr, fit.laps[0].max_hr = 146, 160  # inside the recorded range, if not their mean
    computed = transformer.compute(transformer.normalize(sample_garmin_run), athlete_metrics, fit)
    first = lap_splits(computed["splits"])[0]
    assert (first.avg_hr, first.max_hr) == (146, 160)


# --- Compute without FIT data (fallback) ---


def test_compute_without_fit_uses_summary(transformer, sample_garmin_run, athlete_metrics):
    normalized = transformer.normalize(sample_garmin_run)
    computed = transformer.compute(normalized, athlete_metrics, fit_data=None)

    # Should still compute Load Score from avg HR
    assert computed["load_score"] is not None
    assert computed["splits"] == []


# --- Flag ---


def test_flag_uses_enum_comparison(transformer):
    """Verify the bug fix: flag() compares SportType enum, not strings."""
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 30,
        "distance_km": 500.0,  # impossibly fast
        "avg_hr": 145,
    }
    anomalies = transformer.flag(normalized, {})
    assert "unrealistic_speed" in anomalies


def test_flag_power_spikes(transformer):
    normalized = {"activity_type": SportType.BIKE, "duration_minutes": 60, "avg_hr": 140}
    computed = {"power_spikes_detected": True}
    anomalies = transformer.flag(normalized, computed)
    assert "power_spikes" in anomalies


def test_flag_hr_dropouts(transformer):
    normalized = {"activity_type": SportType.RUN, "duration_minutes": 60, "avg_hr": 145}
    computed = {"hr_dropouts_detected": True}
    anomalies = transformer.flag(normalized, computed)
    assert "hr_dropouts" in anomalies


def test_flag_np_below_avg(transformer):
    """A normalised power below the average power is impossible; three archive
    rows carry it from Garmin's normPower on paused rides (audit 2.15)."""
    normalized = {"activity_type": SportType.BIKE, "duration_minutes": 60, "avg_hr": 140, "avg_power": 230}
    impossible = {**normalized, "weighted_power": 221}
    assert "np_below_avg" in transformer.flag(impossible, {"weighted_power": 221})
    # The stored NP repaired from the stream still records that Garmin's was impossible.
    assert "np_below_avg" in transformer.flag(impossible, {"weighted_power": 240})
    assert "np_below_avg" not in transformer.flag({**normalized, "weighted_power": 245}, {"weighted_power": 245})
    assert "np_below_avg" not in transformer.flag({**normalized, "avg_power": None}, {"weighted_power": 221})
    assert transformer.flag(impossible, {"weighted_power": 221}).count("np_below_avg") == 1


def test_garmin_np_below_average_yields_to_the_stream_np(transformer, sample_garmin_bike, athlete_metrics):
    fit_data = make_bike_fit_data(avg_power=200, power_variance=30)

    impossible = {**sample_garmin_bike, "normPower": 150.0}  # avgPower is 200
    result = transformer.transform(impossible, athlete_metrics, fit_data)
    assert result.weighted_power is not None and result.weighted_power >= 200
    assert "np_below_avg" in (result.anomalies or [])

    plausible = {**sample_garmin_bike, "normPower": 215.0}
    result = transformer.transform(plausible, athlete_metrics, fit_data)
    assert result.weighted_power == 215
    assert "np_below_avg" not in (result.anomalies or [])


def test_summary_only_np_below_average_is_kept_and_flagged(transformer, sample_garmin_bike, athlete_metrics):
    """Without a stream there is nothing better than Garmin's number; the flag is
    what tells a reader the pair is inconsistent."""
    result = transformer.transform({**sample_garmin_bike, "normPower": 150.0}, athlete_metrics, fit_data=None)
    assert result.weighted_power == 150
    assert "np_below_avg" in (result.anomalies or [])


# --- Full pipeline ---


def test_full_transform_with_fit(transformer, sample_garmin_run, athlete_metrics):
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600)
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)

    assert result.sport_type == SportType.RUN
    assert result.load_score is not None
    assert result.zone_distribution is not None
    assert len(result.splits) > 0


def test_full_transform_without_fit(transformer, sample_garmin_run, athlete_metrics):
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data=None)

    assert result.sport_type == SportType.RUN
    assert result.load_score is not None
    assert result.splits == []


# --- Enrichment ---


def test_transform_enriches_splits_with_type(transformer, sample_garmin_run, athlete_metrics):
    """FIT-based activity should have split_type populated on splits when zone_sets provided."""
    from dataclasses import dataclass

    from traen.db.models import ZoneMetricType, ZoneSport

    @dataclass
    class _ZS:
        sport: ZoneSport
        metric_type: ZoneMetricType
        threshold_value: float
        zones: list

    zone_sets = [
        _ZS(
            sport=ZoneSport.RUN,
            metric_type=ZoneMetricType.HEART_RATE,
            threshold_value=172.0,
            zones=[
                {"name": "Z1", "lower": 0.0, "upper": 0.81},
                {"name": "Z2", "lower": 0.81, "upper": 0.90},
                {"name": "Z3", "lower": 0.90, "upper": 0.94},
                {"name": "Z4", "lower": 0.94, "upper": 1.0},
                {"name": "Z5a", "lower": 1.0, "upper": 1.03},
                {"name": "Z5b", "lower": 1.03, "upper": 1.06},
                {"name": "Z5c", "lower": 1.06, "upper": None},
            ],
        )
    ]
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600, num_laps=10)
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data, zone_sets=zone_sets)

    assert len(result.splits) == 10
    for split in result.splits:
        assert split.split_type is not None
        assert split.split_type in ("work", "recovery", "warmup", "cooldown", "unclassified")


def test_transform_computes_peak_powers(transformer, sample_garmin_bike, athlete_metrics):
    """FIT cycling activity should have peak power values."""
    fit_data = make_bike_fit_data(avg_power=200, power_variance=30, duration_s=3600)
    result = transformer.transform(sample_garmin_bike, athlete_metrics, fit_data)

    # With 3600s of data, 5s and 1min windows should definitely be populated
    assert result.peak_power_5s is not None
    assert result.peak_power_1min is not None
    assert result.peak_power_5s > 0
    assert result.peak_power_1min > 0
    # Peak efforts list should contain power entries
    power_efforts = [e for e in result.peak_efforts if e["effort_type"] == "power"]
    assert len(power_efforts) >= 2


def test_transform_computes_session_intent(transformer, sample_garmin_run, athlete_metrics):
    """FIT activity should return a valid session intent dict."""
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600)
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)

    assert result.session_intent is not None
    assert isinstance(result.session_intent, dict)
    assert result.session_intent["primary"] in (
        "recovery",
        "endurance",
        "vo2max",
        "threshold",
        "tempo",
        "mixed",
        "unclassified",
        "sprint",
    )
    assert "confidence" in result.session_intent
    assert "structure" in result.session_intent


# --- Data tier ---


def test_transformer_result_has_data_tier_and_load_basis():
    """TransformerResult should include data_tier and load_basis fields; no load
    derived means no basis."""
    from datetime import datetime, timezone

    from traen.enums import SportType
    from traen.transformers.base import TransformerResult

    result = TransformerResult(
        sport_type=SportType.RUN,
        started_at=datetime.now(timezone.utc),
        duration_minutes=60,
    )
    assert result.data_tier == "full"
    assert result.load_basis is None


def test_data_tier_full_with_fit(transformer, sample_garmin_run, athlete_metrics):
    """Activity with FIT data and HR stream should be tier 'full'."""
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600)
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)
    assert result.data_tier == "full"
    assert result.load_basis == LoadBasis.HR  # HR load, not measured power


def test_data_tier_partial_summary_with_hr(transformer, athlete_metrics):
    """Activity with avg_hr but no FIT data should be tier 'partial'."""
    raw = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        "averageHR": 145.0,
        "maxHR": 165.0,
    }
    result = transformer.transform(raw, athlete_metrics, fit_data=None)
    assert result.data_tier == "partial"
    assert result.load_basis == LoadBasis.HR
    assert result.load_score is not None


def test_data_tier_partial_summary_with_garmin_zones(transformer):
    """Activity with Garmin HR time-in-zone but no avg_hr should be tier 'partial'."""
    raw = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        "hrTimeInZone_1": 1200.0,
        "hrTimeInZone_2": 1800.0,
        "hrTimeInZone_3": 600.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.data_tier == "partial"


def test_data_tier_volume_only_no_hr_no_fit(transformer):
    """Activity with only duration and distance should be tier 'volume_only'."""
    raw = {
        "activityType": {"typeKey": "lap_swimming"},
        "startTimeGMT": "2026-03-19T08:00:00.0",
        "duration": 2700.0,
        "distance": 2000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.data_tier == "volume_only"
    assert result.load_basis == LoadBasis.DURATION
    assert result.load_score is not None


def test_volume_only_skips_classification(transformer):
    """Volume-only activities should have unclassified intent with confidence 0.0."""
    raw = {
        "activityType": {"typeKey": "lap_swimming"},
        "startTimeGMT": "2026-03-19T08:00:00.0",
        "duration": 2700.0,
        "distance": 2000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.session_intent["primary"] == "unclassified"
    assert result.session_intent["confidence"] == 0.0
    assert result.session_intent["structure"] is None
    assert result.session_intent["intensity_band_summary"] is None


def test_transform_without_fit_estimates_intent(transformer, sample_garmin_run, athlete_metrics):
    """Summary-only path should still produce a session_intent dict."""
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data=None)

    assert result.session_intent is not None
    assert isinstance(result.session_intent, dict)
    assert result.session_intent["primary"] in (
        "recovery",
        "endurance",
        "vo2max",
        "threshold",
        "tempo",
        "mixed",
        "unclassified",
        "sprint",
    )
    assert "confidence" in result.session_intent


# --- Duration-based load estimation (volume-only) ---


def test_duration_load_swim_1hr(transformer):
    """A 1-hour volume-only swim is the hour at the flat swim rate (E-S107)."""
    raw = {
        "activityType": {"typeKey": "lap_swimming"},
        "startTimeGMT": "2026-03-19T08:00:00.0",
        "duration": 3600.0,
        "distance": 3000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.load_score == swim_load(3600.0)
    assert result.load_basis == LoadBasis.DURATION


def test_duration_load_run_45min(transformer):
    """45-min volume-only run: (45/60) * 0.72^2 * 100 ≈ 38.9."""
    raw = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 2700.0,
        "distance": 7000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.load_score == pytest.approx(38.9, abs=0.1)
    assert result.load_basis == LoadBasis.DURATION


def test_duration_load_bike_1hr(transformer):
    """1-hour volume-only bike: (60/60) * 0.65^2 * 100 ≈ 42.3."""
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
        "distance": 25000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.load_score == pytest.approx(42.3, abs=0.1)
    assert result.load_basis == LoadBasis.DURATION


def test_duration_load_strength_uses_conservative_default(transformer):
    """Garmin strength uses the same conservative 30 TSS/h manual default."""
    raw = {
        "activityType": {"typeKey": "strength_training"},
        "startTimeGMT": "2026-03-19T07:00:00.0",
        "duration": 3600.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.data_tier == "volume_only"
    assert result.load_score == 30.0
    assert result.load_basis == LoadBasis.DURATION


def test_partial_run_without_threshold_gets_estimated_fallback(transformer):
    raw = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        "averageHR": 145.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)
    assert result.data_tier == "partial"
    assert result.load_score == pytest.approx(51.8, abs=0.1)
    assert result.load_basis == LoadBasis.DURATION


def test_swim_with_fit_without_threshold_gets_the_flat_rate(transformer):
    raw = {
        "activityType": {"typeKey": "lap_swimming"},
        "startTimeGMT": "2026-03-19T08:00:00.0",
        "duration": 3600.0,
        "distance": 3000.0,
    }
    result = transformer.transform(raw, {}, fit_data=make_run_fit_data(duration_s=3600))
    assert result.data_tier == "full"
    assert result.load_score == swim_load(3600.0)  # with or without a CSS
    assert result.load_basis == LoadBasis.DURATION


def test_missing_power_samples_keep_peak_windows_positionally_aligned(transformer, sample_garmin_bike, athlete_metrics):
    fit_data = make_bike_fit_data(avg_power=200, power_variance=0, duration_s=60)
    for i, record in enumerate(fit_data.records):
        if i % 2:
            record.power = None
    result = transformer.transform(sample_garmin_bike, athlete_metrics, fit_data)
    assert result.peak_power_1min == 100


def test_partial_tier_does_not_estimate_load(transformer, athlete_metrics):
    """Partial tier with HR should use HR-based load, not duration estimate."""
    raw = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": 3600.0,
        "distance": 10000.0,
        "averageHR": 145.0,
        "maxHR": 165.0,
    }
    result = transformer.transform(raw, athlete_metrics, fit_data=None)
    assert result.data_tier == "partial"
    assert result.load_basis == LoadBasis.HR
    assert result.load_score is not None


def test_run_gets_pace_based_load_score_without_hr():
    """Pace fallback should produce a non-None load_score when no LTHR/resting_hr is available."""
    fit = make_run_fit_data(duration_s=3600, distance_m=10000, avg_hr=145)
    transformer = GarminTransformer()
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": None,
        "max_hr": None,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }
    # No lthr_run / resting_hr so the HR-based path is skipped; pace fallback must set load_score
    result = transformer.compute(normalized, {"threshold_speed": 3.3}, fit)
    assert result["load_score"] is not None
    assert result["load_score"] > 0
    assert result["intensity_ratio"] is not None


def test_full_pipeline_volume_only_swim(transformer):
    """Full transform of a manual swim entry: volume_only tier, estimated load, unclassified intent."""
    raw = {
        "activityType": {"typeKey": "lap_swimming"},
        "startTimeGMT": "2026-04-04T07:00:00.0",
        "duration": 2700.0,  # 45 minutes
        "distance": 2000.0,
    }
    result = transformer.transform(raw, {}, fit_data=None)

    # Tier and load
    assert result.data_tier == "volume_only"
    assert result.load_basis == LoadBasis.DURATION
    assert result.load_score == swim_load(2700.0)

    # Classification bypassed
    assert result.session_intent["primary"] == "unclassified"
    assert result.session_intent["confidence"] == 0.0
    assert result.session_intent["intensity_band_summary"] is None

    # Basic fields still populated
    assert result.sport_type == SportType.SWIM
    assert result.duration_minutes == 45
    assert result.distance_km == 2.0
    assert result.avg_pace is not None  # pace computed from distance/duration

    # No splits, no peaks
    assert result.splits == []
    assert result.peak_efforts == []


def test_build_splits_from_laps_tags_stream_offset_from_timestamps():
    """stream_offset_s is the lap's wall-clock START index in the gap-filled per-second
    stream (from the lap start timestamp), NOT cumulative timer duration. On a paused
    ride the warm-up timer (600s) is shorter than its wall-clock span (900s), so later
    laps' offsets must follow their start timestamps, keeping bout windows aligned."""
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    laps = [
        FitLap(
            start=t0,
            duration_s=600,
            distance_m=None,
            avg_hr=120,
            max_hr=130,
            avg_power=160,
            avg_cadence=85,
            trigger="manual",
        ),
        FitLap(
            start=t0 + timedelta(seconds=900),
            duration_s=480,
            distance_m=None,
            avg_hr=170,
            max_hr=180,
            avg_power=299,
            avg_cadence=95,
            trigger="manual",
        ),
        FitLap(
            start=t0 + timedelta(seconds=1380),
            duration_s=120,
            distance_m=None,
            avg_hr=140,
            max_hr=150,
            avg_power=150,
            avg_cadence=80,
            trigger="manual",
        ),
    ]
    splits = _build_splits_from_laps(laps, SportType.BIKE, stream_t0=t0)
    assert [s.stream_offset_s for s in splits] == [0, 900, 1380]

    # Without stream_t0 (no timestamps), offsets are None -> cumulative-duration fallback.
    splits_no_t0 = _build_splits_from_laps(laps, SportType.BIKE)
    assert all(s.stream_offset_s is None for s in splits_no_t0)


def test_build_splits_from_laps_handles_non_datetime_lap_start():
    """Regression: fitparse leaves a lap's FIT date_time field as a raw int when the
    value is 'system time' (seconds since device boot, not wall-clock). Subtracting
    that int from a datetime stream_t0 raised
    'TypeError: unsupported operand type(s) for -: int and datetime.datetime'
    and aborted the entire sync (seen on a 2023 BIKE activity). Such a lap has no
    resolvable stream offset, so its stream_offset_s must be None -- and the rest of
    the splits must still build rather than crash."""
    t0 = datetime(2023, 4, 4, 19, 2, 17)
    laps = [
        FitLap(
            start=t0,
            duration_s=600,
            distance_m=None,
            avg_hr=120,
            max_hr=130,
            avg_power=160,
            avg_cadence=85,
            trigger="manual",
        ),
        # fitparse left this lap's start as a raw int (FIT "system time")
        FitLap(
            start=1234,
            duration_s=480,
            distance_m=None,
            avg_hr=170,
            max_hr=180,
            avg_power=299,
            avg_cadence=95,
            trigger="manual",
        ),
    ]
    splits = _build_splits_from_laps(laps, SportType.BIKE, stream_t0=t0)
    assert splits[0].stream_offset_s == 0
    assert splits[1].stream_offset_s is None


def test_paused_bike_interval_analysis_not_inverted_end_to_end():
    """End-to-end seam regression for the paused-ride work/recovery inversion.

    Drives the FULL compute() chain on a paused 4x8 bike interval ride:
    timestamp gap -> _fill_timestamp_gaps pads to wall-clock -> _build_splits_from_laps
    tags stream_offset_s -> classify_splits -> detect_bouts (offset-aligned) ->
    compute_interval_analytics. interval_analysis must report work power (299W) above
    recovery power (150W), not the inverted windows the desync used to produce.
    """
    from dataclasses import dataclass

    from traen.db.models import ZoneMetricType, ZoneSport
    from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession, _fill_timestamp_gaps

    @dataclass
    class _ZS:
        sport: ZoneSport
        metric_type: ZoneMetricType
        threshold_value: float
        zones: list

    power_zones = _ZS(
        sport=ZoneSport.BIKE,
        metric_type=ZoneMetricType.POWER,
        threshold_value=280.0,
        zones=[
            {"name": "Z1", "lower": 0.0, "upper": 0.55},
            {"name": "Z2", "lower": 0.55, "upper": 0.75},
            {"name": "Z3", "lower": 0.75, "upper": 0.90},
            {"name": "Z4", "lower": 0.90, "upper": 1.05},
            {"name": "Z5", "lower": 1.05, "upper": 1.20},
            {"name": "Z6", "lower": 1.20, "upper": None},
        ],
    )

    t0 = datetime(2026, 6, 1, 7, 0, 0)
    # (power, wall-clock seconds, is_pause). A 300s pause after warm-up emits NO records
    # (a real timestamp gap), which _fill_timestamp_gaps later pads with rest records.
    segments = [(160, 600, False), (0, 300, True)]
    for _ in range(4):
        segments += [(299, 480, False), (150, 120, False)]
    segments.append((150, 600, False))

    records = []
    wall = 0
    for power, secs, is_pause in segments:
        for _s in range(secs):
            if not is_pause:
                records.append(
                    FitRecord(
                        timestamp=t0 + timedelta(seconds=wall),
                        hr=150,
                        power=power,
                        speed=8.0,
                        cadence=90,
                        position=None,
                        altitude=100.0,
                    )
                )
            wall += 1
    records = _fill_timestamp_gaps(records)  # parse_fit pads the gap to wall-clock
    assert len(records) == 3900

    # Manual laps with REAL start timestamps; durations are timer time (warm-up excludes pause).
    lap_specs = [
        (0, 600, 160),
        (900, 480, 299),
        (1380, 120, 150),
        (1500, 480, 299),
        (1980, 120, 150),
        (2100, 480, 299),
        (2580, 120, 150),
        (2700, 480, 299),
        (3180, 120, 150),
        (3300, 600, 150),
    ]
    laps = [
        FitLap(
            start=t0 + timedelta(seconds=off),
            duration_s=dur,
            distance_m=None,
            avg_hr=150,
            max_hr=160,
            avg_power=pw,
            avg_cadence=90,
            trigger="manual",
        )
        for (off, dur, pw) in lap_specs
    ]
    fit_data = FitData(
        records=records,
        laps=laps,
        session=FitSession(sport="cycling", total_time_s=3300, total_distance_m=30000.0),
    )
    normalized = {
        "activity_type": SportType.BIKE,
        "duration_minutes": 65,
        "avg_hr": 150,
        "max_hr": 175,
        "distance_km": 30.0,
        "avg_power": 250,
        "avg_pace": None,
        "conditions": None,
    }
    athlete_metrics = {"ftp": 280, "resting_hr": 50, "max_hr": 190}

    computed = GarminTransformer().compute(normalized, athlete_metrics, fit_data, zone_sets=[power_zones])

    assert computed["splits"][1].zone_power == {"Z5": 480}
    assert computed["splits"][2].zone_power == {"Z1": 120}

    ia = computed["interval_analysis"]
    assert ia is not None, "expected interval_analysis for a 4x8 interval ride"
    work_powers = [b["avg_power"] for s in ia["sets"] for b in s["bouts"]]
    recovery_powers = [r["avg_power"] for s in ia["sets"] for r in s["recoveries"]]
    assert work_powers and all(p >= 290 for p in work_powers), (
        f"work bouts should read the 299W segments, got {work_powers}"
    )
    assert recovery_powers and all(p <= 200 for p in recovery_powers), (
        f"recoveries should read the 150W segments, got {recovery_powers}"
    )


def test_bike_splits_zonefree_when_only_another_sports_zones_exist():
    """2026-08-19 incident seam: zone_sets non-empty (swim CSS only) must not
    force a bike ride down the zoned path into all-unclassified laps — the
    per-sport selection inside classify_splits falls back to zonefree.
    """
    from dataclasses import dataclass

    from traen.db.models import ZoneMetricType, ZoneSport
    from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession

    @dataclass
    class _ZS:
        sport: ZoneSport
        metric_type: ZoneMetricType
        threshold_value: float
        zones: list

    swim_css = _ZS(
        sport=ZoneSport.SWIM,
        metric_type=ZoneMetricType.PACE,
        threshold_value=1.389,
        zones=[
            {"name": "Z1", "lower": 0.0, "upper": 0.78},
            {"name": "Z2", "lower": 0.78, "upper": 0.88},
            {"name": "Z3", "lower": 0.88, "upper": 0.94},
            {"name": "Z4", "lower": 0.94, "upper": 1.01},
            {"name": "Z5", "lower": 1.01, "upper": None},
        ],
    )

    t0 = datetime(2026, 8, 19, 17, 0, 0)
    # FTP-test-shaped ride: warmup, opener, recovery, 20-min test, cooldown.
    lap_specs = [(0, 600, 140), (600, 300, 260), (900, 300, 120), (1200, 1200, 305), (2400, 300, 100)]
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=off + s),
            hr=140,
            power=pw,
            speed=9.0,
            cadence=90,
            position=None,
            altitude=100.0,
        )
        for (off, dur, pw) in lap_specs
        for s in range(dur)
    ]
    laps = [
        FitLap(
            start=t0 + timedelta(seconds=off),
            duration_s=dur,
            distance_m=None,
            avg_hr=140,
            max_hr=165,
            avg_power=pw,
            avg_cadence=90,
            trigger="manual",
        )
        for (off, dur, pw) in lap_specs
    ]
    fit_data = FitData(
        records=records,
        laps=laps,
        session=FitSession(sport="cycling", total_time_s=2700, total_distance_m=24300.0),
    )
    normalized = {
        "activity_type": SportType.BIKE,
        "duration_minutes": 45,
        "avg_hr": 140,
        "max_hr": 165,
        "distance_km": 24.3,
        "avg_power": 210,
        "avg_pace": None,
        "conditions": None,
    }
    athlete_metrics = {"resting_hr": 50, "max_hr": 190}

    computed = GarminTransformer().compute(normalized, athlete_metrics, fit_data, zone_sets=[swim_css])

    assert [s.split_type for s in computed["splits"]] == ["warmup", "work", "recovery", "work", "cooldown"]
    # The auto-FTP gate's shape: exactly one work lap at 1200±30 s
    work_in_window = [s for s in computed["splits"] if s.split_type == "work" and abs(s.duration_seconds - 1200) <= 30]
    assert len(work_in_window) == 1


# --- Rich-sync summary extraction (2026-07 spec) ---


RICH_RUN_SUMMARY = {
    "activityType": {"typeKey": "running"},
    "startTimeGMT": "2026-05-13 07:14:09",
    "duration": 2046.0,
    "distance": 5874.0,
    "averageHR": 148,
    "maxHR": 163,
    "activityTrainingLoad": 63.41,
    "aerobicTrainingEffect": 2.6,
    "anaerobicTrainingEffect": 0.0,
    "trainingEffectLabel": "AEROBIC_BASE",
    "aerobicTrainingEffectMessage": "MAINTAINING_AEROBIC_FITNESS_1",
    "anaerobicTrainingEffectMessage": "NO_ANAEROBIC_BENEFIT_0",
    "vO2MaxValue": 49.0,
    "calories": 447.0,
    "bmrCalories": 51.0,
    "waterEstimated": 612.0,
    "avgRespirationRate": 31.84,
    "maxRespirationRate": 40.62,
    "minRespirationRate": 22.97,
    "elevationGain": 31.0,
    "elevationLoss": 29.0,
    "minElevation": 12.6,
    "maxElevation": 27.8,
    "avgElevation": 19.47,
    "avgGroundContactTime": 247.6,
    "avgGroundContactBalance": 50.42,
    "avgVerticalOscillation": 8.86,
    "avgVerticalRatio": 8.4,
    "avgStrideLength": 104.92,
    "avgGradeAdjustedSpeed": 2.884,
    "averageRunningCadenceInStepsPerMinute": 164.25,
    "maxRunningCadenceInStepsPerMinute": 171.0,
    "maxPower": 412.0,
    "maxSpeed": 3.318,
    "movingDuration": 2039.18,
    "steps": 5583,
    "moderateIntensityMinutes": 2,
    "vigorousIntensityMinutes": 31,
    "locationName": "Riverside",
    "hrTimeInZone_1": 141.312,
    "hrTimeInZone_2": 1608.0,
    "hrTimeInZone_3": 296.688,
    "powerTimeInZone_4": 1752.0,
    "splitSummaries": [{"splitType": "INTERVAL_ACTIVE", "totalAscent": 31.0}],
}


def test_rich_summary_fields_flow_to_result(transformer, athlete_metrics):
    tr = transformer.transform(RICH_RUN_SUMMARY, athlete_metrics)
    assert tr.garmin_load == 63.41
    assert tr.aerobic_te == 2.6 and tr.anaerobic_te == 0.0
    assert tr.te_label == "AEROBIC_BASE"
    assert tr.vo2max == 49.0
    assert tr.calories == 447 and tr.bmr_calories == 51
    assert tr.water_estimated_ml == 612
    assert tr.avg_respiration == 31.84 and tr.min_respiration == 22.97
    assert tr.elevation_gain_m == 31.0 and tr.elevation_loss_m == 29.0
    assert tr.avg_gct_ms == 247.6 and tr.gct_balance_pct == 50.42
    assert tr.avg_vertical_oscillation_cm == 8.86 and tr.avg_stride_length_cm == 104.92
    assert tr.avg_cadence == 164.25 and tr.max_cadence == 171.0
    assert tr.max_power_activity == 412 and tr.max_speed_ms == 3.318
    assert tr.moving_duration_s == 2039.18 and tr.steps == 5583
    assert tr.location_name == "Riverside"
    assert tr.garmin_hr_zones == {"Z1": 2.4, "Z2": 26.8, "Z3": 4.9}
    assert tr.garmin_power_zones == {"Z4": 29.2}
    assert tr.split_summaries == RICH_RUN_SUMMARY["splitSummaries"]
    assert tr.feel is None and tr.workout_rpe is None and tr.weather is None


def test_bike_cadence_source_and_missing_fields_null(transformer, athlete_metrics):
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-03-31 18:54:55",
        "duration": 2700.0,
        "averageBikingCadenceInRevPerMinute": 84.0,
        "maxBikingCadenceInRevPerMinute": 117.0,
    }
    tr = transformer.transform(raw, athlete_metrics)
    assert tr.avg_cadence == 84.0 and tr.max_cadence == 117.0
    assert tr.avg_gct_ms is None and tr.vo2max is None  # honestly absent


def test_detail_and_weather_extras(transformer, athlete_metrics):
    detail = {"summaryDTO": {"directWorkoutFeel": 75, "directWorkoutRpe": 30}}
    weather = {
        "temp": 64,
        "apparentTemp": 62,
        "dewPoint": 51,
        "relativeHumidity": 58,
        "windDirection": 230,
        "windDirectionCompassPoint": "sw",
        "windSpeed": 9,
        "windGust": None,
        "weatherTypeDTO": {"desc": "Partly Cloudy"},
    }
    tr = transformer.transform(RICH_RUN_SUMMARY, athlete_metrics, detail_data=detail, weather_data=weather)
    assert tr.feel == 75 and tr.workout_rpe == 30
    assert tr.weather["temp_c"] == 17.8
    assert tr.weather["wind_speed_ms"] == 4.0
    assert tr.weather["wind_gust_ms"] is None
    assert tr.weather["humidity_pct"] == 58
    assert tr.weather["wind_direction"] == "sw"
    assert tr.weather["description"] == "Partly Cloudy"


def test_lap_splits_carry_elevation_and_dynamics():
    from datetime import timezone

    lap = FitLap(
        start=datetime(2026, 5, 13, 7, 14, 9, tzinfo=timezone.utc),
        duration_s=341,
        distance_m=1000.0,
        avg_hr=141,
        max_hr=152,
        avg_power=297,
        avg_cadence=164,
        trigger="manual",
        max_power=351,
        total_ascent=12.0,
        total_descent=7.0,
        avg_stance_time=247.0,
        avg_vertical_oscillation=88.0,
        avg_step_length=1049.0,
        max_cadence=171,
        normalized_power=301,
    )
    (split,) = _build_splits_from_laps([lap], SportType.RUN)
    assert split.elevation_gain_m == 12.0
    assert split.elevation_loss_m == 7.0
    assert split.avg_gct_ms == 247.0
    assert split.avg_vertical_oscillation_cm == 8.8  # mm -> cm
    assert split.avg_stride_length_cm == 104.9  # mm -> cm
    assert split.max_cadence == 171
    assert split.normalized_power == 301


# --- Peak effort offsets (gap 3) ---
# Where a peak sat inside its activity is unrecoverable once the stream is gone,
# and it is what makes two peaks comparable: a 20-minute best at minute 15 and
# one at hour 3 are observations of different capacities. These assert the
# transformer captures it, on the active clock, and never invents one.


def _peak(result, *, effort_type, duration_seconds=None, distance_meters=None):
    for pe in result.peak_efforts:
        if (
            pe["effort_type"] == effort_type
            and pe.get("duration_seconds") == duration_seconds
            and pe.get("distance_meters") == distance_meters
        ):
            return pe
    raise AssertionError(
        f"no {effort_type} peak at {duration_seconds or distance_meters} in "
        f"{[(p['effort_type'], p.get('duration_seconds'), p.get('distance_meters')) for p in result.peak_efforts]}"
    )


def test_power_peak_carries_its_start_offset(transformer, sample_garmin_bike, athlete_metrics):
    fit_data = make_bike_fit_data(duration_s=1800, avg_power=200, power_variance=0)
    for i in range(900, 930):
        fit_data.records[i].power = 500

    result = transformer.transform(sample_garmin_bike, athlete_metrics, fit_data)

    peak = _peak(result, effort_type="power", duration_seconds=30)
    assert peak["value"] == 500.0
    assert peak["start_offset_s"] == 900


def test_peak_offset_counts_active_seconds_not_wall_clock(transformer, sample_garmin_bike, athlete_metrics):
    """A device pause is not preceding work, so it is not in the offset.

    This is the property that separates start_offset_s from
    ActivitySplit.stream_offset_s, which is wall-clock in the gap-filled stream.
    """
    fit_data = make_bike_fit_data(duration_s=1800, avg_power=200, power_variance=0)
    for i in range(900, 930):
        fit_data.records[i].power = 500
    paused = [replace(fit_data.records[0], power=0, is_pause=True) for _ in range(300)]
    fit_data.records[0:0] = paused

    result = transformer.transform(sample_garmin_bike, athlete_metrics, fit_data)

    peak = _peak(result, effort_type="power", duration_seconds=30)
    # 1200 samples of wall clock precede the effort; 900 seconds of work do.
    assert peak["start_offset_s"] == 900


def test_pace_peak_carries_its_start_offset(transformer, sample_garmin_run, athlete_metrics):
    """1000s slow then 1000s fast — the best 1km sits in the fast half."""
    fit_data = make_run_fit_data(duration_s=2000, distance_m=6000.0, speeds=[1.0])
    for i in range(1000, 2000):
        fit_data.records[i].speed = 5.0

    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)

    peak = _peak(result, effort_type="pace", distance_meters=1000.0)
    assert peak["value"] == 200  # 1000 m at 5 m/s
    assert peak["start_offset_s"] >= 999


def _paused_reps(make, *, reps: int, rep_s: int, pause_s: int, **channel):
    """``reps`` efforts of ``rep_s`` seconds with the watch stopped for ``pause_s`` between them."""
    fit_data = make(duration_s=reps * rep_s, **channel)
    pause = [replace(fit_data.records[0], power=0, speed=0.0, is_pause=True)] * pause_s
    records = []
    for rep in range(reps):
        records += (pause if rep else []) + fit_data.records[rep * rep_s : (rep + 1) * rep_s]
    fit_data.records = records
    return fit_data


def test_reps_with_a_paused_rest_are_timed_with_their_rests(transformer, sample_garmin_run, athlete_metrics):
    """Reps with the watch stopped on every rest once read as one long best, 5 km in 1250 s (D308)."""
    fit_data = _paused_reps(make_run_fit_data, reps=6, rep_s=260, pause_s=90, distance_m=6240.0, speeds=[4.0])

    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)

    assert _peak(result, effort_type="pace", distance_meters=1000.0)["value"] == 250
    assert _peak(result, effort_type="pace", distance_meters=5000.0)["value"] == 1250 + 4 * 90


def test_a_stop_costs_a_run_its_time_and_never_its_best(transformer, sample_garmin_run, athlete_metrics):
    """A 10 km with one stop at a light is still a 10 km, the stop in its time."""
    fit_data = _paused_reps(make_run_fit_data, reps=2, rep_s=1300, pause_s=40, distance_m=10400.0, speeds=[4.0])

    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)

    assert _peak(result, effort_type="pace", distance_meters=10000.0)["value"] == 2500 + 40


def test_a_power_window_reads_a_pause_as_no_power(transformer, sample_garmin_bike, athlete_metrics):
    """Two 10-minute efforts with a paused rest are no 20-minute effort at their power, and the second
    one's offset counts the timer, not the rest."""
    fit_data = _paused_reps(make_bike_fit_data, reps=2, rep_s=600, pause_s=300, avg_power=280, power_variance=0)
    for record in fit_data.records[900:]:
        record.power = 300

    result = transformer.transform(sample_garmin_bike, athlete_metrics, fit_data)

    assert result.peak_power_20min == round((300 * 280 + 600 * 300) / 1200)
    five = _peak(result, effort_type="power", duration_seconds=300)
    assert (five["value"], five["start_offset_s"]) == (300.0, 600)


def test_a_pause_never_makes_a_power_window(transformer, sample_garmin_bike, athlete_metrics):
    """A 40-minute ride with a long stop holds no 60-minute best, nor does a stop after the meter died."""
    stopped = _paused_reps(make_bike_fit_data, reps=2, rep_s=1200, pause_s=1500, avg_power=250, power_variance=0)
    result = transformer.transform(sample_garmin_bike, athlete_metrics, stopped)
    assert {e["duration_seconds"] for e in result.peak_efforts} == {5, 30, 60, 180, 300, 720, 1200}

    dead_meter = _paused_reps(make_bike_fit_data, reps=2, rep_s=1300, pause_s=1300, avg_power=250, power_variance=0)
    for record in dead_meter.records[600:]:
        record.power = 0 if record.is_pause else None
    result = transformer.transform(sample_garmin_bike, athlete_metrics, dead_meter)
    assert (result.peak_power_5min, result.peak_power_20min) == (250, None)


def test_no_stream_produces_no_peak_efforts_and_therefore_no_offsets(transformer, sample_garmin_run, athlete_metrics):
    """Absent must stay absent: a summary-only sync fabricates no position.

    The capability ledger reads a NULL offset as UNKNOWN prior work, which is
    the honest answer; a zero would assert the effort was fresh.
    """
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data=None)
    assert result.peak_efforts == []


# --- Session-intent ownership + the ONE whole-session intensity ratio (audit 2026-09-02, §2.2/§2.7) ---


def _run_with_warmup(*, warmup_s: int, warmup_speed: float, main_s: int, main_speed: float, hr: int = 150) -> FitData:
    """A run that starts slow, then holds one steady effort — one work bout after a stream-detected warm-up."""
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    speeds = [warmup_speed] * warmup_s + [main_speed] * main_s
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=i), hr=hr, power=None, speed=s, cadence=170, position=None, altitude=None
        )
        for i, s in enumerate(speeds)
    ]
    session = FitSession(sport="running", total_time_s=len(speeds), total_distance_m=sum(speeds))
    return FitData(records=records, laps=[], session=session)


def test_a_detected_warmup_is_stripped_from_the_work_portion_and_the_label_reads_the_one_bout(transformer):
    """Audit §2.2. A 5 min jog then 40 min at 0.85 of threshold pace: the detector strips
    the jog as warm-up and finds ONE work bout, which the band reader reads in the run's Z2
    (session stimulus W4a: 0.85 is Z2, endurance; the generic ratio table before it read
    'tempo'). The warm-up moves the work-portion figure only, never who labels the session."""
    fit_data = _run_with_warmup(warmup_s=300, warmup_speed=2.6, main_s=2400, main_speed=3.4)
    metrics = {"threshold_speed": 4.0, "lthr_run": 175, "resting_hr": 50}
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 45,
        "duration_seconds": 2700.0,
        "avg_hr": 150,
        "max_hr": 160,
        "distance_km": 8.94,
        "avg_power": None,
        "avg_pace": "5:02",
        "conditions": None,
    }

    computed = transformer.compute(normalized, metrics, fit_data)

    intent = computed["session_intent"]
    assert intent["primary"] == "endurance"
    assert intent["label_source"] == "bands"
    assert intent["structure"] == "continuous"
    assert intent["intensity_band_summary"]["endurance"] == pytest.approx(40.0, abs=0.5)
    # The warm-up WAS detected and stripped from the work-portion figure only.
    assert intent["work_portion_s"] == 2400
    assert intent["work_intensity_ratio"] == pytest.approx(3.4 / 4.0, abs=0.001)
    assert intent["work_intensity_basis"] == "avg_speed/threshold_speed"
    # intensity_ratio stays the whole session: (300 x 2.6 + 2400 x 3.4) / 2700 / 4.0.
    assert computed["intensity_ratio"] == pytest.approx(3.3111 / 4.0, abs=0.001)
    assert intent["intensity_ratio_basis"] == "avg_speed/threshold_speed"  # item 29d, E-S161


def test_short_reps_above_threshold_read_vo2max_by_band(transformer):
    """Eight 45 s reps above threshold after a jog: the detector isolates eight work periods and
    the bands read them vo2max (an archetype k-NN called such reps 'sprint' until W4d)."""
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    speeds = [2.6] * 300
    for _ in range(8):
        speeds += [4.6] * 45 + [2.0] * 120
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=i), hr=165, power=None, speed=s, cadence=180, position=None, altitude=None
        )
        for i, s in enumerate(speeds)
    ]
    fit_data = FitData(
        records=records,
        laps=[],
        session=FitSession(sport="running", total_time_s=len(speeds), total_distance_m=sum(speeds)),
    )
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": len(speeds) // 60,
        "duration_seconds": float(len(speeds)),
        "avg_hr": 165,
        "max_hr": 185,
        "distance_km": round(sum(speeds) / 1000, 2),
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }

    computed = transformer.compute(normalized, {"threshold_speed": 4.0, "lthr_run": 175, "resting_hr": 50}, fit_data)

    intent = computed["session_intent"]
    assert intent["primary"] == "vo2max"
    assert intent["label_source"] == "bands"
    assert intent["structure"] == "short_intervals"


def _steady_run(*, seconds: int, speed: float, stop_at: int | None = None, stop_s: int = 40, hr: int = 150) -> FitData:
    """One steady effort from the first second — optionally interrupted by a standing stop
    (``stop_s`` seconds at 0 m/s with the watch still recording) ``stop_at`` seconds in."""
    speeds = [speed] * seconds
    if stop_at is not None:
        speeds[stop_at : stop_at + stop_s] = [0.0] * stop_s
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=i),
            hr=hr,
            power=None,
            speed=s,
            cadence=170 if s else 0,
            position=None,
            altitude=None,
        )
        for i, s in enumerate(speeds)
    ]
    session = FitSession(sport="running", total_time_s=seconds, total_distance_m=sum(speeds))
    return FitData(records=records, laps=[], session=session)


def _normalized_run(fit_data: FitData, *, hr: int = 150) -> dict:
    seconds = len(fit_data.records)
    distance_m = sum(r.speed or 0.0 for r in fit_data.records)
    pace_s = seconds / (distance_m / 1000)
    return {
        "activity_type": SportType.RUN,
        "duration_minutes": round(seconds / 60),
        "duration_seconds": float(seconds),
        "avg_hr": hr,
        "max_hr": hr + 10,
        "distance_km": round(distance_m / 1000, 2),
        "avg_power": None,
        "avg_pace": f"{int(pace_s // 60)}:{int(pace_s % 60):02d}",
        "conditions": None,
    }


def test_one_standing_stop_does_not_move_a_steady_runs_label(transformer):
    """Reviewer probe on audit §2.2. 92 min at 0.86 of threshold pace is 'endurance' by band
    (0.86 is the run's Z2 since session stimulus W4a; the generic table read it 'tempo'). One
    40 s standing stop at minute 50 splits it into two work bouts with 0.7 % recovery between
    them — a stop, not a structure — and the label must not move."""
    metrics = {"threshold_speed": 4.0, "lthr_run": 175, "resting_hr": 50}
    steady = _steady_run(seconds=5520, speed=3.44)
    stopped = _steady_run(seconds=5520, speed=3.44, stop_at=3000, stop_s=40)

    uninterrupted = transformer.compute(_normalized_run(steady), metrics, steady)["session_intent"]
    interrupted = transformer.compute(_normalized_run(stopped), metrics, stopped)["session_intent"]

    assert uninterrupted["primary"] == "endurance"
    assert uninterrupted["label_source"] == "bands"
    assert (interrupted["primary"], interrupted["label_source"]) == ("endurance", "bands")
    # The detector split the run, and the bands read both bouts in Z2.
    assert interrupted["intensity_band_summary"]["endurance"] == pytest.approx(5480 / 60, abs=0.5)
    # Nor is it two reps: the structure stays one effort, so its decoupling stands (D163).
    assert interrupted["structure"] == "continuous"


def _interval_run(
    *, count: int, work_s: int, work_speed: float, jog_s: int, jog_speed: float, threshold_speed: float = 4.0
) -> FitData:
    """A 5 min jog, ``count`` reps of ``work_s`` at ``work_speed`` with ``jog_s`` at ``jog_speed``
    between them, a 5 min cool-down. HR follows the pace so the HR-based load is plausible."""
    speeds = [0.65 * threshold_speed] * 300
    for _ in range(count):
        speeds += [work_speed] * work_s + [jog_speed] * jog_s
    speeds += [0.60 * threshold_speed] * 300
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=i),
            hr=int(min(185, 100 + 55 * s / threshold_speed)),
            power=None,
            speed=s,
            cadence=175,
            position=None,
            altitude=None,
        )
        for i, s in enumerate(speeds)
    ]
    session = FitSession(sport="running", total_time_s=len(speeds), total_distance_m=sum(speeds))
    return FitData(records=records, laps=[], session=session)


def test_cruise_intervals_with_short_jogs_read_threshold_by_band(transformer):
    """Round-2 review probe on audit §2.2. 4 x 8 min at 1.02 of threshold pace with 60 s jogs:
    near-threshold work by band (0.95–1.05 -> 'threshold'). The recovery is 9.4 % of the work,
    under the rest-fraction floor, and a planned threshold session must still read as executed
    threshold (an archetype k-NN called it 'vo2max' until W4d)."""
    metrics = {"threshold_speed": 4.0, "lthr_run": 175, "resting_hr": 50}
    fit_data = _interval_run(count=4, work_s=480, work_speed=4.08, jog_s=60, jog_speed=2.2)

    intent = transformer.compute(_normalized_run(fit_data), metrics, fit_data)["session_intent"]

    assert intent["primary"] == "threshold"
    assert intent["label_source"] == "bands"
    assert intent["structure"] == "long_intervals"
    assert intent["intensity_band_summary"]["near_threshold"] == pytest.approx(32.0, abs=0.5)


def test_bike_intensity_ratio_is_whole_session_np_over_ftp_and_the_main_set_travels_in_the_intent(transformer):
    """Audit §2.7. FTP-test-shaped ride with manual laps (warm-up, opener, recovery, 20 min
    test, cool-down): `intensity_ratio` is NP / FTP over the WHOLE ride; the warm-up- and
    cool-down-stripped mean the classifier works from is `session_intent.work_intensity_ratio`
    with its basis — not written over the column, as it was until 2026-09-02."""
    t0 = datetime(2026, 8, 19, 17, 0, 0)
    lap_specs = [(0, 600, 140), (600, 300, 260), (900, 300, 120), (1200, 1200, 305), (2400, 300, 100)]
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=off + s),
            hr=140,
            power=pw,
            speed=9.0,
            cadence=90,
            position=None,
            altitude=100.0,
        )
        for (off, dur, pw) in lap_specs
        for s in range(dur)
    ]
    laps = [
        FitLap(
            start=t0 + timedelta(seconds=off),
            duration_s=dur,
            distance_m=None,
            avg_hr=140,
            max_hr=165,
            avg_power=pw,
            avg_cadence=90,
            trigger="manual",
        )
        for (off, dur, pw) in lap_specs
    ]
    fit_data = FitData(
        records=records, laps=laps, session=FitSession(sport="cycling", total_time_s=2700, total_distance_m=24300.0)
    )
    normalized = {
        "activity_type": SportType.BIKE,
        "duration_minutes": 45,
        "duration_seconds": 2700.0,
        "avg_hr": 140,
        "max_hr": 165,
        "distance_km": 24.3,
        "avg_power": 210,
        "avg_pace": None,
        "conditions": None,
    }

    computed = transformer.compute(normalized, {"ftp": 280, "resting_hr": 50}, fit_data)

    np_whole_ride = _compute_weighted_power([r.power for r in records])
    assert computed["weighted_power"] == np_whole_ride
    assert computed["intensity_ratio"] == pytest.approx(np_whole_ride / 280, abs=0.001)
    assert computed["load_score"] == pytest.approx((2700 / 3600) * (np_whole_ride / 280) ** 2 * 100, abs=0.1)
    intent = computed["session_intent"]
    # Warm-up lap (600 s) and cool-down lap (300 s) stripped: (300x260 + 300x120 + 1200x305) / 1800 / 280.
    assert intent["work_portion_s"] == 1800
    assert intent["work_intensity_ratio"] == pytest.approx(266.67 / 280, abs=0.001)
    assert intent["work_intensity_basis"] == "avg_power/ftp"
    assert intent["work_intensity_ratio"] != computed["intensity_ratio"]
    # The whole-session ratio is the ride's NP over FTP, and says so (item 29d, E-S161).
    assert intent["intensity_ratio_basis"] == "np/ftp"
    assert intent["label_source"] == "bands"  # two work laps: the detector split the ride


def test_run_intensity_ratio_is_pace_based_when_a_threshold_pace_exists_even_with_hr(transformer, sample_garmin_run):
    """Audit §2.7. Output over threshold first: a run with HR AND a threshold pace reads
    avg speed / threshold speed; load is pace-first too (D3), with the HR load kept beside it."""
    fit_data = make_run_fit_data(avg_hr=145, duration_s=3600, distance_m=10000.0)  # 2.78 m/s
    normalized = transformer.normalize(sample_garmin_run)

    computed = transformer.compute(normalized, {"lthr_run": 172, "resting_hr": 48, "threshold_speed": 3.5}, fit_data)

    assert computed["intensity_ratio"] == pytest.approx(2.78 / 3.5, abs=0.001)  # not 145 / 172
    assert computed["hr_load_score"] == _compute_hr_load_score([r.hr for r in fit_data.records], 172, 48)
    assert computed["load_basis"] == LoadBasis.PACE


def test_summary_run_intensity_ratio_is_pace_based_when_a_threshold_pace_exists(transformer):
    """The summary-only path follows the same rule: 6:00/km = 2.778 m/s over 3.5 m/s."""
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": 60,
        "avg_hr": 145,
        "max_hr": 165,
        "distance_km": 10.0,
        "avg_power": None,
        "avg_pace": "6:00",
        "conditions": None,
    }

    computed = transformer.compute(normalized, {"lthr_run": 172, "resting_hr": 48, "threshold_speed": 3.5}, None)

    assert computed["intensity_ratio"] == pytest.approx(2.7778 / 3.5, abs=0.001)
    assert computed["load_score"] == pytest.approx((2.7778 / 3.5) ** 2 * 100, abs=0.1)  # pace first (D3)
    assert computed["load_basis"] == LoadBasis.PACE
    assert computed["hr_load_score"] is not None and computed["hr_load_score"] > 0  # the HR load beside it


def test_swim_has_no_whole_session_intensity_ratio_but_the_intent_carries_the_main_set(transformer):
    """A swim never gets an `intensity_ratio` (the per-second swim speed stream is the least
    trustworthy signal ingested); the CSS-relative main-set figure still reaches the payload."""
    t0 = datetime(2026, 6, 1, 7, 0, 0)
    records = [
        FitRecord(
            timestamp=t0 + timedelta(seconds=i),
            hr=None,
            power=None,
            speed=1.3,
            cadence=None,
            position=None,
            altitude=None,
        )
        for i in range(1200)
    ]
    fit_data = FitData(
        records=records, laps=[], session=FitSession(sport="swimming", total_time_s=1200, total_distance_m=1560.0)
    )
    normalized = {
        "activity_type": SportType.SWIM,
        "duration_minutes": 20,
        "duration_seconds": 1200.0,
        "avg_hr": None,
        "max_hr": None,
        "distance_km": 1.56,
        "avg_power": None,
        "avg_pace": None,
        "conditions": None,
    }

    computed = transformer.compute(normalized, {"css": 1.389}, fit_data)

    assert computed["intensity_ratio"] is None
    intent = computed["session_intent"]
    assert "intensity_ratio_basis" not in intent  # no ratio, no basis (item 29d)
    assert intent["work_intensity_ratio"] == pytest.approx(1.3 / 1.389, abs=0.001)
    assert intent["work_intensity_basis"] == "avg_speed/css"


def _smart_recorded(fit_data, every: int = 2):
    """Mark every `every`-th record as gap-fill interpolation, as parse_fit would."""
    for i, rec in enumerate(fit_data.records):
        rec.is_interpolated = bool(i % every)
    fit_data.interpolated_seconds = sum(1 for r in fit_data.records if r.is_interpolated)
    return fit_data


def test_smart_recording_peaks_fall_back_to_the_larger_garmin_summary_value(
    transformer, sample_garmin_bike, athlete_metrics
):
    """Half the stream interpolated flattens the short windows; the summary
    columns take the larger of the stream peak and Garmin's maxAvgPower_N,
    while peak_efforts stay stream-derived (they carry a start offset)."""
    fit_data = _smart_recorded(make_bike_fit_data(duration_s=1800, avg_power=200, power_variance=0))
    raw = {**sample_garmin_bike, "maxAvgPower_5": 610.0, "maxAvgPower_60": 250.0, "maxAvgPower_300": 150.0}

    result = transformer.transform(raw, athlete_metrics, fit_data)

    assert result.peak_power_5s == 610
    assert result.peak_power_1min == 250
    assert result.peak_power_5min == 200  # the stream stands where it is the larger
    assert result.peak_power_20min == 200  # no summary value: the stream
    assert _peak(result, effort_type="power", duration_seconds=5)["value"] == 200.0


def test_a_paused_recording_never_takes_garmins_own_peak(transformer, sample_garmin_bike, athlete_metrics):
    """Garmin's maxAvgPower_N may leave out the pause the stream's windows count (D308)."""
    fit_data = _smart_recorded(
        _paused_reps(make_bike_fit_data, reps=2, rep_s=900, pause_s=60, avg_power=200, power_variance=0)
    )

    result = transformer.transform({**sample_garmin_bike, "maxAvgPower_1200": 260.0}, athlete_metrics, fit_data)

    assert result.peak_power_5min == 200
    assert result.peak_power_20min == round(200 * 1140 / 1200)


def test_one_hz_recording_keeps_the_stream_peaks_over_a_higher_summary_value(
    transformer, sample_garmin_bike, athlete_metrics
):
    fit_data = make_bike_fit_data(duration_s=1800, avg_power=200, power_variance=0)  # nothing interpolated
    raw = {**sample_garmin_bike, "maxAvgPower_5": 610.0}

    result = transformer.transform(raw, athlete_metrics, fit_data)

    assert result.peak_power_5s == 200


def test_light_interpolation_is_not_material(transformer, sample_garmin_bike, athlete_metrics):
    """A 1 Hz file with a few dropped seconds (here 5 %) keeps its stream peaks."""
    fit_data = make_bike_fit_data(duration_s=1800, avg_power=200, power_variance=0)
    for i, rec in enumerate(fit_data.records):
        rec.is_interpolated = i % 20 == 0
    fit_data.interpolated_seconds = 90
    raw = {**sample_garmin_bike, "maxAvgPower_5": 610.0}

    result = transformer.transform(raw, athlete_metrics, fit_data)

    assert result.peak_power_5s == 200


# ---------------------------------------------------------------------------
# #319 — pool lengths become splits after the laps; the two dynamics channels
# ---------------------------------------------------------------------------


def _pool_swim_fit_data(*, with_lengths: bool) -> FitData:
    """600 s in a 25 m pool at 1.1 m/s: two laps and, when asked, ten FIT
    lengths — two sets of four swum lengths, each followed by a rest at the wall."""
    start = datetime(2026, 9, 1, 6, 30, tzinfo=timezone.utc)
    records = [
        FitRecord(timestamp=start + timedelta(seconds=i), hr=135 + (i % 5), power=None,
                  speed=1.1, cadence=None, position=None, altitude=None)
        for i in range(600)
    ]
    laps = [
        FitLap(start=start, duration_s=300, distance_m=330.0, avg_hr=136, max_hr=142,
               avg_power=None, avg_cadence=None, trigger="manual"),
        FitLap(start=start + timedelta(seconds=300), duration_s=300, distance_m=330.0, avg_hr=138,
               max_hr=144, avg_power=None, avg_cadence=None, trigger="manual"),
    ]
    lengths: list[FitLength] = []
    if with_lengths:
        t = 0
        for _set in range(2):
            for _ in range(4):
                lengths.append(FitLength(
                    start=start + timedelta(seconds=t), duration_s=30.0,
                    length_type="active", swim_stroke="freestyle", stroke_count=20,
                ))
                t += 30
            lengths.append(FitLength(
                start=start + timedelta(seconds=t), duration_s=20.0,
                length_type="idle", swim_stroke=None, stroke_count=None,
            ))
            t += 20
    session = FitSession(sport="swimming", total_time_s=600, total_distance_m=660.0, pool_length_m=25.0)
    return FitData(records=records, laps=laps, session=session, lengths=lengths)


_POOL_SWIM_RAW = {
    "activityId": 319,
    "activityType": {"typeKey": "lap_swimming"},
    "startTimeGMT": "2026-09-01T06:30:00.0",
    "duration": 600.0,
    "distance": 660.0,
    "averageHR": 137.0,
    "maxHR": 144.0,
}


def test_pool_swim_lengths_become_one_split_each_after_the_laps(transformer):
    """The measurable claim (#319): a pool-swim FIT with lengths yields one
    split per length — after the laps, which keep their positions."""
    result = transformer.transform(_POOL_SWIM_RAW, {"css": 1.2}, _pool_swim_fit_data(with_lengths=True))

    laps, lengths = lap_splits(result.splits), length_splits(result.splits)
    assert len(laps) == 2 and len(lengths) == 10
    assert [s.split_order for s in laps] == [0, 1]
    assert [s.split_order for s in lengths] == list(range(2, 12))
    swum = [s for s in lengths if s.split_type == LENGTH_SPLIT_TYPE]
    rests = [s for s in lengths if s.split_type == LENGTH_IDLE_SPLIT_TYPE]
    assert len(swum) == 8 and len(rests) == 2
    assert all(s.distance_meters == 25.0 and s.stroke_count == 20 and s.swim_stroke == "freestyle" for s in swum)
    assert all(s.duration_seconds == 30 and s.avg_pace == "20:00" for s in swum)  # 30 s per 25 m
    assert all(s.distance_meters is None and s.stroke_count is None and s.swim_stroke is None for s in rests)
    assert all(s.duration_seconds == 20 and s.lap_trigger is None for s in rests)
    # Positioned in the stream exactly as a lap is: the fifth length (the
    # first rest) starts at 120 s.
    assert lengths[4].stream_offset_s == 120
    # A length never receives a lap classification or a per-lap zone split.
    assert all(s.dominant_zone is None and s.zone_hr is None for s in lengths)


def test_lengths_do_not_change_the_lap_based_answers(transformer):
    """Every lap consumer runs over the laps alone: the same swim with and
    without its lengths gives the same laps, title, intent, classification and
    per-lap zones."""
    metrics = {"css": 1.2, "lthr": 165, "resting_hr": 50}
    with_lengths = transformer.transform(_POOL_SWIM_RAW, metrics, _pool_swim_fit_data(with_lengths=True))
    without = transformer.transform(_POOL_SWIM_RAW, metrics, _pool_swim_fit_data(with_lengths=False))

    assert length_splits(without.splits) == [] and len(length_splits(with_lengths.splits)) == 10
    assert lap_splits(with_lengths.splits) == lap_splits(without.splits)
    assert with_lengths.interval_summary == without.interval_summary
    assert with_lengths.session_intent == without.session_intent
    assert with_lengths.interval_analysis == without.interval_analysis
    assert with_lengths.load_score == without.load_score
    assert with_lengths.hr_pace_decoupling == without.hr_pace_decoupling
    assert with_lengths.zone_distribution == without.zone_distribution


def test_a_length_without_a_pool_length_carries_no_distance(transformer):
    """The message has no distance of its own; without the session's pool
    length the strokes are still the strokes and the distance is honestly None."""
    fit = _pool_swim_fit_data(with_lengths=True)
    fit.session.pool_length_m = None
    result = transformer.transform(_POOL_SWIM_RAW, {}, fit)
    swum = [s for s in length_splits(result.splits) if s.split_type == LENGTH_SPLIT_TYPE]
    assert swum and all(s.distance_meters is None and s.avg_pace is None for s in swum)
    assert all(s.stroke_count == 20 for s in swum)


def test_the_two_dynamics_channels_reach_the_stream_after_transform(transformer, sample_garmin_run, athlete_metrics):
    """`stance_time_balance` and `vertical_ratio` were parsed into FitRecord
    and dropped before the stream; now they are channels, beside a derived
    grade and the interpolation count."""
    fit_data = make_run_fit_data(avg_hr=145, duration_s=600)
    for i, r in enumerate(fit_data.records):
        r.stance_time_balance = 49.4 + (i % 2) * 0.4
        r.vertical_ratio = 8.6
        r.altitude = 50.0 + 0.05 * i
    result = transformer.transform(sample_garmin_run, athlete_metrics, fit_data)
    payload = result.stream_payload
    assert payload.channels["stance_time_balance"][0] == pytest.approx(49.56, abs=0.01)
    assert payload.channels["vertical_ratio"][0] == pytest.approx(8.6)
    assert "grade" in payload.channels
    assert payload.interpolated_seconds == 0


def test_a_two_rep_sweet_spot_ride_has_its_reps_and_no_decoupling(transformer):
    """WORKLOG D163. 12 min warm-up, 2 x 18 min at 0.88 FTP with a 5 min spin, 5 min cool-down,
    no laps and no watch steps: the interval analysis holds the two reps, and no decoupling is read
    across the recovery. Before, the two bouts made the ride ``continuous``: no reps, and a
    decoupling over the whole work portion, recovery included."""
    ftp = 300
    shape = [(720, 160, 120), (1080, 264, 163), (300, 165, 142), (1080, 264, 165), (300, 150, 125)]
    t0 = datetime(2026, 11, 18, 17, 0, 0)
    records, second = [], 0
    for seconds, watts, hr in shape:
        for _ in range(seconds):
            records.append(
                FitRecord(
                    timestamp=t0 + timedelta(seconds=second),
                    hr=hr,
                    power=watts,
                    speed=9.5,
                    cadence=85,
                    position=None,
                    altitude=None,
                )
            )
            second += 1
    session = FitSession(sport="cycling", total_time_s=second, total_distance_m=9.5 * second)
    fit_data = FitData(records=records, laps=[], session=session)
    normalized = {
        "activity_type": SportType.BIKE,
        "duration_minutes": round(second / 60),
        "duration_seconds": float(second),
        "avg_hr": 149,
        "max_hr": 171,
        "distance_km": round(9.5 * second / 1000, 2),
        "avg_power": 219,
        "avg_pace": None,
        "conditions": None,
    }

    computed = transformer.compute(normalized, {"ftp": ftp, "resting_hr": 50}, fit_data)

    assert computed["session_intent"]["structure"] == "long_intervals"
    reps = [bout for interval_set in computed["interval_analysis"]["sets"] for bout in interval_set["bouts"]]
    assert [round(bout["duration_sec"] / 60) for bout in reps] == [18, 18]
    assert computed["hr_pace_decoupling"] is None


def test_an_unmeasured_load_never_decides_a_label(transformer, monkeypatch):
    """D-6, E-S156: a 45 min ride with no power and its strap reading 70 % of the timer has no
    measured load (the HR load needs 80 %), so it stores the duration fallback. The volume gate
    reads none in its place, so the label is the same whether the fallback is applied before the
    label or after it."""
    from tests.traen.transformers import fit_factory as ff
    from traen.transformers import garmin
    from traen.transformers.fit_parser import parse_fit

    shape = ff.ride_with_strap_dropouts(timer_s=2700, dropouts=[(1890, 810)])
    metrics = {"lthr_bike": 165, "resting_hr": 50}

    def computed():
        fit_data = parse_fit(shape.fit_bytes)
        return transformer.compute(transformer.normalize(shape.listing), metrics, fit_data)

    after = computed()
    assert after["load_basis"] == LoadBasis.DURATION
    stream_load = garmin._stream_load
    monkeypatch.setattr(
        garmin, "_stream_load",
        lambda sport_type, normalized, *a: garmin._with_duration_fallback(
            stream_load(sport_type, normalized, *a), normalized, sport_type
        ),
    )
    before = computed()
    assert before["session_intent"] == after["session_intent"]
