"""A vo2max label needs its above-threshold work in efforts of at most 8 minutes
(session stimulus W4a; the owner's A2 rule, after the label evaluation).

Every test runs the real band reader: the bout detector over a synthetic stream, then
``classify_session``. Three instruments, because the rule reads the effort's length, not
the stream it was measured on: an HR-based run, a pace-based run and a power-based bike.

The anchors: LTHR 170 bpm (run HR: Z5b, above threshold, from 1.03 = 175.1 bpm; the
threshold band, Z4, from 0.95 = 161.5 bpm; the lower boundary 0.85 = 144.5 bpm), threshold
speed 4.0 m/s (Z5b from 1.03 = 4.12 m/s; Z4 from 0.94; lower 0.78) and FTP 280 W (Z5 from
1.05 = 294 W; Z4 from 0.90 = 252 W; lower 0.75 = 210 W).
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from traen.transformers.bout_detector import Effort, WorkBout, detect_bouts
from traen.transformers.domain_classifier import (
    VO2MAX_MAX_EFFORT_MINUTES,
    SessionIntent,
    classify_session,
)
from traen.transformers.threshold_resolver import resolve_thresholds


@dataclass(frozen=True)
class Instrument:
    name: str
    sport: str
    metrics: dict
    easy: float  # below the lower boundary: warm-up, cool-down, a full recovery
    float_recovery: float  # above the lower boundary, below the threshold band: a jog or spin
    threshold: float  # inside the threshold band (near_threshold)
    above: float  # above threshold (the band labelled vo2max)


RUN_HR = Instrument("run HR", "run", {"lthr_run": 170}, easy=130, float_recovery=150, threshold=166, above=178)
RUN_PACE = Instrument(
    "run pace", "run", {"threshold_speed": 4.0}, easy=2.8, float_recovery=3.4, threshold=3.95, above=4.25
)
BIKE_POWER = Instrument("bike power", "bike", {"ftp": 280}, easy=160, float_recovery=225, threshold=270, above=310)

INSTRUMENTS = [pytest.param(i, id=i.name) for i in (RUN_HR, RUN_PACE, BIKE_POWER)]

WARM_UP = 600
COOL_DOWN = 600


def _session(instrument: Instrument, main_set: list[float]) -> list[float]:
    return [instrument.easy] * WARM_UP + main_set + [instrument.easy] * COOL_DOWN


def _read(instrument: Instrument, stream: list[float]) -> SessionIntent:
    thresholds = resolve_thresholds(instrument.sport, instrument.metrics)
    assert thresholds is not None
    result = detect_bouts(stream, thresholds)
    return classify_session(result, total_duration_s=len(stream))


def _reps(instrument: Instrument, count: int, rep_s: int, recovery: float, recovery_s: int) -> list[float]:
    main: list[float] = []
    for i in range(count):
        main += [instrument.above] * rep_s
        if i < count - 1:
            main += [recovery] * recovery_s
    return main


def test_the_cut_is_eight_minutes():
    assert VO2MAX_MAX_EFFORT_MINUTES == 8.0


@pytest.mark.parametrize("instrument", INSTRUMENTS)
class TestTheEffortRule:
    def test_a_continuous_20_min_bout_above_threshold_reads_threshold(self, instrument):
        """A 20-min FTP test, a 20-min threshold run whose HR drifted over LTHR."""
        intent = _read(instrument, _session(instrument, [instrument.above] * 1200))
        assert intent.label_source == "bands"
        assert intent.primary == "threshold"

    def test_a_continuous_effort_with_brief_dips_is_still_one_effort(self, instrument):
        """An outdoor effort with a few 20-s dips (a corner, a crest) stays one 22-min effort."""
        main: list[float] = []
        for _ in range(5):
            main += [instrument.above] * 240 + [instrument.float_recovery] * 20
        main += [instrument.above] * 240
        intent = _read(instrument, _session(instrument, main))
        assert intent.primary == "threshold"

    def test_2_x_20_min_cruise_intervals_read_threshold(self, instrument):
        intent = _read(instrument, _session(instrument, _reps(instrument, 2, 1200, instrument.easy, 180)))
        assert intent.primary == "threshold"

    def test_2_x_20_min_with_a_floating_recovery_read_threshold(self, instrument):
        intent = _read(
            instrument, _session(instrument, _reps(instrument, 2, 1200, instrument.float_recovery, 180))
        )
        assert intent.primary == "threshold"

    def test_5_x_4_min_above_threshold_reads_vo2max(self, instrument):
        intent = _read(instrument, _session(instrument, _reps(instrument, 5, 240, instrument.easy, 180)))
        assert intent.primary == "vo2max"

    def test_5_x_4_min_with_jog_recoveries_above_the_lower_boundary_reads_vo2max(self, instrument):
        """The recoveries keep the reps one bout (HR stays above LT1 on a 2-min jog); each
        rep is still its own 4-min effort, so the reps read vo2max."""
        stream = _session(instrument, _reps(instrument, 5, 240, instrument.float_recovery, 120))
        thresholds = resolve_thresholds(instrument.sport, instrument.metrics)
        result = detect_bouts(stream, thresholds)
        assert len(result.work_bouts) == 1
        assert [effort.seconds for effort in result.work_bouts[0].efforts] == [240] * 5
        assert classify_session(result, total_duration_s=len(stream)).primary == "vo2max"

    def test_exactly_8_min_above_threshold_reads_vo2max(self, instrument):
        intent = _read(instrument, _session(instrument, [instrument.above] * 480))
        assert intent.primary == "vo2max"

    def test_9_min_above_threshold_reads_threshold(self, instrument):
        intent = _read(instrument, _session(instrument, [instrument.above] * 540))
        assert intent.primary == "threshold"

    def test_the_measured_band_summary_is_unchanged_by_the_rule(self, instrument):
        """The stored ``intensity_band_summary`` is the physical record: 20 minutes measured
        above threshold stay 20 minutes above threshold, whatever the label reads."""
        intent = _read(instrument, _session(instrument, [instrument.above] * 1200))
        assert intent.primary == "threshold"
        assert intent.intensity_band_summary["above_threshold"] == pytest.approx(20.0)
        assert intent.intensity_band_summary["near_threshold"] == 0.0
        assert intent.to_dict()["intensity_band_summary"] == {"above_threshold": 20.0}

    def test_threshold_work_before_a_long_effort_counts_in_the_effort(self, instrument):
        """6 min in the threshold band, then 6 min above it, unbroken: one 12-min effort,
        so its above-threshold minutes read threshold."""
        intent = _read(
            instrument, _session(instrument, [instrument.threshold] * 360 + [instrument.above] * 360)
        )
        assert intent.primary == "threshold"
        assert intent.intensity_band_summary["above_threshold"] == pytest.approx(6.0)
        assert intent.intensity_band_summary["near_threshold"] == pytest.approx(6.0)


def test_sprint_time_is_unchanged_by_the_rule():
    """A swim's Sprint zone is sprint by label; a long effort in it is not moved."""
    thresholds = resolve_thresholds("swim", {"css": 1.4})
    assert thresholds is not None
    stream = [1.0] * 600 + [1.4 * 1.12] * 600 + [1.0] * 600
    result = detect_bouts(stream, thresholds)
    intent = classify_session(result, total_duration_s=len(stream))
    assert intent.primary == "sprint"
    assert intent.intensity_band_summary["sprint"] == pytest.approx(10.0)


def test_a_bout_built_without_efforts_is_read_by_its_measured_bands():
    """``efforts`` is the detector's measurement; a bout built without it (a hand-built
    test bout) moves nothing."""
    bout = WorkBout(
        start_sec=0,
        end_sec=1200,
        duration_seconds=1200,
        avg_intensity=310.0,
        peak_intensity=310.0,
        dominant_band="above_threshold",
        band_time={"above_threshold": 1200.0},
    )
    assert bout.efforts == ()
    from traen.transformers.bout_detector import BoutDetectorResult

    intent = classify_session(BoutDetectorResult(work_bouts=[bout], structure="continuous"))
    assert intent.primary == "vo2max"

    long_effort = WorkBout(**{**bout.__dict__, "efforts": (Effort(seconds=1200, above_threshold_seconds=1200),)})
    assert classify_session(BoutDetectorResult(work_bouts=[long_effort], structure="continuous")).primary == (
        "threshold"
    )
