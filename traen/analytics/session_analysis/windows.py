"""Resolving segment ids to offsets, and reading the stored bins inside them (#320).

Every toolkit read after ``session_structure`` takes segment ids. A id resolves
against the structure map (``rep:3`` → the bout the comparator scored) or, for
the ``t:START-END`` form, to the span itself (a span past the session's end
is refused, never clamped). Samples come from the stream's
stored bins at their stored step: a bin belongs to a window when its CENTRE
falls inside it, so a 300 s rep at 5 s bins holds exactly 60 samples wherever
its edges land, and neighbouring segments never share a bin. A point read
(:func:`bin_at`) takes, among the window's own bins, the one containing the
instant, else the window's edge bin: never a bin of the whole series, which can
belong to the next rep (E-S144).
"""

from __future__ import annotations

import math

from traen.refusal import Refused
from traen.schemas.segment_id import is_span_id, parse_span_id, validate_segment_id
from traen.schemas.session_analysis import Segment, SessionStructure
from traen.schemas.streams import StreamPayload

__all__ = ["Sample", "bin_at", "bins_in", "resolve_hull", "resolve_segment", "samples_in"]

#: ``(bin_start_s, value)`` — the bin's start offset and its stored value (None for a gap).
Sample = tuple[int, float | None]


def resolve_segment(structure: SessionStructure, segment_id: str) -> tuple[int, int, Segment | None]:
    """``(start_s, end_s, segment)`` for one id; the segment is None for a span.

    Refuses an id outside the grammar or one the structure does not hold,
    naming the ids it does — so an analyst never reads an absent rep as an
    empty one.
    """
    validate_segment_id(segment_id)
    if is_span_id(segment_id):
        start_s, end_s = parse_span_id(segment_id)
        if end_s > structure.total_s:
            raise Refused(
                f"{segment_id!r} runs past the session's end — its offsets run 0..{structure.total_s} s"
            )
        return start_s, end_s, None
    segment = structure.segment(segment_id)
    if segment is None:
        known = ", ".join(s.id for s in structure.segments) or "(none)"
        raise Refused(f"segment {segment_id!r} is not in this session's structure — it has: {known}")
    return segment.start_s, segment.end_s, segment


def resolve_hull(structure: SessionStructure, ids: list[str]) -> tuple[int, int]:
    """The span from the earliest start to the latest end of ``ids``."""
    if not ids:
        raise Refused("window needs at least one segment id")
    bounds = [resolve_segment(structure, segment_id)[:2] for segment_id in ids]
    return min(b[0] for b in bounds), max(b[1] for b in bounds)


def bins_in(step_s: int, samples: int, start_s: int, end_s: int) -> range:
    """The stored bin indices whose centre lies in ``[start_s, end_s)``.

    Bin ``b`` covers ``[b*step, (b+1)*step)`` and its centre is ``b*step + step/2``.
    """
    if step_s <= 0 or samples <= 0 or end_s <= start_s:
        return range(0)
    half = step_s / 2.0
    first = max(0, math.ceil((start_s - half) / step_s))
    last = min(samples, math.ceil((end_s - half) / step_s))
    return range(first, max(first, last))


def samples_in(payload: StreamPayload, channel: str, start_s: int, end_s: int) -> list[Sample]:
    """The channel's stored bins inside the window, as ``(bin_start_s, value)``."""
    series = payload.channels.get(channel)
    if series is None:
        return []
    step = payload.step_s
    return [(b * step, series[b]) for b in bins_in(step, len(series), start_s, end_s)]


def bin_at(samples: list[Sample], at: float, step_s: int) -> Sample | None:
    """The bin of a window's own ``samples`` (from :func:`samples_in`) that an instant reads.

    The one containing ``at``, else the window's first bin for an instant before it and its
    last for one after: an off-grid window's edges hold part of a bin whose centre is its
    neighbour's. Whether the instant lies in the window at all is the caller's to say. None
    only for a window with no bin.
    """
    if not samples:
        return None
    hit = next((sample for sample in samples if sample[0] <= at < sample[0] + step_s), None)
    if hit is not None:
        return hit
    return samples[0] if at < samples[0][0] else samples[-1]
