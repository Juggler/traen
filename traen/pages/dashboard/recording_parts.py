"""The parts of a recording a done session's screen draws: its efforts, what came before and after
them, or the whole as one effort.

The screen's one reader of a session's segments. They are ``build_structure``'s, the segment map every
session read serves, so the screen, the coach chat and the athlete's own Claude name one set of bouts
and a better detection reaches all three. Nothing here detects or scores: it gives each segment the
figures a row shows, and leaves out what the map holds for other readers (the rests between efforts).
"""

from __future__ import annotations

from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import samples_in
from traen.schemas.activity_detail import PartTarget, RecordedPart
from traen.schemas.session_analysis import PrescribedTarget, Segment
from traen.transformers.base import LENGTH_SPLIT_TYPE
from traen.transformers.garmin import MIN_HR_COVERAGE

#: The segment kinds that are an effort of the session.
_EFFORTS = {"rep", "work", "unmatched"}

#: How much of a stretch before or after the efforts the plan's step there must cover, and be covered
#: by, to be its target. The map gives the whole stretch before the first effort the plan's one warm-up
#: step, so an hour's ride before the intervals would read as held to its four minutes.
_COVERS = 0.75


def recorded_parts(subject: SessionSubject) -> list[RecordedPart]:
    """The recording's parts in time order, a planned effort that was not done in its place among them.
    Empty when the recording has nothing to divide: no stream, laps or lengths, or one effort with no
    target of its own."""
    if subject.stream is None and not subject.laps and not subject.lengths:
        return []
    structure = build_structure(subject)
    if structure.alignment.basis == "laps":
        return []  # a lapped swim: its efforts are its laps, which the recording lists as they are
    whole = next((s for s in structure.segments if s.kind == "steady"), None)
    if whole is not None and whole.target is not None:
        # One continuous effort was planned, by a band or by feel: the bouts detected inside it are not
        # the session's.
        return [_part(subject, whole, "whole")]
    efforts = [s for s in structure.segments if s.kind in _EFFORTS]
    if not efforts and not structure.missing:
        return []
    alone = efforts[0] if len(efforts) == 1 and not structure.missing else None
    if alone is not None and alone.target is None and alone.duration_s >= _COVERS * structure.total_s:
        return []
    # Every length of a pool swim is in one of its efforts: what is outside them was not swum.
    outside = () if structure.alignment.basis == "lengths" else ("warmup", "cooldown")
    parts: list[RecordedPart] = []
    for segment in structure.segments:
        if segment.kind in _EFFORTS:
            parts.append(_part(subject, segment, "effort"))
        elif segment.kind in outside:
            parts.append(_part(subject, segment, "before" if segment.kind == "warmup" else "after"))
    for step in structure.missing:
        parts.insert(_place(parts, step.target.rep_index), RecordedPart(
            id=f"missing:{step.target.rep_index}", kind="effort", outcome=step.outcome, target=_target(step.target)))
    return parts


def _place(parts: list[RecordedPart], rep_index: int | None) -> int:
    """Where a planned effort that was not done goes: before the first later one that was, else before
    the cool-down."""
    for i, part in enumerate(parts):
        done = _rep(part)
        if part.kind == "after" or (done is not None and rep_index is not None and done > rep_index):
            return i
    return len(parts)


def _rep(part: RecordedPart) -> int | None:
    kind, _, number = part.id.partition(":")
    return int(number) if kind in ("rep", "missing") and number.isdigit() else None


def _part(subject: SessionSubject, segment: Segment, kind: str) -> RecordedPart:
    """A segment with its figures: the detected bout's own where it has them, else the stream's over it."""
    bout = segment.bout
    distance = bout.distance_m if bout is not None and bout.distance_m else _distance(subject, segment)
    speed = bout.avg_speed if bout is not None and bout.avg_speed else _mean(subject, "speed", segment)
    if speed is None and distance and segment.duration_s:
        speed = distance / segment.duration_s
    power = bout.avg_power if bout is not None and bout.avg_power is not None else _mean(subject, "power", segment)
    hr = bout.avg_hr if bout is not None and bout.avg_hr is not None else _mean_hr(subject, segment)
    return RecordedPart(
        id=segment.id, kind=kind, start_s=segment.start_s, end_s=segment.end_s,
        duration_s=bout.duration_s if bout is not None and bout.duration_s else segment.duration_s,
        distance_m=round(distance, 1) if distance else None,
        avg_power=round(power) if power is not None else None,
        avg_hr=round(hr) if hr is not None else None,
        avg_speed_ms=round(speed, 3) if speed else None,
        outcome=segment.outcome,
        target=_target(segment.target) if kind in ("effort", "whole") or _covers(segment) else None,
    )


def _covers(segment: Segment) -> bool:
    planned = segment.target.duration_s if segment.target is not None else None
    if not planned or not segment.duration_s:
        return False
    return min(planned, segment.duration_s) >= _COVERS * max(planned, segment.duration_s)


def _target(target: PrescribedTarget | None) -> PartTarget | None:
    if target is None:
        return None
    resolved = target.resolved
    return PartTarget(
        set_id=target.set_id, name=target.step_name, duration_s=target.duration_s, distance_m=target.distance_m,
        channel=resolved.channel if resolved is not None else None,
        value=resolved.value if resolved is not None else None,
        low=resolved.low if resolved is not None else None,
        high=resolved.high if resolved is not None else None,
    )


def _values(subject: SessionSubject, channel: str, segment: Segment) -> list[float]:
    if subject.stream is None:
        return []
    samples = samples_in(subject.stream.payload, channel, segment.start_s, segment.end_s)
    return [value for _, value in samples if value is not None]


def _mean(subject: SessionSubject, channel: str, segment: Segment) -> float | None:
    values = _values(subject, channel, segment)
    return sum(values) / len(values) if values else None


def _mean_hr(subject: SessionSubject, segment: Segment) -> float | None:
    """A segment's average heart rate, None where under ``MIN_HR_COVERAGE`` of it has one: the average of part of an
    effort is not the effort's (E-S287)."""
    if subject.stream is None:
        return None
    samples = samples_in(subject.stream.payload, "hr", segment.start_s, segment.end_s)
    values = [value for _, value in samples if value is not None]
    return sum(values) / len(values) if values and len(values) >= MIN_HR_COVERAGE * len(samples) else None


def _distance(subject: SessionSubject, segment: Segment) -> float | None:
    """The metres covered in a segment: a pool swim's lengths, else the stream's cumulative distance."""
    if segment.source == "length" and segment.lengths:
        swum = [row.distance_meters for row in subject.lengths
                if row.split_type == LENGTH_SPLIT_TYPE and row.distance_meters]
        return segment.lengths * swum[0] if swum else None
    run = _values(subject, "distance", segment)
    return run[-1] - run[0] if len(run) > 1 else None
