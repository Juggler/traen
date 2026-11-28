"""Downsampler + codec for the persisted activity stream payload — and, since
#319, the closed channel set, the derived grade, the interpolation count and
the coverage block every stream read serves beside the arrays."""
import statistics
import zlib
from datetime import datetime, timedelta, timezone

import pytest

from traen.enums import HrSource
from traen.schemas.streams import (
    DERIVED_CHANNELS,
    STREAM_CHANNELS,
    ChannelState,
    StreamPayload,
    decode_stream,
    encode_stream,
    stream_coverage,
)
from traen.transformers.fit_parser import FitRecord, _fill_timestamp_gaps
from traen.transformers.stream_builder import (
    GRADE_CLIP_PCT,
    build_stream_payload,
    complete_derived_channels,
    derive_grade,
)


def _records(n, **overrides):
    start = datetime(2026, 5, 13, 7, 14, 9, tzinfo=timezone.utc)
    out = []
    for i in range(n):
        out.append(FitRecord(
            timestamp=start + timedelta(seconds=i),
            hr=overrides.get("hr", 140 + (i % 3)),
            power=overrides.get("power"),
            speed=overrides.get("speed", 2.0),
            cadence=80, position=None, altitude=5.0,
            stance_time=overrides.get("stance_time"),
            vertical_oscillation=overrides.get("vertical_oscillation"),
            step_length=overrides.get("step_length"),
            stance_time_balance=overrides.get("stance_time_balance"),
            vertical_ratio=overrides.get("vertical_ratio"),
        ))
    return out, start


def test_bins_are_means_and_distance_is_cumulative():
    records, start = _records(10, speed=2.0)
    payload, start_ts = build_stream_payload(records, step_s=5)
    assert start_ts == start
    assert payload.step_s == 5
    assert len(payload.channels["hr"]) == 2          # 10 s / 5 s bins
    assert payload.channels["speed"] == [2.0, 2.0]
    assert payload.channels["distance"] == [10.0, 20.0]  # cumulative meters


def test_dynamics_converted_mm_to_cm_and_empty_channels_dropped():
    records, _ = _records(5, vertical_oscillation=88.6, step_length=1049.2)
    payload, _ = build_stream_payload(records, step_s=5)
    assert payload.channels["vertical_oscillation"] == [pytest.approx(8.86)]
    assert payload.channels["stride_length"] == [pytest.approx(104.92)]
    assert "power" not in payload.channels           # all-None channel dropped
    assert "gct" not in payload.channels


def test_no_records_or_no_timestamps_returns_none():
    assert build_stream_payload([], step_s=5) is None
    rec = FitRecord(timestamp=None, hr=140, power=None, speed=1.0, cadence=80,
                    position=None, altitude=None)
    assert build_stream_payload([rec], step_s=5) is None


def test_codec_round_trip():
    payload = StreamPayload(step_s=5, channels={"hr": [140.0, None, 141.5]})
    blob = encode_stream(payload)
    assert isinstance(blob, bytes) and len(blob) < 200
    assert decode_stream(blob) == payload


def test_schema_rejects_unknown_channel_and_ragged_lengths():
    with pytest.raises(ValueError, match="unknown stream channels"):
        StreamPayload(step_s=5, channels={"watts": [1.0]})
    with pytest.raises(ValueError, match="length mismatch"):
        StreamPayload(step_s=5, channels={"hr": [1.0], "speed": [1.0, 2.0]})


# ---------------------------------------------------------------------------
# #319 — the closed set, the two dynamics channels, the derived grade
# ---------------------------------------------------------------------------


def test_the_channel_set_is_closed_and_pinned():
    """Adding a channel is a schema change: it lands here, in the builder and
    in every reader's coverage block at once, never as a stray dict key."""
    assert STREAM_CHANNELS == (
        "hr", "power", "speed", "cadence", "altitude", "distance",
        "gct", "vertical_oscillation", "stride_length",
        "stance_time_balance", "vertical_ratio",
        "grade",
    )
    assert DERIVED_CHANNELS == ("grade",)
    assert set(DERIVED_CHANNELS) <= set(STREAM_CHANNELS)
    # The agent reads the set off the payload: `activity_detail`'s `stream` block is
    # this coverage, which names every member even on a stream that carries none, so a
    # channel added here reaches it in the same change. (The tool's description listed
    # them until the MCP pivot's description budget moved field detail to the payload.)
    empty = stream_coverage(StreamPayload(step_s=5, channels={}), hr_source=None)
    assert tuple(empty.channels) == STREAM_CHANNELS
    assert empty.not_carried == list(STREAM_CHANNELS)


def test_the_builder_carries_every_channel_it_is_given():
    """Every non-derived member of the closed set is binned when the records
    carry it — the two dynamics channels included — and the derived one is
    computed from the bins. FIT-native percentages are not rescaled."""
    records, _ = _records(
        600, power=210, stance_time=250.0, vertical_oscillation=90.0, step_length=1100.0,
        stance_time_balance=49.6, vertical_ratio=8.4,
    )
    for i, r in enumerate(records):
        r.altitude = 100.0 + 0.1 * i  # 0.1 m per second at 2 m/s: a 5 % grade
    payload, _ = build_stream_payload(records, step_s=5)
    assert set(payload.channels) == set(STREAM_CHANNELS)
    assert payload.channels["stance_time_balance"][0] == pytest.approx(49.6)
    assert payload.channels["vertical_ratio"][0] == pytest.approx(8.4)
    assert payload.channels["grade"][60] == pytest.approx(5.0, abs=0.1)


def test_grade_is_the_slope_over_the_smoothing_window_on_a_synthetic_climb():
    """0.2 m of altitude per second at 2 m/s is a 10 % grade; the plateau is
    0; the descent is negative. Each sample is a slope over at least half a
    window of travel, so a metre of altimeter jitter divides by the window
    instead of accumulating into it."""
    records, _ = _records(600, speed=2.0)
    for i, r in enumerate(records):
        if i < 200:
            r.altitude = 100.0
        elif i < 400:
            r.altitude = 100.0 + 0.2 * (i - 200)
        else:
            r.altitude = 140.0 - 0.1 * (i - 400)
    payload, _ = build_stream_payload(records, step_s=5)
    grade = payload.channels["grade"]
    assert len(grade) == len(payload.channels["altitude"])
    assert grade[20] == pytest.approx(0.0, abs=0.05)   # inside the plateau
    assert grade[60] == pytest.approx(10.0, abs=0.1)   # mid-climb
    assert grade[100] == pytest.approx(-5.0, abs=0.1)  # mid-descent


def test_grade_is_not_derivable_when_nothing_moves():
    """A treadmill with no speed has a distance channel of zeros: no slope can
    be taken, and the answer is "not derivable" — never an all-None channel
    and never a zero grade."""
    records, _ = _records(300, speed=None)
    for i, r in enumerate(records):
        r.altitude = 100.0 + 0.1 * i
    payload, _ = build_stream_payload(records, step_s=5)
    assert "grade" not in payload.channels
    assert derive_grade([1.0, 2.0, 3.0], [0.0, 0.0, 0.0]) is None
    assert derive_grade(None, [0.0]) is None and derive_grade([1.0], None) is None
    assert derive_grade([1.0, 2.0, 3.0, 4.0], [10.0 * i for i in range(4)]) is None  # 30 m: under half a window


def test_grade_is_clipped_to_the_plausible_range():
    """An altimeter step of 60 m over 100 m of travel is not terrain."""
    grade = derive_grade([100.0] * 10 + [160.0] * 10, [10.0 * i for i in range(20)])
    assert max(g for g in grade if g is not None) == GRADE_CLIP_PCT


def test_an_old_payload_completes_at_read_and_is_marked_derived():
    """A row stored before the grade channel existed gets the SAME series at
    read that a fresh transform stores — both derive from the binned channels —
    and the coverage block says which happened."""
    records, _ = _records(600, speed=2.0)
    for i, r in enumerate(records):
        r.altitude = 100.0 + 0.1 * i
    fresh, _ = build_stream_payload(records, step_s=5)
    old = StreamPayload(step_s=5, channels={k: v for k, v in fresh.channels.items() if k != "grade"})

    completed, derived = complete_derived_channels(old)
    assert derived == ("grade",)
    assert completed.channels["grade"] == fresh.channels["grade"]
    assert stream_coverage(completed, hr_source=None, derived=derived).channels["grade"] is ChannelState.DERIVED
    assert stream_coverage(fresh, hr_source=None).channels["grade"] is ChannelState.PRESENT
    # Already carried: returned as is, nothing derived.
    again, derived_again = complete_derived_channels(fresh)
    assert derived_again == () and again is fresh


def test_interpolated_seconds_are_counted_from_the_gap_fill():
    records, _ = _records(100)
    for r in records[10:30]:
        r.is_interpolated = True
    payload, _ = build_stream_payload(records, step_s=5)
    assert payload.interpolated_seconds == 20
    assert stream_coverage(payload, hr_source=None).interpolated_fraction == pytest.approx(0.2)


def test_an_old_payload_decodes_with_interpolation_unrecorded():
    """The field arrived on 2026-09-13; bytes stored without it must still
    decode, and their coverage must say "not recorded" rather than 0."""
    payload = decode_stream(zlib.compress(b'{"step_s":5,"channels":{"hr":[140.0,141.0]}}'))
    assert payload.interpolated_seconds is None
    coverage = stream_coverage(payload, hr_source=None)
    assert coverage.interpolated_fraction is None
    assert "not recorded" in coverage.statement


# ---------------------------------------------------------------------------
# #319 — the coverage block
# ---------------------------------------------------------------------------


def test_coverage_names_a_channel_not_carried_and_never_serves_a_zero_series():
    """The measurable claim: a synthetic activity with no power stream
    produces a coverage block naming power as not carried — and there is no
    power series anywhere, zeros or otherwise."""
    records, _ = _records(60)  # power=None on every record
    payload, _ = build_stream_payload(records, step_s=5)
    coverage = stream_coverage(payload, hr_source=HrSource.WRIST_OPTICAL)

    assert "power" not in payload.channels
    assert coverage.channels["power"] is ChannelState.NOT_CARRIED
    assert "power" in coverage.not_carried and "power" not in coverage.channels_present
    assert coverage.channels["hr"] is ChannelState.PRESENT and "hr" in coverage.channels_present
    assert set(coverage.channels) == set(STREAM_CHANNELS)  # every channel, every time
    assert coverage.hr_source is HrSource.WRIST_OPTICAL
    assert "not carried: power" in coverage.statement
    assert coverage.samples == 12 and coverage.step_s == 5


def test_a_recording_without_speed_carries_no_distance():
    """The distance channel is the recorded speed summed, so a recording with no speed reading at
    all (a strength or yoga session, a watch that wrote no speed) has no distance to carry: summed
    as 0 m/s it read "distance present" in the coverage block and offered a distance axis on which
    the whole session sat at 0 m. A pause's rest sample (0 m/s by construction) is no reading."""
    start = datetime(2026, 3, 2, 18, 0, tzinfo=timezone.utc)
    recorded = [*range(40), *range(70, 130)]  # a 30 s device pause in the middle
    records = [
        FitRecord(timestamp=start + timedelta(seconds=t), hr=120 + (t % 4), power=None, speed=None,
                  cadence=None, position=None, altitude=None)
        for t in recorded
    ]
    filled = _fill_timestamp_gaps(records, pause_seconds=30)
    assert any(r.is_pause for r in filled)
    payload, _ = build_stream_payload(filled, step_s=5)
    coverage = stream_coverage(payload, hr_source=HrSource.WRIST_OPTICAL)

    assert "speed" not in payload.channels
    assert "distance" not in payload.channels
    assert coverage.channels["distance"] is ChannelState.NOT_CARRIED
    assert "distance" not in coverage.channels_present
    assert payload.channels["hr"]  # the heart rate is still carried


def test_coverage_keeps_carried_empty_apart_from_not_carried():
    payload = StreamPayload(step_s=5, channels={"hr": [140.0, 141.0], "power": [None, None]})
    coverage = stream_coverage(payload, hr_source=None)
    assert coverage.channels["power"] is ChannelState.CARRIED_EMPTY
    assert coverage.channels["speed"] is ChannelState.NOT_CARRIED
    assert coverage.carried_empty == ["power"] and "power" not in coverage.not_carried
    assert coverage.hr_source == "not_recorded"
    assert "carried but empty: power" in coverage.statement


def test_coverage_serialises_to_plain_json():
    payload = StreamPayload(step_s=5, channels={"hr": [140.0]})
    dumped = stream_coverage(payload, hr_source=HrSource.PAIRED_SENSOR).model_dump(mode="json")
    assert dumped["channels"]["hr"] == "present" and dumped["channels"]["grade"] == "not_carried"
    assert dumped["hr_source"] == "paired_sensor"


# ---------------------------------------------------------------------------
# Pipeline bug hunt 2026-10 (BH-17): a pause second carries no reading
# ---------------------------------------------------------------------------

#: The paused shape below: recorded seconds 0..62, a 30 s device pause (63..92), recorded 93..152.
_PAUSE = (63, 93)


def _paused_records() -> list[FitRecord]:
    """60-odd seconds at about 150 bpm, a 30 s device pause starting three seconds into a 5 s
    bin, 60 seconds more — gap-filled the way ``parse_fit`` fills it, the session's pause budget
    covering the hole (so the pause seconds are the gap-fill's rest samples: HR 0, 0 W, 0 m/s)."""
    start = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)
    recorded = [*range(_PAUSE[0]), *range(_PAUSE[1], _PAUSE[1] + 60)]
    records = [
        FitRecord(timestamp=start + timedelta(seconds=t), hr=150 + (t % 3), power=210, speed=8.0, cadence=90,
                  position=None, altitude=12.0)
        for t in recorded
    ]
    return _fill_timestamp_gaps(records, pause_seconds=_PAUSE[1] - _PAUSE[0])


def test_a_pause_second_carries_no_reading_in_the_stream():
    """The gap-fill writes a pause second as HR 0 / 0 W / 0 m/s / cadence 0 so the 1 Hz stream
    stays positionally honest; binned as values, every toolkit statistic read them as
    measurements, and the bin straddling the pause averaged real seconds with zeros
    (150, 150, 150, 0, 0 → 90). The interval analytics already mask them (audit 2.15)."""
    filled = _paused_records()
    assert sum(r.is_pause for r in filled) == _PAUSE[1] - _PAUSE[0]
    payload, _ = build_stream_payload(filled, step_s=5)

    for name in ("hr", "power", "speed", "cadence"):
        series = payload.channels[name]
        assert series[13:18] == [None] * 5, name  # bins 13..17 = seconds 65..89, wholly paused
        assert 0 not in series, name  # no zero anywhere: a pause is a gap
    # Bin 12 (60..64): three recorded seconds, two paused — the mean of the three.
    assert payload.channels["hr"][12] == pytest.approx(statistics.mean(150 + t % 3 for t in (60, 61, 62)), abs=0.01)
    # Bin 18 (90..94): three paused seconds, then 93 and 94.
    assert payload.channels["hr"][18] == pytest.approx(statistics.mean(150 + t % 3 for t in (93, 94)), abs=0.01)
    assert payload.channels["power"][12] == 210.0 and payload.channels["speed"][18] == 8.0
    # A paused athlete travels nowhere, and is still somewhere.
    distance = payload.channels["distance"]
    assert distance[13] == distance[17] == pytest.approx(8.0 * _PAUSE[0])
    assert distance[-1] == pytest.approx(8.0 * 123)
    assert payload.channels["altitude"][15] == 12.0
    assert payload.pause_masked is True


def test_a_zero_heart_rate_is_never_binned():
    """0 bpm is not a reading, wherever a FitData came from."""
    records, _ = _records(10, hr=0)
    payload, _ = build_stream_payload(records, step_s=5)
    assert "hr" not in payload.channels


def test_the_pause_marker_survives_the_read_time_completion():
    records, _ = _records(600, speed=2.0)
    for i, r in enumerate(records):
        r.altitude = 100.0 + 0.1 * i
    fresh, _ = build_stream_payload(records, step_s=5)
    stored = StreamPayload(
        step_s=5, channels={k: v for k, v in fresh.channels.items() if k != "grade"},
        interpolated_seconds=0, pause_masked=True,
    )
    completed, derived = complete_derived_channels(stored)
    assert derived == ("grade",)
    assert completed.pause_masked is True and completed.interpolated_seconds == 0


def test_a_payload_stored_before_the_marker_reads_as_unmarked():
    """The marker arrived with the bug hunt; bytes stored without it decode as None ("this
    payload predates masking"), never as False."""
    payload = decode_stream(zlib.compress(b'{"step_s":5,"channels":{"hr":[140.0,0.0]},"interpolated_seconds":0}'))
    assert payload.pause_masked is None
    assert decode_stream(encode_stream(payload)).pause_masked is None


def test_a_coast_stays_a_reading_in_the_stream():
    """Only a pause second is masked: a recorded 0 W coast, a cadence of 0 and a standing
    0 m/s are readings, binned as 0 on a marked payload."""
    records, _ = _records(10, power=0, speed=0.0)
    for r in records:
        r.cadence = 0
    payload, _ = build_stream_payload(records, step_s=5)
    assert payload.pause_masked is True
    for name in ("power", "speed", "cadence"):
        assert payload.channels[name] == [0.0, 0.0], name


# ---------------------------------------------------------------------------
# A recording hole breaks the grade window (WP1 review, BH-67)
# ---------------------------------------------------------------------------


def _climb_with_a_hole(hole: tuple[int, int]) -> list[FitRecord]:
    """A steady 0.5 % climb at 9 m/s (0.045 m a second), recorded every second but ``hole``
    — the timer running, so the gap-fill fills it as missing seconds — and gap-filled the way
    ``parse_fit`` fills a file whose elapsed time equals its timer."""
    start = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)
    records = [
        FitRecord(timestamp=start + timedelta(seconds=t), hr=145, power=210, speed=9.0, cadence=88,
                  position=None, altitude=100.0 + 0.045 * t)
        for t in range(1800) if not hole[0] <= t < hole[1]
    ]
    return _fill_timestamp_gaps(records, pause_seconds=0)


def test_the_grade_window_never_spans_a_recording_hole():
    """Distance holds still through a hole the athlete rode, climbing 35 m unrecorded: a window
    across it divided that climb by the few metres either side of it, and the bins beside the
    hole read 20 %+ on a 0.5 % road. Each side of the hole is graded on its own."""
    filled = _climb_with_a_hole((600, 1380))
    assert sum(1 for r in filled if r.hr is None) == 780  # the hole is missing, not invented
    payload, _ = build_stream_payload(filled, step_s=5)
    grade = [g for g in payload.channels["grade"] if g is not None]
    assert grade and max(grade) <= 0.6 and min(grade) >= 0.4
    assert payload.channels["distance"][-1] == pytest.approx(9.0 * (1800 - 780))


def test_derive_grade_never_spans_a_break():
    """A 1 m step in altitude across bin 5, 10 m of travel per bin: with no break the windows
    across the step read it as a 1-2 % climb on flat ground; a break at bin 5 grades each side
    alone."""
    altitude = [100.0] * 5 + [None] + [101.0] * 6
    distance = [10.0 * i for i in range(12)]
    whole = derive_grade(altitude, distance)
    assert max(g for g in whole if g is not None) > 0
    broken = derive_grade(altitude, distance, breaks=[5])
    assert broken is not None and {g for g in broken if g is not None} == {0.0}
    assert broken[5] is None
