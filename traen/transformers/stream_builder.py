"""Downsample per-second FIT records into the persisted stream payload.

Runs at transform time — the only moment the FIT is reliably in hand (the
cloud round-trip strips FIT bytes afterwards; see the rich-sync spec).

Also home to the one DERIVED channel, ``grade``, and the read-time completion
that adds it to a payload stored before it existed. The derivation runs over
the binned ``altitude`` and ``distance`` channels in both cases — never over
the 1 Hz records — so a row transformed today and a row completed at read from
its stored bins carry the same series for the same bytes; only the coverage
block's provenance (``present`` vs ``derived``) differs. One thing only the
records show: a recording hole (``fit_parser.MAX_INTERPOLATED_GAP_S``), which
breaks the window at build time. Holes exist only on payloads built since
2026-10, and those carry their grade whenever any stretch between holes is
long enough to hold one, so read-time completion meets a hole only on a payload
none of whose stretches could."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Collection
from datetime import datetime
from typing import TYPE_CHECKING

from traen.schemas.streams import DERIVED_CHANNELS, PAUSE_MASKED_CHANNELS, STREAM_CHANNELS, StreamPayload

if TYPE_CHECKING:
    from traen.transformers.fit_parser import FitRecord

#: Distance window (metres of travel) a grade sample is the slope over — an
#: ENGINEERING CHOICE, not a measured constant. A 5 s bin covers ~15 m running
#: and ~50 m riding, and a barometric altitude channel jitters by a metre or
#: two between bins; over 100 m of travel that jitter is a ±1–2 % grade error,
#: while a per-bin delta would be ±10 % running. Garmin's own on-device grade
#: smooths over a comparable span. The window is centred on the bin (half on
#: each side) and shrinks to one side at the ends of the activity.
GRADE_SMOOTHING_M = 100.0

#: |grade| beyond this is not terrain an endurance session is ridden or run on
#: (the steepest public road is ~35 %); it is an altimeter step or a distance
#: stall, and the value is clipped rather than served as a slope. Engineering
#: choice — a bound on residual noise, not a physiological threshold.
GRADE_CLIP_PCT = 40.0

#: Seconds per stored stream bin: what :func:`build_stream_payload` bins the 1 Hz records into.
STREAM_STEP_S = 5


def _mean(vals: list[float | None]) -> float | None:
    present = [v for v in vals if v is not None]
    return round(sum(present) / len(present), 2) if present else None


def _unrecorded(record: "FitRecord") -> bool:
    """A second on the timeline that the device recorded nothing for: the gap-fill's
    sample inside a hole too long to interpolate (``fit_parser._missing_sample``), or a
    record that carries no reading at all. Neither a pause (``is_pause``: the athlete
    stood still) nor an interpolated second."""
    return (
        not record.is_pause
        and not record.is_interpolated
        and record.position is None
        and all(v is None for v in (record.hr, record.power, record.speed, record.cadence, record.altitude))
    )


def derive_grade(
    altitude: list[float | None] | None,
    distance: list[float | None] | None,
    *,
    window_m: float = GRADE_SMOOTHING_M,
    breaks: Collection[int] = (),
) -> list[float | None] | None:
    """Per-bin grade in percent — rise over run across ``window_m`` of travel.

    For each bin the slope is taken between the nearest bins at least
    ``window_m / 2`` of travel behind and ahead (clamped to the ends of the
    activity), so every sample is the mean slope over at least half a window
    and normally a whole one. A bin with no altitude or no distance carries
    None; so does one whose window spans less than half ``window_m`` of travel
    (the athlete was stationary, or the activity is shorter than the window).
    Returns None — "not derivable", rather than an all-None channel — when the
    inputs are missing, mismatched, or never move.

    ``breaks`` are bins no window may span, each side of one clamped like an end
    of the activity: a recording hole, where the distance channel holds still
    while the athlete travelled and climbed unrecorded, so a window across it
    divides the hole's climb by the few metres either side of it (a 0.5 % ride
    read 22 % at the hole's edge). The builder passes them; the stored bins
    cannot show them.

    Why a windowed slope survives what gap 7 / gap 8 forbade: their finding was
    that SUMMED per-bin altitude deltas overstate the device's own ascent total
    by a per-athlete factor (0.62x / 0.23x stored-over-stream). Summing every
    positive 5 s delta of a channel quantised to whole metres counts its jitter
    as climbing, and the factor tracks the device's altimeter noise — the
    prohibition on per-bin gradient DECOMPOSITION into metres stands. A slope
    over 100 m of travel is a ratio of two differences, not a sum of small
    ones: jitter of a metre or two divides by the window instead of
    accumulating over it. If a level-scale error on the altitude channel is
    ever measured, this channel inherits it and ``grade_context``'s share is
    what survives — that is why both are served.
    """
    if not altitude or not distance or len(altitude) != len(distance):
        return None
    n = len(altitude)
    cut = sorted(set(breaks))
    idx = [i for i in range(n) if altitude[i] is not None and distance[i] is not None]
    if cut:
        idx = [i for i in idx if bisect_left(cut, i) == bisect_right(cut, i)]
    if len(idx) < 2:
        return None
    half = window_m / 2.0
    out: list[float | None] = [None] * n
    for run in _runs_between_breaks(idx, cut):
        _grade_run(run, altitude, distance, half, out)
    if not any(v is not None for v in out):
        return None
    return out


def _runs_between_breaks(idx: list[int], breaks: list[int]) -> list[list[int]]:
    """``idx`` (which holds no break) cut wherever a break bin lies between two neighbours."""
    if not breaks:
        return [idx]
    runs: list[list[int]] = [[idx[0]]]
    for previous, i in zip(idx, idx[1:], strict=False):
        if bisect_right(breaks, previous) < bisect_left(breaks, i):
            runs.append([])
        runs[-1].append(i)
    return runs


def _grade_run(
    idx: list[int],
    altitude: list[float | None],
    distance: list[float | None],
    half: float,
    out: list[float | None],
) -> None:
    """Fill ``out`` for the bins of one unbroken run (see :func:`derive_grade`)."""
    m = len(idx)
    lo = 0
    hi = 0
    for k, i in enumerate(idx):
        d_i = distance[i]
        assert d_i is not None
        hi = max(hi, k)
        # First bin at least half a window AHEAD (or the last bin).
        while hi < m - 1 and (distance[idx[hi]] or 0.0) - d_i < half:
            hi += 1
        # Last bin at least half a window BEHIND (or the first bin).
        while lo < k and d_i - (distance[idx[lo + 1]] or 0.0) >= half:
            lo += 1
        span = (distance[idx[hi]] or 0.0) - (distance[idx[lo]] or 0.0)
        if span <= 0 or span < half:
            continue
        rise = (altitude[idx[hi]] or 0.0) - (altitude[idx[lo]] or 0.0)
        out[i] = round(max(-GRADE_CLIP_PCT, min(GRADE_CLIP_PCT, rise / span * 100.0)), 1)


def complete_derived_channels(payload: StreamPayload) -> tuple[StreamPayload, tuple[str, ...]]:
    """Add every derivable member of ``DERIVED_CHANNELS`` the stored payload lacks.

    Returns the (possibly new) payload and the names that were derived here, so
    the coverage block can say ``derived`` rather than ``present`` for them. A
    payload that already carries the channel is returned unchanged; one whose
    inputs cannot support the derivation is returned unchanged and the channel
    stays ``not_carried``.
    """
    added: list[str] = []
    channels = dict(payload.channels)
    for name in DERIVED_CHANNELS:
        if name in channels:
            continue
        if name == "grade":
            grade = derive_grade(channels.get("altitude"), channels.get("distance"))
            if grade is not None:
                channels[name] = grade
                added.append(name)
    if not added:
        return payload, ()
    # Every other field (the interpolation count, the pause marker) is carried as stored.
    return StreamPayload(**{**dict(payload), "channels": channels}), tuple(added)


def build_stream_payload(
    records: "list[FitRecord]", step_s: int = STREAM_STEP_S
) -> tuple[StreamPayload, datetime] | None:
    """5 s-binned channel series from gap-filled 1 Hz records, or None when
    there is nothing chartable (no records / no wall-clock timestamps).

    Every member of ``STREAM_CHANNELS`` that has at least one value is carried;
    an all-None channel is dropped (``not_carried``), never stored as nulls.
    ``grade`` is derived from the binned altitude and distance channels last,
    and ``interpolated_seconds`` counts the 1 Hz samples the FIT gap-fill
    invented across smart-recording gaps so a reader can weigh the stream.

    A pause second is a gap: the gap-fill's rest sample (HR 0, 0 W, 0 m/s,
    cadence 0) is None on ``PAUSE_MASKED_CHANNELS``, so a bin averages the
    seconds the device recorded and a bin wholly inside a pause carries no
    value (BH-17). The payload says so (``pause_masked``). Distance holds still
    through the pause and altitude carries on. A heart rate at or below 0 is
    never binned, whatever built the records. Distance is the recorded speed
    summed, so a recording without a single speed reading carries no distance
    (``not_carried``), never a series of 0 m.

    A recording hole's seconds (``fit_parser._missing_sample``: on the timeline,
    every reading None) are None on every channel but distance, which sums
    recorded speed only and so holds still through the hole: the travel the
    recorder never wrote is not in it. The grade window never spans a hole
    (``derive_grade``'s ``breaks``)."""
    if not records:
        return None
    start_ts = next((r.timestamp for r in records if r.timestamp is not None), None)
    if start_ts is None:
        return None

    series: dict[str, list[float | None]] = {
        "hr": [r.hr if r.hr is not None and r.hr > 0 else None for r in records],
        "power": [r.power for r in records],
        "speed": [r.speed for r in records],
        "cadence": [r.cadence for r in records],
        "altitude": [r.altitude for r in records],
        "gct": [r.stance_time for r in records],
        "vertical_oscillation": [
            r.vertical_oscillation / 10 if r.vertical_oscillation is not None else None
            for r in records
        ],
        "stride_length": [
            r.step_length / 10 if r.step_length is not None else None for r in records
        ],
        # FIT-native percentages (scale 100 already applied by fitparse).
        "stance_time_balance": [r.stance_time_balance for r in records],
        "vertical_ratio": [r.vertical_ratio for r in records],
    }
    for name in PAUSE_MASKED_CHANNELS:
        series[name] = [None if r.is_pause else value for r, value in zip(records, series[name], strict=True)]
    # Distance is the recorded speed summed, so without one speed reading (the pause-fill's 0 m/s
    # is none) there is no distance to carry: summed as 0 m/s it read as a recorded 0 m.
    distance: list[float | None] = [None] * len(records)
    if any(value is not None for value in series["speed"]):
        cum = 0.0
        distance = []
        for r in records:
            cum += r.speed or 0.0  # m/s at 1 Hz
            distance.append(round(cum, 1))
    series["distance"] = distance

    n_bins = (len(records) + step_s - 1) // step_s
    channels: dict[str, list[float | None]] = {}
    for name in STREAM_CHANNELS:
        if name in DERIVED_CHANNELS:
            continue
        vals = series[name]
        if name == "distance":  # cumulative: take the bin's last value
            binned = [vals[min((b + 1) * step_s, len(vals)) - 1] for b in range(n_bins)]
        else:
            binned = [_mean(vals[b * step_s : (b + 1) * step_s]) for b in range(n_bins)]
        if any(v is not None for v in binned):
            channels[name] = binned

    if not channels:
        return None
    holes = [b for b in range(n_bins) if all(_unrecorded(r) for r in records[b * step_s : (b + 1) * step_s])]
    grade = derive_grade(channels.get("altitude"), channels.get("distance"), breaks=holes)
    if grade is not None:
        channels["grade"] = grade
    payload = StreamPayload(
        step_s=step_s,
        channels=channels,
        interpolated_seconds=sum(1 for r in records if r.is_interpolated),
        pause_masked=True,
    )
    return payload, start_ts
