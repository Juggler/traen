"""The comparison read — ``session_compare`` (#321).

Segment against segment: rep 1 against rep 5 of one session (power fade, HR
at matched power, cadence drift), or the same segment id in a comparable
session ``session_history`` named. Each side is a ``session_stats`` read over
ONE segment — the same ``build_stats`` and the same closed vocabulary, so a
number here is a number ``session_stats`` would return — and the deltas are
``b − a`` wherever both sides are ``ok``. Both coverage blocks, both windows and both days' anchors
in force travel with the result, and ``anchors_differ`` names any anchor
whose value moved between the two days, so a target comparison across
sessions is never silent about a changed anchor.

"HR at matched power" is the one derived comparison: the mean HR of each side
over the bins whose power sat within ±:data:`MATCHED_POWER_TOLERANCE_PCT` of
side a's mean power, with the n it rests on. Side a is the reference by
definition (it is the earlier rep, or the earlier session, in the questions
this answers), and the rule is printed in the result.
"""

from __future__ import annotations

from traen.analytics.session_analysis.stats import build_stats
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import resolve_segment, samples_in
from traen.analytics.threshold_state.vocabulary import field_name
from traen.refusal import Refused
from traen.schemas.session_analysis import (
    Band,
    CompareSide,
    MatchedPowerHr,
    MatchedPowerSide,
    SegmentMarker,
    SessionCompare,
    SessionStructure,
    StatDelta,
)
from traen.schemas.stat_vocabulary import StatSpec
from traen.schemas.streams import STREAM_CHANNELS

__all__ = ["MATCHED_POWER_TOLERANCE_PCT", "MIN_MATCHED_BINS", "build_compare"]

#: Half-width, as a percent of side a's mean power, of the band a bin's power
#: must fall in to count as "matched power". The comparator's own target
#: tolerance (``TARGET_TOLERANCE_PCT``, 5 %) reused as a number, not as a
#: claim: an ENGINEERING band wide enough that a rep held at target has most
#: of its bins inside it, narrow enough that the two sides' matched bins sit
#: at the same power to within what a power meter resolves.
MATCHED_POWER_TOLERANCE_PCT = 5.0

#: Fewer matched bins than this (30 s at 5 s) on a side and its mean HR is
#: reported with ``insufficient_n`` rather than as a comparison.
MIN_MATCHED_BINS = 6

_ROUND = 3


def _r(value: float | None) -> float | None:
    return None if value is None else round(float(value), _ROUND)


def _side(
    subject: SessionSubject, structure: SessionStructure, *, segment_id: str, channels: list[str], stats: list[StatSpec]
) -> CompareSide:
    start_s, end_s, segment = resolve_segment(structure, segment_id)
    result = build_stats(subject, structure, segments=[segment_id], channels=channels, stats=stats)
    return CompareSide(
        activity_key=subject.activity_key,
        date=subject.day.isoformat(),
        sport=subject.activity.sport_type.value,
        segment=SegmentMarker(id=segment_id, start_s=start_s, end_s=end_s),
        kind=segment.kind if segment is not None else None,
        target=segment.target if segment is not None else None,
        outcome=segment.outcome if segment is not None else None,
        anchors_as_of=subject.day.isoformat(),
        # By published name (``threshold_pace``, ``hr_max_run``), as every tool names an anchor;
        # ``anchors_differ`` is read off these keys, so it names them the same way.
        anchors=dict(sorted((field_name(k), _r(v)) for k, v in subject.profile.items())),
        anchor_status=dict(sorted((field_name(k), v) for k, v in subject.anchor_status.items())) or None,
        not_carried=result.not_carried,
        rows=result.rows,
        coverage=subject.coverage,
    )


def _deltas(a: CompareSide, b: CompareSide, stats: list[StatSpec]) -> list[StatDelta]:
    """``b - a`` per channel and statistic asked. Each side's row holds one value per spec, in the
    order asked (``build_stats``), so the two are paired by that place, never by the row's label:
    ``time_in_band(±P%)`` reads ``time_in_band(target)`` on a side whose target is a zone (its own
    bounds), so paired by label a rep with a zone target and one with a percent target lost the
    delta. A delta whose two labels differ carries the label asked."""
    out: list[StatDelta] = []
    rows_b = {r.channel: r for r in b.rows}
    for row in a.rows:
        row_b = rows_b.get(row.channel)
        if row_b is None:
            continue
        for spec, va, vb in zip(stats, row.stats, row_b.stats, strict=True):
            stat = va.stat if va.stat == vb.stat else spec.key()
            ok = va.status == "ok" and vb.status == "ok"
            if va.values is not None or vb.values is not None:
                pairs = list(zip(va.values or [], vb.values or [], strict=False))
                delta_values = [
                    _r(y - x) if (x is not None and y is not None) else None for x, y in pairs
                ] if ok and pairs else None
                out.append(StatDelta(
                    channel=row.channel, stat=stat, unit=va.unit, a_values=va.values, b_values=vb.values,
                    delta_values=delta_values, a_status=va.status, b_status=vb.status,
                    status="ok" if delta_values is not None else "unavailable",
                ))
                continue
            usable = ok and va.value is not None and vb.value is not None
            out.append(StatDelta(
                channel=row.channel, stat=stat, unit=va.unit, a=va.value, b=vb.value,
                delta=_r(vb.value - va.value) if usable else None, a_status=va.status, b_status=vb.status,
                status="ok" if usable else "unavailable",
            ))
    return out


def _carries_power_and_hr(subject: SessionSubject) -> bool:
    coverage = subject.coverage
    return subject.stream is not None and {"power", "hr"} <= set(coverage.channels_present)


def _without_reference(subject: SessionSubject) -> MatchedPowerSide:
    """A side's status when side a's reference power does not exist: its OWN
    coverage decides between ``not_carried`` and ``no_reference``."""
    return MatchedPowerSide(n=0, status="no_reference" if _carries_power_and_hr(subject) else "not_carried")


def _matched_side(subject: SessionSubject, side: CompareSide, band: Band) -> MatchedPowerSide:
    if not _carries_power_and_hr(subject):
        return MatchedPowerSide(n=0, status="not_carried")
    payload = subject.stream.payload
    lo, hi = side.segment.start_s, side.segment.end_s
    power = samples_in(payload, "power", lo, hi)
    hr = dict(samples_in(payload, "hr", lo, hi))
    matched = [
        float(hr[t]) for t, p in power
        if p is not None and band.low is not None and band.high is not None and band.low <= p <= band.high
        and hr.get(t) is not None
    ]
    if not matched:
        return MatchedPowerSide(n=0, status="no_samples")
    mean = sum(matched) / len(matched)
    if len(matched) < MIN_MATCHED_BINS:
        return MatchedPowerSide(mean_hr=_r(mean), n=len(matched), status="insufficient_n")
    return MatchedPowerSide(mean_hr=_r(mean), n=len(matched), status="ok")


def _hr_at_matched_power(
    subject_a: SessionSubject, a: CompareSide, subject_b: SessionSubject, b: CompareSide
) -> MatchedPowerHr:
    rule = (
        f"mean hr over each side's bins whose power lies within ±{MATCHED_POWER_TOLERANCE_PCT:g} % of side a's mean "
        f"power (side a is the reference); a side with fewer than MIN_MATCHED_BINS = {MIN_MATCHED_BINS} such bins "
        "reads insufficient_n; delta = b − a"
    )
    payload_a = subject_a.stream.payload if subject_a.stream is not None else None
    if payload_a is None or "power" not in subject_a.coverage.channels_present:
        return MatchedPowerHr(
            tolerance_pct=MATCHED_POWER_TOLERANCE_PCT, a=MatchedPowerSide(n=0, status="not_carried"),
            b=_without_reference(subject_b), status="unavailable", rule=rule,
        )
    ref_power = [float(p) for _, p in samples_in(payload_a, "power", a.segment.start_s, a.segment.end_s)
                 if p is not None]
    if not ref_power:
        return MatchedPowerHr(
            tolerance_pct=MATCHED_POWER_TOLERANCE_PCT, a=MatchedPowerSide(n=0, status="no_samples"),
            b=_without_reference(subject_b), status="unavailable", rule=rule,
        )
    reference = sum(ref_power) / len(ref_power)
    tol = MATCHED_POWER_TOLERANCE_PCT / 100.0
    band = Band(low=_r(reference * (1 - tol)), high=_r(reference * (1 + tol)), basis="explicit")
    side_a = _matched_side(subject_a, a, band)
    side_b = _matched_side(subject_b, b, band)
    ok = side_a.status == "ok" and side_b.status == "ok"
    return MatchedPowerHr(
        reference_power=_r(reference), tolerance_pct=MATCHED_POWER_TOLERANCE_PCT, band=band, a=side_a, b=side_b,
        delta=_r(side_b.mean_hr - side_a.mean_hr) if ok and side_a.mean_hr is not None and side_b.mean_hr is not None
        else None,
        status="ok" if ok else "unavailable", rule=rule,
    )


def build_compare(
    subject_a: SessionSubject,
    structure_a: SessionStructure,
    subject_b: SessionSubject,
    structure_b: SessionStructure,
    *,
    a: str,
    b: str,
    channels: list[str],
    stats: list[StatSpec],
) -> SessionCompare:
    """``session_compare`` (see the module docstring). ``subject_b`` is ``subject_a``
    for a same-session comparison."""
    unknown = [c for c in channels if c not in STREAM_CHANNELS]
    if unknown:
        raise Refused(f"unknown channel(s) {unknown}; the stream channels are {list(STREAM_CHANNELS)}")
    if not channels or not stats:
        raise Refused("session_compare needs at least one channel and one statistic")
    seen: list[str] = []
    for channel in channels:
        if channel not in seen:
            seen.append(channel)
    channels = seen
    side_a = _side(subject_a, structure_a, segment_id=a, channels=channels, stats=stats)
    side_b = _side(subject_b, structure_b, segment_id=b, channels=channels, stats=stats)
    same = subject_a.activity.id == subject_b.activity.id
    differ = sorted(
        k for k in set(side_a.anchors) | set(side_b.anchors) if side_a.anchors.get(k) != side_b.anchors.get(k)
    )
    return SessionCompare(
        same_session=same,
        a=side_a,
        b=side_b,
        channels=list(channels),
        deltas=_deltas(side_a, side_b, stats),
        hr_at_matched_power=_hr_at_matched_power(subject_a, side_a, subject_b, side_b),
        anchors_differ=differ,
    )
