"""The comparable-sessions read — ``session_history`` (#321).

``benchmarks`` answers "typical output per intent"; this answers "this exact
workout, the last N times". The subject's structure signature
(``signature.py``) is computed, every activity of the sport inside the window
is signed the same way — a candidate's planned session resolved through the
same claim resolution the subject's was (``subject.resolve_planned``), so the
two never disagree about which plan a session was — and the matches come
back newest first, bounded by :data:`MAX_HISTORY`, each with the anchors in
force on ITS day (the threshold pipeline as of that day, the same source its
targets resolve against), its conditions from the environment resolver and a
one-line summary built from ``session_stats`` over its rep segments.
``session_context``'s ``comparables`` slot is the first
:data:`CONTEXT_COMPARABLES` of these. (The ids of each match's stored session
assessments went with the MCP pivot: that store is dropped.)

Two selectors: an ``activity_key`` (the window ends at the subject; nothing
after it is comparable to it, and the read is clock-free) or a printed
``signature`` string (the window ends at the ``as_of`` day the tool pinned).
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_between
from traen.analytics.environment.resolve import conditions_from_rows
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.signature import parse_signature, signature_from_bouts, signature_from_plan
from traen.analytics.session_analysis.stats import build_stats
from traen.analytics.session_analysis.subject import SessionSubject, load_subject, prescription_parts, resolve_planned
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.threshold_state.vocabulary import field_name
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.refusal import Refused
from traen.schemas.session_analysis import (
    HistoryAnchors,
    HistoryMatch,
    HistorySummary,
    HistoryWindow,
    PlannedRef,
    SessionHistory,
    SessionStats,
    StructureSignature,
)
from traen.schemas.stat_vocabulary import StatSpec
from traen.schemas.streams import CHANNEL_UNITS
from traen.timezone import athlete_day, naive_utc, utc_bounds_for_local_days
from traen.transformers.plan_flattener import flatten_plan

logger = logging.getLogger(__name__)

__all__ = [
    "CONTEXT_COMPARABLES",
    "HISTORY_MONTHS",
    "MAX_HISTORY",
    "MAX_HISTORY_MONTHS",
    "NOT_CARRIED",
    "build_history",
    "conditions_of",
    "months_before",
    "subject_signature",
]

#: How far back the window runs by default — half a season, the span over
#: which the same workout recurs a handful of times in a periodised plan and
#: the anchors it was set against are still the same order of magnitude.
#: Engineering; ``months`` overrides it up to :data:`MAX_HISTORY_MONTHS`.
HISTORY_MONTHS = 6
MAX_HISTORY_MONTHS = 24

#: The most matches one read returns (newest first); ``truncated`` says when
#: there were more. Each match costs a subject load (its stream, its plan, its
#: anchors), so the bound is a cost bound.
MAX_HISTORY = 10

#: How many of the newest matches ``session_context`` carries in ``comparables``.
CONTEXT_COMPARABLES = 3

#: What this read leaves to other reads — stated in every result. Only published
#: tools are named (the MCP pivot): a pointer to a tool the caller cannot call is
#: worse than none.
NOT_CARRIED: tuple[str, ...] = (
    "a match's per-segment statistics (session_stats on its activity_key) and its segment map (session_structure)",
    "typical output per intent across every session of the sport",
    "sessions after the subject (activity_key form): only the past is comparable to it",
)

#: The channel a sport's output is read on for the one-line summary; a bike
#: without a power stream falls back to speed.
_OUTPUT_CHANNEL: dict[str, tuple[str, ...]] = {"bike": ("power", "speed"), "run": ("speed",), "swim": ("speed",)}

_ROUND = 3


def _r(value: float | None) -> float | None:
    return None if value is None else round(float(value), _ROUND)


def months_before(day: dt.date, months: int) -> dt.date:
    """The same day-of-month ``months`` earlier, clamped to that month's length."""
    month_index = day.year * 12 + (day.month - 1) - months
    year, month = divmod(month_index, 12)
    month += 1
    last = (dt.date(year + (month // 12), (month % 12) + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(day.day, last))


def subject_signature(subject: SessionSubject) -> StructureSignature:
    """The subject's signature — from its plan when one resolved, else from its executed side."""
    sport = subject.activity.sport_type.value
    if subject.planned is not None and subject.all_planned:
        return signature_from_plan(sport, subject.general_info.get("workout_type"), subject.all_planned)
    return signature_from_bouts(
        sport, subject.activity.session_intent, subject.activity.interval_analysis,
        int(subject.activity.duration_minutes) * 60,
    )


def _candidate_signature(
    session: Session, activity: ActivityResult
) -> tuple[StructureSignature, PlannedRef | None, str]:
    """A candidate's signature by the same resolution the subject's used; with its planned ref and week."""
    day = athlete_day(activity.started_at)
    _summary, entry, planned, session_revision, iso_week = resolve_planned(session, activity, day)
    sport = activity.sport_type.value
    if planned is not None:
        structure, general_info, plan_sport = prescription_parts(planned)
        bouts: list = []
        if structure and plan_sport is not None:
            try:
                bouts = flatten_plan(plan_sport, structure)
            except Exception:  # the same guard the subject has: a malformed stored plan signs from its bouts
                logger.warning("flatten_plan failed for candidate %s", activity.id, exc_info=True)
                bouts = []
        if bouts:
            ref = PlannedRef(
                session_id=planned.id, iso_week=iso_week,
                date=entry.date.isoformat() if entry is not None else None,
                title=planned.title, purpose=planned.purpose, sport=planned.sport,
                workout_type=general_info.get("workout_type"),
                match_inferred=bool(entry.match_inferred) if entry is not None else False,
                session_revision=session_revision,
            )
            return signature_from_plan(sport, general_info.get("workout_type"), bouts), ref, iso_week
    signature = signature_from_bouts(
        sport, activity.session_intent, activity.interval_analysis, int(activity.duration_minutes) * 60,
    )
    return signature, None, iso_week


def _rep_segments(structure) -> list[str]:
    for kind in ("rep", "work"):
        ids = [s.id for s in structure.segments if s.kind == kind]
        if ids:
            return ids
    return ["steady"] if structure.segment("steady") is not None else []


def _summary_of(subject: SessionSubject) -> HistorySummary:
    structure = build_structure(subject)
    segments = _rep_segments(structure)
    sport = subject.activity.sport_type.value
    carried = set(subject.coverage.channels_present)
    output = next((c for c in _OUTPUT_CHANNEL.get(sport, ()) if c in carried), None)
    output = output or (_OUTPUT_CHANNEL.get(sport, (None,))[0])
    channels = [c for c in (output, "hr") if c is not None]
    if not segments or not channels:
        return HistorySummary(segments=segments, reps=len(segments), output_channel=output,
                              output_unit=CHANNEL_UNITS.get(output) if output else None,
                              in_band_status="no_segments", line="no addressable segment")
    stats: SessionStats = build_stats(
        subject, structure, segments=segments, channels=channels,
        stats=[StatSpec(stat="mean"), StatSpec(stat="time_in_band")],
    )

    def pooled_mean(channel: str) -> tuple[float | None, int]:
        total, n = 0.0, 0
        for row in stats.rows:
            if row.channel != channel:
                continue
            mean = next((v for v in row.stats if v.stat == "mean"), None)
            if mean is not None and mean.status == "ok" and mean.value is not None:
                total += mean.value * mean.n
                n += mean.n
        return (_r(total / n) if n else None), n

    output_mean, output_n = pooled_mean(output) if output else (None, 0)
    hr_mean, hr_n = pooled_mean("hr")
    in_band_s: float | None = None
    in_band_share: float | None = None
    statuses: list[str] = []
    seconds, observed_s = 0.0, 0.0
    for row in stats.rows:
        if output is None or row.channel != output:
            continue
        band = next((v for v in row.stats if v.stat.startswith("time_in_band")), None)
        if band is None:
            continue
        statuses.append(band.status)
        if band.status == "ok" and band.value is not None:
            seconds += band.value
            observed_s += band.n * row.step_s
    if statuses and all(s == "ok" for s in statuses):
        in_band_status = "ok"
        in_band_s = _r(seconds)
        in_band_share = _r(seconds / observed_s) if observed_s else None
    elif statuses:
        in_band_status = next(s for s in statuses if s != "ok")
    else:
        in_band_status = "not_carried" if output else "no_output_channel"
    parts = [f"{len(segments)} segment(s)"]
    if output is not None:
        parts.append(
            f"{output} {output_mean:g} {CHANNEL_UNITS[output]} mean" if output_mean is not None
            else f"{output} not carried"
        )
    parts.append(f"hr {hr_mean:g} bpm mean" if hr_mean is not None else "hr not carried")
    if in_band_status == "ok" and in_band_share is not None:
        parts.append(f"{round(100 * in_band_share)} % of observed time in the prescribed band")
    else:
        parts.append(f"time in band: {in_band_status}")
    return HistorySummary(
        segments=segments, reps=len(segments), output_channel=output,
        output_unit=CHANNEL_UNITS.get(output) if output else None, output_mean=output_mean, output_n=output_n,
        hr_mean=hr_mean, hr_n=hr_n, in_band_s=in_band_s, in_band_share=in_band_share, in_band_status=in_band_status,
        line=" · ".join(parts),
    )


def conditions_of(activity: ActivityResult, raw: RawActivity) -> dict[str, Any]:
    """The environment resolver's conditions of one activity: the weather, or the named
    reason there is none — a state, never a bare null. Every comparable carries it, and so
    does ``session_context``'s own activity, so the two state conditions one way. Never the
    stored ``ActivityResult.conditions`` column, which gap 13 retired as a read (it holds
    ``{"indoor": true}`` or nothing)."""
    return conditions_from_rows(
        weather=activity.weather, raw_data=raw.raw_data, provider=raw.provider,
    ).model_dump(mode="json", exclude_none=True)


def _match(session: Session, activity: ActivityResult, signature: StructureSignature, planned: PlannedRef | None,
           iso_week: str, subject_day: dt.date | None) -> HistoryMatch:
    raw = session.get(RawActivity, activity.raw_activity_id)
    if raw is None:  # the FK is non-nullable; only a delete under the read gets here
        raise ValueError(f"activity {activity.id} has no raw row")
    key = raw.provider_activity_id
    match_subject = load_subject(session, key)
    intent = activity.session_intent if isinstance(activity.session_intent, dict) else None
    return HistoryMatch(
        activity_key=key,
        id=str(activity.id),
        date=match_subject.day.isoformat(),
        iso_week=iso_week,
        sport=activity.sport_type.value,
        title=activity.title,
        minutes=int(activity.duration_minutes),
        load=activity.load_score,
        days_before=(subject_day - match_subject.day).days if subject_day is not None else None,
        signature=signature.string,
        basis=signature.basis,
        planned=planned,
        intent={k: intent.get(k) for k in ("primary", "structure") if intent.get(k) is not None} if intent else None,
        # Each anchor by its published name (``threshold_pace``, ``hr_max_run``), never the resolver's
        # field (``threshold_speed``, ``max_hr_run``): the toolkit evaluation's one vocabulary.
        anchors=HistoryAnchors(as_of=match_subject.day.isoformat(),
                               values=dict(sorted((field_name(k), _r(v)) for k, v in match_subject.profile.items())),
                               status=dict(sorted((field_name(k), v)
                                                  for k, v in match_subject.anchor_status.items())) or None),
        conditions=conditions_of(activity, raw),
        has_stream=match_subject.stream is not None and match_subject.coverage.samples > 0,
        summary=_summary_of(match_subject),
    )


def build_history(
    session: Session,
    *,
    subject: SessionSubject | None = None,
    signature: str | None = None,
    months: int | None = None,
    as_of: dt.date | None = None,
    limit: int = MAX_HISTORY,
) -> SessionHistory:
    """``session_history`` (see the module docstring): exactly one of ``subject``
    or ``signature``; ``as_of`` is required with a signature."""
    if (subject is None) == (signature is None):
        raise Refused("session_history takes exactly one of activity_key or signature")
    months = HISTORY_MONTHS if months is None else int(months)
    if not 1 <= months <= MAX_HISTORY_MONTHS:
        raise Refused(f"months must be between 1 and {MAX_HISTORY_MONTHS}; got {months}")
    if subject is not None:
        signed = subject_signature(subject)
        to_day = subject.day
        subject_key: str | None = subject.activity_key
        subject_day: dt.date | None = subject.day
    else:
        assert signature is not None
        if as_of is None:
            raise Refused("the signature form needs as_of (the athlete day the window ends on)")
        signed = parse_signature(signature)
        to_day = as_of
        subject_key = None
        subject_day = None
    from_day = months_before(to_day, months)
    from_dt, to_dt = utc_bounds_for_local_days(from_day, to_day)
    try:
        sport = SportType(signed.sport)
    except ValueError as exc:
        raise Refused(f"{signed.sport!r} is not a sport the archive knows") from exc
    rows = activities_between(session, from_dt, to_dt, sports=[sport])
    if subject is not None:
        cutoff = naive_utc(subject.activity.started_at)
        rows = [a for a in rows if a.id != subject.activity.id and naive_utc(a.started_at) < cutoff]
    # A recording flagged as a glitch is no comparable: a bout-signed match rests on its glitched bouts, and
    # its summary on its efforts (WP34, census ruling 4). It is left out before signing, and named.
    flagged = [a for a in rows if athlete_flagged(a.anomalies)]
    rows = [a for a in rows if not athlete_flagged(a.anomalies)]
    rows = sorted(rows, key=lambda a: (naive_utc(a.started_at), str(a.id)), reverse=True)
    matched: list[tuple[ActivityResult, StructureSignature, PlannedRef | None, str]] = []
    for activity in rows:
        candidate, planned, iso_week = _candidate_signature(session, activity)
        if candidate.string == signed.string:
            matched.append((activity, candidate, planned, iso_week))
    limit = max(0, min(int(limit), MAX_HISTORY))
    matches = [_match(session, a, s, p, w, subject_day) for a, s, p, w in matched[:limit]]
    return SessionHistory(
        subject_activity_key=subject_key,
        subject_date=subject_day.isoformat() if subject_day is not None else None,
        as_of=as_of.isoformat() if (subject is None and as_of is not None) else None,
        signature=signed,
        window=HistoryWindow(from_date=from_day.isoformat(), to_date=to_day.isoformat(), months=months),
        candidates=len(rows),
        matched=len(matched),
        matches=matches,
        truncated=len(matched) > limit,
        max_matches=limit,
        not_carried=list(NOT_CARRIED),
        flagged_left_out=[_key_of(session, a) for a in sorted(flagged, key=lambda a: naive_utc(a.started_at))]
        or None,
    )


def _key_of(session: Session, activity: ActivityResult) -> str:
    raw = session.get(RawActivity, activity.raw_activity_id)
    return raw.provider_activity_id if raw is not None else str(activity.id)

