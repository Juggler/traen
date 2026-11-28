"""The published plan audit, read without a store: ``assemble_dated_audit`` over weeks a
test hands in.

``plan_audit`` publishes the dated audit (``traen.analytics.audit.dated``):
the stored sessions with a draft laid over them (``traen.coach.draft.overlay``), audited week
by week from the section builders. Its pure half, ``assemble_dated_audit``, takes that overlay;
:func:`dated_audit` builds it from a week file and, optionally, the week before it, placing
their sessions as the overlay would. So a test of what the published audit computes can hand
in its own anchors, history and staleness map, as the week audit's pure tests did.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from traen.analytics.audit.dated import assemble_dated_audit
from traen.analytics.audit.models import DatedAudit, WeekAudit
from traen.coach.derived import derive_duration_into
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import session_date, week_monday
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import WeekFile


def dated_audit(
    week: WeekFile,
    *,
    evidence_date: dt.date,
    prev_week: WeekFile | None = None,
    drafted: bool = True,
    activities: Sequence = (),
    profile: dict | None = None,
    zone_sets: dict | None = None,
    anchor_staleness: dict[str, str] | None = None,
    occurrences: Sequence[CommitmentOccurrence] = (),
) -> DatedAudit:
    """The dated audit of ``week``, its neighbour ``prev_week`` (on record; none: an empty
    week). ``drafted`` places ``week``'s sessions as a draft's items, numbered in order, each
    with its run, bike or swim minutes derived from its structure against ``profile`` and
    ``zone_sets``, as the overlay derives them (a draft is also what the session checks hold
    to the derived field's refusal); otherwise they are on record, as the store holds them.
    ``occurrences`` are the standing commitments' over both weeks."""
    anchors = (profile or {}, zone_sets or {})
    overlaid: list[OverlaidSession] = []
    for file, from_draft in ((prev_week, False), (week, drafted)):
        if file is None:
            continue
        for ordinal, session in enumerate(file.sessions):
            if from_draft:
                session = session.model_copy(deep=True)
                derive_duration_into(session, None, anchors)
            overlaid.append(OverlaidSession(
                session=session, iso_week=file.iso_week, date=session_date(file.iso_week, session.day),
                ordinal=ordinal, drafted=from_draft, item=ordinal if from_draft else None,
            ))
    monday = week_monday(week.iso_week)
    plan = PlanOverlay(
        first=monday - dt.timedelta(days=7), last=monday + dt.timedelta(days=6),
        sessions=sorted(overlaid, key=lambda o: (o.date, o.ordinal)),
        drafted=[o for o in overlaid if o.drafted], removed={}, moved_from={},
    )
    return assemble_dated_audit(
        plan=plan, weeks=[week.iso_week], evidence_date=evidence_date, activities=list(activities),
        profile=anchors[0], zone_sets=anchors[1], anchor_staleness=anchor_staleness, occurrences=occurrences,
    )


def audited_week(report: DatedAudit) -> WeekAudit:
    """The one week a :func:`dated_audit` audits."""
    (week,) = report.weeks
    return week
