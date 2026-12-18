"""The "look at the chart" read — ``session_series`` (#320).

The stored stream's bins over one window, resampled to a caller's step and
optionally smoothed, BOUNDED: a request that would return more values than
:data:`MAX_POINTS` is refused with the bound and the smallest step that would
fit, never silently truncated or thinned. A channel the stream does not carry
is named under ``not_carried`` and served no series at all — never a zero
series (gap 9's trap) — and a request none of whose channels is carried
returns zero points and no time axis. The coverage block rides beside the
arrays.
"""

from __future__ import annotations

import math

from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import bins_in, resolve_hull
from traen.refusal import Refused
from traen.schemas.session_analysis import SegmentMarker, SeriesWindow, SessionSeries, SessionStructure
from traen.schemas.streams import CHANNEL_UNITS, STREAM_CHANNELS

__all__ = ["MAX_POINTS", "build_series", "resample", "smooth", "smoothing_window"]

#: The most VALUES one series read may return — points × carried channels. An
#: ENGINEERING bound sized for a model's context (about 2 400 numbers is
#: roughly 7 k tokens), not a claim about what resolution a physiological
#: question needs: a whole 3 h ride fits at one channel and 5 s bins, three
#: channels fit at 15 s, and a rep fits at anything. A request over it is
#: refused with the smallest ``step_s`` that would fit, so the caller chooses
#: between resolution, span and channel count knowingly.
MAX_POINTS = 2400


def resample(values: list[float | None], stored_step: int, start_s: int, end_s: int, step_s: int) -> list[float | None]:
    """Mean of the stored bins whose centre falls in each output point
    ``[start + k*step, start + (k+1)*step)``; None where no bin carries a value."""
    points = math.ceil((end_s - start_s) / step_s)
    out: list[float | None] = []
    for k in range(points):
        lo = start_s + k * step_s
        hi = min(end_s, lo + step_s)
        present = [values[b] for b in bins_in(stored_step, len(values), lo, hi) if values[b] is not None]
        out.append(round(sum(present) / len(present), 3) if present else None)
    return out


def smooth(values: list[float | None], window_points: int) -> list[float | None]:
    """A centred moving average over ``window_points`` points that leaves a
    None gap as None (a gap is a fact about the recording, not a value to fill)."""
    if window_points <= 1:
        return list(values)
    half = window_points // 2
    out: list[float | None] = []
    for i, value in enumerate(values):
        if value is None:
            out.append(None)
            continue
        present = [v for v in values[max(0, i - half): i + half + 1] if v is not None]
        out.append(round(sum(present) / len(present), 3))
    return out


def smoothing_window(smooth_s: int | None, step_s: int) -> tuple[int, int | None]:
    """``(points, seconds)`` of the centred window a ``smooth_s`` request gets.

    A centred window has one point on each side of the point it smooths, so
    it is an ODD number of points: the request is rounded to points and an
    even count is raised to the next odd one — 10 s or 12 s at a 5 s step both
    smooth over 15 s, and the result says so rather than echoing the request.
    ``(1, None)`` for no request.
    """
    if not smooth_s:
        return 1, None
    points = max(1, round(smooth_s / step_s))
    if points % 2 == 0:
        points += 1
    return points, points * step_s


def _min_step(span_s: int, channels: int, stored_step: int) -> int:
    step = stored_step
    while channels and math.ceil(span_s / step) * channels > MAX_POINTS:
        step += stored_step
    return step


def build_series(
    subject: SessionSubject,
    structure: SessionStructure,
    *,
    channels: list[str],
    window: list[str],
    step_s: int | None,
    smooth_s: int | None,
) -> SessionSeries:
    """The series for ``window`` (the hull of the ids) at ``step_s`` (default: the stored step)."""
    unknown = [c for c in channels if c not in STREAM_CHANNELS]
    if unknown:
        raise Refused(f"unknown channel(s) {unknown}; the stream channels are {list(STREAM_CHANNELS)}")
    if not channels:
        raise Refused("channels needs at least one stream channel")
    seen: list[str] = []
    for channel in channels:
        if channel not in seen:
            seen.append(channel)
    channels = seen
    start_s, end_s = resolve_hull(structure, window)
    coverage = subject.coverage
    stored_step = coverage.step_s or 0
    carried = [c for c in channels if c in coverage.channels_present]
    not_carried = [c for c in channels if c not in coverage.channels_present]

    if subject.stream is None or not stored_step:
        step = step_s or 0
        return SessionSeries(
            activity_key=subject.activity_key, date=subject.day.isoformat(), sport=subject.activity.sport_type.value,
            window=SeriesWindow(ids=list(window), start_s=start_s, end_s=end_s), step_s=step, smooth_s=smooth_s,
            points=0, t_s=[], channels={}, units={}, not_carried=not_carried,
            segments=_markers(structure, start_s, end_s), coverage=coverage,
        )

    step = step_s if step_s is not None else stored_step
    if step <= 0 or step % stored_step:
        raise Refused(f"step_s must be a positive multiple of the stored step ({stored_step} s); got {step}")
    span = end_s - start_s
    points = math.ceil(span / step)
    total = points * len(carried)
    if total > MAX_POINTS:
        min_step = _min_step(span, len(carried), stored_step)
        raise Refused(
            f"session_series would return {total} values ({points} points × {len(carried)} channel(s)) over the "
            f"bound MAX_POINTS = {MAX_POINTS}; use step_s ≥ {min_step} (a multiple of {stored_step}), a narrower "
            "window, or fewer channels — the read refuses rather than thinning the series silently"
        )
    if smooth_s is not None and (smooth_s <= 0 or smooth_s < step):
        raise Refused(f"smooth_s must be at least step_s ({step} s); got {smooth_s}")
    smooth_points, applied = smoothing_window(smooth_s, step)
    if not carried:
        # Nothing to serve: no series, and no time axis either — a bare t_s would be
        # an unbounded payload describing values that are not there.
        return SessionSeries(
            activity_key=subject.activity_key, date=subject.day.isoformat(), sport=subject.activity.sport_type.value,
            window=SeriesWindow(ids=list(window), start_s=start_s, end_s=end_s), step_s=step, smooth_s=smooth_s,
            smooth_s_applied=None, points=0, t_s=[], channels={}, units={}, not_carried=not_carried,
            segments=_markers(structure, start_s, end_s), coverage=coverage,
        )

    payload = subject.stream.payload
    series: dict[str, list[float | None]] = {}
    for channel in carried:
        values = resample(payload.channels[channel], stored_step, start_s, end_s, step)
        if smooth_points > 1:
            values = smooth(values, smooth_points)
        series[channel] = values
    return SessionSeries(
        activity_key=subject.activity_key,
        date=subject.day.isoformat(),
        sport=subject.activity.sport_type.value,
        window=SeriesWindow(ids=list(window), start_s=start_s, end_s=end_s),
        step_s=step,
        smooth_s=smooth_s,
        smooth_s_applied=applied,
        points=points,
        t_s=[start_s + k * step for k in range(points)],
        channels=series,
        units={c: CHANNEL_UNITS[c] for c in carried},
        not_carried=not_carried,
        segments=_markers(structure, start_s, end_s),
        coverage=coverage,
    )


def _markers(structure: SessionStructure, start_s: int, end_s: int) -> list[SegmentMarker]:
    out: list[SegmentMarker] = []
    for segment in structure.segments:
        lo, hi = max(segment.start_s, start_s), min(segment.end_s, end_s)
        if hi > lo:
            out.append(SegmentMarker(id=segment.id, start_s=lo, end_s=hi))
    return out
