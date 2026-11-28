from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import traen.transformers.fit_parser as fit_parser
from tests.traen.transformers import fit_factory as ff
from traen.transformers.fit_parser import (
    FitData,
    FitLap,
    FitRecord,
    FitSession,
    _as_datetime,
    _fill_timestamp_gaps,
    parse_fit,
)


def test_fit_data_dataclass():
    """FitData can be constructed with records, laps, and session."""
    record = FitRecord(timestamp=None, hr=145, power=None, speed=3.0, cadence=170, position=None, altitude=None)
    lap = FitLap(start=None, duration_s=600, distance_m=1000.0, avg_hr=145, max_hr=155, avg_power=None, avg_cadence=170)
    session = FitSession(sport="running", total_time_s=3600, total_distance_m=10000.0)
    data = FitData(records=[record], laps=[lap], session=session)

    assert len(data.records) == 1
    assert len(data.laps) == 1
    assert data.session.sport == "running"


def test_parse_fit_returns_fit_data():
    """parse_fit over the repo's Zwift FIT file — a synthetic FTP-test ride in the
    layout Zwift writes (``fixtures/make_zwift_fixture.py``).

    The fake-message tests in this file pin our wiring but not fitparse's actual
    vocabulary. This one exercises the real decode path end to end over FIT
    bytes: records, gap-filling, laps (including the 1200 s main effort), and
    session totals."""
    fit = parse_fit((Path(__file__).parent / "fixtures" / "zwift_app_authored.fit").read_bytes())

    assert fit.session.sport == "cycling"
    assert fit.session.total_time_s == 2856.0
    assert len(fit.records) >= 2856  # 1 Hz plus filled pause seconds
    assert len(fit.laps) == 10
    assert 1200 in [lap.duration_s for lap in fit.laps]


def test_the_zwift_fixture_is_its_generator_output():
    """The committed file is exactly what its generator writes, so it stays synthetic: a
    recorded ride dropped in its place fails here. After changing the generator, rerun it
    (its docstring says how)."""
    from tests.traen.transformers.fixtures import make_zwift_fixture

    assert make_zwift_fixture.FIXTURE.read_bytes() == make_zwift_fixture.build()


def test_parse_fit_corrupt_bytes_raises():
    """parse_fit with corrupt bytes raises ValueError."""
    with pytest.raises(ValueError, match="Failed to parse FIT"):
        parse_fit(b"not a fit file")


def test_parse_fit_empty_bytes_raises():
    """parse_fit with empty bytes raises ValueError."""
    with pytest.raises(ValueError, match="Failed to parse FIT"):
        parse_fit(b"")


def test_fit_lap_trigger_and_max_power():
    """FitLap can be created with trigger and max_power fields."""
    lap = FitLap(
        start=None,
        duration_s=300,
        distance_m=1000.0,
        avg_hr=150,
        max_hr=165,
        avg_power=250,
        avg_cadence=90,
        trigger="manual",
        max_power=320,
    )
    assert lap.trigger == "manual"
    assert lap.max_power == 320


def test_as_datetime_passes_datetime_through():
    """An already-decoded FIT date_time (a datetime) is returned unchanged."""
    dt = datetime(2023, 4, 4, 19, 2, 17)
    assert _as_datetime(dt) is dt


def test_as_datetime_maps_non_datetime_to_none():
    """fitparse leaves FIT 'system time' date_time values as raw ints; these are not
    wall-clock times, so they normalize to None rather than leaking an int into
    FitLap.start (declared datetime | None) and breaking int - datetime arithmetic."""
    assert _as_datetime(1234) is None
    assert _as_datetime(0) is None
    assert _as_datetime("2023-04-04") is None


def test_as_datetime_none_stays_none():
    assert _as_datetime(None) is None


def test_fit_lap_trigger_and_max_power_defaults():
    """FitLap defaults to trigger='unknown' and max_power=None."""
    lap = FitLap(
        start=None,
        duration_s=300,
        distance_m=1000.0,
        avg_hr=150,
        max_hr=165,
        avg_power=250,
        avg_cadence=90,
    )
    assert lap.trigger == "unknown"
    assert lap.max_power is None


# ---------------------------------------------------------------------------
# Gap-filling tests
# ---------------------------------------------------------------------------


def _make_records(
    timestamps_s: list[int], hr: int = 150, speed: float = 3.0, altitude: float | None = 100.0
) -> list[FitRecord]:
    """Helper: build FitRecords at given second offsets from a base time."""
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        FitRecord(
            timestamp=base + timedelta(seconds=t),
            hr=hr,
            power=None,
            speed=speed,
            cadence=170,
            position=None,
            altitude=altitude,
        )
        for t in timestamps_s
    ]


class TestFillTimestampGaps:
    def test_45s_gap_produces_45_synthetic_records(self):
        """A 45-second pause inserts 45 rest records (one per missing second)."""
        # 3 real records, then a 45-second gap, then 3 more real records
        records = _make_records([0, 1, 2, 48, 49, 50])
        filled = _fill_timestamp_gaps(records)
        # Original 6 + 45 gap-fill records (seconds 3..47)
        assert len(filled) == 6 + 45

    def test_synthetic_records_have_rest_values(self):
        """Gap-filled records have hr=0, speed=0, power=0, cadence=0."""
        records = _make_records([0, 1, 10])  # 8-second gap (seconds 2..9)
        filled = _fill_timestamp_gaps(records)
        synthetic = [r for r in filled if r.hr == 0]
        assert len(synthetic) == 8
        for r in synthetic:
            assert r.hr == 0
            assert r.speed == 0.0
            assert r.power == 0
            assert r.cadence == 0
            assert r.position is None
            assert r.is_pause is True

    def test_altitude_carried_forward(self):
        """Gap-filled records inherit altitude from the preceding real record."""
        records = _make_records([0, 1, 10], altitude=250.0)
        filled = _fill_timestamp_gaps(records)
        synthetic = [r for r in filled if r.hr == 0]
        for r in synthetic:
            assert r.altitude == 250.0

    def test_2s_smart_recording_is_interpolated_not_paused(self):
        """Timer metadata distinguishes sparse recording from a real pause."""
        records = _make_records([0, 2, 4, 6])  # 2s gaps everywhere
        filled = _fill_timestamp_gaps(records, pause_seconds=0)
        assert len(filled) == 7
        assert all(not r.is_pause for r in filled)
        assert all(r.hr == 150 and r.speed == 3.0 for r in filled)

    def test_no_timestamps_returns_unchanged(self):
        """Records without timestamps pass through unchanged."""
        records = [
            FitRecord(timestamp=None, hr=150, power=None, speed=3.0, cadence=170, position=None, altitude=None)
            for _ in range(5)
        ]
        filled = _fill_timestamp_gaps(records)
        assert len(filled) == 5

    def test_single_record_returns_unchanged(self):
        records = _make_records([0])
        filled = _fill_timestamp_gaps(records)
        assert len(filled) == 1

    def test_multiple_gaps_filled(self):
        """Multiple pauses in a session all get filled."""
        # Rep1: 0-2, gap 3-9, Rep2: 10-12, gap 13-19, Rep3: 20-22
        records = _make_records([0, 1, 2, 10, 11, 12, 20, 21, 22])
        filled = _fill_timestamp_gaps(records)
        # 9 real + 7 fill (3..9) + 7 fill (13..19) = 23
        assert len(filled) == 23

    def test_timestamps_are_sequential(self):
        """After gap-filling, all timestamps are sequential with no gaps > 1s."""
        records = _make_records([0, 1, 2, 50, 51, 52])
        filled = _fill_timestamp_gaps(records)
        for i in range(1, len(filled)):
            delta = (filled[i].timestamp - filled[i - 1].timestamp).total_seconds()
            assert delta == 1.0


class _FakeField:
    def __init__(self, name, value):
        self.name, self.value = name, value


class _FakeMessage:
    def __init__(self, name, values: dict):
        self.name = name
        self.fields = [_FakeField(k, v) for k, v in values.items()]


class _FakeFitFile:
    def __init__(self, messages):
        self._messages = messages

    def parse(self):
        pass

    def get_messages(self):
        return self._messages


def test_parse_fit_maps_dynamics_record_and_lap_fields(monkeypatch):
    import traen.transformers.fit_parser as fp

    ts = datetime(2026, 5, 13, 7, 14, 9, tzinfo=timezone.utc)
    messages = [
        _FakeMessage("record", {
            "timestamp": ts, "heart_rate": 148, "power": 289,
            "enhanced_speed": 2.87, "cadence": 83, "enhanced_altitude": 18.2,
            "stance_time": 247.6, "stance_time_balance": 50.42,
            "vertical_oscillation": 88.6, "vertical_ratio": 8.4,
            "step_length": 1049.2,
        }),
        _FakeMessage("lap", {
            "start_time": ts, "total_timer_time": 341.0, "total_distance": 1000.0,
            "avg_heart_rate": 141, "max_heart_rate": 152, "avg_power": 297,
            "avg_running_cadence": 82, "lap_trigger": "manual", "max_power": 351,
            "total_ascent": 12.0, "total_descent": 7.0, "avg_stance_time": 247.0,
            "avg_vertical_oscillation": 88.0, "avg_step_length": 1049.0,
            "max_running_cadence": 87, "normalized_power": 301,
        }),
        _FakeMessage("session", {"sport": "running", "total_timer_time": 2046.0,
                                 "total_distance": 5874.0}),
    ]
    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(messages))

    data = fp.parse_fit(b"stub-not-a-zip")

    r = data.records[0]
    assert r.stance_time == 247.6
    assert r.stance_time_balance == 50.42
    assert r.vertical_oscillation == 88.6
    assert r.vertical_ratio == 8.4
    assert r.step_length == 1049.2
    # A running FIT counts one foot: 83 strides/min is 166 steps/min.
    assert r.cadence == 166

    lap = data.laps[0]
    assert lap.total_ascent == 12.0 and lap.total_descent == 7.0
    assert lap.avg_stance_time == 247.0
    assert lap.avg_vertical_oscillation == 88.0
    assert lap.avg_step_length == 1049.0
    assert lap.avg_cadence == 164
    assert lap.max_cadence == 174
    assert lap.normalized_power == 301


def _cadence_messages(sport: str) -> list:
    ts = datetime(2026, 5, 13, 7, 14, 9, tzinfo=timezone.utc)
    return [
        _FakeMessage("record", {"timestamp": ts, "heart_rate": 140, "cadence": 82, "fractional_cadence": 0.5}),
        _FakeMessage("record", {"timestamp": ts + timedelta(seconds=1), "heart_rate": 141, "cadence": None}),
        _FakeMessage("record", {"timestamp": ts + timedelta(seconds=2), "heart_rate": 141, "cadence": 82}),
        _FakeMessage("lap", {
            "start_time": ts, "total_timer_time": 3.0,
            "avg_cadence": 81, "avg_fractional_cadence": 0.5, "max_cadence": 90,
        }),
        _FakeMessage("session", {"sport": sport, "total_timer_time": 3.0}),
    ]


@pytest.mark.parametrize("sport", ["running", "walking", "hiking"])
def test_step_sports_report_cadence_in_steps_per_minute(monkeypatch, sport):
    """FIT cadence for a step sport counts one leg; the archive's activity-level
    figure (Garmin's steps-per-minute summary) was exactly twice the lap figure on
    every run. Records and laps now speak steps per minute like the header, with
    the profile's half-stride ``fractional_cadence`` folded in before doubling."""
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_cadence_messages(sport)))
    data = fp.parse_fit(b"stub")
    assert [r.cadence for r in data.records] == [165, None, 164]
    assert data.laps[0].avg_cadence == 163
    assert data.laps[0].max_cadence == 180


def test_cycling_cadence_is_left_alone(monkeypatch):
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_cadence_messages("cycling")))
    data = fp.parse_fit(b"stub")
    assert [r.cadence for r in data.records] == [82, None, 82]
    assert data.laps[0].avg_cadence == 81
    assert data.laps[0].max_cadence == 90


def test_fit_record_and_lap_new_fields_default_none():
    r = FitRecord(timestamp=None, hr=None, power=None, speed=None, cadence=None,
                  position=None, altitude=None)
    assert r.stance_time is None and r.step_length is None
    lap = FitLap(start=None, duration_s=60, distance_m=None, avg_hr=None,
                 max_hr=None, avg_power=None, avg_cadence=None)
    assert lap.total_ascent is None and lap.normalized_power is None


# ---------------------------------------------------------------------------
# Interpolation exposure (smart recording)
# ---------------------------------------------------------------------------


class TestInterpolationExposure:
    def test_interpolated_samples_are_flagged_and_pause_samples_are_not(self):
        filled = _fill_timestamp_gaps(_make_records([0, 2, 4, 6]), pause_seconds=0)
        assert [r.is_interpolated for r in filled] == [False, True, False, True, False, True, False]
        assert not any(r.is_pause for r in filled)

        paused = _fill_timestamp_gaps(_make_records([0, 1, 10]))  # legacy: every gap is a pause
        assert sum(r.is_pause for r in paused) == 8
        assert not any(r.is_interpolated for r in paused)

    def test_parse_fit_exposes_interpolated_seconds(self, monkeypatch):
        import traen.transformers.fit_parser as fp

        ts = datetime(2026, 5, 13, 7, 14, 9, tzinfo=timezone.utc)
        messages = [
            _FakeMessage("record", {"timestamp": ts + timedelta(seconds=s), "heart_rate": 140, "power": 200})
            for s in (0, 3, 6, 9)
        ]
        messages.append(_FakeMessage("session", {
            "sport": "cycling", "start_time": ts, "total_timer_time": 10.0, "total_elapsed_time": 10.0,
        }))
        monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(messages))

        data = fp.parse_fit(b"stub")

        assert len(data.records) == 10
        assert data.interpolated_seconds == 6
        assert data.session_count == 1
        assert not any(r.is_pause for r in data.records)

    def test_the_one_hz_zwift_fixture_is_barely_interpolated(self):
        """Its elapsed-minus-timer budget covers every missing second but one."""
        fit = parse_fit((Path(__file__).parent / "fixtures" / "zwift_app_authored.fit").read_bytes())
        assert fit.session_count == 1
        assert fit.interpolated_seconds == 1
        assert sum(r.is_pause for r in fit.records) == 45


# ---------------------------------------------------------------------------
# Multi-sport files
# ---------------------------------------------------------------------------


def _multisport_messages(*, timestamps: bool = True) -> list:
    """Swim 60 s, bike 240 s, run 120 s — each leg's records then its `session`,
    the way a triathlon file is laid out. The bike and run legs each hold a 30 s
    device pause (a timestamp gap that leg's elapsed − timer accounts for)."""
    t0 = datetime(2026, 7, 1, 7, 0, 0, tzinfo=timezone.utc)
    legs = [("swimming", 60, 0), ("cycling", 240, 30), ("running", 120, 30)]
    messages: list = []
    clock = t0
    for sport, timer_s, pause_s in legs:
        start = clock
        for i in range(timer_s):
            if pause_s and i == timer_s // 2:
                clock += timedelta(seconds=pause_s)  # paused: no records
            messages.append(_FakeMessage("record", {
                "timestamp": clock if timestamps else None,
                "heart_rate": 140,
                "cadence": 80 if sport == "running" else 90,
                "power": 200 if sport == "cycling" else None,
            }))
            clock += timedelta(seconds=1)
        messages.append(_FakeMessage("session", {
            "sport": sport,
            "start_time": start if timestamps else None,
            "total_timer_time": float(timer_s),
            "total_elapsed_time": float(timer_s + pause_s),
            "total_distance": float(timer_s * 3),
        }))
    return messages


def test_multisport_main_session_is_the_sport_owning_most_recorded_time(monkeypatch):
    """The last `session` message used to win — the run leg of a triathlon file, or
    its final transition (audit 2.15). The main leg is the sport that owns most
    of the recorded seconds; the count says the file carried more than one."""
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_multisport_messages()))
    data = fp.parse_fit(b"stub")

    assert data.session_count == 3
    assert data.session.sport == "cycling"
    assert data.session.total_time_s == 240.0
    assert data.session.start_time == datetime(2026, 7, 1, 7, 1, 0, tzinfo=timezone.utc)


def test_multisport_step_cadence_is_normalised_per_leg(monkeypatch):
    """The run leg's one-foot cadence doubles; the bike and swim legs are left alone.
    With the last session (running) deciding for the whole file, every leg doubled."""
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_multisport_messages()))
    data = fp.parse_fit(b"stub")

    cadences = [r.cadence for r in data.records if not r.is_pause]
    assert cadences[:300] == [90] * 300  # swim 60 + bike 240
    assert cadences[300:] == [160] * 120  # run


def test_multisport_pause_budget_is_the_whole_files(monkeypatch):
    """Each leg's elapsed − timer is a pause in the ONE record stream; the main
    leg's budget alone would leave the other leg's pause interpolated as if the
    athlete had kept moving."""
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_multisport_messages()))
    data = fp.parse_fit(b"stub")

    assert len(data.records) == 420 + 60
    assert sum(r.is_pause for r in data.records) == 60
    assert data.interpolated_seconds == 0


def test_multisport_without_timestamps_prefers_the_longest_timer_time(monkeypatch):
    import traen.transformers.fit_parser as fp

    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_multisport_messages(timestamps=False)))
    data = fp.parse_fit(b"stub")

    assert data.session_count == 3
    assert data.session.sport == "cycling"
    # Nothing can be attributed to a leg, so no leg's cadence rule is applied.
    assert {r.cadence for r in data.records} == {80, 90}


def test_multisport_record_with_a_system_time_timestamp_is_placed_not_a_crash(monkeypatch):
    """fitparse leaves a FIT "system time" (seconds since boot) as a raw int. It
    is not a wall-clock time: it belongs to no leg and fills no gap, rather than
    raising a TypeError against a session window or a neighbouring datetime."""
    import traen.transformers.fit_parser as fp

    messages = _multisport_messages()
    odd_one = [m for m in messages if m.name == "record"][100]  # inside the bike leg
    for f in odd_one.fields:
        if f.name == "timestamp":
            f.value = 1234
    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(messages))

    data = fp.parse_fit(b"stub")

    assert data.session_count == 3 and data.session.sport == "cycling"
    assert data.records[100].timestamp is None
    assert fp._owner_of(1234, [data.session]) == -1


# ---------------------------------------------------------------------------
# #319 — pool-swim `length` messages
# ---------------------------------------------------------------------------


def _pool_swim_messages(ts):
    """A 25 m pool swim in fitparse's own vocabulary for mesg 101 (`length`):
    `total_timer_time`, `total_strokes`, `swim_stroke`, `length_type`, and the
    session's `pool_length`. Two swum lengths, a rest at the wall, a drill.

    No pool-swim FIT file exists under tests/ (the one fixture file is a Zwift
    ride), so this pins OUR wiring against the profile's field names — read
    off `fitparse/profile.py`, not invented here (gap 8's "a hand-built fixture
    is not coverage of a parser" is why the names are the profile's)."""
    return [
        _FakeMessage("length", {
            "start_time": ts, "total_timer_time": 22.5, "total_elapsed_time": 22.5,
            "total_strokes": 18, "avg_speed": 1.111, "swim_stroke": "freestyle", "length_type": "active",
        }),
        _FakeMessage("length", {
            "start_time": ts + timedelta(seconds=23), "total_timer_time": 23.1,
            "total_strokes": 19, "swim_stroke": "freestyle", "length_type": "active",
        }),
        _FakeMessage("length", {
            "start_time": ts + timedelta(seconds=46), "total_timer_time": 15.0,
            "total_strokes": 0, "length_type": "idle",
        }),
        # An enum fitparse did not resolve arrives as the raw int; 1 is active.
        _FakeMessage("length", {
            "start_time": ts + timedelta(seconds=61), "total_timer_time": 24.0,
            "total_strokes": 0, "swim_stroke": "drill", "length_type": 1,
        }),
        _FakeMessage("lap", {"start_time": ts, "total_timer_time": 85.0, "total_distance": 75.0}),
        _FakeMessage("session", {
            "sport": "swimming", "sub_sport": "lap_swimming", "total_timer_time": 85.0,
            "total_distance": 75.0, "pool_length": 25.0,
        }),
    ]


def test_pool_swim_lengths_are_parsed_from_length_messages(monkeypatch):
    import traen.transformers.fit_parser as fp

    ts = datetime(2026, 9, 1, 6, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(_pool_swim_messages(ts)))

    data = fp.parse_fit(b"stub-not-a-zip")

    assert data.session.pool_length_m == 25.0
    assert len(data.lengths) == 4
    first, second, rest, drill = data.lengths
    assert first.is_active and first.stroke_count == 18 and first.swim_stroke == "freestyle"
    assert first.duration_s == 22.5 and first.start == ts
    assert second.stroke_count == 19
    assert not rest.is_active and rest.swim_stroke is None and rest.duration_s == 15.0
    assert drill.is_active and drill.length_type == "1" and drill.swim_stroke == "drill"
    # Laps stay laps: the lap beside the lengths is untouched by them.
    assert len(data.laps) == 1 and data.laps[0].duration_s == 85


def test_a_raw_zero_length_type_reads_as_idle(monkeypatch):
    """`length_type` 0 is idle in the profile; a raw 0 must not become a rep."""
    import traen.transformers.fit_parser as fp

    ts = datetime(2026, 9, 1, 6, 30, tzinfo=timezone.utc)
    messages = [
        _FakeMessage("length", {"start_time": ts, "total_timer_time": 12.0, "length_type": 0}),
        _FakeMessage("session", {"sport": "swimming", "total_timer_time": 12.0}),
    ]
    monkeypatch.setattr(fp.fitparse, "FitFile", lambda b: _FakeFitFile(messages))
    assert not fp.parse_fit(b"stub-not-a-zip").lengths[0].is_active


def test_a_file_without_length_messages_has_no_lengths():
    """The Zwift fixture is a ride: no lengths, and no pool length on its session."""
    fit = parse_fit((Path(__file__).parent / "fixtures" / "zwift_app_authored.fit").read_bytes())
    assert fit.lengths == [] and fit.session.pool_length_m is None


# ---------------------------------------------------------------------------
# Samples that mean what they say (pipeline bug hunt 2026-10, WP1)
#
# A recorded 0 is 0; an impossible 0 is missing; a pause is a gap; the clock
# never invents hours. Each shape below is FIT bytes in the layout the
# read-only production census recorded (tests/traen/transformers/fit_factory.py),
# decoded by the real fitparse.
# ---------------------------------------------------------------------------


def _offsets(records: list[FitRecord]) -> list[float]:
    t0 = records[0].timestamp
    return [(r.timestamp - t0).total_seconds() for r in records]


class TestARecordedZeroIsZero:
    """BH-01: ``enhanced_speed or speed`` turned a recorded 0.0 into None on the files that
    carry only the enhanced pair (most device files in the census), and altitude 0.0 the
    same way."""

    def test_a_standing_second_and_sea_level_parse_as_zero(self):
        data = parse_fit(ff.track_session_with_standing_rests().fit_bytes)
        first_rest = ff.TRACK_JOG_S + ff.TRACK_REP_S
        rest = data.records[first_rest : first_rest + ff.TRACK_REST_S]
        assert [r.speed for r in rest] == [0.0] * ff.TRACK_REST_S
        assert data.records[0].altitude == 0.0
        assert data.records[0].speed == ff.TRACK_JOG_SPEED

    def test_the_device_field_layout_changes_no_sample(self):
        """The legacy ``speed`` and ``altitude`` beside the enhanced pair used to rescue the
        zero; the samples are now the same whichever fields the device wrote."""
        enhanced = parse_fit(ff.track_session_with_standing_rests().fit_bytes)
        legacy = parse_fit(ff.track_session_with_standing_rests(legacy_record_fields=True).fit_bytes)
        assert [(r.speed, r.altitude) for r in enhanced.records] == [(r.speed, r.altitude) for r in legacy.records]

    def test_a_stop_inside_a_smart_recording_gap_ramps_down_to_zero(self):
        """Smart recording: a sample every 4 s, moving, then stopped. With the stop read as
        None, ``_interpolate(3.0, None)`` copied the moving speed across the gap."""
        messages = ff.garmin_watch_header() + [
            ff.fit_record(0, heart_rate=140, enhanced_speed=3.0),
            ff.fit_record(4, heart_rate=140, enhanced_speed=0.0),
            ff.fit_record(8, heart_rate=138, enhanced_speed=0.0),
            ff.fit_record(12, heart_rate=139, enhanced_speed=3.0),
            ff.fit_session("running", timer_s=13, elapsed_s=13, distance_m=24.0),
        ]
        data = parse_fit(ff.encode_census_fit(messages))
        assert [r.speed for r in data.records] == pytest.approx(
            [3.0, 2.25, 1.5, 0.75, 0.0, 0.0, 0.0, 0.0, 0.0, 0.75, 1.5, 2.25, 3.0]
        )


class TestAnImpossibleZeroIsMissing:
    """BH-05: Zwift with no strap paired writes ``heart_rate = 0`` on every record and lap.
    0 bpm is not a reading; 0 W is (coasting), and so is cadence 0."""

    def test_a_written_zero_heart_rate_parses_as_no_reading(self):
        data = parse_fit(ff.zwift_ride_without_hr_strap().fit_bytes)
        assert data.records and all(r.hr is None for r in data.records)
        assert [(lap.avg_hr, lap.max_hr) for lap in data.laps] == [(None, None)] * len(data.laps)
        assert all(r.power is not None and r.power > 0 for r in data.records)

    def test_coasting_power_and_cadence_zeros_stay_readings(self):
        messages = ff.garmin_watch_header(power_meter=True) + [
            ff.fit_record(t, heart_rate=130, power=0 if t % 2 else 180, cadence=0 if t % 2 else 85,
                          enhanced_speed=8.0)
            for t in range(10)
        ] + [ff.fit_session("cycling", timer_s=10, elapsed_s=10, distance_m=80.0)]
        data = parse_fit(ff.encode_census_fit(messages))
        assert [r.power for r in data.records] == [180, 0] * 5
        assert [r.cadence for r in data.records] == [85, 0] * 5
        assert [r.hr for r in data.records] == [130] * 10


def test_a_lap_duration_rounds_its_timer_time():
    """BH-66: ``int()`` truncated a lap's timer time, biasing short reps fast (a 200 m in 40.9 s
    stored 40 s) and the CSS computed from two laps; the pool lengths beside them already round."""
    messages = ff.garmin_watch_header() + [
        ff.fit_record(0, heart_rate=150), ff.fit_record(81, heart_rate=150),
        ff.fit_lap(0, 40.9), ff.fit_lap(41, 40.4),
        ff.fit_session("running", timer_s=81.3, elapsed_s=82),
    ]
    data = parse_fit(ff.encode_census_fit(messages))
    assert [lap.duration_s for lap in data.laps] == [41, 40]


class TestDuplicateStamps:
    """BH-67: a duplicate timestamp was kept as an extra sample, so a 1 200-sample window was
    not 20 minutes; Zwift writes hundreds per ride, each followed by a 2-s step."""

    def test_a_duplicate_stamp_is_retimed_into_the_empty_second_after_it(self):
        fit, truth = ff.zwift_ride_with_duplicate_stamps()
        data = parse_fit(fit.fit_bytes)
        assert len(data.records) == ff.DUPLICATE_RIDE_S == fit.elapsed_s
        assert [r.power for r in data.records] == truth
        assert _offsets(data.records) == list(range(ff.DUPLICATE_RIDE_S))
        assert data.interpolated_seconds == 0

    def test_a_duplicate_with_no_empty_second_after_it_is_dropped(self):
        records = _make_records([0, 1, 1, 2, 3])
        records[2].hr = 151  # the duplicate's own reading
        filled = _fill_timestamp_gaps(records, pause_seconds=0)
        assert _offsets(filled) == [0, 1, 2, 3]
        assert [r.hr for r in filled] == [150, 150, 150, 150]

    def test_a_run_of_duplicates_fills_the_seconds_after_it_in_order(self):
        records = _make_records([0, 0, 0, 3])
        for i, r in enumerate(records):
            r.hr = 150 + i
        filled = _fill_timestamp_gaps(records, pause_seconds=0)
        assert _offsets(filled) == [0, 1, 2, 3]
        assert [r.hr for r in filled] == [150, 151, 152, 153]
        assert not any(r.is_interpolated for r in filled)

    def test_a_frozen_clock_costs_one_look_ahead_per_run(self, monkeypatch):
        """A clock that froze stamps every record with one second. The look-ahead for the
        first later stamp ran once per duplicate, so such a file cost the square of its
        length (8 000 records took most of a second; a ten-hour ride, minutes). Within one
        run of duplicates the answer is the same, so it runs once per run."""
        calls = []
        real = fit_parser._next_later_stamp

        def counting(records, start, stamp):
            calls.append(start)
            return real(records, start, stamp)

        monkeypatch.setattr(fit_parser, "_next_later_stamp", counting)
        filled = _fill_timestamp_gaps(_make_records([0] * 1000 + [1, 1, 5]), pause_seconds=0)
        assert len(calls) == 2  # the run of 0s, the run of 1s
        # One sample per second: the frozen run keeps its first record (no empty second
        # follows it), the second 1 moves into second 2, and 3 and 4 are interpolated.
        assert _offsets(filled) == [0, 1, 2, 3, 4, 5]


class TestLongHoles:
    """BH-67: with elapsed equal to timer there is no pause budget, and a hole of minutes was
    interpolated as if the athlete had kept moving; the census found 20-min observations 18-20 %
    above the figure from the real samples."""

    def test_a_long_hole_is_missing_not_invented(self):
        data = parse_fit(ff.zwift_ride_with_long_holes().fit_bytes)
        assert len(data.records) == ff.LONG_HOLE_RIDE_S
        for start, end in ff.LONG_HOLES:
            hole = data.records[start:end]
            assert all(r.hr is None and r.power is None and r.speed is None and r.cadence is None for r in hole)
            assert not any(r.is_interpolated or r.is_pause for r in hole)
        assert data.interpolated_seconds == 0

    def test_the_interpolation_bound_is_sixty_seconds(self):
        sixty = _fill_timestamp_gaps(_make_records([0, 61]), pause_seconds=0)  # 60 seconds missing
        assert len(sixty) == 62 and all(r.is_interpolated and r.hr == 150 for r in sixty[1:-1])
        longer = _fill_timestamp_gaps(_make_records([0, 62]), pause_seconds=0)  # 61 seconds missing
        assert len(longer) == 63
        assert all(r.hr is None and r.speed is None and not r.is_interpolated for r in longer[1:-1])

    def test_a_long_gap_the_pause_budget_covers_is_still_a_pause(self):
        filled = _fill_timestamp_gaps(_make_records([0, 1, 300, 301]), pause_seconds=298)
        assert sum(r.is_pause for r in filled) == 298 and not any(r.is_interpolated for r in filled)

    def test_the_uncovered_rest_of_a_long_gap_is_missing(self):
        """298 seconds missing, 100 of them a pause: the 198 the budget does not cover are a hole."""
        filled = _fill_timestamp_gaps(_make_records([0, 1, 300, 301]), pause_seconds=100)
        assert len(filled) == 302 and sum(r.is_pause for r in filled) == 100
        hole = [r for r in filled if not r.is_pause and r.hr is None]
        assert len(hole) == 198 and not any(r.is_interpolated for r in filled)


class TestPausesWhereTheTimerStopped:
    """The file's timer stop and start events say where it was paused. Given to the largest gaps
    instead, a short stop's seconds went to a longer smart-recording gap the athlete ran through,
    and the stop itself was interpolated as running."""

    #: A smart-recording run (a record every 3 s, 0..900 s): a 12 s recording gap with no stop at
    #: 300, a 9 s stop from 403 to 412 inside an 11 s gap, and a 60 s stop from 600 to 660.
    DECOY = (300, 313)
    SHORT_STOP = (403, 412)
    LONG_STOP = (600, 660)

    def _messages(self, *, events: bool):
        stamps = sorted({*range(0, 301, 3), *range(313, 401, 3), *range(412, 601, 3), 600, *range(660, 901, 3)})
        messages = ff.garmin_watch_header()
        messages += [ff.fit_record(t, heart_rate=150, enhanced_speed=3.0, cadence=85) for t in stamps]
        if events:
            timer, kind = ff.sim_fit.EVENT["timer"], ff.sim_fit.EVENT_TYPE
            for start, end in (self.SHORT_STOP, self.LONG_STOP):
                messages.append(("event", {"timestamp": ff.FIT_T0 + timedelta(seconds=start),
                                           "event": timer, "event_type": kind["stop_all"]}))
                messages.append(("event", {"timestamp": ff.FIT_T0 + timedelta(seconds=end),
                                           "event": timer, "event_type": kind["start"]}))
        stopped = sum(end - start for start, end in (self.SHORT_STOP, self.LONG_STOP))
        elapsed = 900
        messages.append(ff.fit_lap(0, elapsed - stopped, elapsed_s=elapsed,
                                   lap_trigger=ff.sim_fit.LAP_TRIGGER["session_end"]))
        messages.append(ff.fit_session("running", timer_s=elapsed - stopped, elapsed_s=elapsed))
        return messages, stopped

    @staticmethod
    def _paused_in(data: FitData, span: tuple[int, int]) -> int:
        return sum(1 for r in data.records[span[0] + 1 : span[1]] if r.is_pause)

    def test_each_stop_is_paused_where_the_timer_stopped(self):
        messages, stopped = self._messages(events=True)
        data = parse_fit(ff.encode_census_fit(messages))
        assert self._paused_in(data, self.DECOY) == 0
        assert self._paused_in(data, (400, 412)) == 10  # the stop's 9 s, and the second it had over
        assert self._paused_in(data, self.LONG_STOP) == 59  # every second the gap holds
        assert sum(r.is_pause for r in data.records) == stopped

    def test_without_timer_events_the_largest_gaps_take_the_budget(self):
        messages, stopped = self._messages(events=False)
        data = parse_fit(ff.encode_census_fit(messages))
        assert self._paused_in(data, self.LONG_STOP) == 59
        assert self._paused_in(data, self.DECOY) == stopped - 59
        assert self._paused_in(data, (400, 412)) == 0


class TestClockJump:
    """BH-07: a forward jump of the watch clock was interpolated into hours of moving samples,
    because elapsed equals timer and so no pause budget absorbed it. The stream now never runs
    past the elapsed time the file states (plus ``CLOCK_SLACK_S``): the excess is cut out of the
    step that holds it, and every later record, lap and length moves back by it."""

    def test_a_clock_jump_is_cut_out_of_the_timeline(self):
        jump = 6 * 3600
        data = parse_fit(ff.run_with_a_clock_jump(jump_s=jump).fit_bytes)
        total = 2 * ff.JUMP_HALF_S
        assert len(data.records) <= total + fit_parser.CLOCK_SLACK_S
        assert len(data.records) == total
        assert data.clock_jump_s == jump
        assert data.interpolated_seconds == 0
        assert _offsets(data.records) == list(range(total))
        t0 = data.records[0].timestamp
        assert [(lap.start - t0).total_seconds() for lap in data.laps] == [0, ff.JUMP_HALF_S]

    def test_smart_recording_across_a_jump_interpolates_its_own_gaps_only(self):
        data = parse_fit(ff.run_with_a_clock_jump(every_s=3).fit_bytes)
        total = 2 * ff.JUMP_HALF_S
        recorded = 2 * ff.JUMP_HALF_S // 3
        assert len(data.records) <= total + fit_parser.CLOCK_SLACK_S
        assert data.interpolated_seconds <= total - recorded
        assert abs(data.clock_jump_s - 6 * 3600) <= 3
        second_lap = (data.laps[1].start - data.records[0].timestamp).total_seconds()
        assert abs(second_lap - ff.JUMP_HALF_S) <= 3

    def test_a_long_pause_is_never_taken_for_a_clock_jump(self):
        """Two hours at a cafe with the watch paused: elapsed exceeds timer by the pause, so
        the span is within the elapsed time and the pause is filled as one."""
        messages = ff.garmin_watch_header() + [
            ff.fit_record(t, heart_rate=140, enhanced_speed=3.0) for t in (*range(300), *range(7500, 7800))
        ] + [ff.fit_session("running", timer_s=600, elapsed_s=7800, distance_m=1800.0)]
        data = parse_fit(ff.encode_census_fit(messages))
        assert data.clock_jump_s == 0
        assert len(data.records) == 7800 and sum(r.is_pause for r in data.records) == 7200

    def test_a_watch_left_stopped_after_its_last_record_pauses_no_timer_second(self):
        """A smart-recording run (a record every 3 s) with one 120 s pause, then the watch left
        stopped for 1000 s before it was saved: elapsed − timer is 1120 s, but only the pause lies
        between two records. The rest of the budget used to go to the smart-recording gaps, the
        largest first, so two thirds of the timer read as pause-fill and left the load, the zone
        minutes and the peaks. The records' span holds the pause and nothing more."""
        recorded = (*range(0, 600, 3), *range(720, 1200, 3))
        timer = 600 + 480
        messages = ff.garmin_watch_header() + [
            ff.fit_record(t, heart_rate=140, enhanced_speed=3.0) for t in recorded
        ] + [ff.fit_session("running", timer_s=timer, elapsed_s=1200 + 1000, distance_m=3240.0)]
        data = parse_fit(ff.encode_census_fit(messages))
        assert data.clock_jump_s == 0
        assert len(data.records) == 1198  # the records' span, 0 to 1197 s
        assert sum(not r.is_pause for r in data.records) == timer
        paused = [i for i, r in enumerate(data.records) if r.is_pause]
        assert paused == list(range(598, 598 + 118))  # inside the one long gap, 597 to 720 s

    @pytest.mark.parametrize(("pause_s", "jump_s"), [(300, 6 * 3600), (1800, 600)])
    def test_a_jump_beside_a_pause_leaves_the_pause_where_it_was(self, pause_s, jump_s):
        """Both on one file, the jump the larger or the pause the larger: the pause stays in its
        own gap and the jump is cut from its own step."""
        before = range(300)
        after_pause = range(300 + pause_s, 600 + pause_s)
        after_jump = range(600 + pause_s + jump_s, 900 + pause_s + jump_s)
        messages = ff.garmin_watch_header() + [
            ff.fit_record(t, heart_rate=140, enhanced_speed=3.0) for t in (*before, *after_pause, *after_jump)
        ] + [ff.fit_session("running", timer_s=900, elapsed_s=900 + pause_s, distance_m=2700.0)]
        data = parse_fit(ff.encode_census_fit(messages))
        assert data.clock_jump_s == jump_s
        assert len(data.records) == 900 + pause_s
        paused = [i for i, r in enumerate(data.records) if r.is_pause]
        assert paused == list(range(300, 300 + pause_s))

    def test_a_file_within_its_elapsed_time_states_no_jump(self):
        """The paused chest-strap Zwift ride and a paused watch ride keep every sample."""
        zwift = parse_fit((Path(__file__).parent / "fixtures" / "zwift_app_authored.fit").read_bytes())
        assert zwift.clock_jump_s == 0 and zwift.interpolated_seconds == 1
        assert sum(r.is_pause for r in zwift.records) == 45
        paused = parse_fit(ff.ride_with_an_auto_pause().fit_bytes)
        assert paused.clock_jump_s == 0
        assert len(paused.records) == ff.PAUSE_BEFORE_S + ff.PAUSE_S + ff.PAUSE_AFTER_S
        assert sum(r.is_pause for r in paused.records) == ff.PAUSE_S

    def test_without_a_stated_elapsed_time_nothing_is_cut(self):
        """A hand-built file (or one that never said) has nothing to check the span against."""
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + [
            ff.fit_record(0, heart_rate=140), ff.fit_record(5000, heart_rate=140),
            ("session", {"start_time": ff.FIT_T0, "sport": 1, "total_timer_time": 600.0}),
        ]))
        assert data.clock_jump_s == 0 and len(data.records) == 5001


# ---------------------------------------------------------------------------
# The clock cut never eats a recorded sample (WP1 review, BH-07)
#
# Every recorded sample below carries its ordinal in ``power``, so a shape can be checked
# for a sample dropped or reordered, and every lap and length for the record it starts on.
# "The timer" is the non-pause seconds of the filled stream: the cut takes wall clock only.
# ---------------------------------------------------------------------------

_H = 3600


def _tagged(stamps: list[int], *, cadence: int = 85) -> list[ff.Message]:
    return [
        ff.fit_record(t, heart_rate=140, power=k, cadence=cadence, enhanced_speed=3.0)
        for k, t in enumerate(stamps)
    ]


def _leg(sport: str, start_s: float, timer_s: float, elapsed_s: float | None = None) -> ff.Message:
    values = {
        "timestamp": ff.FIT_T0 + timedelta(seconds=start_s + (elapsed_s if elapsed_s is not None else timer_s)),
        "start_time": ff.FIT_T0 + timedelta(seconds=start_s),
        "sport": ff.sim_fit.SPORT[sport],
        "total_timer_time": float(timer_s),
    }
    if elapsed_s is not None:
        values["total_elapsed_time"] = float(elapsed_s)
    return ("session", values)


def _recorded(data: FitData) -> list[FitRecord]:
    return [r for r in data.records if not r.is_pause and not r.is_interpolated and r.power is not None]


def _starts_on(data: FitData, starts) -> list[int | None]:
    """The ordinal of the record each start lands on in the filled stream (None: outside it)."""
    t0 = data.records[0].timestamp
    out = []
    for start in starts:
        offset = round((start - t0).total_seconds())
        out.append(data.records[offset].power if 0 <= offset < len(data.records) else None)
    return out


def _assert_every_sample_kept(data: FitData, recorded: int) -> None:
    assert [r.power for r in _recorded(data)] == list(range(recorded))


class TestTheClockCutKeepsEverySample:
    def test_a_pause_and_a_jump_in_one_gap_leave_the_pause_and_cut_the_jump(self):
        stamps = [*range(300), *range(600 + 2 * _H, 900 + 2 * _H)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 300), ff.fit_lap(600 + 2 * _H, 300),
            ff.fit_session("running", timer_s=600, elapsed_s=900, distance_m=1800.0),
        ]))
        assert data.clock_jump_s == 2 * _H
        _assert_every_sample_kept(data, 600)
        assert len(data.records) == 900 and sum(r.is_pause for r in data.records) == 300
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 300]

    def test_smart_recording_gaps_that_sum_past_the_jump_stay_interpolated(self):
        """A sample every 7 s: the gaps hold 3 000 missing seconds, the jump 120. Only the jump
        is cut, and the stream stays the timer."""
        first, second = list(range(0, 1800, 7)), [t + 1800 + 120 for t in range(0, 1800, 7)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(first + second) + [
            ff.fit_lap(0, 1800), ff.fit_lap(1800 + 120, 1800),
            ff.fit_session("running", timer_s=3600, elapsed_s=3600, distance_m=10800.0),
        ]))
        assert data.clock_jump_s == 120
        _assert_every_sample_kept(data, len(first) + len(second))
        assert len(data.records) == 3600 and not any(r.is_pause for r in data.records)
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, len(first)]

    def test_a_multi_leg_file_cuts_the_jump_inside_a_leg(self):
        """Bike, transition, run, the clock jumping 3 h in the middle of the run. The run's
        records after the jump stay its own: their one-foot cadence doubles like the rest."""
        stamps = [*range(1560), *range(1560 + 3 * _H, 2460 + 3 * _H)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 600), ff.fit_lap(600, 60), ff.fit_lap(660, 900), ff.fit_lap(1560 + 3 * _H, 900),
            _leg("cycling", 0, 600, 600), _leg("generic", 600, 60, 60), _leg("running", 660, 1800, 1800),
        ]))
        assert data.clock_jump_s == 3 * _H and data.session_count == 3
        _assert_every_sample_kept(data, 2460)
        assert len(data.records) == 2460
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 600, 660, 1560]
        assert data.session.sport == "running"
        assert (data.session.start_time - data.records[0].timestamp).total_seconds() == 660
        assert {r.cadence for r in data.records[660:]} == {170}
        assert {r.cadence for r in data.records[:600]} == {85}

    def test_legs_that_start_after_the_jump_move_back_with_it(self):
        """The jump inside the bike leg: the transition and the run were stamped on the jumped
        clock, laps and session starts alike, and all of it moves back by the cut."""
        stamps = [*range(300), *range(300 + 3 * _H, 2460 + 3 * _H)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 600), ff.fit_lap(600 + 3 * _H, 60), ff.fit_lap(660 + 3 * _H, 1800),
            _leg("cycling", 0, 600, 600), _leg("generic", 600 + 3 * _H, 60, 60),
            _leg("running", 660 + 3 * _H, 1800, 1800),
        ]))
        assert data.clock_jump_s == 3 * _H
        _assert_every_sample_kept(data, 2460)
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 600, 660]
        assert data.session.sport == "running"
        assert (data.session.start_time - data.records[0].timestamp).total_seconds() == 660
        assert {r.cadence for r in data.records[660:]} == {170}

    def test_zwift_states_its_elapsed_under_its_timer(self):
        """Elapsed 3600, timer 3600.6: the wall clock is never shorter than the timer, so the
        span keeps its 3 601 timer seconds and the cut is the rest of the jump."""
        stamps = [*range(1800), *range(1800 + _H, 3600 + _H)]
        data = parse_fit(ff.encode_census_fit(ff.zwift_header() + _tagged(stamps) + [
            ff.fit_lap(0, 1800), ff.fit_lap(1800 + _H, 1800),
            ff.fit_session("cycling", timer_s=3600.6, elapsed_s=3600, distance_m=32400.0,
                           sub_sport="virtual_activity"),
        ]))
        assert data.clock_jump_s == _H - 1
        _assert_every_sample_kept(data, 3600)
        assert len(data.records) == 3601 and not any(r.is_pause for r in data.records)
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 1800]

    def test_pool_lengths_after_a_jump_move_with_the_records(self):
        stamps = [*range(600), *range(600 + 2 * _H, 1200 + 2 * _H)]
        starts = [i * 30 for i in range(10)] + [600 + 2 * _H + i * 30 for i in range(10)]
        lengths = [("length", {
            "timestamp": ff.FIT_T0 + timedelta(seconds=s + 30), "start_time": ff.FIT_T0 + timedelta(seconds=s),
            "total_elapsed_time": 30.0, "total_timer_time": 30.0, "total_strokes": 20,
            "swim_stroke": ff.sim_fit.SWIM_STROKE["freestyle"], "length_type": ff.sim_fit.LENGTH_TYPE["active"],
        }) for s in starts]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + lengths + [
            ff.fit_lap(0, 600), ff.fit_lap(600 + 2 * _H, 600),
            ff.fit_session("swimming", timer_s=1200, elapsed_s=1200, distance_m=500.0, sub_sport="lap_swimming",
                           pool_length=25.0),
        ]))
        assert data.clock_jump_s == 2 * _H
        _assert_every_sample_kept(data, 1200)
        assert _starts_on(data, [length.start for length in data.lengths]) == [
            *(i * 30 for i in range(10)), *(600 + i * 30 for i in range(10))]
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 600]

    def test_two_jumps_are_both_cut(self):
        stamps = [*range(400), *range(400 + _H, 800 + _H), *range(800 + 3 * _H, 1200 + 3 * _H)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 400), ff.fit_lap(400 + _H, 400), ff.fit_lap(800 + 3 * _H, 400),
            ff.fit_session("running", timer_s=1200, elapsed_s=1200, distance_m=3600.0),
        ]))
        assert data.clock_jump_s == 3 * _H
        _assert_every_sample_kept(data, 1200)
        assert len(data.records) == 1200
        assert _starts_on(data, [lap.start for lap in data.laps]) == [0, 400, 800]

    def test_a_backward_step_is_not_cut_and_keeps_every_sample(self):
        """Never seen in the archive. Nothing runs past the elapsed time, so nothing is cut and
        nothing is filled; the lap stamped on the corrected clock lands early, inside the stream."""
        stamps = [*range(600), *range(300, 900)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 600), ff.fit_lap(300, 600),
            ff.fit_session("running", timer_s=1200, elapsed_s=1200, distance_m=3600.0),
        ]))
        assert data.clock_jump_s == 0
        _assert_every_sample_kept(data, 1200)
        assert len(data.records) == 1200
        assert None not in _starts_on(data, [lap.start for lap in data.laps])


# ---------------------------------------------------------------------------
# A summary without a start_time (D-7, E-S157)
# ---------------------------------------------------------------------------


def _without_start(message: ff.Message) -> ff.Message:
    """``message`` with its ``start_time`` left out, as some third-party exporters write it."""
    name, values = message
    return name, {k: v for k, v in values.items() if k != "start_time"}


def _start_offsets(data: FitData, summaries) -> list[float | None]:
    t0 = data.records[0].timestamp
    return [None if x.start is None else (x.start - t0).total_seconds() for x in summaries]


class TestASummaryWithoutAStartTime:
    """A lap or length without ``start_time`` starts where the one before it ended (its start plus
    its elapsed time), the first at the session's start; never at its own timestamp, which is
    when it was written: the lap's end."""

    @staticmethod
    def _run(*, summary_first: bool = False, session_start: bool = True) -> FitData:
        """Two 600 s laps, a 60 s pause at the end of the first, no lap stating its start."""
        stamps = [*range(600), *range(660, 1260)]
        laps = [_without_start(ff.fit_lap(0, 600, elapsed_s=660)), _without_start(ff.fit_lap(660, 600))]
        session = ff.fit_session("running", timer_s=1200, elapsed_s=1260, distance_m=3600.0)
        if not session_start:
            session = _without_start(session)
        body = _tagged(stamps) + laps
        messages = [session, *body] if summary_first else [*body, session]
        return parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + messages))

    def test_laps_chain_their_starts_and_carry_a_pause(self):
        data = self._run()
        assert _start_offsets(data, data.laps) == [0, 660]

    def test_a_summary_first_file_places_its_laps_alike(self):
        data = self._run(summary_first=True)
        assert _start_offsets(data, data.laps) == [0, 660]

    def test_no_chain_leaves_the_start_unknown(self):
        data = self._run(session_start=False)
        assert [lap.start for lap in data.laps] == [None, None]

    def test_a_stated_start_still_wins(self):
        stamps = list(range(1200))
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 500), _without_start(ff.fit_lap(500, 200)), ff.fit_lap(720, 480),
            ff.fit_session("running", timer_s=1180, elapsed_s=1200, distance_m=3600.0),
        ]))
        assert _start_offsets(data, data.laps) == [0, 500, 720]

    def test_pool_lengths_chain_within_the_session(self):
        stamps = list(range(300))
        lengths = [_without_start(("length", {
            "timestamp": ff.FIT_T0 + timedelta(seconds=30 * (i + 1)), "start_time": None,
            "total_elapsed_time": 30.0, "total_timer_time": 30.0, "total_strokes": 20,
            "swim_stroke": ff.sim_fit.SWIM_STROKE["freestyle"],
            "length_type": ff.sim_fit.LENGTH_TYPE["idle" if i == 4 else "active"],
        })) for i in range(10)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + lengths + [
            ff.fit_lap(0, 300),
            ff.fit_session("swimming", timer_s=300, elapsed_s=300, distance_m=225.0, sub_sport="lap_swimming",
                           pool_length=25.0),
        ]))
        assert _start_offsets(data, data.lengths) == [30.0 * i for i in range(10)]

    def test_a_chained_start_is_a_time_on_the_repaired_clock(self):
        """A session from 0, the clock jumping +2 h at 30 min, three 20 min laps of which only the
        first states its start. A chained start adds real elapsed time, so it is chained after the
        clock is repaired: chained before, the third lap's 40 min was read as a time on the jumped
        clock and moved back to the jump, 30 min."""
        stamps = [*range(1800), *range(1800 + 2 * _H, 3600 + 2 * _H)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + [
            ff.fit_lap(0, 1200), _without_start(ff.fit_lap(1200, 1200)), _without_start(ff.fit_lap(2400, 1200)),
            ff.fit_session("running", timer_s=3600, elapsed_s=3600, distance_m=10800.0),
        ]))
        assert data.clock_jump_s == 2 * _H
        assert _start_offsets(data, data.laps) == [0, 1200, 2400]

    def test_lengths_start_at_the_swim_leg_of_a_multisport_file(self):
        """A ride leg, then a pool swim leg whose lengths state no start: the first length starts
        at the swim leg's start, not the file's."""
        stamps = list(range(900))
        lengths = [_without_start(("length", {
            "timestamp": ff.FIT_T0 + timedelta(seconds=600 + 30 * (i + 1)),
            "total_elapsed_time": 30.0, "total_timer_time": 30.0, "total_strokes": 20,
            "swim_stroke": ff.sim_fit.SWIM_STROKE["freestyle"], "length_type": ff.sim_fit.LENGTH_TYPE["active"],
        })) for i in range(10)]
        data = parse_fit(ff.encode_census_fit(ff.garmin_watch_header() + _tagged(stamps) + lengths + [
            ff.fit_lap(0, 600), ff.fit_lap(600, 300),
            _leg("cycling", 0, 600, 600), _leg("swimming", 600, 300, 300),
        ]))
        assert _start_offsets(data, data.lengths) == [600.0 + 30 * i for i in range(10)]
