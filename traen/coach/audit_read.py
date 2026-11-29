"""``plan_audit``'s DB-backed entry: it lays a ``put_sessions`` payload over the stored sessions
(:func:`traen.coach.draft.overlay`, writing nothing), reads the executed history, the anchors and
the commitments, and hands them to the audit's pure assembler (``traen.analytics.audit.dated``).

It sits here, above the analytics, because the overlay parses each drafted item with the write
path's own parser (``traen.plan.overlay`` holds the overlaid plan's types, below the analytics).
It is the audit's code all the same: ``audit-no-acwr`` reads it with ``traen/analytics/audit/``,
so it imports no load model; the forecast's entry, which seeds from one, is
:mod:`traen.coach.forecast_read`.

A session write's answer reads its weeks twice, as the write left them and as they stood before
it (:func:`build_write_audits`), both assembled from one read of everything but the sessions the
write changed, so the two differ by the write alone (WORKLOG D201).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.audit.anchors import stale_bands, target_anchor_statuses
from traen.analytics.audit.dated import (
    AUDIT_CSS_USE,
    AUDIT_USE,
    HISTORY_WEEKS,
    WINDOW_DAYS,
    assemble_dated_audit,
    audit_weeks,
)
from traen.analytics.audit.models import DatedAudit
from traen.analytics.commitment_view import occurrences_for
from traen.analytics.executed_sessions import executed_session_ids
from traen.analytics.prediction.snapshot import DayInputs
from traen.analytics.threshold_state.status import AnchorStatus
from traen.analytics.threshold_state.view import TARGET_ANCHORS
from traen.analytics.threshold_state.vocabulary import anchor_for
from traen.analytics.zones_view import day_inputs
from traen.coach.draft import overlay, restored
from traen.db.models import ActivityResult
from traen.plan.dates import iso_week_of, week_monday
from traen.plan.overlay import PlanOverlay
from traen.schemas.plan_sessions import PlanDraft
from traen.timezone import utc_bounds_for_local_days


def build_dated_audit(
    session: Session,
    *,
    start: dt.date | None,
    end: dt.date | None,
    evidence_date: dt.date,
    draft: PlanDraft | None = None,
) -> DatedAudit:
    """DB-backed entry: resolve the weeks (:func:`audit_weeks`), lay ``draft`` over the
    stored sessions, read the executed history, the anchors and the commitments, and
    assemble. ``evidence_date`` is the athlete's today, resolved by the caller inside the
    athlete's scope.

    Raises ``ValueError`` for a range past ``traen.analytics.audit.dated.MAX_AUDIT_WEEKS`` and
    :class:`traen.coach.draft.DraftRefused` (a ``ValueError``) for a draft that cannot be
    laid over the plan."""
    # Each session is costed on the set of its own date, as the write stores it: today's on the
    # set before today's activities when one started today (``zones_view.day_inputs``).
    anchors = day_inputs(session)

    def read_executed(candidates):
        return executed_session_ids(session, candidates)

    touched: list[dt.date] = []
    if start is None and end is None and draft is not None and (draft.items or draft.remove):
        touched = overlay(session, draft, first=evidence_date, last=evidence_date, anchors=anchors,
                          read_executed=read_executed).touched_dates()
    weeks = audit_weeks(start, end, today=evidence_date, touched=touched)
    span_start, last_sunday = _plan_span(weeks, evidence_date)
    plan = overlay(session, draft, first=span_start, last=last_sunday, anchors=anchors, read_executed=read_executed)
    (report,) = _assembled(session, [plan], weeks=weeks, evidence_date=evidence_date, anchors=anchors, draft=draft)
    return report


class WriteAudits(NamedTuple):
    """A committed session write's weeks, after it and before it (:func:`build_write_audits`)."""

    after: DatedAudit
    before: DatedAudit
    #: The ``(iso_week, sport)`` of each session the write changed, where it is now and where it
    #: was, within the audited weeks: a move counts in both weeks, a change of sport in both sports.
    touched: frozenset[tuple[str, str]]


def build_write_audits(
    session: Session,
    *,
    start: dt.date,
    end: dt.date,
    evidence_date: dt.date,
    before: Mapping[str, dict | None],
) -> WriteAudits:
    """The ISO weeks holding ``start`` … ``end`` as a committed session write left them, and as they
    stood before it. ``before`` is the write's ``SessionsResult.before``: each session it changed as
    its transaction read it under the week locks (None for one it created). The plan before is the
    stored plan with those put back (:func:`traen.coach.draft.restored`).

    One read serves both: the stored sessions, the executed history, the anchors, the anchors'
    statuses, the commitments and the sessions already done, on one ``evidence_date``. So the two
    differ by the write's sessions alone: an activity that synced while the write ran, or another
    writer's change since, is on both sides and is never counted as the write's."""
    anchors = day_inputs(session)
    weeks = audit_weeks(start, end, today=evidence_date)
    span_start, last_sunday = _plan_span(weeks, evidence_date)
    after = overlay(session, None, first=span_start, last=last_sunday, anchors=anchors,
                    read_executed=lambda candidates: executed_session_ids(session, candidates))
    prior = restored(after, before)
    after_report, before_report = _assembled(
        session, [after, prior], weeks=weeks, evidence_date=evidence_date, anchors=anchors,
    )
    audited = set(weeks)
    touched = frozenset(
        (o.iso_week, o.session.sport) for o in (*after.sessions, *prior.sessions)
        if o.session.id in before and o.iso_week in audited
    )
    return WriteAudits(after=after_report, before=before_report, touched=touched)


def _plan_span(weeks: Sequence[str], evidence_date: dt.date) -> tuple[dt.date, dt.date]:
    """The days the audit reads the plan over: from the week before the first audited one, and every
    day a projected baseline reads, to the last audited Sunday."""
    first_monday = week_monday(weeks[0])
    last_sunday = week_monday(weeks[-1]) + dt.timedelta(days=6)
    span_start = min(
        first_monday - dt.timedelta(days=7), max(evidence_date, first_monday - dt.timedelta(days=WINDOW_DAYS))
    )
    return span_start, last_sunday


def _assembled(
    session: Session,
    plans: Sequence[PlanOverlay],
    *,
    weeks: Sequence[str],
    evidence_date: dt.date,
    anchors: DayInputs,
    draft: PlanDraft | None = None,
) -> list[DatedAudit]:
    """Each of ``plans`` assembled over ``weeks``, from one read of the executed history, the
    commitments, the anchors' statuses and the sessions already done. The first plan is the store's:
    where two plans hold one session on different days, its day there is the one the done read asks
    about, and a session done holds as done in every plan."""
    profile, zone_sets = anchors.later
    first_monday = week_monday(weeks[0])
    span_start, last_sunday = _plan_span(weeks, evidence_date)
    # The executed history, as the athlete's days: from the 53 weeks before the first
    # audited Monday to the day before the last one. Those days stamped UTC (BH-28) put a
    # run in the audited Monday's first local hours into the history before it, and moved
    # a Sunday-evening run west of UTC out of the history it belongs to.
    # From today's week too: a projected week ranks against the weeks before today's.
    history_from, history_to = utc_bounds_for_local_days(
        min(first_monday, week_monday(iso_week_of(evidence_date))) - dt.timedelta(weeks=HISTORY_WEEKS),
        week_monday(weeks[-1]) - dt.timedelta(days=1),
    )
    activities = list(session.execute(
        select(ActivityResult).where(ActivityResult.started_at >= history_from, ActivityResult.started_at <= history_to)
    ).scalars())
    occurrences = occurrences_for(session, start=span_start, end=last_sunday)
    # One status read on the evidence date: the stale-target flag and the anchors' statements
    # both come from it, so the audit says of each anchor what every other tool says.
    statuses = target_anchor_statuses(session, evidence_date=evidence_date)
    # The sessions from today on that already have their activity: a projected baseline
    # leaves them to the executed side.
    ahead = {
        o.session.id: o.date for plan in reversed(plans) for o in plan.sessions
        if o.date >= evidence_date and o.session.id
    }
    projected = evidence_date < week_monday(weeks[-1])
    done = frozenset(executed_session_ids(session, ahead)) if projected and ahead else frozenset()
    anchor_uses = [
        standing.use((AUDIT_CSS_USE if of == "css" else AUDIT_USE)[standing.status is AnchorStatus.CURRENT])
        for of in TARGET_ANCHORS
        if (standing := statuses.get(anchor_for(of))) is not None
    ]
    return [
        assemble_dated_audit(
            plan=plan, weeks=list(weeks), evidence_date=evidence_date, activities=activities, profile=profile,
            zone_sets=zone_sets, day_inputs=anchors, anchor_staleness=stale_bands(statuses), occurrences=occurrences,
            draft=draft, done=done, anchors=anchor_uses,
        )
        for plan in plans
    ]
