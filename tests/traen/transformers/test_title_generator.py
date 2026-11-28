"""Tests for session title generator."""

from __future__ import annotations

import pytest

from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.title_generator import _format_duration, generate_title


class TestStrengthAndOther:
    def test_strength_session(self):
        result = generate_title(
            sport_type=SportType.STRENGTH,
            duration_minutes=45,
            splits=[],
            session_intent=None,
        )
        assert result == "Strength: 45 min"

    def test_other_session(self):
        result = generate_title(
            sport_type=SportType.OTHER,
            duration_minutes=30,
            splits=[],
            session_intent=None,
        )
        assert result == "Other: 30 min"


class TestSummaryFallback:
    """No splits available — summary-only or volume-only data."""

    def test_summary_with_intent_and_power(self):
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=72,
            splits=[],
            session_intent={"primary": "tempo", "structure": "continuous", "confidence": 0.6},
            avg_power=245,
        )
        assert result == "Bike: 72 min tempo @245w"

    def test_summary_with_intent_and_pace(self):
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=55,
            splits=[],
            session_intent={"primary": "endurance", "structure": "continuous", "confidence": 0.6},
            avg_pace="5:12",
        )
        assert result == "Run: 55 min endurance @5:12/km"

    def test_summary_with_intent_no_metric(self):
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=72,
            splits=[],
            session_intent={"primary": "tempo", "structure": "continuous", "confidence": 0.6},
        )
        assert result == "Bike: 72 min tempo"

    def test_summary_no_intent(self):
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=72,
            splits=[],
            session_intent=None,
        )
        assert result == "Bike: 72 min"

    def test_summary_unclassified_intent(self):
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=40,
            splits=[],
            session_intent={"primary": "unclassified", "structure": "continuous", "confidence": 0.1},
        )
        assert result == "Run: 40 min"

    def test_swim_summary_with_pace(self):
        # avg_pace is stored as /km; title generator converts to /100m for swim
        result = generate_title(
            sport_type=SportType.SWIM,
            duration_minutes=45,
            splits=[],
            session_intent={"primary": "endurance", "structure": "continuous", "confidence": 0.5},
            avg_pace="20:50",  # 20:50/km = 1250s/km → 125s/100m = 2:05/100m
        )
        assert result == "Swim: 45 min endurance @2:05/100m"


def _split(
    split_type: str | None = "work",
    duration_seconds: int = 300,
    distance_meters: float | None = None,
    avg_power: int | None = None,
    avg_pace: str | None = None,
    dominant_zone: str | None = None,
    lap_trigger: str | None = None,
) -> SplitResult:
    """Helper to build SplitResult for tests."""
    return SplitResult(
        split_order=0,
        split_type=split_type,
        duration_seconds=duration_seconds,
        distance_meters=distance_meters,
        avg_power=avg_power,
        avg_pace=avg_pace,
        dominant_zone=dominant_zone,
        lap_trigger=lap_trigger,
    )


class TestContinuousSessions:
    def test_steady_endurance_ride(self):
        splits = [_split(avg_power=180, duration_seconds=600) for _ in range(6)]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=60,
            splits=splits,
            session_intent={"primary": "endurance", "structure": "continuous", "confidence": 0.7},
            avg_power=180,
        )
        assert result == "Bike: 60 min endurance @180w"

    def test_recovery_run(self):
        splits = [_split(avg_pace="6:00", duration_seconds=600) for _ in range(3)]
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=30,
            splits=splits,
            session_intent={"primary": "recovery", "structure": "continuous", "confidence": 0.6},
            avg_pace="6:00",
        )
        assert result == "Run: 30 min recovery @6:00/km"

    def test_auto_lap_run_not_intervals(self):
        """10 x 1km auto-laps on a steady run must NOT become '10x1km'."""
        splits = [_split(avg_pace="5:12", duration_seconds=312, distance_meters=1000.0) for _ in range(10)]
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=52,
            splits=splits,
            session_intent={"primary": "endurance", "structure": "continuous", "confidence": 0.7},
            avg_pace="5:12",
        )
        assert result == "Run: 52 min endurance @5:12/km"
        assert "x" not in result

    def test_auto_lap_bike_not_intervals(self):
        splits = [_split(avg_power=180, duration_seconds=300) for _ in range(12)]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=60,
            splits=splits,
            session_intent={"primary": "endurance", "structure": "continuous", "confidence": 0.7},
            avg_power=180,
        )
        assert result == "Bike: 60 min endurance @180w"
        assert "x" not in result

    def test_all_unclassified_splits(self):
        splits = [_split(split_type="unclassified", avg_power=200, duration_seconds=600) for _ in range(4)]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=40,
            splits=splits,
            session_intent={"primary": "mixed", "structure": "continuous", "confidence": 0.3},
            avg_power=200,
        )
        assert result == "Bike: 40 min mixed @200w"

    def test_single_warmup_split_only(self):
        splits = [_split(split_type="warmup", avg_power=120, duration_seconds=600)]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=10,
            splits=splits,
            session_intent=None,
        )
        assert result == "Bike: 10 min"

    def test_only_warmup_and_cooldown(self):
        splits = [
            _split(split_type="warmup", duration_seconds=600, avg_power=120),
            _split(split_type="cooldown", duration_seconds=600, avg_power=100),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=20,
            splits=splits,
            session_intent=None,
        )
        assert result == "Bike: 20 min"

    def test_no_recovery_between_similar_work(self):
        splits = [
            _split(split_type="warmup", duration_seconds=600, avg_power=120),
            _split(split_type="work", duration_seconds=300, avg_power=280),
            _split(split_type="work", duration_seconds=300, avg_power=275),
            _split(split_type="work", duration_seconds=300, avg_power=282),
            _split(split_type="cooldown", duration_seconds=600, avg_power=100),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=35,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "continuous", "confidence": 0.5},
            avg_power=250,
        )
        assert "x" not in result


class TestDurationText:
    """D-3: a duration prints as measured: seconds under a minute, whole minutes within 2 s of
    one (a watch's ±1 s at each end, E-S131), m:ss under 10 min, whole minutes half up from 10."""

    @pytest.mark.parametrize(
        ("seconds", "text"),
        [
            (59, "59s"),
            (60, "1 min"),
            (61, "1 min"),
            (90, "1:30"),
            (150, "2:30"),
            (210, "3:30"),
            (297, "4:57"),
            (298, "5 min"),
            (302, "5 min"),
            # The 10 min edge: m:ss up to 2 s short of it, whole minutes from there.
            (595, "9:55"),
            (599, "10 min"),
            (629, "10 min"),
            (630, "11 min"),
        ],
    )
    def test_a_duration_prints_as_measured(self, seconds, text):
        assert _format_duration(seconds) == text

    def test_ninety_second_reps_print_as_ninety_seconds(self):
        splits = [_split(split_type="warmup", duration_seconds=900, avg_power=150)]
        for _ in range(6):
            splits += [
                _split(split_type="work", duration_seconds=90, avg_power=400),
                _split(split_type="recovery", duration_seconds=90, avg_power=110),
            ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=33,
            splits=splits,
            session_intent={"primary": "vo2max", "structure": "short_intervals", "confidence": 0.8},
        )
        assert "6x1:30" in result
        assert "P. 1:30" in result


class TestStructuredSessions:
    def test_classic_bike_intervals(self):
        splits = [
            _split(split_type="warmup", duration_seconds=1200, avg_power=150),
            _split(split_type="work", duration_seconds=600, avg_power=310),
            _split(split_type="recovery", duration_seconds=180, avg_power=120),
            _split(split_type="work", duration_seconds=600, avg_power=310),
            _split(split_type="recovery", duration_seconds=180, avg_power=120),
            _split(split_type="work", duration_seconds=600, avg_power=310),
            _split(split_type="cooldown", duration_seconds=1200, avg_power=130),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=70,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "long_intervals", "confidence": 0.8},
        )
        assert result == "Bike: 20 min WU, 3x10 min @310w, P. 3:00, 20 min CD"

    def test_classic_distance_intervals_run(self):
        splits = [
            _split(split_type="warmup", duration_seconds=900, avg_pace="5:30"),
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="recovery", duration_seconds=120, avg_pace="6:00"),
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="recovery", duration_seconds=120, avg_pace="6:00"),
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="recovery", duration_seconds=120, avg_pace="6:00"),
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="recovery", duration_seconds=120, avg_pace="6:00"),
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="cooldown", duration_seconds=600, avg_pace="5:45"),
        ]
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=50,
            splits=splits,
            session_intent={"primary": "vo2max", "structure": "short_intervals", "confidence": 0.8},
        )
        assert result == "Run: 15 min WU, 5x1km @3:55/km, P. 2:00, 10 min CD"

    def test_swim_distance_intervals(self):
        splits = []
        for _ in range(10):
            splits.append(_split(split_type="work", duration_seconds=95, distance_meters=100.0, avg_pace="1:35"))
            splits.append(_split(split_type="recovery", duration_seconds=30))
        splits.pop()  # remove trailing recovery
        result = generate_title(
            sport_type=SportType.SWIM,
            duration_minutes=20,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.8},
        )
        assert result == "Swim: 10x100m @1:35/100m, P. 0:30"

    def test_tempo_block(self):
        splits = [
            _split(split_type="warmup", duration_seconds=900, avg_power=150),
            _split(split_type="work", duration_seconds=1500, avg_power=280),
            _split(split_type="cooldown", duration_seconds=600, avg_power=130),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=50,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "continuous", "confidence": 0.7},
        )
        assert result == "Bike: 15 min WU, 25 min @280w, 10 min CD"

    def test_sprint_repeats(self):
        splits = [_split(split_type="warmup", duration_seconds=1200, avg_power=150)]
        for _ in range(8):
            splits.append(_split(split_type="work", duration_seconds=30, avg_power=500))
            splits.append(_split(split_type="recovery", duration_seconds=180, avg_power=100))
        splits.pop()  # remove trailing recovery
        splits.append(_split(split_type="cooldown", duration_seconds=900, avg_power=130))
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=60,
            splits=splits,
            session_intent={"primary": "sprint", "structure": "sprint_repeats", "confidence": 0.8},
        )
        assert result == "Bike: 20 min WU, 8x30s @500w, P. 3:00, 15 min CD"

    def test_zone_fallback_no_power(self):
        splits = [
            _split(split_type="warmup", duration_seconds=1200, dominant_zone="Z2"),
            _split(split_type="work", duration_seconds=300, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=180, dominant_zone="Z1"),
            _split(split_type="work", duration_seconds=300, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=180, dominant_zone="Z1"),
            _split(split_type="work", duration_seconds=300, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=180, dominant_zone="Z1"),
            _split(split_type="work", duration_seconds=300, dominant_zone="Z4"),
            _split(split_type="cooldown", duration_seconds=900, dominant_zone="Z2"),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=55,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.7},
        )
        assert result == "Bike: 20 min WU, 4x5 min @Z4, P. 3:00, 15 min CD"

    def test_no_metric_at_all(self):
        splits = [
            _split(split_type="work", duration_seconds=300),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=25,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.7},
        )
        assert result == "Bike: 3x5 min, P. 2:00"

    def test_stochastic_no_manual_laps(self):
        """Stochastic structure + no manual laps → continuous fallback."""
        splits = [
            _split(split_type="work", duration_seconds=180, avg_pace="4:30"),
            _split(split_type="recovery", duration_seconds=60, avg_pace="6:00"),
            _split(split_type="work", duration_seconds=300, avg_pace="5:00"),
            _split(split_type="recovery", duration_seconds=90, avg_pace="5:45"),
            _split(split_type="work", duration_seconds=120, avg_pace="4:15"),
        ]
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=50,
            splits=splits,
            session_intent={"primary": "mixed", "structure": "stochastic", "confidence": 0.3},
            avg_pace="5:10",
        )
        assert result == "Run: 50 min mixed @5:10/km"


class TestMultiSetAndEdgeCases:
    """Multi-set sessions and edge cases."""

    def test_multi_set_with_inter_set_segment(self):
        """Two different interval sets separated by a steady segment."""
        splits = [
            _split(split_type="warmup", duration_seconds=900, avg_power=150),
            # Set A: 2x1min @300w
            _split(split_type="work", duration_seconds=60, avg_power=300),
            _split(split_type="recovery", duration_seconds=60, avg_power=100),
            _split(split_type="work", duration_seconds=60, avg_power=300),
            # Inter-set: 10 min @210w (recovery-classified, ≥3 min)
            _split(split_type="recovery", duration_seconds=600, avg_power=210),
            # Set B: 4x2min @350w
            _split(split_type="work", duration_seconds=120, avg_power=350),
            _split(split_type="recovery", duration_seconds=120, avg_power=100),
            _split(split_type="work", duration_seconds=120, avg_power=350),
            _split(split_type="recovery", duration_seconds=120, avg_power=100),
            _split(split_type="work", duration_seconds=120, avg_power=350),
            _split(split_type="recovery", duration_seconds=120, avg_power=100),
            _split(split_type="work", duration_seconds=120, avg_power=350),
            # Cooldown
            _split(split_type="cooldown", duration_seconds=600, avg_power=130),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=50,
            splits=splits,
            session_intent={"primary": "vo2max", "structure": "short_intervals", "confidence": 0.7},
        )
        assert "2x1 min @300w" in result
        assert "10 min @210w" in result
        assert "4x2 min @350w" in result

    def test_variable_recovery_range(self):
        """Recovery durations vary > ±30% → show range."""
        splits = [
            _split(split_type="work", duration_seconds=300, avg_power=310),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=310),
            _split(split_type="recovery", duration_seconds=200),
            _split(split_type="work", duration_seconds=300, avg_power=310),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=22,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.7},
        )
        assert "3x5 min @310w" in result
        assert "P. 2:00-3:20" in result

    def test_missing_metric_majority_have_power(self):
        """3/5 reps have power (≥50%) → average those."""
        splits = [
            _split(split_type="work", duration_seconds=300, avg_power=310),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=None, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=290),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=None, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=300),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=30,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.7},
        )
        assert "5x5 min @300w" in result  # avg of 310, 290, 300 = 300

    def test_missing_metric_minority_have_power(self):
        """1/4 reps have power (<50%) → fall back to zone."""
        splits = [
            _split(split_type="work", duration_seconds=300, avg_power=310, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=None, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=None, dominant_zone="Z4"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=300, avg_power=None, dominant_zone="Z4"),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=25,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.7},
        )
        assert "@Z4" in result
        assert "w" not in result.split("@")[-1] if "@" in result else True

    def test_pace_averaging_uses_total_time_over_distance(self):
        """Pace averaging: total time / total distance, not arithmetic mean."""
        splits = [
            _split(split_type="work", duration_seconds=235, distance_meters=1000.0, avg_pace="3:55"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=240, distance_meters=1000.0, avg_pace="4:00"),
            _split(split_type="recovery", duration_seconds=120),
            _split(split_type="work", duration_seconds=230, distance_meters=1000.0, avg_pace="3:50"),
        ]
        result = generate_title(
            sport_type=SportType.RUN,
            duration_minutes=20,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "short_intervals", "confidence": 0.8},
        )
        # Total: 705s / 3000m = 235s/km = 3:55/km
        assert "3x1km @3:55/km" in result

    def test_single_work_block_with_wu_cd(self):
        """WU + 1 work + CD — single block, not repeat."""
        splits = [
            _split(split_type="warmup", duration_seconds=900, avg_power=150),
            _split(split_type="work", duration_seconds=1500, avg_power=280),
            _split(split_type="cooldown", duration_seconds=600, avg_power=130),
        ]
        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=50,
            splits=splits,
            session_intent={"primary": "threshold", "structure": "continuous", "confidence": 0.7},
        )
        assert result == "Bike: 15 min WU, 25 min @280w, 10 min CD"


class TestTruncation:
    def test_segment_aware_truncation(self):
        """Very long title truncated at segment boundaries."""
        # Build a session with many different interval blocks to exceed 200 chars
        splits = [_split(split_type="warmup", duration_seconds=1200, avg_power=150)]
        # 6 different work blocks of 3 reps each
        powers = [280, 300, 320, 340, 360, 380]
        for pwr in powers:
            for _ in range(3):
                splits.append(_split(split_type="work", duration_seconds=300, avg_power=pwr))
                splits.append(_split(split_type="recovery", duration_seconds=120, avg_power=100))
            # Inter-set recovery
            splits.append(_split(split_type="recovery", duration_seconds=300, avg_power=150))
        splits.append(_split(split_type="cooldown", duration_seconds=900, avg_power=130))

        result = generate_title(
            sport_type=SportType.BIKE,
            duration_minutes=120,
            splits=splits,
            session_intent={"primary": "mixed", "structure": "short_intervals", "confidence": 0.6},
        )
        assert len(result) <= 200
        assert result.startswith("Bike: ")
        assert "..." in result
        assert "CD" in result  # cooldown preserved
        assert "WU" in result  # warmup preserved
        # No mid-segment truncation
        assert result.count("@") == result.count("w") or "..." in result
