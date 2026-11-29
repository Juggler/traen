"""One activity, resolved once, for every toolkit read (#320).

The four reads share their inputs: the result row and its durable key, the
stream (through :func:`traen.analytics.streams.read_stream` — the one
chokepoint, so the coverage block rides with the arrays), the recorded splits,
the planned session the activity resolved to, and the comparator's alignment of
prescribed steps to detected bouts. :func:`load_subject` builds them together
and memoizes the result under the request memo (``traen.memo``), so
``session_structure`` followed by ``session_stats`` in one call pays once.

Two decisions live here rather than in the readers:

- **Which planned session.** The read-side claim resolution of ``week_review``
  (``analytics.week._build_planned_summary``: by fit, not arrival, plus the
  same-day inference) decides, exactly as ``plan_compare`` and the dashboard
  see it — never the raw ``planned_session_id`` column alone. The week asked
  is the one the stored link names, then the activity's own week. Matching is
  week-local (``traen.transformers.matching``), so a DATE_SHIFTED match names a
  session of the activity's own week, never of the neighbouring one.
- **Which anchors.** One set, the one the sync stored the adherence on: the
  session day's stale-inclusive set at its scoring horizon
  (``build_threshold_dict(as_of=scoring_horizon(day), include_stale=True)``),
  not the clock: what a "100 % of FTP" rep meant on the day it was ridden is a
  fact about that day, and a read pinned to it is deterministic for the stored
  rows. The comparator scores the reps on it, as the sync and every session
  report do, so a stale FTP scores alike here and in ``week_review``; each
  target band resolves on it too, so a rep's target and its outcome name one
  anchor (E-S192), and ``anchors`` publishes it. An anchor of it that is not
  fresh (``stale_admitted``, ``provisional_estimate``: ``zones_view.TransformStatus``)
  is named so beside every target and anchor list that publishes it, absent
  meaning fresh. A zone target still needs the targeting zone set, so it reads
  ``no_anchor`` on a stale anchor. ``plan_compare`` reads the targeting set at
  the day it READ on instead (its status ladder needs a today), so the two
  differ when an anchor moved in between, when only a stale or provisional
  anchor exists, and on a test day (the test is in ``plan_compare``'s set and
  not in this one); the toolkit's ``alignment.anchors_as_of`` says which day
  it used.

Nothing here writes, and nothing reads a clock.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_view import resolve_activity
from traen.analytics.adherence import adherence_to_dict, classify, comparator_plan, declares_test, stage_evidence
from traen.analytics.flagged_recording import FLAGGED_SUBJECT_NOTE
from traen.analytics.streams import StreamRead, read_stream
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.week import PlannedSessionEntry, WeekSummary, get_week_execution_summary
from traen.analytics.zones_view import (
    RESOLVER_TO_ANCHOR,
    get_current_training_zones,
    scoring_horizon,
    to_resolver_dict,
    transform_anchors,
)
from traen.db.errors import safe_text
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, RawActivity
from traen.db.scoped import get_plan_session
from traen.enums import HrSource, SportType
from traen.memo import memoized, tenant_key
from traen.plan.dates import iso_week_of
from traen.plan.loader import load_week_file
from traen.plan.match_source import plan_sessions_for_links
from traen.plan.schema import PlannedSession
from traen.plan.session_read import CoachReadError
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.streams import STREAM_CHANNELS, ChannelState, StreamCoverage
from traen.timezone import athlete_day
from traen.transformers.base import lap_splits, length_splits
from traen.transformers.plan_flattener import flatten_plan

logger = logging.getLogger(__name__)

__all__ = ["SessionSubject", "load_subject", "no_stream_coverage", "prescription_parts", "resolve_planned"]


def no_stream_coverage(hr_source: HrSource | None) -> StreamCoverage:
    """The coverage block for an activity with NO stored stream.

    Every channel is ``not_carried`` and there are zero samples; the statement
    says why, so a reader meets the same block shape on every result and never
    has to tell "no stream" apart from "a stream with nothing in it" by absence.
    """
    return StreamCoverage(
        step_s=0,
        samples=0,
        channels={name: ChannelState.NOT_CARRIED for name in STREAM_CHANNELS},
        channels_present=[],
        not_carried=list(STREAM_CHANNELS),
        carried_empty=[],
        interpolated_fraction=None,
        hr_source=hr_source if hr_source is not None else "not_recorded",
        statement="No stream is stored for this activity; every channel is not carried.",
    )


class SessionSubject(BaseModel):
    """Everything the toolkit reads share about one activity — see the module docstring."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    activity: ActivityResult
    raw: RawActivity
    activity_key: str
    day: dt.date
    iso_week: str
    stream: StreamRead | None
    coverage: StreamCoverage
    laps: list[ActivitySplit]
    lengths: list[ActivitySplit]
    #: The week summary the planned session was resolved in — or the activity's
    #: OWN week's when nothing matched, so the day's other sessions are still known.
    summary: WeekSummary | None
    entry: PlannedSessionEntry | None
    planned: PlannedSession | None
    #: The matched planned session's own revision — what its prescription was read
    #: at (the MCP pivot: sessions carry the revision, weeks left the surface). None
    #: when nothing matched, or for a legacy session with no durable id.
    session_revision: int | None
    #: The prescription's ``general_info`` block (workout_type, test_protocol_id, …).
    general_info: dict[str, Any]
    #: ``flatten_plan`` over the planned prescription — every step, in order.
    all_planned: list[PlannedBout]
    #: The comparator's result as a dict (``adherence_to_dict``), or None when
    #: there is no planned structure to compare against.
    adherence: dict[str, Any] | None
    adherence_failed: str | None
    #: The threshold profile (``build_threshold_dict``, stale-inclusive) and zone sets at ``day``'s
    #: scoring horizon: the set the comparator scores on and every target resolves on.
    profile: dict[str, float]
    #: How that set admitted each of its anchors that is not fresh, by resolver field
    #: (``stale_admitted`` / ``provisional_estimate``): what every read that publishes an anchor
    #: of it says beside it (E-S192).
    anchor_status: dict[str, str] = Field(default_factory=dict)
    zone_sets: dict[tuple[str, str], list[dict]]

    @property
    def total_s(self) -> int:
        """Seconds the offsets run over: the stream's extent, else the duration."""
        if self.stream is not None and self.coverage.samples:
            return self.coverage.samples * self.coverage.step_s
        return int(self.activity.duration_minutes) * 60

    @property
    def interval_analysis(self) -> dict[str, Any] | None:
        return self.activity.interval_analysis

    @property
    def flagged_note(self) -> str | None:
        """How to read this recording when it is flagged as a glitch (``FLAGGED_SUBJECT_NOTE``), else None:
        the ``flagged`` field of ``session_context``, ``session_structure`` and ``session_stats``, which show
        its own values rather than leave them out (WP42, F32)."""
        return FLAGGED_SUBJECT_NOTE if athlete_flagged(self.activity.anomalies) else None

    @property
    def comparator_plan(self) -> list[PlannedBout]:
        """``all_planned`` as the comparator aligned it (``adherence.comparator_plan``): an easy
        work step leading or trailing the repeats reads as the warm-up or cool-down (E-S132)."""
        return comparator_plan(
            self.all_planned, declared_test=declares_test(self.general_info), zone_sets=self.zone_sets
        )

    @property
    def planned_work(self) -> list[PlannedBout]:
        """The plan's reps, as the comparator counted them: ``rep:N`` is the N-th."""
        return [b for b in self.comparator_plan if b.intent == "work"]


def _resolve_or_refuse(session: Session, activity_key: str) -> ActivityResult:
    activity = resolve_activity(session, activity_key)
    if activity is None:
        raise CoachReadError(
            f"activity {activity_key!r} not found (or ambiguous) — pass the `activity_key` from "
            "recent_activities / activity_detail"
        )
    return activity


def _link_week(session: Session, activity: ActivityResult) -> str | None:
    """The ISO week of the session the stored link names; None for no link or a
    link that names no stored session."""
    if not activity.planned_session_id:
        return None
    rows = plan_sessions_for_links(session, [activity.planned_session_id])
    row = rows.get(activity.planned_session_id)
    return row.iso_week if row is not None else None


def _session_revision(session: Session, planned: PlannedSession | None) -> int | None:
    """The stored revision of a planned session (None for a legacy row without an id)."""
    if planned is None or not planned.id:
        return None
    row = get_plan_session(session, planned.id)
    return row.revision if row is not None else None


def resolve_planned(
    session: Session, activity: ActivityResult, day: dt.date
) -> tuple[WeekSummary | None, PlannedSessionEntry | None, PlannedSession | None, int | None, str]:
    """The planned session this activity resolved to, through the week summary's
    claim resolution, with its own revision and the week it was found in.

    With no match, the activity's OWN week's summary comes back (entry, session
    and revision None): a reader can then tell "unplanned beside planned
    sessions" — the day's other sessions are known — from "nothing planned that
    week". Public because ``session_history`` (#321) signs every candidate
    activity through this same resolution, so a subject and its comparables
    never disagree about which plan a session was.
    """
    own_week = iso_week_of(day)
    weeks = [w for w in (_link_week(session, activity), own_week) if w is not None]
    seen: set[str] = set()
    summaries: dict[str, WeekSummary] = {}
    for week in weeks:
        if week in seen:
            continue
        seen.add(week)
        summary = get_week_execution_summary(session, iso_week=week)
        summaries[week] = summary
        planned = summary.planned
        if planned is None:
            continue
        entry = next((e for e in planned.sessions if e.matched_activity_id == str(activity.id)), None)
        if entry is None:
            continue
        week_file = load_week_file(week)
        planned_session = next((s for s in week_file.sessions if s.id == entry.id), None) if week_file else None
        return summary, entry, planned_session, _session_revision(session, planned_session), week
    own_summary = summaries.get(own_week) or get_week_execution_summary(session, iso_week=own_week)
    return own_summary, None, None, None, own_week


def _load_stream(session: Session, activity: ActivityResult) -> StreamRead | None:
    row = session.execute(
        select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
    ).scalars().one_or_none()
    if row is None:
        return None
    return read_stream(row, hr_source=activity.hr_source)


def _load_splits(session: Session, activity: ActivityResult) -> list[ActivitySplit]:
    return list(
        session.execute(
            select(ActivitySplit)
            .where(ActivitySplit.activity_result_id == activity.id)
            .order_by(ActivitySplit.split_order)
        ).scalars().all()
    )


def prescription_parts(planned: PlannedSession) -> tuple[list[dict[str, Any]], dict[str, Any], SportType | None]:
    """``(session_structure, general_info, sport)`` of a planned session's prescription — the
    inputs ``flatten_plan`` and the comparator take, read once here for the subject and for
    every history candidate."""
    dump = planned.prescription.model_dump()
    structure = dump.get("session_structure") or []
    general_info = dump.get("general_info") or {}
    try:
        sport = SportType(planned.sport)
    except ValueError:
        sport = None
    return structure, general_info, sport


def _build(session: Session, activity_key: str) -> SessionSubject:
    activity = _resolve_or_refuse(session, activity_key)
    raw = session.get(RawActivity, activity.raw_activity_id)
    if raw is None:  # the FK is non-nullable; only a delete under the read gets here
        raise CoachReadError(f"activity {activity_key!r} has no raw row")
    day = athlete_day(activity.started_at)
    stream = _load_stream(session, activity)
    coverage = stream.coverage if stream is not None else no_stream_coverage(activity.hr_source)
    splits = _load_splits(session, activity)
    summary, entry, planned, session_revision, iso_week = resolve_planned(session, activity, day)

    scored_at = scoring_horizon(day)
    # `build_threshold_dict(include_stale=True)`'s set, with how each anchor was admitted.
    scored = transform_anchors(session, as_of=scored_at)
    profile_raw = {field: scored[field].value if field in scored else None for field in RESOLVER_TO_ANCHOR}
    profile = {field: anchor.value for field, anchor in scored.items()}
    anchor_status = {field: anchor.status for field, anchor in scored.items() if anchor.status != "fresh"}
    zone_sets = to_resolver_dict(get_current_training_zones(session, as_of=scored_at))

    all_planned: list[PlannedBout] = []
    adherence: dict[str, Any] | None = None
    failed: str | None = None
    general_info: dict[str, Any] = {}
    if planned is not None:
        structure, general_info, sport = prescription_parts(planned)
        if structure and sport is not None:
            try:
                all_planned = flatten_plan(sport, structure)
                result = classify(
                    sport=sport,
                    session_structure=structure,
                    interval_analysis=activity.interval_analysis,
                    # The set the sync stored the adherence on and every session report
                    # scores it on (`execution._session_execution_reports`).
                    athlete_metrics=profile_raw,
                    general_info=general_info,
                    laps=stage_evidence(lap_splits(splits)),
                    zone_sets=zone_sets,
                )
                adherence = adherence_to_dict(result)
            except Exception as exc:  # the structure read must still describe the session
                logger.warning("comparator failed for activity %s", activity.id, exc_info=True)
                failed = f"{type(exc).__name__}: {safe_text(exc)}"
                adherence = None

    return SessionSubject(
        activity=activity,
        raw=raw,
        activity_key=raw.provider_activity_id,
        day=day,
        iso_week=iso_week,
        stream=stream,
        coverage=coverage,
        laps=lap_splits(splits),
        lengths=length_splits(splits),
        summary=summary,
        entry=entry,
        planned=planned,
        session_revision=session_revision,
        general_info=general_info,
        all_planned=all_planned,
        adherence=adherence,
        adherence_failed=failed,
        profile=profile,
        anchor_status=anchor_status,
        zone_sets=zone_sets,
    )


def load_subject(session: Session, activity_key: str) -> SessionSubject:
    """The subject for one handle (durable key or result-id prefix), memoized per request.

    Refuses an unknown or ambiguous handle with ``CoachReadError``.
    """
    return memoized(("session_subject", tenant_key(), activity_key.strip()), lambda: _build(session, activity_key))
