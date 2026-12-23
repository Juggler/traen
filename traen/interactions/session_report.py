"""The post-session record's read path, and the resolution of the activity a record is on.

The write is ``traen.interactions.session_report_write``, apart from the reads because it mirrors a
record into a self-report through the sync's manual write path (``traen.sync.manual``): the reads sit
below the analytics, which read every record through here.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.db.session_report_models import SessionReport
from traen.refusal import Refused
from traen.schemas.activity_detail import is_activity_key
from traen.schemas.session_report import (
    SessionFuelling,
    SessionReportView,
)
from traen.timezone import athlete_local


class SessionReportError(Refused):
    """A record was refused (unknown activity)."""

    code = "SESSION_REPORT_ERROR"


class ReportContradicts(SessionReportError):
    """A record was refused: it would say two things at once (an all-out part with minutes left)."""

    code = "REPORT_CONTRADICTS"


# ── resolution ───────────────────────────────────────────────────────────────


def raw_for_key(db: Session, activity_key: str) -> RawActivity:
    """The raw activity a record for ``activity_key`` belongs on (``man_…`` or a Garmin id).

    ``activity_key`` is ``RawActivity.provider_activity_id`` — the handle the
    dashboard already deep-links with (``session.activity_key``) and the one
    ``log_activity`` echoes. Resolution is by key rather than by
    ``ActivityResult.id`` for the reason the whole table is keyed that way: the
    result row does not survive a retransform.

    **A superseded self-report resolves to the recording that replaced it.** Claude
    holds the ``man_`` key ``log_activity`` answered with; the watch syncs, often in the
    same conversation; the athlete then adds an RPE or a sore knee. The record used to
    land on the superseded raw, which produces no result, so no read ever joined it —
    while the write answered ``recorded: true`` (the pipeline bug hunt's BH-12). It
    lands on the device raw now, the record that ``repoint_session_reports`` put
    there at supersession, and the answer names the device key. ``superseded_by``
    holds the recording's provider key; a recording that is gone (the Garmin mirror is
    a re-syncable cache) leaves the key resolving to itself.
    """
    # A key of no activity's shape is never sent to Postgres, which refuses a NUL byte as an error.
    raw = db.execute(
        select(RawActivity).where(RawActivity.provider_activity_id == activity_key)
    ).scalar_one_or_none() if is_activity_key(activity_key) else None
    if raw is None:
        raise SessionReportError(f"no activity with key {activity_key!r}")
    if raw.provider == "manual" and raw.superseded_by is not None:
        recording = db.execute(
            select(RawActivity).where(
                RawActivity.provider == "garmin",
                RawActivity.provider_activity_id == raw.superseded_by,
            )
        ).scalar_one_or_none()
        if recording is not None:
            return recording
    return raw


def report_for_raw(db: Session, raw_activity_id: uuid.UUID) -> SessionReport | None:
    return db.execute(
        select(SessionReport).where(SessionReport.raw_activity_id == raw_activity_id)
    ).scalar_one_or_none()


def result_for_raw(db: Session, raw_activity_id: uuid.UUID) -> ActivityResult | None:
    return db.execute(
        select(ActivityResult).where(ActivityResult.raw_activity_id == raw_activity_id)
    ).scalar_one_or_none()


# ── the read ─────────────────────────────────────────────────────────────────


def get_session_report(db: Session, activity_key: str) -> SessionReportView | None:
    raw = raw_for_key(db, activity_key)
    report = report_for_raw(db, raw.id)
    return None if report is None else build_view(db, raw, report)


def reports_by_raw_id(db: Session, raw_ids: list[uuid.UUID]) -> dict[uuid.UUID, SessionReport]:
    """Bulk read for the aggregate surfaces (the week review, the REST detail).

    Delegates to :func:`traen.db.scoped.session_reports_by_raw_id`, where the
    query lives, below every reader (its docstring says why).

    Batch-aware: the week summaries ask per week (~20 queries per dashboard
    request), so under an active request memo every stored report is loaded
    once and subset here. ``scoped`` itself stays a plain query either way.
    """
    from traen.db.scoped import session_reports_by_raw_id
    from traen.memo import bulk_memo_reads, memoized, tenant_key

    if not bulk_memo_reads():
        return memoized(("session_report_ids", tenant_key(), tuple(sorted(raw_ids))),
                        lambda: session_reports_by_raw_id(db, raw_ids))

    def _load_all() -> dict[uuid.UUID, SessionReport]:
        # Attached rows only: a detached one is the account of no activity (the model's docstring).
        rows = db.execute(select(SessionReport).where(SessionReport.raw_activity_id.is_not(None))).scalars()
        return {row.raw_activity_id: row for row in rows}

    full = memoized(("session_reports", tenant_key()), _load_all)
    return {rid: full[rid] for rid in raw_ids if rid in full}


def build_view(db: Session, raw: RawActivity, report: SessionReport) -> SessionReportView:
    """Render one record, deriving the fuelling rates from the session duration."""
    result = result_for_raw(db, raw.id)
    minutes = result.duration_minutes if result is not None else None
    return report_view(raw.provider_activity_id, report, minutes)


def report_view(activity_key: str, report: SessionReport, duration_minutes: int | None) -> SessionReportView:
    """Render one record when the caller already holds its activity's duration — a read
    over a window renders every report without a query per report.

    The two instants are on the athlete's clock WITH its offset (``athlete_local``): the
    stored values read back naive UTC, and an ISO time without an offset asserts local
    time, so every one read two hours early in a Copenhagen summer (BH-38). Call inside
    the athlete's scope, as every surface does."""
    return SessionReportView(
        activity_key=activity_key,
        session_rpe=report.session_rpe,
        feel=report.feel,
        notes=report.notes,
        effort_label=report.effort_label,
        fresh=report.fresh,
        minutes_in_reserve=report.minutes_in_reserve,
        fuelling=build_fuelling(report, duration_minutes),
        source=report.source,
        updated_by=report.updated_by,
        recorded_at=athlete_local(report.created_at).isoformat(),
        updated_at=athlete_local(report.updated_at).isoformat(),
    )


def build_fuelling(report: SessionReport, duration_minutes: int | None) -> SessionFuelling | None:
    """The fuelling half, with per-hour rates derived and the duration band named.

    The band is gap 2's consensus PLANNING band and is reported as context, never
    as a target — nothing here scores an intake, because the athlete-specific
    rate gap 12 was meant to establish does not exist and a handful of records
    would not establish it.
    """
    from traen.schemas.fuelling import fuelling_band

    hours = (duration_minutes or 0) / 60.0
    band = reference = None
    if duration_minutes:
        band_enum, reference = fuelling_band(int(duration_minutes * 60))
        band = band_enum.value
    # `is not None`, never truthiness: ZERO IS A REAL ANSWER. "I took nothing on
    # a four-hour ride" is the single most informative fuelling record there is,
    # and reading 0 as unrecorded would drop exactly those sessions out of any
    # rate median — biasing observed intake upward precisely where it matters.
    # Same reason gi_severity's floor is 0 rather than 1.
    rate = lambda total, digits: (  # noqa: E731
        round(total / hours, digits) if total is not None and hours > 0 else None
    )
    fuelling = SessionFuelling(
        carbs_g=report.carbs_g,
        fluid_ml=report.fluid_ml,
        sodium_mg=report.sodium_mg,
        carbs_g_per_h=rate(report.carbs_g, 1),
        fluid_ml_per_h=rate(report.fluid_ml, 0),
        sodium_mg_per_h=rate(report.sodium_mg, 0),
        gi_severity=report.gi_severity,
        gi_note=report.gi_note,
        fuelling_note=report.fuelling_note,
        band=band,
        band_reference=reference,
    )
    return fuelling if fuelling.any_recorded() else None
