"""What HR did across one rest — the recovery block ``session_kinetics`` attaches (#321).

Until the MCP pivot this was its own read, ``session_recovery``; it is now the
``recovery`` block of a ``session_kinetics`` read over a rest's ``hr`` (the
pivot's merge: one read per segment, the rep's shape or the rest's recovery).

How much HR recovered in the rest between two reps, read off the stored bins
with #320's semantics: the preceding rep's END value is its last observed bin
(a gap at the end is named, never filled), HRR at 30 / 60 / 120 s is that
value minus the rest's own bin containing the instant, else its last bin
(``windows.bin_at``: never the next rep's first bin; a gap is ``no_samples``,
an instant more than ``REST_END_GRACE_S`` past the rest's end
``outside_window`` — nothing is interpolated; E-S144),
the nadir is the lowest observed bin, the next rep's START is its first
observed bin, and the rest's observed duration is set beside the prescribed
one from the segment's aligned step (``no_target`` when unplanned). HR only:
the block is named for what it measures.
"""

from __future__ import annotations

from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import Sample, bin_at, resolve_segment, samples_in
from traen.refusal import Refused
from traen.schemas.segment_id import is_span_id
from traen.schemas.session_analysis import (
    KineticsPoint,
    RecoveryDrop,
    RecoveryDuration,
    RestRecovery,
    Segment,
    SessionStructure,
)

__all__ = ["HRR_AFTER_S", "RECOVERY_CHANNEL", "REP_KINDS", "REST_END_GRACE_S", "REST_KINDS", "build_recovery",
           "is_rest"]

#: The instants into the rest at which the drop is read — the conventional
#: 30 s and 60 s heart-rate-recovery marks plus 2 min, the length of the
#: shortest common rest that still holds all three.
HRR_AFTER_S: tuple[int, ...] = (30, 60, 120)

#: How far past a rest's recorded end an instant still reads its last bin: a prescribed
#: 60 s rest the watch recorded as 59 s still yields HRR60 (E-S144). The 2 s is recording
#: precision, a step being whole seconds with either end a second off (E-S131). The drop's
#: ``at_s`` is that bin's own centre, so the reading's true offset is never hidden.
REST_END_GRACE_S = 2

RECOVERY_CHANNEL = "hr"

#: Segment kinds a rest can follow / precede.
REP_KINDS: tuple[str, ...] = ("rep", "work", "unmatched")
REST_KINDS: tuple[str, ...] = ("rest", "recovery")

_ROUND = 3


def _r(value: float | None) -> float | None:
    return None if value is None else round(float(value), _ROUND)


def _last_observed(samples: list[Sample], *, origin: int, step_s: int) -> KineticsPoint | None:
    """The last observed bin as a point (centre, relative to ``origin``); the note
    names the trailing gap — from its FIRST bin — when the segment's last bin
    carried no value."""
    observed = [(t, v) for t, v in samples if v is not None]
    if not observed:
        return None
    t, v = observed[-1]
    note = None
    trailing = [tt for tt, _vv in samples if tt > t]  # every bin after the last observed one is a gap
    if trailing:
        note = (
            f"the rep's last {len(trailing)} bin(s) from t={trailing[0] - origin + step_s / 2:g} s carry no value; "
            f"the last observed bin at t={t - origin + step_s / 2:g} s was used"
        )
    return KineticsPoint(value=_r(v), at_s=_r(t - origin + step_s / 2.0), note=note)


def _first_observed(samples: list[Sample], *, origin: int, step_s: int) -> KineticsPoint | None:
    observed = [(t, v) for t, v in samples if v is not None]
    if not observed:
        return None
    t, v = observed[0]
    return KineticsPoint(value=_r(v), at_s=_r(t - origin + step_s / 2.0))


def is_rest(segment: Segment | None) -> bool:
    """Whether a resolved segment is a rest (``rest:N`` / ``recovery:N``); a span never is."""
    return segment is not None and segment.kind in REST_KINDS


def build_recovery(subject: SessionSubject, structure: SessionStructure, *, rest_segment: str) -> RestRecovery:
    """The recovery block for one rest segment (see the module docstring).

    ``session_kinetics`` calls it for a rest read on ``hr``; any other id is
    refused here, naming the session's rests, so a direct caller never reads a
    rep as a rest.
    """
    start_s, end_s, rest = resolve_segment(structure, rest_segment)
    if is_span_id(rest_segment) or rest is None or not is_rest(rest):
        rests = ", ".join(s.id for s in structure.segments if s.kind in REST_KINDS) or "(none)"
        raise Refused(
            f"a recovery is read over a rest segment (rest:N or recovery:N); {rest_segment!r} is "
            f"{'a span' if is_span_id(rest_segment) else 'a ' + str(getattr(rest, 'kind', 'segment'))}. "
            f"This session's rests: {rests}"
        )
    channel = RECOVERY_CHANNEL
    coverage = subject.coverage
    step_s = coverage.step_s
    payload = subject.stream.payload if subject.stream is not None else None
    carried = channel in coverage.channels_present and payload is not None

    reps = [s for s in structure.segments if s.kind in REP_KINDS]
    before: Segment | None = max((s for s in reps if s.end_s <= start_s), key=lambda s: s.end_s, default=None)
    after: Segment | None = min((s for s in reps if s.start_s >= end_s), key=lambda s: s.start_s, default=None)

    prescribed = rest.target.duration_s if rest.target is not None else None
    if rest.target is None:
        duration = RecoveryDuration(observed_s=end_s - start_s, status="no_target")
    elif prescribed is None:
        duration = RecoveryDuration(observed_s=end_s - start_s, status="no_prescribed_duration")
    else:
        duration = RecoveryDuration(
            observed_s=end_s - start_s, prescribed_s=float(prescribed), delta_s=_r((end_s - start_s) - prescribed),
            status="ok",
        )
    common = dict(
        preceding_rep=before.id if before is not None else None, next_rep=after.id if after is not None else None,
        duration=duration,
    )
    if not carried or payload is None:
        return RestRecovery(
            **common, status="not_carried", hrr=[RecoveryDrop(after_s=a, status="not_carried") for a in HRR_AFTER_S],
            resolution_note="the stream does not carry hr; nothing was read",
        )
    rest_samples = samples_in(payload, channel, start_s, end_s)
    observed = [(t, v) for t, v in rest_samples if v is not None]
    rep_end: KineticsPoint | None = None
    if before is not None:
        rep_end = _last_observed(samples_in(payload, channel, before.start_s, before.end_s),
                                 origin=before.start_s, step_s=step_s)
    drops: list[RecoveryDrop] = []
    for after_s in HRR_AFTER_S:
        at = start_s + after_s
        if at > end_s + REST_END_GRACE_S:
            drops.append(RecoveryDrop(after_s=after_s, status="outside_window"))
            continue
        hit = bin_at(rest_samples, at, step_s)
        if hit is None or hit[1] is None:
            drops.append(RecoveryDrop(after_s=after_s, status="no_samples"))
            continue
        at_s = _r(hit[0] - start_s + step_s / 2.0)
        if rep_end is None:
            drops.append(RecoveryDrop(after_s=after_s, at_s=at_s, value=_r(hit[1]), status="no_end_value"))
            continue
        drops.append(RecoveryDrop(
            after_s=after_s, at_s=at_s, value=_r(hit[1]), drop=_r(rep_end.value - float(hit[1])), status="ok",
        ))
    nadir = None
    if observed:
        t, v = min(observed, key=lambda tv: (tv[1], tv[0]))
        nadir = KineticsPoint(value=_r(v), at_s=_r(t - start_s + step_s / 2.0))
    next_start = None
    if after is not None:
        next_start = _first_observed(samples_in(payload, channel, after.start_s, after.end_s),
                                     origin=after.start_s, step_s=step_s)
    return RestRecovery(
        **common, status="ok" if observed else "no_samples",
        rep_end=rep_end, hrr=drops, nadir=nadir, next_rep_start=next_start,
        resolution_note=(
            f"read on the stored {step_s} s bins: a drop at t is the rest's bin containing t, else its last bin "
            "(its centre is at_s), never interpolated; a gap is no_samples"
        ),
    )
