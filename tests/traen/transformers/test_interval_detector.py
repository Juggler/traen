"""Tests for zone-based interval detection and split classification."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from traen.db.models import ZoneMetricType, ZoneSport
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import detect_bouts
from traen.transformers.interval_detector import classify_splits, classify_splits_zonefree
from traen.transformers.threshold_resolver import ResolvedThresholds
from traen.zone_defaults import BIKE_HR_DEFAULTS, RUN_HR_DEFAULTS

# --- Fake zone set (duck-types the TrainingZones view for classify_splits) ---


@dataclass
class FakeZoneSet:
    sport: ZoneSport
    metric_type: ZoneMetricType
    threshold_value: float
    zones: list[dict]


# Standard HR zones (threshold 165 bpm), a run's set. Zone selection is sport-scoped, so
# bike tests use BIKE_HR_ZONES, and a sport without zones of its own reads none.
HR_ZONES = FakeZoneSet(
    sport=ZoneSport.RUN,
    metric_type=ZoneMetricType.HEART_RATE,
    threshold_value=165.0,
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

BIKE_HR_ZONES = replace(HR_ZONES, sport=ZoneSport.BIKE)

# Standard power zones (FTP 280W)
POWER_ZONES = FakeZoneSet(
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

# Standard pace zones (threshold 3.704 m/s = 4:30/km = 270 sec/km → 1000/270 ≈ 3.704)
PACE_ZONES = FakeZoneSet(
    sport=ZoneSport.RUN,
    metric_type=ZoneMetricType.PACE,
    threshold_value=3.704,
    zones=[
        {"name": "Z1", "lower": 0.0, "upper": 0.78},
        {"name": "Z2", "lower": 0.78, "upper": 0.88},
        {"name": "Z3", "lower": 0.88, "upper": 0.94},
        {"name": "Z4", "lower": 0.94, "upper": 1.01},
        {"name": "Z5a", "lower": 1.01, "upper": 1.03},
        {"name": "Z5b", "lower": 1.03, "upper": 1.11},
        {"name": "Z5c", "lower": 1.11, "upper": None},
    ],
)

# Swim CSS zones (threshold 1.389 m/s = 12:00/km ≈ 1:12/100m), same bands as pace
CSS_ZONES = replace(PACE_ZONES, sport=ZoneSport.SWIM, threshold_value=1.389)


class TestZoneResolution:
    """Test that dominant_zone is correctly assigned from zone boundaries."""

    def test_hr_zone_resolution(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120),  # 0.73 -> Z1
            SplitResult(split_order=1, duration_seconds=300, avg_hr=156),  # 0.945 -> Z4
            SplitResult(split_order=2, duration_seconds=300, avg_hr=175),  # 1.06 -> Z5c
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].dominant_zone == "Z1"
        assert classified[1].dominant_zone == "Z4"
        assert classified[2].dominant_zone == "Z5c"

    def test_power_zone_resolution_bike(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_power=140),  # 0.50 -> Z1
            SplitResult(split_order=1, duration_seconds=300, avg_power=260),  # 0.93 -> Z4
            SplitResult(split_order=2, duration_seconds=300, avg_power=350),  # 1.25 -> Z6
        ]
        classified = classify_splits(splits, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        assert classified[0].dominant_zone == "Z1"
        assert classified[1].dominant_zone == "Z4"
        assert classified[2].dominant_zone == "Z6"

    def test_pace_zone_resolution_run(self):
        """Pace 5:30/km = 330 sec/km. Speed = 1000/330 = 3.03. Threshold speed = 1000/270 = 3.70. Ratio = 0.82 -> Z2."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_pace="5:30"),  # ratio 0.82 -> Z2
            SplitResult(
                split_order=1, duration_seconds=300, avg_pace="4:20"
            ),  # 260 s/km, speed 3.85, ratio 1.04 -> Z5b
            SplitResult(
                split_order=2, duration_seconds=300, avg_pace="3:40"
            ),  # 220 s/km, speed 4.55, ratio 1.23 -> Z5c
        ]
        classified = classify_splits(splits, SportType.RUN, [PACE_ZONES, HR_ZONES])
        assert classified[0].dominant_zone == "Z2"
        assert classified[1].dominant_zone == "Z5b"
        assert classified[2].dominant_zone == "Z5c"

    def test_top_zone_unbounded(self):
        """Values above the highest zone lower bound should match the top zone."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=200),  # 1.21 -> Z5c (upper=None)
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].dominant_zone == "Z5c"


class TestMetricPriority:
    """Test that the preferred metric is used, with HR as fallback."""

    def test_bike_prefers_power_over_hr(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_power=300, avg_hr=120),  # power 1.07 -> Z5
            SplitResult(split_order=1, duration_seconds=300, avg_power=140, avg_hr=175),  # power 0.50 -> Z1
        ]
        classified = classify_splits(splits, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        # Should use power, not HR
        assert classified[0].dominant_zone == "Z5"
        assert classified[1].dominant_zone == "Z1"

    def test_bike_falls_back_to_hr_when_power_missing(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_power=None, avg_hr=175),  # HR 1.06 -> Z5c
        ]
        classified = classify_splits(splits, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        assert classified[0].dominant_zone == "Z5c"

    def test_run_prefers_pace_over_hr(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_pace="4:20", avg_hr=120),  # pace ratio 1.04 -> Z5b
        ]
        classified = classify_splits(splits, SportType.RUN, [PACE_ZONES, HR_ZONES])
        assert classified[0].dominant_zone == "Z5b"

    def test_run_falls_back_to_hr_when_pace_missing(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_pace=None, avg_hr=175),  # HR 1.06 -> Z5c
        ]
        classified = classify_splits(splits, SportType.RUN, [PACE_ZONES, HR_ZONES])
        assert classified[0].dominant_zone == "Z5c"


class TestSplitTypeDerivation:
    """Test that split_type is correctly derived from dominant_zone + position."""

    def test_classic_interval_session(self):
        """Warmup -> work -> recovery -> work -> recovery -> work -> cooldown."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120),  # Z1 first -> warmup
            SplitResult(split_order=1, duration_seconds=180, avg_hr=170),  # Z5a -> work
            SplitResult(split_order=2, duration_seconds=120, avg_hr=130),  # Z1 between work -> recovery
            SplitResult(split_order=3, duration_seconds=180, avg_hr=172),  # Z5b -> work
            SplitResult(split_order=4, duration_seconds=120, avg_hr=128),  # Z1 between work -> recovery
            SplitResult(split_order=5, duration_seconds=180, avg_hr=168),  # Z5a -> work
            SplitResult(split_order=6, duration_seconds=300, avg_hr=115),  # Z1 last -> cooldown
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].split_type == "warmup"
        assert classified[1].split_type == "work"
        assert classified[2].split_type == "recovery"
        assert classified[3].split_type == "work"
        assert classified[4].split_type == "recovery"
        assert classified[5].split_type == "work"
        assert classified[6].split_type == "cooldown"

    def test_all_hard_session_no_false_recovery(self):
        """All splits in Z3+ — nothing should be labeled recovery."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=160),  # Z4
            SplitResult(split_order=1, duration_seconds=300, avg_hr=170),  # Z5a
            SplitResult(split_order=2, duration_seconds=300, avg_hr=165),  # Z4
            SplitResult(split_order=3, duration_seconds=300, avg_hr=172),  # Z5b
            SplitResult(split_order=4, duration_seconds=300, avg_hr=162),  # Z4
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        for s in classified:
            assert s.split_type == "work"

    def test_recovery_not_adjacent_to_work_becomes_unclassified(self):
        """A low split between two others that are not work is no recovery."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120),  # Z1 -> warmup
            SplitResult(split_order=1, duration_seconds=300, avg_hr=125),  # Z1, beside no work
            SplitResult(split_order=2, duration_seconds=300, avg_hr=118),  # Z1, beside no work
            SplitResult(split_order=3, duration_seconds=300, avg_hr=170),  # Z5a -> work
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert [s.split_type for s in classified] == ["warmup", "unclassified", "recovery", "work"]


    def test_short_split_unclassified(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=20, avg_hr=175),
            SplitResult(split_order=1, duration_seconds=180, avg_hr=170),
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].split_type == "unclassified"
        assert classified[0].dominant_zone is None
        assert classified[1].split_type == "work"


class TestNoWorkNoFrame:
    """D-5 (E-S155): a low lap is a warm-up, cool-down or recovery only when some lap of the
    activity is work; otherwise it is "unclassified", never None."""

    def test_one_easy_lap_is_no_warmup(self):
        splits = [SplitResult(split_order=0, duration_seconds=3000, avg_hr=120)]  # 50 min Z1
        assert [s.split_type for s in classify_splits(splits, SportType.RUN, [HR_ZONES])] == ["unclassified"]

    def test_ten_easy_laps_have_no_warmup_cooldown_or_recovery(self):
        splits = [SplitResult(split_order=i, duration_seconds=300, avg_hr=118 + i) for i in range(10)]  # Z1
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert [s.split_type for s in classified] == ["unclassified"] * 10
        assert all(s.dominant_zone == "Z1" for s in classified)

    def test_easy_laps_framing_work_are_warmup_work_cooldown(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=600, avg_hr=120),  # Z1
            SplitResult(split_order=1, duration_seconds=1200, avg_hr=152),  # Z3
            SplitResult(split_order=2, duration_seconds=600, avg_hr=118),  # Z1
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert [s.split_type for s in classified] == ["warmup", "work", "cooldown"]

    def test_a_steady_easy_pool_swim_has_no_warmup_or_cooldown_seconds(self):
        """A steady recovery-zone pool swim with manual laps: the manual-lap detector reads its
        warm-up and cool-down seconds off these types, and there are none."""
        laps = [
            SplitResult(split_order=i, duration_seconds=400, distance_meters=400.0, avg_pace="16:40",
                        lap_trigger="manual")
            for i in range(5)
        ]  # 1.0 m/s against a 1.389 m/s CSS: Z1
        classified = classify_splits(laps, SportType.SWIM, [CSS_ZONES])
        assert all(s.split_type == "unclassified" for s in classified)
        thresholds = ResolvedThresholds(
            lower_boundary=1.18,
            upper_boundary=1.389,
            metric="speed",
            sport="swim",
            upper_source="css",
            lower_source="test_fraction_proxy",
            lower_basis="fixed_fraction_proxy",
        )
        result = detect_bouts([1.0] * 2000, thresholds, splits=classified, sport_type=SportType.SWIM)
        assert (result.warmup_seconds, result.cooldown_seconds) == (0, 0)

class TestPerMetricLowZoneThreshold:
    """Verify that per-metric thresholds correctly classify tempo as work."""

    def test_bike_tempo_power_is_work(self):
        """Bike Z3 (tempo, 75-90% FTP) should be classified as work, not low.

        Previously Z3 power (upper=0.90) was classified as low because the
        single _LOW_ZONE_UPPER was 0.90.  With per-metric thresholds, the
        power threshold is 0.76, so Z3 is correctly 'work'.
        """
        # FTP = 280W.  Warmup 120W (Z1), tempo 230W (Z3, 82% FTP), cooldown 100W (Z1)
        splits = [
            SplitResult(split_order=0, duration_seconds=600, avg_power=120),  # Z1 -> warmup
            SplitResult(split_order=1, duration_seconds=1200, avg_power=230),  # Z3 -> work
            SplitResult(split_order=2, duration_seconds=1200, avg_power=235),  # Z3 -> work
            SplitResult(split_order=3, duration_seconds=600, avg_power=100),  # Z1 -> cooldown
        ]
        classified = classify_splits(splits, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        assert classified[0].split_type == "warmup"
        assert classified[1].split_type == "work"
        assert classified[2].split_type == "work"
        assert classified[3].split_type == "cooldown"

    def test_bike_endurance_power_is_low(self):
        """Bike Z2 (endurance, 55-75% FTP) should still be classified as low."""
        # FTP = 280W.  Z2 at 180W (64% FTP) around one Z4 lap at 270W
        splits = [
            SplitResult(split_order=0, duration_seconds=600, avg_power=180),  # Z2 -> warmup
            SplitResult(split_order=1, duration_seconds=600, avg_power=270),  # Z4 -> work
            SplitResult(split_order=2, duration_seconds=600, avg_power=175),  # Z2 -> cooldown
        ]
        classified = classify_splits(splits, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        assert [s.split_type for s in classified] == ["warmup", "work", "cooldown"]

    def test_run_tempo_pace_is_work(self):
        """Run Z3 pace (88-94% threshold speed) should be work.

        Threshold = 3.704 m/s (4:30/km).  Tempo at 4:50/km = 290 s/km
        → speed = 3.448 m/s → ratio = 3.448/3.704 = 0.931 → Z3.
        """
        splits = [
            SplitResult(split_order=0, duration_seconds=600, avg_pace="6:00"),  # Z1 -> warmup
            SplitResult(split_order=1, duration_seconds=1200, avg_pace="4:50"),  # Z3 -> work
            SplitResult(split_order=2, duration_seconds=600, avg_pace="6:00"),  # Z1 -> cooldown
        ]
        classified = classify_splits(splits, SportType.RUN, [PACE_ZONES, HR_ZONES])
        assert classified[0].split_type == "warmup"
        assert classified[1].split_type == "work"
        assert classified[2].split_type == "cooldown"

    def test_hr_z3_is_work_when_primary(self):
        """HR Z3 (90-94% LTHR) is above the HR line (0.90, E-S169), so it's work; Z2 is low.

        When HR is the primary metric (no power/pace available), Z3 HR is the first
        zone of meaningful effort.
        """
        # LTHR = 165. Z3 HR at 152 bpm = 92.1% LTHR
        splits = [
            SplitResult(split_order=0, duration_seconds=600, avg_hr=120),  # Z1 (73%) -> warmup
            SplitResult(split_order=1, duration_seconds=1200, avg_hr=152),  # Z3 (92%) -> work
            SplitResult(split_order=2, duration_seconds=600, avg_hr=115),  # Z1 (70%) -> cooldown
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].split_type == "warmup"
        assert classified[1].split_type == "work"
        assert classified[2].split_type == "cooldown"


class TestHeartRateLowLine:
    """E-S169: a heart-rate lap is low below 90 % of LTHR (the top of Friel's Z2), the line the
    session parts already draw. At 85 % a steady easy run's laps flipped between work and low on a
    few beats either side of the line."""

    LTHR = 150.0
    RUN = FakeZoneSet(sport=ZoneSport.RUN, metric_type=ZoneMetricType.HEART_RATE, threshold_value=LTHR,
                      zones=RUN_HR_DEFAULTS)
    BIKE = FakeZoneSet(sport=ZoneSport.BIKE, metric_type=ZoneMetricType.HEART_RATE, threshold_value=LTHR,
                       zones=BIKE_HR_DEFAULTS)

    @staticmethod
    def _laps(*hrs: int) -> list[SplitResult]:
        return [SplitResult(split_order=i, duration_seconds=600, avg_hr=hr) for i, hr in enumerate(hrs)]

    @pytest.mark.parametrize(("sport", "zone_set"), [(SportType.RUN, RUN), (SportType.BIKE, BIKE)])
    def test_laps_from_84_to_89_percent_of_lthr_are_all_unclassified(self, sport, zone_set):
        laps = classify_splits(self._laps(126, 129, 132, 133), sport, [zone_set])  # 0.84 .. 0.89 of LTHR
        assert [s.split_type for s in laps] == ["unclassified"] * 4

    @pytest.mark.parametrize(("sport", "zone_set"), [(SportType.RUN, RUN), (SportType.BIKE, BIKE)])
    def test_one_lap_at_91_percent_is_work_and_its_neighbours_frame_it(self, sport, zone_set):
        laps = classify_splits(self._laps(129, 137, 132, 126, 133), sport, [zone_set])  # 137 is 0.91
        assert [s.split_type for s in laps] == ["warmup", "work", "recovery", "unclassified", "cooldown"]


class TestTheSetThatNamedTheZone:
    """BH-20: a lap's zone is checked against the set that produced it. On a ride without
    a power meter by an athlete with an FTP, every lap's zone comes from the HR set but was
    looked up in the power set: a zone name that is work in the HR set and low in the power
    set (here an HR set whose Z2 runs past the HR line, against power Z2 at 55-75 % of FTP)
    read the reps as recovery, and they dropped out as bouts."""

    #: An HR set whose Z2 reaches 93 % of LTHR, above the HR line: Z2 is work in it.
    WIDE_Z2_HR = replace(BIKE_HR_ZONES, zones=[
        {"name": "Z1", "lower": 0.0, "upper": 0.81},
        {"name": "Z2", "lower": 0.81, "upper": 0.93},
        {"name": "Z3", "lower": 0.93, "upper": 1.0},
        {"name": "Z4", "lower": 1.0, "upper": None},
    ])

    @staticmethod
    def _commute_laps() -> list[SplitResult]:
        return [
            SplitResult(split_order=i, duration_seconds=180, distance_meters=1000.0, avg_hr=hr, lap_trigger="manual")
            for i, hr in enumerate([118, 150, 151, 152, 160, 150, 120])
        ]

    def test_hr_zoned_laps_of_a_ride_without_power_are_work(self):
        both = classify_splits(self._commute_laps(), SportType.BIKE, [POWER_ZONES, self.WIDE_Z2_HR])
        hr_only = classify_splits(self._commute_laps(), SportType.BIKE, [self.WIDE_Z2_HR])
        assert [s.dominant_zone for s in both][1:4] == ["Z2"] * 3
        assert [s.split_type for s in both] == [s.split_type for s in hr_only]
        assert [s.split_type for s in both][1:6] == ["work"] * 5

    def test_a_power_zoned_lap_still_reads_the_power_set(self):
        laps = [
            SplitResult(split_order=0, duration_seconds=600, avg_power=120, avg_hr=150),  # power Z1 -> low
            SplitResult(split_order=1, duration_seconds=600, avg_power=None, avg_hr=152),  # HR Z3 (92 %) -> work
            SplitResult(split_order=2, duration_seconds=600, avg_power=100, avg_hr=150),  # power Z1 -> low
        ]
        classified = classify_splits(laps, SportType.BIKE, [POWER_ZONES, BIKE_HR_ZONES])
        assert [s.split_type for s in classified] == ["warmup", "work", "cooldown"]


class TestEdgeCases:
    def test_no_zone_sets_single_split_unclassified(self):
        """No zone sets delegates to zonefree, which can't rank a lone split."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=170),
        ]
        classified = classify_splits(splits, SportType.OTHER, [])
        assert classified[0].split_type == "unclassified"
        assert classified[0].dominant_zone is None

    def test_no_metric_value_unclassified(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=None, avg_power=None, avg_pace=None),
        ]
        classified = classify_splits(splits, SportType.RUN, [HR_ZONES])
        assert classified[0].split_type == "unclassified"
        assert classified[0].dominant_zone is None

    def test_empty_splits_returns_empty(self):
        assert classify_splits([], SportType.RUN, [HR_ZONES]) == []


# ---------------------------------------------------------------------------
# Per-sport zone scoping (2026-08-19 FTP-test incident)
# ---------------------------------------------------------------------------


class TestPerSportZoneScoping:
    """A zone set may only classify activities of its own sport.

    The 2026-08-19 incident: swim CSS was the only usable zone set, so bike
    rides took the zoned path, matched nothing, and every lap came out
    unclassified — including the 20-minute FTP-test lap that the automatic
    candidate extraction needs (exactly one work lap at 1200±30 s,
    threshold_state/candidates.py). The correct behavior is falling through
    to the zone-free heuristic for the zoneless sport.
    """

    @staticmethod
    def _ftp_test_splits() -> list[SplitResult]:
        """FTP-test-shaped ride: warmup, opener, recovery, 20-min test, cooldown."""
        return [
            SplitResult(split_order=0, duration_seconds=600, avg_power=140, avg_hr=120),
            SplitResult(split_order=1, duration_seconds=300, avg_power=260, avg_hr=155),
            SplitResult(split_order=2, duration_seconds=300, avg_power=120, avg_hr=125),
            SplitResult(split_order=3, duration_seconds=1200, avg_power=305, avg_hr=170),
            SplitResult(split_order=4, duration_seconds=300, avg_power=100, avg_hr=115),
        ]

    def test_bike_with_only_swim_zones_falls_back_to_zonefree(self):
        splits = self._ftp_test_splits()
        classify_splits(splits, SportType.BIKE, [CSS_ZONES])
        assert [s.split_type for s in splits] == ["warmup", "work", "recovery", "work", "cooldown"]
        # Zone-free path: median-relative labels, not zone names
        assert all(s.dominant_zone in ("high", "low") for s in splits)
        # The gate the incident could never satisfy: exactly one work lap at 1200±30 s
        in_window = [s for s in splits if s.split_type == "work" and abs(s.duration_seconds - 1200) <= 30]
        assert len(in_window) == 1

    def test_no_zone_sets_at_all_falls_back_to_zonefree(self):
        splits = self._ftp_test_splits()
        classify_splits(splits, SportType.BIKE, [])
        assert [s.split_type for s in splits] == ["warmup", "work", "recovery", "work", "cooldown"]

    def test_bike_does_not_classify_against_another_sports_hr_zones(self):
        """HR-only bike laps + a RUN HR set: lthr_run != lthr_bike, so no zoned
        classification — and with no power either, zonefree honestly can't tell."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120),
            SplitResult(split_order=1, duration_seconds=300, avg_hr=170),
            SplitResult(split_order=2, duration_seconds=300, avg_hr=125),
        ]
        classify_splits(splits, SportType.BIKE, [HR_ZONES])
        for s in splits:
            assert s.split_type == "unclassified"
            assert s.dominant_zone is None

    def test_bike_still_classifies_against_its_own_hr_zones(self):
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_hr=120),
            SplitResult(split_order=1, duration_seconds=300, avg_hr=170),
            SplitResult(split_order=2, duration_seconds=300, avg_hr=125),
        ]
        classify_splits(splits, SportType.BIKE, [BIKE_HR_ZONES])
        assert [s.split_type for s in splits] == ["warmup", "work", "cooldown"]
        assert splits[0].dominant_zone == "Z1"

    def test_swim_with_swim_zones_stays_zoned(self):
        """The sport that DOES own a set keeps zoned classification; the
        other sport's set in the list is ignored."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_pace="14:00"),  # 1.19 m/s, 0.86 → Z2
            SplitResult(split_order=1, duration_seconds=300, avg_pace="11:00"),  # 1.52 m/s, 1.09 → Z5b
            SplitResult(split_order=2, duration_seconds=300, avg_pace="14:30"),  # 1.15 m/s, 0.83 → Z2
        ]
        classify_splits(splits, SportType.SWIM, [POWER_ZONES, CSS_ZONES])
        assert [s.dominant_zone for s in splits] == ["Z2", "Z5b", "Z2"]
        assert [s.split_type for s in splits] == ["warmup", "work", "cooldown"]

    def test_a_sport_without_its_own_zones_reads_none(self):
        """D-12, E-S158: heart rate differs between exercise modes, so a strength session or a hike
        borrows no sport's HR set. Its laps go to the zone-free rule, which types none."""
        for sport in (SportType.STRENGTH, SportType.OTHER):
            splits = [
                SplitResult(split_order=0, duration_seconds=300, avg_hr=120),
                SplitResult(split_order=1, duration_seconds=300, avg_hr=170),
                SplitResult(split_order=2, duration_seconds=300, avg_hr=125),
            ]
            classify_splits(splits, sport, [HR_ZONES, BIKE_HR_ZONES])
            assert [s.split_type for s in splits] == ["unclassified"] * 3
            assert [s.dominant_zone for s in splits] == [None] * 3

    def test_a_run_with_both_hr_sets_reads_its_own(self):
        """The run set's Z2 (0.81-0.90 of 165) holds 140 bpm; the bike set, shifted to 0.85, would
        not: the run reads its own set whichever comes first."""
        shifted_bike = replace(BIKE_HR_ZONES, zones=[
            {"name": "Z1", "lower": 0.0, "upper": 0.85}, *BIKE_HR_ZONES.zones[2:],
        ])
        for sets in ([shifted_bike, HR_ZONES], [HR_ZONES, shifted_bike]):
            splits = [SplitResult(split_order=i, duration_seconds=300, avg_hr=hr)
                      for i, hr in enumerate([120, 140, 120])]
            classify_splits(splits, SportType.RUN, sets)
            assert [s.dominant_zone for s in splits] == ["Z1", "Z2", "Z1"]


# ---------------------------------------------------------------------------
# Zone-free fallback classifier
# ---------------------------------------------------------------------------


class TestZoneFreeClassifier:
    """Tests for classify_splits_zonefree — median-based heuristic."""

    def test_zonefree_bike_intervals_classified(self):
        """Classic bike interval session: WU, 3×work with recovery, CD."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_power=100),  # WU
            SplitResult(split_order=1, duration_seconds=600, avg_power=280),  # work
            SplitResult(split_order=2, duration_seconds=180, avg_power=120),  # recovery
            SplitResult(split_order=3, duration_seconds=600, avg_power=290),  # work
            SplitResult(split_order=4, duration_seconds=180, avg_power=110),  # recovery
            SplitResult(split_order=5, duration_seconds=600, avg_power=275),  # work
            SplitResult(split_order=6, duration_seconds=300, avg_power=105),  # CD
        ]
        classify_splits_zonefree(splits, sport_type=SportType.BIKE)
        assert splits[0].split_type == "warmup"
        assert splits[1].split_type == "work"
        assert splits[2].split_type == "recovery"
        assert splits[3].split_type == "work"
        assert splits[4].split_type == "recovery"
        assert splits[5].split_type == "work"
        assert splits[6].split_type == "cooldown"

    def test_zonefree_all_same_power_unclassified(self):
        """All splits at identical power — no variation → all unclassified."""
        splits = [SplitResult(split_order=i, duration_seconds=300, avg_power=200) for i in range(5)]
        classify_splits_zonefree(splits, sport_type=SportType.BIKE)
        for s in splits:
            assert s.split_type == "unclassified"

    def test_zonefree_no_metric_unclassified(self):
        """Splits with no avg_power or avg_pace → all unclassified."""
        splits = [SplitResult(split_order=i, duration_seconds=300) for i in range(4)]
        classify_splits_zonefree(splits, sport_type=SportType.BIKE)
        for s in splits:
            assert s.split_type == "unclassified"

    def test_zonefree_run_pace_intervals(self):
        """Run session with fast work and slow recovery paces."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_pace="6:00"),  # slow → WU
            SplitResult(split_order=1, duration_seconds=300, avg_pace="4:30"),  # fast → work
            SplitResult(split_order=2, duration_seconds=180, avg_pace="6:00"),  # slow → recovery
            SplitResult(split_order=3, duration_seconds=300, avg_pace="4:30"),  # fast → work
            SplitResult(split_order=4, duration_seconds=300, avg_pace="6:00"),  # slow → CD
        ]
        classify_splits_zonefree(splits, sport_type=SportType.RUN)
        assert splits[0].split_type == "warmup"
        assert splits[1].split_type == "work"
        assert splits[2].split_type == "recovery"
        assert splits[3].split_type == "work"
        assert splits[4].split_type == "cooldown"

    def test_zonefree_two_splits_unchanged(self):
        """Only 2 splits — fewer than 3, so all unclassified."""
        splits = [
            SplitResult(split_order=0, duration_seconds=300, avg_power=100),
            SplitResult(split_order=1, duration_seconds=300, avg_power=280),
        ]
        classify_splits_zonefree(splits, sport_type=SportType.BIKE)
        for s in splits:
            assert s.split_type == "unclassified"
