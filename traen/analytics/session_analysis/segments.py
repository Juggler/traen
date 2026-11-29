"""The segment map — ``session_structure`` (#320).

Turns one :class:`~traen.analytics.session_analysis.subject.SessionSubject`
into the addressable parts of the session, in the grammar
``traen.schemas.session_analysis`` states. The alignment is the comparator's:
where ``traen.analytics.adherence.classify`` applied, ``rep:N`` IS the bout (on a
recording with the watch's own steps, the step) it paired with the plan's N-th
rep (a work step the comparator counts: ``adherence.rep_plan`` reads an easy
lead-in to strides as the warm-up) and carries that step's target and the
comparator's outcome; where it did not, the detector's bouts are offered as
``work:N`` / ``recovery:N`` with the comparator's reason stated; a pool swim's
lengths group into reps (#319); a session with no structure is one ``steady``
segment. ``steady`` — the session as one effort — is present whenever the
comparator did not align reps, beside whatever bouts exist, so "was the whole
thing in zone" stays askable on an easy session the detector segmented.

Offsets are seconds from the stream's start, on the same gap-filled time base
the 5 s bins and the stored bouts share (``transformers.stream_builder`` bins
the very records ``interval_analytics`` indexes). Nothing here re-detects: the
map is a projection of stored rows plus the plan, so it is the same on every
read until one of those changes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from traen.analytics.adherence import declares_test, prescribes_graded_stages
from traen.analytics.session_analysis.subject import SessionSubject
from traen.intensity_resolver import IntensityTarget, canonical_of, offset_resolvable
from traen.intensity_resolver import resolve as resolve_intensity
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.session_analysis import (
    TARGET_KIND_CHANNEL,
    Alignment,
    BoutSummary,
    MissingStep,
    PlannedRef,
    PrescribedTarget,
    ResolvedTarget,
    Segment,
    SessionStructure,
)
from traen.transformers.base import LENGTH_IDLE_SPLIT_TYPE, LENGTH_SPLIT_TYPE

__all__ = ["build_structure", "prescribed_target"]

#: How far (seconds) a segment's bounds may sit from a recorded lap's and still
#: be "that lap" — the lap's ``stream_offset_s`` is whole seconds and a bout cut
#: from laps ends at the NEXT lap's offset, so exact equality is the normal case
#: and two seconds absorbs a rounding of either end.
LAP_MATCH_TOLERANCE_S = 2


# ── the prescribed side ─────────────────────────────────────────────────────


def prescribed_target(
    bout: PlannedBout,
    *,
    rep_index: int | None,
    profile: dict[str, float],
    zone_sets: dict[tuple[str, str], list[dict]],
    recovery_style: str | None = None,
    anchor_status: Mapping[str, str] | None = None,
) -> PrescribedTarget:
    """The plan's step as a :class:`PrescribedTarget`, its intensity resolved
    through the comparator's anchor rule (``intensity_of`` → the athlete's
    anchor on the session's day; a zone through the anchor's own zone set; a
    swim offset to the speed of CSS pace plus the offset).

    ``profile`` is the set the session's outcome is scored on (the subject's, E-S192),
    stale and provisional anchors included; ``anchor_status`` names those (by resolver
    field), and a target resolved on one carries its word. ``no_anchor`` when that set
    holds no value for the named anchor or the zone set does not exist — no target,
    never one the outcome was not scored on (audit 2.8). An offset on
    an anchor that is not a speed (``offset_resolvable``) is ``no_target``: a pace band
    on power or heart rate names nothing to resolve.
    ``recovery_style`` is a rest's authored style; the flattener records it on
    the WORK step the rest follows, so the caller passes it across.
    """
    base = dict(
        step_name=bout.name,
        intent=bout.intent,
        set_id=bout.set_id,
        rep_index=rep_index,
        duration_s=bout.duration_seconds,
        distance_m=bout.distance_meters,
        intensity_zone=bout.intensity_zone,
        intensity_percent=bout.intensity_percent,
        intensity_of=bout.intensity_of,
        intensity_offset=bout.intensity_offset,
        rpe_min=bout.rpe_min,
        rpe_max=bout.rpe_max,
        cadence_min=bout.cadence_min,
        cadence_max=bout.cadence_max,
        recovery_style=recovery_style if bout.intent == "recovery" else None,
    )
    modes = (bout.intensity_percent, bout.intensity_zone, bout.intensity_offset)
    if all(m is None for m in modes) or not bout.intensity_of:
        return PrescribedTarget(**base, resolution="no_target", resolved=None)
    if bout.intensity_offset is not None and not offset_resolvable(bout.intensity_of):
        return PrescribedTarget(**base, resolution="no_target", resolved=None)
    try:
        target = IntensityTarget(
            percent=bout.intensity_percent, zone=bout.intensity_zone, offset=bout.intensity_offset,
            of=bout.intensity_of,
        )
        resolved = resolve_intensity(target, profile, zone_sets)
        anchor = canonical_of(bout.intensity_of) or bout.intensity_of
        anchor_value = float(profile[anchor])
    except (ValueError, KeyError):
        return PrescribedTarget(**base, resolution="no_anchor", resolved=None)
    kind = str(resolved["kind"])
    status = (anchor_status or {}).get(anchor)
    if "value" in resolved:
        detail = ResolvedTarget(
            kind=kind, channel=TARGET_KIND_CHANNEL[kind],
            basis="offset" if target.offset is not None else "percent_of_anchor",
            value=round(float(resolved["value"]), 3), anchor=anchor, anchor_value=anchor_value,
            anchor_status=status,
        )
    else:
        upper = resolved.get("upper")
        detail = ResolvedTarget(
            kind=kind, channel=TARGET_KIND_CHANNEL[kind], basis="zone",
            low=round(float(resolved["lower"]), 3), high=round(float(upper), 3) if upper is not None else None,
            anchor=anchor, anchor_value=anchor_value, anchor_status=status,
        )
    return PrescribedTarget(**base, resolution="resolved", resolved=detail)


def _target(
    subject: SessionSubject, bout: PlannedBout, *, rep_index: int | None, recovery_style: str | None = None
) -> PrescribedTarget:
    return prescribed_target(
        bout, rep_index=rep_index, profile=subject.profile, zone_sets=subject.zone_sets, recovery_style=recovery_style,
        anchor_status=subject.anchor_status,
    )


def _recovery_after(all_planned: list[PlannedBout], work: PlannedBout) -> PlannedBout | None:
    """The recovery step that immediately follows ``work`` in the flattened plan."""
    for i, bout in enumerate(all_planned):
        if bout is work and i + 1 < len(all_planned) and all_planned[i + 1].intent == "recovery":
            return all_planned[i + 1]
    return None


def _first_with_intent(subject: SessionSubject, intent: str, *, last: bool = False) -> PlannedBout | None:
    """The plan's first (``last``: last) step the comparator read as ``intent``, as authored: an
    easy lead-in to strides is the warm-up's step (``adherence.rep_plan``) and keeps its own
    intent in the target."""
    matches = [b for b in subject.comparator_plan if b.intent == intent]
    if not matches:
        return None
    chosen = matches[-1] if last else matches[0]
    return next((b for b in subject.all_planned if b.order == chosen.order), chosen)


# ── the executed side ───────────────────────────────────────────────────────


def _bout_rows(interval_analysis: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every stored work bout in the comparator's global order, each with the
    recovery that follows it inside its set (``recovery`` key, or None) and, when
    none does, the span to the next stored bout (``set_rest``, or None): the rest
    between two sets, which the detector stores in neither."""
    rows: list[dict[str, Any]] = []
    for set_dict in (interval_analysis or {}).get("sets", []) or []:
        bouts = set_dict.get("bouts", []) or []
        recoveries = set_dict.get("recoveries", []) or []
        for i, bout in enumerate(bouts):
            recovery = recoveries[i] if i < len(recoveries) else None
            rows.append({"bout": bout, "recovery": recovery, "set_rest": None, "set_order": set_dict.get("set_order")})
    for row, following in zip(rows, rows[1:]):
        start, end = row["bout"].get("end_sec"), following["bout"].get("start_sec")
        if row["recovery"] is None and start is not None and end is not None and end > start:
            row["set_rest"] = {"start_sec": start, "end_sec": end}
    return rows


def _rest_after(row: dict[str, Any], total_s: int) -> tuple[tuple[int, int], str, BoutSummary | None] | None:
    """The span after a row's bout, its source and summary: the recovery stored after it, else the
    rest between its set and the next (``set_rest``, bounded by the two bouts, with no summary of
    its own); None when there is neither."""
    recovery = row["recovery"]
    if recovery:
        bounds = _offsets(recovery, total_s)
        return (bounds, "recovery", _summary(recovery)) if bounds is not None else None
    gap = row.get("set_rest")
    bounds = _offsets(gap, total_s) if gap else None
    return (bounds, "bout_bounds", None) if bounds is not None else None


def _step_rows(interval_analysis: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The watch's own steps (WP15), in their stored order, each with the recovery or rest step
    that follows it (``recovery`` key, or None). When the analysis carries them, the comparator
    paired on them and a comparison's ``actual.order`` is a place in this list
    (``traen.analytics.adherence``), so these are the rows it indexes."""
    steps = (interval_analysis or {}).get("watch_steps") or []
    rows: list[dict[str, Any]] = []
    for i, step in enumerate(steps):
        following = steps[i + 1] if i + 1 < len(steps) else None
        recovery = following if following is not None and following.get("kind") in ("recovery", "rest") else None
        rows.append({"bout": step, "recovery": recovery, "set_order": None})
    return rows


def _summary(bout: dict[str, Any]) -> BoutSummary:
    return BoutSummary(
        duration_s=int(bout.get("duration_sec") or 0),
        distance_m=bout.get("distance_m"),
        avg_power=bout.get("avg_power"),
        avg_hr=bout.get("avg_hr"),
        avg_speed=bout.get("avg_speed"),
    )


def _offsets(bout: dict[str, Any], total_s: int) -> tuple[int, int] | None:
    start, end = bout.get("start_sec"), bout.get("end_sec")
    if start is None or end is None:
        return None
    start_i, end_i = max(0, int(start)), min(int(end), total_s)
    return (start_i, end_i) if end_i > start_i else None


def _lap_bounds(laps: list[Any]) -> list[tuple[int, int, int]]:
    """``(split_order, start_s, end_s)`` per recorded lap with a duration — from
    the laps' stream offsets when every lap carries one, else cumulative timer
    durations (the detector's own fallback).

    One entry for EVERY lap with a duration, as ``adherence._lap_bouts`` numbers them, since a
    graded comparison's ``actual.order`` indexes this list. A lap whose next one starts at its
    own offset (two laps the transform clamped to offset 0) keeps a 1 s extent rather than
    being dropped, which moved every later stage onto its neighbour's lap (survey C-14)."""
    timed = [lap for lap in laps if lap.duration_seconds and int(lap.duration_seconds) > 0]
    use_offsets = bool(timed) and all(lap.stream_offset_s is not None for lap in timed)
    out: list[tuple[int, int, int]] = []
    cursor = 0
    for i, lap in enumerate(timed):
        if use_offsets:
            start = int(lap.stream_offset_s)
            end = int(timed[i + 1].stream_offset_s) if i + 1 < len(timed) else start + int(lap.duration_seconds)
        else:
            start = cursor
            end = cursor + int(lap.duration_seconds)
            cursor = end
        out.append((int(lap.split_order), start, max(end, start + 1)))
    return out


def _lap_for(start_s: int, end_s: int, lap_bounds: list[tuple[int, int, int]]) -> int | None:
    for order, lap_start, lap_end in lap_bounds:
        if abs(lap_start - start_s) <= LAP_MATCH_TOLERANCE_S and abs(lap_end - end_s) <= LAP_MATCH_TOLERANCE_S:
            return order
    return None


def _segment(
    segment_id: str, kind: str, index: int | None, start_s: int, end_s: int, source: str,
    *, lap_bounds: list[tuple[int, int, int]], lap: int | None = None, **extra: Any,
) -> Segment:
    """A segment; ``lap`` is the coinciding recorded lap — given for a lap-sourced
    segment, looked up for every other source."""
    if source not in ("lap", "length"):
        lap = _lap_for(start_s, end_s, lap_bounds)
    return Segment(
        id=segment_id, kind=kind, index=index, start_s=start_s, end_s=end_s, duration_s=end_s - start_s,
        source=source, lap=lap, **extra,
    )


def _bounds_segments(
    segments: list[Segment], total_s: int, subject: SessionSubject, lap_bounds: list[tuple[int, int, int]]
) -> list[Segment]:
    """``warmup`` before the first and ``cooldown`` after the last executed segment, the cool-down
    unless the alignment already placed it (a graded ladder's cool-down lap, :func:`_graded_cooldown`)."""
    if not segments:
        return []
    placed = {s.id for s in segments}
    ordered = sorted(segments, key=lambda s: (s.start_s, s.end_s))
    out: list[Segment] = []
    first_start = ordered[0].start_s
    last_end = max(s.end_s for s in ordered)
    if first_start > 0:
        warm = _first_with_intent(subject, "warmup")
        out.append(_segment(
            "warmup", "warmup", None, 0, first_start, "bout_bounds", lap_bounds=lap_bounds,
            target=_target(subject, warm, rep_index=None)
            if warm is not None else None,
        ))
    if last_end < total_s and "cooldown" not in placed:
        cool = _first_with_intent(subject, "cooldown", last=True)
        out.append(_segment(
            "cooldown", "cooldown", None, last_end, total_s, "bout_bounds", lap_bounds=lap_bounds,
            target=_target(subject, cool, rep_index=None)
            if cool is not None else None,
        ))
    return out


def _steady(subject: SessionSubject, total_s: int, lap_bounds: list[tuple[int, int, int]]) -> Segment:
    """The whole session as one effort; carries the plan's single work step when the plan is continuous."""
    work = subject.planned_work
    target = (
        _target(subject, work[0], rep_index=1)
        if len(work) == 1 else None
    )
    source = "stream_bounds" if subject.stream is not None and subject.coverage.samples else "activity_bounds"
    return _segment("steady", "steady", None, 0, total_s, source, lap_bounds=lap_bounds, target=target)


# ── the three alignments ────────────────────────────────────────────────────


def _comparator_bouts(
    subject: SessionSubject, lap_bounds: list[tuple[int, int, int]]
) -> tuple[list[Segment], list[MissingStep]]:
    adherence = subject.adherence or {}
    rows = _step_rows(subject.interval_analysis) or _bout_rows(subject.interval_analysis)
    work_index = {b.order: i + 1 for i, b in enumerate(subject.planned_work)}
    by_order = {b.order: b for b in subject.all_planned}
    segments: list[Segment] = []
    missing: list[MissingStep] = []
    unmatched = 0
    total_s = subject.total_s
    for comparison in adherence.get("bout_comparisons") or []:
        planned = comparison.get("planned")
        actual = comparison.get("actual")
        outcome = str(getattr(comparison.get("outcome"), "value", comparison.get("outcome")))
        planned_bout = by_order.get((planned or {}).get("order")) if planned else None
        rep_index = work_index.get(planned_bout.order) if planned_bout is not None else None
        if planned_bout is not None and actual is None:
            missing.append(MissingStep(
                outcome=outcome,
                target=_target(subject, planned_bout, rep_index=rep_index),
            ))
            continue
        if actual is None:
            continue
        row = rows[int(actual["order"]) - 1] if 0 < int(actual["order"]) <= len(rows) else None
        if row is None:
            continue
        bounds = _offsets(row["bout"], total_s)
        if bounds is None:
            continue
        if planned_bout is not None and rep_index is not None:
            segments.append(_segment(
                f"rep:{rep_index}", "rep", rep_index, *bounds, "bout", lap_bounds=lap_bounds,
                bout=_summary(row["bout"]), outcome=outcome,
                target=_target(subject, planned_bout, rep_index=rep_index),
            ))
            rest_id, rest_kind, rest_index = f"rest:{rep_index}", "rest", rep_index
            rest_step = _recovery_after(subject.all_planned, planned_bout)
            rest_style = planned_bout.recovery_style
        else:
            unmatched += 1
            segments.append(_segment(
                f"unmatched:{unmatched}", "unmatched", unmatched, *bounds, "bout", lap_bounds=lap_bounds,
                bout=_summary(row["bout"]), outcome="extra",
            ))
            rest_id, rest_kind, rest_index = f"recovery:{unmatched}", "recovery", unmatched
            rest_step, rest_style = None, None
        rest = _rest_after(row, total_s)
        if rest is not None:
            rest_bounds, rest_source, rest_summary = rest
            segments.append(_segment(
                rest_id, rest_kind, rest_index, *rest_bounds, rest_source, lap_bounds=lap_bounds,
                bout=rest_summary,
                target=_target(subject, rest_step, rep_index=None, recovery_style=rest_style)
                if rest_step is not None else None,
            ))
    return segments, missing


def _comparator_laps(
    subject: SessionSubject, lap_bounds: list[tuple[int, int, int]]
) -> tuple[list[Segment], list[MissingStep]]:
    """The graded-ladder path: the comparator aligned the plan's stages to the RECORDED LAPS, and
    the lap it paired with the plan's cool-down is the ``cooldown`` (:func:`_graded_cooldown`)."""
    adherence = subject.adherence or {}
    work_index = {b.order: i + 1 for i, b in enumerate(subject.planned_work)}
    by_order = {b.order: b for b in subject.all_planned}
    segments: list[Segment] = []
    missing: list[MissingStep] = []
    unmatched = 0
    named: set[int] = set()
    for comparison in adherence.get("bout_comparisons") or []:
        planned = comparison.get("planned")
        actual = comparison.get("actual")
        outcome = str(getattr(comparison.get("outcome"), "value", comparison.get("outcome")))
        planned_bout = by_order.get((planned or {}).get("order")) if planned else None
        rep_index = work_index.get(planned_bout.order) if planned_bout is not None else None
        if planned_bout is not None and actual is None:
            missing.append(MissingStep(
                outcome=outcome,
                target=_target(subject, planned_bout, rep_index=rep_index),
            ))
            continue
        if actual is None:
            continue
        order = int(actual["order"])
        if not 0 < order <= len(lap_bounds):
            continue
        named.add(order)
        lap_order, start_s, end_s = lap_bounds[order - 1]
        summary = BoutSummary(
            duration_s=int(actual.get("duration_sec") or 0), distance_m=actual.get("distance_m"),
            avg_power=actual.get("avg_power"), avg_hr=actual.get("avg_hr"), avg_speed=actual.get("avg_speed"),
        )
        if planned_bout is not None and rep_index is not None:
            segments.append(_segment(
                f"rep:{rep_index}", "rep", rep_index, start_s, end_s, "lap", lap_bounds=lap_bounds, lap=lap_order,
                bout=summary, outcome=outcome,
                target=_target(subject, planned_bout, rep_index=rep_index),
            ))
        else:
            unmatched += 1
            segments.append(_segment(
                f"unmatched:{unmatched}", "unmatched", unmatched, start_s, end_s, "lap", lap_bounds=lap_bounds,
                lap=lap_order, bout=summary, outcome="extra",
            ))
    return segments + _graded_cooldown(subject, lap_bounds, segments, named), missing


def _graded_cooldown(
    subject: SessionSubject, lap_bounds: list[tuple[int, int, int]], segments: list[Segment], named: set[int]
) -> list[Segment]:
    """The lap the graded comparator paired with the plan's cool-down, as ``cooldown``.

    That comparator aligns the whole plan to the laps but keeps only the stages and the laps it
    paired with nothing (``adherence.classify``), so the cool-down's lap is in no comparison: it is
    the last lap after the last stage that no comparison names (``named``, places in
    ``lap_bounds``). Bounded after the last segment instead, the cool-down fell on the short lap a
    stop press leaves behind it, or on nothing, and the cool-down's own lap had no segment. None
    when the plan has no cool-down step, or no stage was done."""
    cool = _first_with_intent(subject, "cooldown", last=True)
    reps = [s for s in segments if s.kind == "rep"]
    if cool is None or not reps:
        return []
    last_stage_end = max(s.end_s for s in reps)
    after = [bounds for place, bounds in enumerate(lap_bounds, start=1)
             if place not in named and bounds[1] >= last_stage_end]
    if not after:
        return []
    lap_order, start_s, end_s = after[-1]
    return [_segment(
        "cooldown", "cooldown", None, start_s, end_s, "lap", lap_bounds=lap_bounds, lap=lap_order,
        target=_target(subject, cool, rep_index=None),
    )]


def _bouts_only(subject: SessionSubject, lap_bounds: list[tuple[int, int, int]]) -> list[Segment]:
    segments: list[Segment] = []
    total_s = subject.total_s
    for n, row in enumerate(_bout_rows(subject.interval_analysis), start=1):
        bounds = _offsets(row["bout"], total_s)
        if bounds is None:
            continue
        segments.append(
            _segment(f"work:{n}", "work", n, *bounds, "bout", lap_bounds=lap_bounds, bout=_summary(row["bout"]))
        )
        rest = _rest_after(row, total_s)
        if rest is not None:
            rest_bounds, rest_source, rest_summary = rest
            segments.append(_segment(
                f"recovery:{n}", "recovery", n, *rest_bounds, rest_source, lap_bounds=lap_bounds, bout=rest_summary,
            ))
    return segments


def _length_groups(subject: SessionSubject) -> list[Segment]:
    """Runs of ``length`` rows between ``length_idle`` rows → ``rep:N``; the idle
    runs between them → ``rest:N`` (#319's seam). Offsets from the rows' own
    stream offsets when every row carries one, else cumulative durations."""
    rows = subject.lengths
    if not rows:
        return []
    use_offsets = all(r.stream_offset_s is not None for r in rows)
    bounds: list[tuple[str, int, int]] = []
    cursor = 0
    for i, row in enumerate(rows):
        if use_offsets:
            start = int(row.stream_offset_s)
            end = int(rows[i + 1].stream_offset_s) if i + 1 < len(rows) else start + int(row.duration_seconds)
        else:
            start = cursor
            end = cursor + int(row.duration_seconds)
            cursor = end
        bounds.append((str(row.split_type), start, max(start, end)))
    # Group consecutive rows of one type.
    groups: list[tuple[str, int, int, int]] = []  # (type, start, end, count)
    for kind, start, end in bounds:
        if groups and groups[-1][0] == kind:
            _k, g_start, _e, count = groups[-1]
            groups[-1] = (kind, g_start, end, count + 1)
        else:
            groups.append((kind, start, end, 1))
    work = subject.planned_work
    positional = len([g for g in groups if g[0] == LENGTH_SPLIT_TYPE]) == len(work) and bool(work)
    segments: list[Segment] = []
    rep = 0
    for kind, start, end, count in groups:
        if end <= start:
            continue
        if kind == LENGTH_SPLIT_TYPE:
            rep += 1
            target = None
            if positional:
                target = _target(subject, work[rep - 1], rep_index=rep)
            segments.append(Segment(
                id=f"rep:{rep}", kind="rep", index=rep, start_s=start, end_s=end, duration_s=end - start,
                source="length", lengths=count, target=target,
            ))
        elif kind == LENGTH_IDLE_SPLIT_TYPE and rep > 0:
            target = None
            if positional:
                rest_step = _recovery_after(subject.all_planned, work[rep - 1])
                if rest_step is not None:
                    target = _target(subject, rest_step, rep_index=None, recovery_style=work[rep - 1].recovery_style)
            segments.append(Segment(
                id=f"rest:{rep}", kind="rest", index=rep, start_s=start, end_s=end, duration_s=end - start,
                source="length", lengths=count, target=target,
            ))
    return segments


def _work_laps(subject: SessionSubject, lap_bounds: list[tuple[int, int, int]]) -> list[Segment]:
    """A lapped swim with no length rows: the laps the classifier typed ``work``."""
    typed = {int(lap.split_order): str(lap.split_type or "") for lap in subject.laps}
    segments: list[Segment] = []
    n = 0
    for order, start, end in lap_bounds:
        if typed.get(order) != "work":
            continue
        n += 1
        segments.append(Segment(
            id=f"work:{n}", kind="work", index=n, start_s=start, end_s=end, duration_s=end - start,
            source="lap", lap=order,
        ))
    return segments


# ── the read ────────────────────────────────────────────────────────────────


def build_structure(subject: SessionSubject) -> SessionStructure:
    """The segment map for one subject (see the module docstring)."""
    total_s = subject.total_s
    lap_bounds = _lap_bounds(subject.laps)
    adherence = subject.adherence or {}
    applicable = bool(adherence.get("applicable"))
    reason = adherence.get("reason")
    if subject.adherence_failed:
        reason = f"comparator_failed: {subject.adherence_failed}"
    notes = [str(n) for n in adherence.get("summary_notes") or []]
    verdict = adherence.get("verdict")
    verdict = getattr(verdict, "value", verdict)
    has_bouts = bool(_bout_rows(subject.interval_analysis))

    segments: list[Segment] = []
    missing: list[MissingStep] = []
    if applicable:
        graded = prescribes_graded_stages(subject.planned_work, declared_test=declares_test(subject.general_info))
        if graded:
            basis = "comparator_laps"
            segments, missing = _comparator_laps(subject, lap_bounds)
        else:
            basis = "comparator"
            segments, missing = _comparator_bouts(subject, lap_bounds)
        segments += _bounds_segments(segments, total_s, subject, lap_bounds)
    elif has_bouts:
        basis = "bouts_only"
        if subject.planned is None and reason is None:
            reason = "no_planned_session"
        segments = _bouts_only(subject, lap_bounds)
        segments += _bounds_segments(segments, total_s, subject, lap_bounds)
        segments.append(_steady(subject, total_s, lap_bounds))
    elif subject.lengths:
        basis = "lengths"
        segments = _length_groups(subject)
        # The comparator never aligns a swim (no interval_analysis), so its reason
        # says nothing here; the grouping owns the statement of how targets attached.
        if subject.planned is None:
            reason = "no_planned_session"
        elif not subject.planned_work:
            reason = "no_prescribed_work_steps"
        elif segments and segments[0].target is not None:
            reason = "swim_positional_by_count"
        else:
            reason = "swim_positional_count_mismatch"
        segments += _bounds_segments(segments, total_s, subject, lap_bounds)
        segments.append(_steady(subject, total_s, lap_bounds))
    elif subject.activity.sport_type.value == "swim" and any((lap.split_type or "") == "work" for lap in subject.laps):
        basis = "laps"
        if subject.planned is None and reason is None:
            reason = "no_planned_session"
        segments = _work_laps(subject, lap_bounds)
        segments += _bounds_segments(segments, total_s, subject, lap_bounds)
        segments.append(_steady(subject, total_s, lap_bounds))
    else:
        basis = "none"
        if subject.planned is None and reason is None:
            reason = "no_planned_session"
        elif reason is None:
            reason = "no_detected_structure"
        segments = [_steady(subject, total_s, lap_bounds)]

    segments.sort(key=lambda s: (s.start_s, -s.end_s, s.id))  # at equal starts the envelope leads
    planned_ref = None
    if subject.entry is not None:
        info = subject.general_info
        planned_ref = PlannedRef(
            session_id=subject.entry.id,
            iso_week=subject.iso_week,
            date=subject.entry.date.isoformat(),
            title=subject.entry.title,
            purpose=subject.entry.purpose,
            sport=subject.entry.sport,
            workout_type=info.get("workout_type"),
            match_inferred=subject.entry.match_inferred,
            session_revision=subject.session_revision,
        )
    return SessionStructure(
        activity_key=subject.activity_key,
        flagged=subject.flagged_note,
        date=subject.day.isoformat(),
        sport=subject.activity.sport_type.value,
        total_s=total_s,
        planned=planned_ref,
        alignment=Alignment(
            basis=basis,
            applicable=applicable,
            reason=reason,
            verdict=verdict,
            adherence_score=adherence.get("adherence_score"),
            target_metric=adherence.get("target_metric"),
            notes=notes,
            anchors_as_of=subject.day.isoformat(),
        ),
        segments=segments,
        missing=missing,
        coverage=subject.coverage,
    )
