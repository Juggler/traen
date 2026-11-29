"""Per-athlete lookups over the plan tables.

RLS scopes every table to the athlete on the connection, so these helpers never
name ``athlete_id``: the former global singletons (``coach_meta``, ``plan_macro``)
are one row per athlete — ``select(...).scalar_one[_or_none]`` returns *this*
athlete's row — and the natural-key tables are looked up by their key alone (the
composite ``athlete_id`` half is supplied by RLS, not the query).

Pure: a ``Session`` in, a row (or None) out. No engine/settings construction, so
the core packages can depend on this without breaking core-purity.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.coach_models import CoachMeta, PlanSession, PlanWeek


def get_meta_or_none(s: Session) -> CoachMeta | None:
    return s.execute(select(CoachMeta)).scalar_one_or_none()


def get_week(s: Session, iso_week: str) -> PlanWeek | None:
    return s.execute(select(PlanWeek).where(PlanWeek.iso_week == iso_week)).scalar_one_or_none()


def get_plan_session(s: Session, session_id: str) -> PlanSession | None:
    """One session by id. The composite ``athlete_id`` half of the PK is supplied
    by RLS, not the query — a session id is unique only within its athlete."""
    return s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one_or_none()


# ── write serialization (SELECT … FOR UPDATE) ────────────────────────────────
#
# A compare-and-write guard that only compares in Python is not a guard: under
# READ COMMITTED two writers both read revision N, both find it acceptable, and
# the second UPDATE re-targets the same primary key and wins — a lost update
# with both checks passing. Taking the row lock FIRST makes the second writer
# block until the first commits and then re-read the COMMITTED row (Postgres
# re-evaluates a locked row after the wait), so it sees revision N+1 and its
# guard fires. The lock is on the object that owns the write: the week row
# serializes every writer of that week's sessions, the macro row the macro.

#: How long a plan write waits for a lock, from its first lock to its transaction's end. A waiting
#: write holds a pooled connection and the lock's holder needs another, so waits without a bound
#: took the whole pool and stalled every athlete.
LOCK_WAIT = "10s"


def bound_lock_wait(s: Session) -> None:
    """No lock of this transaction is waited for longer than :data:`LOCK_WAIT`: SQLSTATE 55P03 then,
    which the adapters answer as ``BUSY`` (``traen.app.tools.plan_gate.refused_when_busy``). Set as a
    transaction-local setting, so it ends with the transaction. Every plan write sets it before its
    first lock: the item write's (``traen.coach.items.write.lock_items``) and the session writes'
    week locks (``traen.coach.write.txn.lock_weeks``); so does every writer of an activity's plan
    link before it takes the same week (``traen.sync.plan_match.lock_plan_week``)."""
    s.execute(select(func.set_config("lock_timeout", LOCK_WAIT, True)))


def lock_week(s: Session, iso_week: str) -> PlanWeek | None:
    """This athlete's week row, locked FOR UPDATE — the week-subtree write mutex.

    Every writer of a week's notes/structure OR of any session inside it takes
    this lock before reading the state it will compare against, which is what
    makes the week revision token an atomic check rather than a hopeful one;
    so does every writer of an activity's link to one of its sessions, before it
    reads the plan (``traen.sync.plan_match.lock_plan_week``, the rule).
    ``None`` when the week does not exist: there is no row to lock, and a
    concurrent create is caught by the primary key instead.
    """
    return s.execute(
        select(PlanWeek).where(PlanWeek.iso_week == iso_week).with_for_update()
    ).scalar_one_or_none()


def activity_provenance_by_raw_id(s: Session, raw_ids: list) -> dict:
    """``{raw_activity_id: (provider, activity_type_key, has_position)}`` (gap 13).

    The three facts about a raw row that decide whether an outdoor environment
    existed to be observed. Projected in SQL rather than loading ``raw_data``:
    the blob is the whole Garmin activity summary and a rebuild derives over all
    history, so pulling it for every activity to read two keys would be tens of
    megabytes for a few hundred bytes of answer.

    ``has_position`` is NOT evidence of being outdoors — Zwift supplies synthetic
    coordinates, which is why ``resolve_activity_conditions`` lets the activity
    TYPE decide first. It only separates "no lookup was possible" from "the
    lookup came back empty".

    Lives here for the same reason ``session_reports_by_raw_id`` does: its
    callers include the capability derivation, which `check_capability_evidence`
    forbids from reaching modules that can see a projection.
    """
    from traen.db.models import RawActivity

    if not raw_ids:
        return {}
    type_key = RawActivity.raw_data["activityType"]["typeKey"].as_string()
    latitude = RawActivity.raw_data["startLatitude"].as_string()
    rows = s.execute(
        select(RawActivity.id, RawActivity.provider, type_key, latitude).where(
            RawActivity.id.in_(list(raw_ids))
        )
    ).all()
    return {row[0]: (row[1], row[2], row[3] is not None) for row in rows}


def session_reports_by_raw_id(s: Session, raw_ids: list) -> dict:
    """Post-session records for a set of activities, keyed by ``raw_activity_id``.

    Lives HERE rather than with the record's other reads
    (``traen/interactions/session_report.py``) because the record's write imports
    ``traen.sync.manual`` (to mirror a record into a manual raw), which reaches
    ``traen.analytics.forecast.estimator``, and a capability observation must not be
    able to see a projection: the READ was separated from the write and put where
    everything can depend on it. The write is ``session_report_write.py`` now.

    Keyed on ``raw_activity_id`` because that is what an ``ActivityResult``
    carries across a rebuild; the result row's own id is re-minted by every
    transform.
    """
    from traen.db.session_report_models import SessionReport

    if not raw_ids:
        return {}
    rows = s.execute(
        select(SessionReport).where(SessionReport.raw_activity_id.in_(list(raw_ids)))
    ).scalars()
    return {row.raw_activity_id: row for row in rows}


def detached_sessions(s: Session) -> set[str]:
    """The planned sessions a detached post-session record waits for (``s_`` ids).

    With :func:`newest_detached_report`, the only reads of a detached row, and neither is a read
    of what the athlete said: they find a row to re-attach (``session-report-detached``)."""
    from traen.db.session_report_models import SessionReport

    return set(
        s.execute(
            select(SessionReport.detached_from_session).where(
                SessionReport.raw_activity_id.is_(None),
                SessionReport.detached_from_session.is_not(None),
            )
        ).scalars()
    )


def newest_detached_report(s: Session, session_id: str):
    """The detached post-session record to bring back for one planned session, locked, or None.

    The latest the athlete wrote, the order ``session_reports.repoint_session_reports`` reads records
    in; an older one stays detached. Under ``FOR UPDATE`` so two writers cannot attach one row: the
    second waits, finds it attached, and gets the next one there is, or None."""
    from traen.db.session_report_models import SessionReport

    return s.execute(
        select(SessionReport)
        .where(
            SessionReport.raw_activity_id.is_(None),
            SessionReport.detached_from_session == session_id,
        )
        .order_by(SessionReport.updated_at.desc(), SessionReport.id.desc())
        .limit(1)
        .with_for_update()
    ).scalars().first()


def withdrawn_log_sessions(s: Session) -> set[str]:
    """The planned sessions a kept set log waits for (``s_`` ids): not taken back yet, and with sets to bring.

    With :func:`newest_withdrawn_log` and :func:`withdrawn_log_restored_to`, the only reads of a kept row, and none
    is a read of what the athlete did: they find a log to bring back (``withdrawn-activity-kept``)."""
    from traen.db.models import WithdrawnActivity

    return set(
        s.execute(
            select(WithdrawnActivity.session_id).where(
                WithdrawnActivity.session_id.is_not(None),
                WithdrawnActivity.restored_at.is_(None),
                WithdrawnActivity.set_count > 0,
            )
        ).scalars()
    )


def newest_withdrawn_log(s: Session, session_id: str):
    """The kept set log to bring back for one planned session, locked, or None.

    The one the athlete took back last; an older one stays. Under ``FOR UPDATE`` so two writers cannot take one row:
    the second waits, finds it taken, and gets the next one there is, or None."""
    from traen.db.models import WithdrawnActivity

    return s.execute(
        select(WithdrawnActivity)
        .where(
            WithdrawnActivity.session_id == session_id,
            WithdrawnActivity.restored_at.is_(None),
            WithdrawnActivity.set_count > 0,
        )
        .order_by(WithdrawnActivity.withdrawn_at.desc(), WithdrawnActivity.id.desc())
        .limit(1)
        .with_for_update()
    ).scalars().first()


def withdrawn_log_restored_to(s: Session, provider_key: str):
    """The kept set log a raw took back, or None: a recording's retransform re-applies it (nothing else holds it)."""
    from traen.db.models import WithdrawnActivity

    return s.execute(
        select(WithdrawnActivity)
        .where(WithdrawnActivity.restored_to == provider_key)
        .order_by(WithdrawnActivity.restored_at.desc(), WithdrawnActivity.id.desc())
        .limit(1)
    ).scalars().first()
