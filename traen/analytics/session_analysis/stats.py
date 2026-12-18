"""The closed-vocabulary summary read — ``session_stats`` (#320).

Per segment × channel, only the statistics asked for
(``traen.schemas.stat_vocabulary``), each over the stored bins whose centre
falls inside the segment, at the stored step. Every row states its window,
its bin count and its ``n``; every value its unit. A channel the stream does
not carry is a row of ``not_carried`` values, never zeros. ``time_in_band``
without an explicit band resolves the segment's PRESCRIBED target through
the same anchor rule the comparator uses (``segments.prescribed_target``) and
reports ``no_target`` / ``no_anchor`` / ``target_not_on_channel`` rather than
counting nothing as zero seconds.
"""

from __future__ import annotations

import statistics

from traen.analytics.adherence import TARGET_TOLERANCE_PCT
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import Sample, bin_at, resolve_segment, samples_in
from traen.refusal import Refused
from traen.schemas.session_analysis import Band, Segment, SessionStats, SessionStructure, StatRow, StatValue
from traen.schemas.stat_vocabulary import StatSpec
from traen.schemas.streams import CHANNEL_UNITS, STREAM_CHANNELS

__all__ = ["build_stats", "compute_stat", "slope_per_min"]

_ROUND = 3


def _r(value: float | None) -> float | None:
    return None if value is None else round(float(value), _ROUND)


def _observed(samples: list[Sample]) -> list[Sample]:
    return [(t, v) for t, v in samples if v is not None]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def slope_per_min(samples: list[Sample], step_s: int) -> float | None:
    """Least-squares slope of value against time (minutes), at the bins' centres.

    The one slope rule of the toolkit: ``session_stats``'s ``slope_per_min``
    and the kinetics read's late slope (#321) are this function over different
    windows, so the two never disagree about what a slope is.
    """
    if len(samples) < 2:
        return None
    xs = [(t + step_s / 2.0) / 60.0 for t, _ in samples]
    ys = [float(v) for _, v in samples]
    x_mean, y_mean = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - x_mean) ** 2 for x in xs)
    if den == 0:
        return None
    return sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True)) / den


def _half_samples(samples: list[Sample], start_s: int, end_s: int, step_s: int) -> tuple[list[float], list[float]]:
    """The observed values in each time half of the window (by bin centre)."""
    mid = start_s + (end_s - start_s) / 2.0
    first = [float(v) for t, v in samples if t + step_s / 2.0 < mid]
    second = [float(v) for t, v in samples if t + step_s / 2.0 >= mid]
    return first, second


def _quartile_samples(samples: list[Sample], start_s: int, end_s: int, step_s: int) -> list[list[float]]:
    """The observed values in each time quarter of the window (by bin centre)."""
    span = (end_s - start_s) / 4.0
    out: list[list[float]] = []
    for q in range(4):
        lo, hi = start_s + q * span, start_s + (q + 1) * span
        out.append([float(v) for t, v in samples if lo <= t + step_s / 2.0 < (hi if q < 3 else end_s)])
    return out


def _band_for(spec: StatSpec, segment: Segment | None, channel: str) -> tuple[Band | None, str | None]:
    """The band ``time_in_band`` counts, or the status explaining why there is none."""
    if spec.low is not None and spec.high is not None:
        return Band(low=spec.low, high=spec.high, basis="explicit"), None
    if segment is None or segment.target is None or segment.target.resolution == "no_target":
        return None, "no_target"
    if segment.target.resolution == "no_anchor":
        return None, "no_anchor"
    resolved = segment.target.resolved
    assert resolved is not None
    if resolved.channel != channel:
        return None, "target_not_on_channel"
    if resolved.basis == "zone":
        return Band(low=resolved.low, high=resolved.high, basis="zone"), None
    tolerance = (spec.tolerance_pct if spec.tolerance_pct is not None else TARGET_TOLERANCE_PCT * 100.0) / 100.0
    value = float(resolved.value or 0.0)
    return Band(low=_r(value * (1 - tolerance)), high=_r(value * (1 + tolerance)), basis=resolved.basis), None


def _in_band(v: float, band: Band) -> bool:
    if band.low is not None and v < band.low:
        return False
    return not (band.high is not None and v > band.high)


def compute_stat(
    spec: StatSpec,
    samples: list[Sample],
    *,
    segment: Segment | None,
    channel: str,
    start_s: int,
    end_s: int,
    step_s: int,
    carried: bool,
) -> StatValue:
    """One statistic over one segment × channel — the whole vocabulary, one branch each."""
    key = spec.key()
    unit = CHANNEL_UNITS[channel]
    observed = _observed(samples)
    n = len(observed)
    if not carried:
        return StatValue(stat=key, status="not_carried", n=0, unit=unit)
    if spec.stat == "value_at":
        assert spec.t_s is not None
        at = start_s + spec.t_s
        # The segment's end is inside it and reads its last bin (windows.bin_at).
        if at > end_s:
            return StatValue(stat=key, status="outside_window", n=0, unit=unit,
                             note=f"t_s {spec.t_s} lies past the segment's {end_s - start_s} s")
        hit = bin_at(samples, at, step_s)
        if hit is None or hit[1] is None:
            return StatValue(stat=key, status="no_samples", n=0, unit=unit)
        return StatValue(stat=key, status="ok", value=_r(hit[1]), n=1, unit=unit)
    if n == 0:
        return StatValue(stat=key, status="no_samples", n=0, unit=unit)
    values = [float(v) for _, v in observed]
    if spec.stat == "mean":
        return StatValue(stat=key, status="ok", value=_r(_mean(values)), n=n, unit=unit)
    if spec.stat == "median":
        return StatValue(stat=key, status="ok", value=_r(statistics.median(values)), n=n, unit=unit)
    if spec.stat == "min":
        return StatValue(stat=key, status="ok", value=_r(min(values)), n=n, unit=unit)
    if spec.stat == "max":
        return StatValue(stat=key, status="ok", value=_r(max(values)), n=n, unit=unit)
    if spec.stat in ("sd", "cv", "slope_per_min"):
        if n < 2:
            return StatValue(stat=key, status="insufficient_n", n=n, unit=unit, note="needs at least 2 samples")
        if spec.stat == "sd":
            return StatValue(stat=key, status="ok", value=_r(statistics.stdev(values)), n=n, unit=unit)
        if spec.stat == "cv":
            mean = _mean(values) or 0.0
            if mean == 0:
                return StatValue(stat=key, status="undefined_zero_mean", n=n, unit="%", note="mean is zero")
            return StatValue(stat=key, status="ok", value=_r(100.0 * statistics.stdev(values) / mean), n=n, unit="%")
        slope = slope_per_min(observed, step_s)
        if slope is None:
            return StatValue(stat=key, status="insufficient_n", n=n, unit=f"{unit}/min", note="no time spread")
        return StatValue(stat=key, status="ok", value=_r(slope), n=n, unit=f"{unit}/min")
    if spec.stat in ("first_half_mean", "second_half_mean"):
        first, second = _half_samples(observed, start_s, end_s, step_s)
        half = first if spec.stat == "first_half_mean" else second
        if not half:
            return StatValue(stat=key, status="no_samples", n=0, unit=unit, note="no sample in that half")
        return StatValue(stat=key, status="ok", value=_r(_mean(half)), n=len(half), unit=unit)
    if spec.stat == "quartile_means":
        quarters = _quartile_samples(observed, start_s, end_s, step_s)
        return StatValue(
            stat=key, status="ok", values=[_r(_mean(q)) for q in quarters], counts=[len(q) for q in quarters],
            n=sum(len(q) for q in quarters), unit=unit,
        )
    if spec.stat in ("time_above", "time_below"):
        assert spec.x is not None
        count = sum(1 for v in values if (v > spec.x if spec.stat == "time_above" else v < spec.x))
        return StatValue(stat=key, status="ok", value=float(count * step_s), fraction=_r(count / n), n=n, unit="s")
    if spec.stat == "time_in_band":
        band, status = _band_for(spec, segment, channel)
        if band is None:
            assert status is not None
            return StatValue(stat=key, status=status, n=n, unit="s")
        note = None
        if band.basis == "zone" and spec.tolerance_pct is not None:
            key, note = "time_in_band(target)", "tolerance_pct ignored: a zone target has its own bounds"
        count = sum(1 for v in values if _in_band(v, band))
        return StatValue(
            stat=key, status="ok", value=float(count * step_s), fraction=_r(count / n), n=n, unit="s", band=band,
            note=note,
        )
    raise ValueError(f"unknown statistic {spec.stat!r}")  # unreachable: the Literal refuses it first


def build_stats(
    subject: SessionSubject,
    structure: SessionStructure,
    *,
    segments: list[str],
    channels: list[str],
    stats: list[StatSpec],
) -> SessionStats:
    unknown = [c for c in channels if c not in STREAM_CHANNELS]
    if unknown:
        raise Refused(f"unknown channel(s) {unknown}; the stream channels are {list(STREAM_CHANNELS)}")
    if not channels or not segments or not stats:
        raise Refused("session_stats needs at least one segment, one channel and one statistic")
    coverage = subject.coverage
    step_s = coverage.step_s
    payload = subject.stream.payload if subject.stream is not None else None
    rows: list[StatRow] = []
    for segment_id in segments:
        start_s, end_s, segment = resolve_segment(structure, segment_id)
        for channel in channels:
            carried = channel in coverage.channels_present and payload is not None
            samples = samples_in(payload, channel, start_s, end_s) if carried and payload is not None else []
            n = sum(1 for _, v in samples if v is not None)
            rows.append(StatRow(
                segment=segment_id, channel=channel, start_s=start_s, end_s=end_s, step_s=step_s,
                bins=len(samples), n=n, unit=CHANNEL_UNITS[channel],
                stats=[
                    compute_stat(spec, samples, segment=segment, channel=channel, start_s=start_s, end_s=end_s,
                                 step_s=step_s, carried=carried)
                    for spec in stats
                ],
            ))
    return SessionStats(
        activity_key=subject.activity_key,
        flagged=subject.flagged_note,
        date=subject.day.isoformat(),
        sport=subject.activity.sport_type.value,
        rows=rows,
        not_carried=[c for c in channels if c not in coverage.channels_present],
        anchors_as_of=subject.day.isoformat(),
        coverage=coverage,
    )
