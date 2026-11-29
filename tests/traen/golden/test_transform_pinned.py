"""Every stored figure of a device recording's transform, pinned exactly.

Each case is one made-up FIT recording (real FIT bytes, decoded by the real parser; every number
invented), stored as a raw row and transformed by the sync's own write path against anchors seeded
as protocol tests, under a frozen clock and a pinned zone. The pin is what the store then holds:
the result row (every column of ``activity_results``), its splits, its peak efforts, its stream
(step, start and the payload's sha256) and the heart-rate detector's findings. A change that moves
one figure of one recording, a load, a zone minute, a decoupling, a lap's heart rate or a byte of
the stream, fails here, by recording, table and column.

Identity and clock columns (ids, the tenant, ``created_at`` and the like) are left out, and so is a
column that reads NULL: a nullable column added or dropped that these recordings leave NULL does
not move the pin, while a figure that turns NULL, or stops being NULL, does.

Regenerate only on purpose, when a change is meant to move a figure, and read the diff:

    GOLDEN_UPDATE=1 uv run python -m pytest tests/traen/golden/test_transform_pinned.py -q
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import json
import math
import os
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.activity_fixtures import add_raw
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.transformers import fit_encoder as sim_fit
from tests.traen.transformers import fit_factory as ff
from traen.db.hr_quality_models import Finding
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    PeakEffort,
    RawActivity,
)
from traen.db.session import session_scope
from traen.sync.service import SyncService
from traen.timezone import use_athlete_zone

SNAPSHOT = Path(__file__).parent / "snapshots" / "transform_pinned.json"
UPDATE = os.environ.get("GOLDEN_UPDATE") == "1"

#: The clock every case runs under: six days after the recordings (``ff.FIT_T0``).
FROZEN_INSTANT = "2026-10-20 12:00:00+00:00"
ANCHOR_DAY = dt.date(2026, 9, 20)

#: Identity and clock columns, never compared.
_VOLATILE = frozenset({
    "id", "athlete_id", "raw_activity_id", "activity_result_id", "created_at", "updated_at", "found_at",
    "status_at",
})


# --- the made-up recordings ------------------------------------------------------------------------


def _wobble(t: int, spread: int) -> int:
    """A deterministic wobble of +/- ``spread``."""
    return (t * 37) % (2 * spread + 1) - spread


def _heart(drive: Sequence[float], *, rest: float = 52.0, gain: float = 0.31, start: float = 86.0) -> list[float]:
    """A first-order heart toward ``rest + gain * drive`` (time constant 57.6 s), plus a +/-3 bpm wobble."""
    step = 1.0 - math.exp(-1.0 / 57.6)
    out, hr = [], start
    for t, x in enumerate(drive):
        hr += (rest + gain * x - hr) * step
        out.append(hr + _wobble(t, 3))
    return out


def _profile(parts: Sequence[tuple[int, float]]) -> list[float]:
    """``(seconds, level)`` parts, end to end."""
    return [level for seconds, level in parts for _ in range(seconds)]


#: A warm-up, five 4-minute efforts with 3 minutes easy between, and a cool-down (watts).
_INTERVALS = _profile([(600, 150.0), *[(part, level) for _ in range(5) for part, level in ((240, 300.0), (180, 120.0))],
                       (600, 140.0)])


def _encoded(
    sport: str,
    type_key: str,
    *,
    hr: Sequence[float | None],
    power: Sequence[float | None] | None = None,
    speed: Callable[[int], float],
    laps: int = 4,
    sub_sport: str,
) -> ff.CensusFit:
    """FIT bytes from per-second channels at 1 Hz, with ``laps`` equal manual laps, and the listing beside."""
    n = len(hr)
    watts = power if power is not None else [None] * n
    messages = ff.garmin_watch_header(power_meter=power is not None)
    distance = 0.0
    for t in range(n):
        distance += speed(t)
        messages.append(ff.fit_record(
            t, heart_rate=None if hr[t] is None else int(round(hr[t])),
            power=None if watts[t] is None else int(round(watts[t])),
            cadence=88 if sport == "cycling" else 86, enhanced_speed=round(speed(t), 3), distance=round(distance, 2),
        ))
    size = n // laps
    for j in range(laps):
        start = j * size
        end = n if j == laps - 1 else start + size
        beats = [round(h) for h in hr[start:end] if h is not None]
        lap_watts = [round(w) for w in watts[start:end] if w is not None]
        messages.append(ff.fit_lap(
            start, end - start, total_distance=round(sum(speed(t) for t in range(start, end)), 2),
            avg_heart_rate=round(sum(beats) / len(beats)) if beats else None,
            max_heart_rate=max(beats) if beats else None,
            avg_power=round(sum(lap_watts) / len(lap_watts)) if lap_watts else None,
            lap_trigger=sim_fit.LAP_TRIGGER["manual" if j < laps - 1 else "session_end"],
        ))
    messages.append(ff.fit_session(sport, timer_s=n, elapsed_s=n, distance_m=round(distance, 2), sub_sport=sub_sport))
    beats = [h for h in hr if h is not None]
    extra = {}
    if beats:
        extra |= {"averageHR": float(round(sum(beats) / len(beats))), "maxHR": float(round(max(beats)))}
    if power is not None:
        extra["avgPower"] = float(round(sum(power) / n))
    listing = ff.garmin_listing(type_key, duration_s=n, distance_m=round(distance, 2), **extra)
    return ff.CensusFit(ff.encode_census_fit(messages), listing, float(n), float(n), distance)


def _steady_ride() -> ff.CensusFit:
    """One continuous endurance effort in one lap: the ride's decoupling is read."""
    power = [180.0 + _wobble(t, 5) for t in range(3600)]
    return _encoded("cycling", "road_biking", hr=_heart(power), power=power, speed=lambda t: 8.0, laps=1,
                    sub_sport="road")


def _ride_with_a_high_start() -> ff.CensusFit:
    """The steady ride whose first 13 minutes read about 23 bpm high and then fall at once: the
    detector's start plateau (it raises a finding, and no figure is corrected)."""
    power = [245.0 + _wobble(t, 5) for t in range(2700)]
    hr = [h + 23.0 + (t * 5) % 9 - 4 if t < 780 else h for t, h in enumerate(_heart(power))]
    return _encoded("cycling", "road_biking", hr=hr, power=power, speed=lambda t: 8.4, sub_sport="road")


def _interval_ride() -> ff.CensusFit:
    power = [w + _wobble(t, 5) for t, w in enumerate(_INTERVALS)]
    return _encoded("cycling", "road_biking", hr=_heart(power), power=power, speed=lambda t: 8.4, laps=6,
                    sub_sport="road")


def _interval_ride_without_power() -> ff.CensusFit:
    """The interval ride with no power meter: heart rate is the detector's metric."""
    return _encoded("cycling", "road_biking", hr=_heart(_INTERVALS), speed=lambda t: 7.0 + _INTERVALS[t] / 100,
                    laps=6, sub_sport="road")


def _steady_run() -> ff.CensusFit:
    speed = [3.2 + _wobble(t, 4) / 100 for t in range(3000)]
    return _encoded("running", "running", hr=_heart([s * 75 for s in speed]), speed=lambda t: speed[t],
                    sub_sport="street")


CASES: dict[str, Callable[[], ff.CensusFit]] = {
    "steady_ride": _steady_ride,
    "ride_with_a_high_start": _ride_with_a_high_start,
    "interval_ride": _interval_ride,
    "interval_ride_without_power": _interval_ride_without_power,
    "steady_run": _steady_run,
    "run_with_watch_steps": lambda: ff.run_with_watch_steps(),
    "track_session_with_standing_rests": ff.track_session_with_standing_rests,
    "ride_with_an_auto_pause": ff.ride_with_an_auto_pause,
    "ride_with_strap_dropouts": lambda: ff.ride_with_strap_dropouts(timer_s=3600, dropouts=[(600, 90), (1800, 240)]),
    "run_with_partial_hr": lambda: ff.run_with_partial_hr(timer_s=3600, hr_s=2400),
}


# --- what the store holds --------------------------------------------------------------------------


def _plain(value):
    """A stored value in a JSON form that keeps every digit."""
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return "sha256:" + hashlib.sha256(bytes(value)).hexdigest()
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _columns(row) -> dict:
    """A table row's columns, the volatile and the NULL ones left out (the module says why)."""
    return {k: _plain(v) for k, v in row._mapping.items() if k not in _VOLATILE and v is not None}


def _stored(s, key: str) -> dict:
    results = ActivityResult.__table__
    [row] = s.execute(select(results).where(results.c.raw_activity_id == _raw_id(s, key))).all()
    splits = ActivitySplit.__table__
    peaks = PeakEffort.__table__
    streams = ActivityStream.__table__
    findings = Finding.__table__
    return {
        "row": _columns(row),
        "splits": [_columns(r) for r in s.execute(
            select(splits).where(splits.c.activity_result_id == row.id).order_by(splits.c.split_order)
        )],
        "peaks": sorted(
            (_columns(r) for r in s.execute(select(peaks).where(peaks.c.activity_result_id == row.id))),
            key=lambda p: json.dumps(p, sort_keys=True),
        ),
        "stream": [_columns(r) for r in s.execute(select(streams).where(streams.c.activity_result_id == row.id))],
        "findings": [_columns(r) for r in s.execute(
            select(findings).where(findings.c.provider_activity_id == key)
            .order_by(findings.c.shape, findings.c.start_s, findings.c.end_s)
        )],
    }


def _raw_id(s, key: str):
    return s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == key)).scalar_one()


def _transformed(engine, name: str) -> dict:
    """One case stored and transformed through the sync's write path, and what the store then holds."""
    census = CASES[name]()
    key = str(7400000000 + sorted(CASES).index(name))
    listing = {**census.listing, "activityId": int(key), "activityName": "Made-up session"}
    with time_machine.travel(FROZEN_INSTANT, tick=False), use_athlete_zone("UTC"):
        with session_scope(engine) as s:
            for sport, anchor, value, unit in (
                (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 162.0, "bpm"),
                (AnchorSport.CYCLING, AnchorId.FTP, 260.0, "W"),
                (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm"),
                (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s"),
            ):
                add_candidate(s, sport, anchor, value, unit, ANCHOR_DAY)  # sanctioned direct insert: test seeding only
            add_raw(s, key=key, raw_data=listing, fit_data=census.fit_bytes, processed=False)
        with session_scope(engine) as s:
            assert SyncService(s, match_plan=True).retransform() == {"transformed": 1, "transform_failed": 0}
        with session_scope(engine) as s:
            return _stored(s, key)


@pytest.mark.parametrize("name", sorted(CASES))
def test_a_device_recording_transforms_to_its_pinned_figures(engine, name):
    got = _transformed(engine, name)
    pinned = json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {}
    if UPDATE:
        pinned[name] = got
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip(f"updated the pin of {name}")
    assert name in pinned, f"no pin for {name}: run GOLDEN_UPDATE=1 to create it"
    want = pinned[name]
    for table in ("row", "stream", "findings", "peaks", "splits"):
        assert got[table] == want[table], f"{name}: the stored {table} moved"
