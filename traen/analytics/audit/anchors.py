"""Stale-anchor exposure — which planned targets lean on an expired anchor?

Sessions prescribe intensity as ``{percent/zone/offset, of: ftp |
threshold_pace | css | lthr_run | lthr_bike}``. When the anchor behind an ``of``
reference has the status ``stale`` (``threshold_state.status``: the best evidence
on record is past its staleness band), every percent hung off it inherits that
error — the audit names the anchor so the coach can retest (or
``declare_threshold``) before precision work leans on it. The status is the one
every tool states (the toolkit evaluation's item 9): an anchor the targeting read
stands behind is ``current`` and is never flagged here, whatever older evidence
the stale-inclusive read ranks above it.

Staleness is read ONLY through the selection pipeline (``get_threshold_state``,
through ``status.anchor_statuses``) — never from candidate rows directly; the
repo harness enforces the pipeline as the sole reader. The DB-side accessor
(:func:`target_anchor_statuses`) lives here next to the pure flag builder: the dated
audit reads the statuses once and hands the builder the map (:func:`stale_bands`).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.audit.common import session_bouts
from traen.analytics.audit.constants import ENDURANCE_SPORTS
from traen.analytics.audit.models import AuditFlag
from traen.analytics.threshold_state.models import AnchorId
from traen.analytics.threshold_state.status import AnchorStanding, AnchorStatus, anchor_statuses
from traen.analytics.threshold_state.vocabulary import anchor_for
from traen.analytics.zones_view import normalise_as_of
from traen.plan.dates import session_date
from traen.plan.schema import PlannedSession, WeekFile

# The prescriptions' ``of:`` vocabulary -> the pipeline anchor behind it, run, bike and swim in order: the
# session write's dose names them in this order (``traen.coach.dose.LOAD_ANCHORS``).
OF_TO_ANCHOR: dict[str, AnchorId] = {
    of: anchor_for(of) for of in ("threshold_pace", "lthr_run", "ftp", "lthr_bike", "css")
}
#: The LT1s read beside the five: the session write's dose names a current one beside its upper anchor
#: (``traen.coach.dose.anchors_line``, WORKLOG D250).
LT1_ANCHORS: tuple[AnchorId, ...] = (AnchorId.LT1_PACE, AnchorId.LT1_POWER)


def stale_bands(statuses: dict[AnchorId, AnchorStanding]) -> dict[str, str]:
    """The ``of`` keys whose anchor's status is ``stale``, each with its evidence's band
    ("stale"/"very_stale"). Pure: the map ``build_anchor_flags`` takes, from statuses a
    caller already holds."""
    out: dict[str, str] = {}
    for of_key, anchor_id in OF_TO_ANCHOR.items():
        standing = statuses.get(anchor_id)
        if standing is not None and standing.status is AnchorStatus.STALE and standing.anchor is not None:
            out[of_key] = standing.anchor.staleness_band.value
    return out


def target_anchor_statuses(session: Session, *, evidence_date: dt.date) -> dict[AnchorId, AnchorStanding]:
    """The five prescribable anchors' statuses on ``evidence_date`` — the athlete's today,
    never an audited week's Monday: how old the test behind an anchor is, is a question
    about evidence — and the two LT1s' (:data:`LT1_ANCHORS`). One anchor set for every
    caller, so the audit and the dose share one memoized read in a call; selection is per
    anchor, so the five select what they select alone."""
    return anchor_statuses(
        session,
        as_of=normalise_as_of(evidence_date),
        anchor_ids=[*OF_TO_ANCHOR.values(), *LT1_ANCHORS],
    )


def build_anchor_flags(*, week: WeekFile, anchor_staleness: dict[str, str]) -> list[AuditFlag]:
    """STALE_ANCHOR_TARGETS — one flag per (sport, anchor) the week leans on.

    ``anchor_staleness`` maps an ``of`` key to its band ("stale"/"very_stale"),
    per :func:`stale_bands`. Pure: no DB access.
    """
    if not anchor_staleness:
        return []

    hits: dict[tuple[str, str], list[PlannedSession]] = {}
    for s in week.sessions:
        if s.sport not in ENDURANCE_SPORTS:
            continue
        refs = {bout.intensity_of for bout in session_bouts(s) if bout.intensity_of in anchor_staleness}
        for of_key in refs:
            hits.setdefault((s.sport, of_key), []).append(s)

    flags: list[AuditFlag] = []
    for (sport, of_key), sessions in sorted(hits.items()):
        band = anchor_staleness[of_key]
        # The status, and the band only where it says more (very stale: past every band).
        detail = " (its evidence is very stale)" if band == "very_stale" else ""
        flags.append(AuditFlag(
            code="STALE_ANCHOR_TARGETS", severity="warning",
            message=(
                f"{len(sessions)} {sport} session(s) prescribe intensity of {of_key}, and {of_key} is stale{detail} "
                "— percent targets inherit that error; retest (or declare_threshold) before precision work leans "
                "on it."
            ),
            session_ids=[s.id for s in sessions if s.id],
            dates=sorted({session_date(week.iso_week, s.day) for s in sessions}),
        ))
    return flags
