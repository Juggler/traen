"""Writes ``zwift_app_authored.fit``: a SYNTHETIC indoor ride in the layout Zwift writes.

Every value in the file is invented here: its clock, its power, heart-rate, cadence and speed
streams, its laps and its totals. It carries no serial number, no user profile and no position.
It stands in for a recorded ride, so that no athlete's training ships with the tests, and keeps
the shape those tests read off an app-authored file:

- Zwift's ``file_id`` and exactly one ``device_info``, its own creator record (manufacturer
  zwift, product 0, source type ANT and device type 0, which fitparse names ``ant_device_type``),
  with no sensor announced although every record carries heart rate (``test_hr_source``);
- the legacy record ``speed`` and ``altitude`` an app writes rather than the enhanced pair, and
  the ``event`` and ``activity`` messages ``parse_fit`` walks past;
- one cycling session (sub sport ``virtual_activity``) recorded every second, with two pauses and
  a three-second hole, and an elapsed-minus-timer budget that covers all of them but one second,
  so the gap-fill pauses 45 s and interpolates 1 (``test_fit_parser``);
- ten manual laps, one of them a 1200 s test effort that is even by the quarter and rough by
  the sample: a boundary second, sample noise and a short finishing kick (``test_output_review``).

The streams are deterministic, from a seeded ``random.Random`` (whose ``random()`` sequence
Python keeps stable across versions) and plain arithmetic, so a rebuild is byte-identical:
``test_fit_parser`` pins the committed file to :func:`build`. After changing this script,
regenerate the file from the repository root:

    .venv/bin/python -m tests.traen.transformers.fixtures.make_zwift_fixture

Encoded with the tests' FIT encoder (``fit_encoder``), decoded by the real fitparse in the
tests. Not a test module: it defines no ``test_*`` function.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from tests.traen.transformers import fit_encoder as sim_fit

FIXTURE = Path(__file__).with_name("zwift_app_authored.fit")

#: An invented Thursday evening.
T0 = datetime(2025, 2, 13, 17, 40, tzinfo=UTC)
SEED = 4711

#: The profile messages and fields this file writes beyond the encoder's seven: the legacy
#: record pair and the ``event`` / ``activity`` messages, by the FIT profile's own numbers.
_EXTRA_RECORD_FIELDS = {
    "altitude": sim_fit.Field(2, sim_fit.UINT16, scale=5, offset=500),
    "speed": sim_fit.Field(6, sim_fit.UINT16, scale=1000),
}
_EXTRA_MESSAGES = {
    "event": sim_fit.MessageType(21, {
        "timestamp": sim_fit.Field(253, sim_fit.UINT32, timestamp=True),
        "event": sim_fit.Field(0, sim_fit.ENUM),
        "event_type": sim_fit.Field(1, sim_fit.ENUM),
        "event_group": sim_fit.Field(4, sim_fit.UINT8),
    }),
    "activity": sim_fit.MessageType(34, {
        "timestamp": sim_fit.Field(253, sim_fit.UINT32, timestamp=True),
        "total_timer_time": sim_fit.Field(0, sim_fit.UINT32, scale=1000),
        "num_sessions": sim_fit.Field(1, sim_fit.UINT16),
        "type": sim_fit.Field(2, sim_fit.ENUM),
        "event": sim_fit.Field(3, sim_fit.ENUM),
        "event_type": sim_fit.Field(4, sim_fit.ENUM),
    }),
}
_EVENT_ACTIVITY = 26
_ACTIVITY_MANUAL = 0


class Lap(NamedTuple):
    """One workout step: its timer seconds, FIT intensity, a linear power and heart-rate ramp
    from start to end, and a cadence."""

    timer_s: int
    intensity: str
    watts: tuple[float, float]
    hr: tuple[float, float]
    cadence: int


#: The workout: warmup, two spin-ups, a five-minute opener, recovery, the 20-minute test,
#: cooldown. ``TEST_LAP`` is the index of the 1200 s effort.
LAPS = (
    Lap(480, "warmup", (115, 190), (98, 132), 86),
    Lap(45, "active", (210, 210), (134, 141), 108),
    Lap(45, "rest", (140, 140), (140, 133), 88),
    Lap(45, "active", (220, 220), (135, 144), 110),
    Lap(45, "rest", (140, 140), (143, 134), 88),
    Lap(300, "active", (248, 248), (138, 163), 92),
    Lap(300, "rest", (135, 135), (160, 128), 84),
    Lap(1200, "active", (263, 263), (156, 174), 93),
    Lap(360, "cooldown", (170, 105), (150, 112), 82),
    Lap(36, "cooldown", (100, 100), (112, 110), 78),
)
TEST_LAP = 7

#: Where the recording stops: ``{lap index: (records into the lap, seconds with no record)}``.
#: The session's elapsed-minus-timer budget is one second short of their sum.
HOLES = {0: (150, 34), 6: (120, 9), 8: (200, 3)}

#: The test lap's boundary second, its finishing kick (the last ``KICK_S`` seconds, a ramp
#: between the two powers) and how far its second half sits under the first, which offsets
#: the kick so the halves stay even.
TEST_BOUNDARY_W = 121.0
KICK_S = 15
KICK_W = (300.0, 410.0)
SECOND_HALF_OFFSET_W = 3.0


def _triangle(t: float, period: float) -> float:
    """A triangle wave in [-1, 1]: arithmetic only, so every platform computes the same bits."""
    phase = (t % period) / period
    return 4 * phase - 1 if phase < 0.5 else 3 - 4 * phase


def _noise(rng: random.Random, spread: float) -> float:
    """A bell-shaped sample (a sum of three uniforms) with standard deviation ``spread / 2``."""
    return (rng.random() + rng.random() + rng.random() - 1.5) * spread


def _ramp(span: tuple[float, float], i: int, n: int) -> float:
    start, end = span
    return start + (end - start) * (i / max(1, n - 1))


def _watts(rng: random.Random, lap_index: int, lap: Lap, i: int) -> int:
    if lap_index != TEST_LAP:
        return max(60, round(_ramp(lap.watts, i, lap.timer_s) + _noise(rng, 16.0)))
    if i == 0:
        return round(TEST_BOUNDARY_W)
    kick_from = lap.timer_s - KICK_S
    if i >= kick_from:
        return round(_ramp(KICK_W, i - kick_from, KICK_S) + _noise(rng, 10.0))
    base = lap.watts[0] - (SECOND_HALF_OFFSET_W if i >= lap.timer_s // 2 else 0.0)
    return round(base + 3.0 * _triangle(i, 400.0) + _noise(rng, 28.0))


class _Sample(NamedTuple):
    offset_s: int
    watts: int
    hr: int
    cadence: int
    speed: float
    distance: float
    altitude: float


def _samples() -> list[list[_Sample]]:
    """Each lap's 1 Hz samples, on the wall clock (seconds after :data:`T0`)."""
    rng = random.Random(SEED)
    laps: list[list[_Sample]] = []
    clock = 0
    distance = 0.0
    for lap_index, lap in enumerate(LAPS):
        hole = HOLES.get(lap_index)
        samples = []
        for i in range(lap.timer_s):
            if hole is not None and i == hole[0]:
                clock += hole[1]
            watts = _watts(rng, lap_index, lap, i)
            hr = round(_ramp(lap.hr, i, lap.timer_s) + _triangle(i, 37.0) + _noise(rng, 1.0))
            cadence = round(lap.cadence + 2.0 * _triangle(i, 23.0) + _noise(rng, 4.0))
            speed = round(4.0 + 0.021 * watts, 3)  # a flat virtual road: m/s from watts
            samples.append(_Sample(
                offset_s=clock, watts=watts, hr=hr, cadence=cadence, speed=speed,
                distance=round(distance, 2), altitude=round(14.0 + 6.0 * _triangle(distance, 3100.0), 1),
            ))
            distance += speed
            clock += 1
        laps.append(samples)
    return laps


def _at(offset_s: float) -> datetime:
    return T0 + timedelta(seconds=offset_s)


def _summary(samples: list[_Sample]) -> dict[str, Any]:
    """The lap and session totals the records add up to."""
    n = len(samples)
    return {
        "avg_heart_rate": round(sum(s.hr for s in samples) / n),
        "max_heart_rate": max(s.hr for s in samples),
        "avg_power": round(sum(s.watts for s in samples) / n),
        "max_power": max(s.watts for s in samples),
        "avg_cadence": round(sum(s.cadence for s in samples) / n),
        "max_cadence": max(s.cadence for s in samples),
        "total_calories": round(sum(s.watts for s in samples) / 1000),  # kJ of work ~ kcal burned
    }


def messages() -> list[tuple[str, dict[str, Any]]]:
    """The file's messages, in file order."""
    laps = _samples()
    every = [s for lap in laps for s in lap]
    end_s = every[-1].offset_s + 1
    timer_s = float(len(every))
    out: list[tuple[str, dict[str, Any]]] = [
        ("file_id", {"type": sim_fit.FILE_ACTIVITY, "manufacturer": sim_fit.MANUFACTURER["zwift"],
                     "product": 0, "time_created": T0}),
        ("device_info", {"timestamp": T0, "device_index": sim_fit.DEVICE_INDEX_CREATOR, "device_type": 0,
                         "manufacturer": sim_fit.MANUFACTURER["zwift"], "product": 0,
                         "source_type": sim_fit.SOURCE_TYPE["ant"]}),
        ("event", {"timestamp": T0, "event": sim_fit.EVENT["timer"], "event_type": sim_fit.EVENT_TYPE["start"],
                   "event_group": 0}),
    ]
    for index, (lap, samples) in enumerate(zip(LAPS, laps, strict=True)):
        for s in samples:
            out.append(("record", {
                "timestamp": _at(s.offset_s), "heart_rate": s.hr, "cadence": s.cadence,
                "distance": s.distance, "power": s.watts, "speed": s.speed, "altitude": s.altitude,
            }))
        start_s = samples[0].offset_s
        lap_end_s = laps[index + 1][0].offset_s if index + 1 < len(laps) else end_s
        out.append(("lap", {
            "timestamp": _at(lap_end_s), "message_index": index,
            "event": sim_fit.EVENT["lap"], "event_type": sim_fit.EVENT_TYPE["stop"],
            "start_time": _at(start_s),
            "total_elapsed_time": float(lap_end_s - start_s), "total_timer_time": float(lap.timer_s),
            "total_distance": round(samples[-1].distance + samples[-1].speed - samples[0].distance, 2),
            **_summary(samples),
            "intensity": sim_fit.INTENSITY[lap.intensity], "lap_trigger": sim_fit.LAP_TRIGGER["manual"],
            "sport": sim_fit.SPORT["cycling"],
        }))
    # The session's elapsed time is its last stamp less its first: one second short of the
    # records' wall-clock span, as the app writes it.
    elapsed_s = float(every[-1].offset_s - every[0].offset_s)
    out += [
        ("event", {"timestamp": _at(end_s), "event": sim_fit.EVENT["timer"],
                   "event_type": sim_fit.EVENT_TYPE["stop_all"], "event_group": 0}),
        ("session", {
            "timestamp": _at(end_s), "message_index": 0,
            "event": sim_fit.EVENT["session"], "event_type": sim_fit.EVENT_TYPE["stop"],
            "start_time": T0, "sport": sim_fit.SPORT["cycling"], "sub_sport": sim_fit.SUB_SPORT["virtual_activity"],
            "total_elapsed_time": elapsed_s, "total_timer_time": timer_s,
            "total_distance": round(every[-1].distance + every[-1].speed, 2),
            **_summary(every),
            "first_lap_index": 0, "num_laps": len(LAPS), "trigger": sim_fit.SESSION_TRIGGER_ACTIVITY_END,
        }),
        ("activity", {"timestamp": _at(end_s), "total_timer_time": timer_s, "num_sessions": 1,
                      "type": _ACTIVITY_MANUAL, "event": _EVENT_ACTIVITY, "event_type": sim_fit.EVENT_TYPE["stop"]}),
    ]
    return out


@contextmanager
def _zwift_profile() -> Iterator[None]:
    """Teach the encoder the extra fields and messages for one encode, then forget them."""
    original = sim_fit.PROFILE
    record = original["record"]
    sim_fit.PROFILE = {
        **original,
        "record": sim_fit.MessageType(record.number, {**record.fields, **_EXTRA_RECORD_FIELDS}),
        **_EXTRA_MESSAGES,
    }
    try:
        yield
    finally:
        sim_fit.PROFILE = original


def build() -> bytes:
    """The fixture's bytes."""
    with _zwift_profile():
        return sim_fit.encode_fit(messages())


if __name__ == "__main__":
    data = build()
    FIXTURE.write_bytes(data)
    print(f"wrote {FIXTURE} ({len(data)} bytes)")
