"""Windowed activity reads — one chokepoint, batch-aware under a request memo.

The dashboard snapshot (and the inbox) run many builders, and each used to
issue its own windowed ``select(ActivityResult)`` — the week summaries alone
read three windows per week over ~20 weeks, ~90 near-identical queries per
request. Those repeated reads added network latency. Under an active ``traen.memo`` request
memo the history is loaded ONCE (heavy blob columns deferred, chronological)
and every window is a slice of it; outside a memo each call keeps its own
windowed SQL, so CLI/one-shot callers behave exactly as before.

``started_at`` values come back naive UTC (``UTCDateTime``), so aware bounds
are normalised to naive UTC before the in-memory comparison — equivalent to
what the SQL comparison does with an aware bind.

Whole-history reads defer every heavy detail blob. Consumers needing weather
or interval analysis batch-hydrate their actual window through
``hydrate_activity_columns`` before accessing it. One-shot window reads retain
those two columns so their existing callers need no request memo.
"""

from __future__ import annotations

import datetime as dt
import uuid
from bisect import bisect_left, bisect_right

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, attributes, defer

from traen.analytics.activity_columns import HEAVY_ACTIVITY_COLUMNS, defer_heavy_activity_columns
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.memo import bulk_memo_reads, memoized, tenant_key
from traen.timezone import naive_utc, utc_bounds_for_local_days

# One-shot WINDOW reads keep the detail columns their consumers may use.
# Request-memo history reads defer them and consumers batch their needed rows.
_KEEP_LOADED = {ActivityResult.weather.key, ActivityResult.interval_analysis.key}


def _defer_untouched_blobs() -> list:
    return [defer(col) for col in HEAVY_ACTIVITY_COLUMNS if col.key not in _KEEP_LOADED]


def all_activities(session: Session) -> list[ActivityResult]:
    """The athlete's whole activity history, ``started_at`` ascending.

    All heavy blob columns are deferred. Memoized per
    request (and per ambient athlete — see ``memo.tenant_key``); outside a memo
    it is a plain whole-history read.
    """

    def _load() -> list[ActivityResult]:
        return list(
            session.execute(
                select(ActivityResult)
                .options(*defer_heavy_activity_columns())
                .order_by(ActivityResult.started_at)
            ).scalars()
        )

    return memoized(("activity_history", tenant_key()), _load)


def hydrate_activity_columns(session: Session, activities: list[ActivityResult], *columns) -> None:
    """Batch deferred detail columns only for the activities a consumer uses.

    A request can retain history objects across short database sessions. Assign
    committed values to those exact objects, including detached ones, without
    dirtying them or issuing a lazy query for every row. Already loaded values
    survive unchanged and overlapping windows do not read them again.
    """
    for column in columns:
        missing = {
            activity.id: activity for activity in activities
            if (state := inspect(activity, raiseerr=False)) is not None
            and column.key in state.unloaded
        }
        if not missing:
            continue
        for activity_id, value in session.execute(
            select(ActivityResult.id, column).where(ActivityResult.id.in_(missing))
        ):
            attributes.set_committed_value(missing[activity_id], column.key, value)


def activities_on_days(session: Session, start: dt.date, end: dt.date) -> list[ActivityResult]:
    """Activities on the athlete's days ``start`` … ``end``, chronological: the local days' UTC
    extent (a 00:30 Monday in Copenhagen is 22:30 Sunday UTC and belongs to Monday), read
    through :func:`activities_between`, so a request memo serves it from the one history load."""
    return activities_between(session, *utc_bounds_for_local_days(start, end))


def activities_between(
    session: Session,
    from_dt: dt.datetime,
    to_dt: dt.datetime,
    *,
    sports: list[SportType] | None = None,
) -> list[ActivityResult]:
    """Activities with ``from_dt <= started_at <= to_dt``, chronological.

    Under an active memo this slices the one whole-history load; otherwise it
    issues the same windowed SELECT its callers used to own.
    """
    if bulk_memo_reads():
        lo, hi = naive_utc(from_dt), naive_utc(to_dt)
        history = all_activities(session)
        dates = memoized(
            ("activity_history_dates", tenant_key()),
            lambda: [a.started_at for a in history],
        )
        # The history is ordered: find the requested window instead of scanning
        # years of ORM objects again for every week and threshold consumer.
        rows = history[bisect_left(dates, lo):bisect_right(dates, hi)]
        if sports is not None:
            wanted = set(sports)
            rows = [a for a in rows if a.sport_type in wanted]
        return rows

    stmt = (
        select(ActivityResult)
        .where(ActivityResult.started_at >= from_dt, ActivityResult.started_at <= to_dt)
        .options(*_defer_untouched_blobs())
        .order_by(ActivityResult.started_at)
    )
    if sports is not None:
        stmt = stmt.where(ActivityResult.sport_type.in_(sports))
    return memoized(
        ("activity_window", tenant_key(), naive_utc(from_dt), naive_utc(to_dt),
         None if sports is None else tuple(sorted(s.value for s in sports))),
        lambda: list(session.execute(stmt).scalars()),
    )


def provenance_by_raw_id(session: Session, raw_ids: list[uuid.UUID]) -> dict:
    """Memo-aware front for ``traen.db.scoped.activity_provenance_by_raw_id``.

    The week summaries ask per week; under a memo the (three light columns per
    raw row) projection is loaded once for the whole history and subset here.
    ``scoped`` itself stays pure — the capability/dose readers keep calling it
    directly, outside any memo.
    """
    from traen.db.models import RawActivity
    from traen.db.scoped import activity_provenance_by_raw_id

    if not raw_ids:
        return {}
    if not bulk_memo_reads():
        return memoized(("activity_provenance_ids", tenant_key(), tuple(sorted(raw_ids))),
                        lambda: activity_provenance_by_raw_id(session, raw_ids))

    def _load_all() -> dict:
        all_ids = list(session.execute(select(RawActivity.id)).scalars())
        return activity_provenance_by_raw_id(session, all_ids)

    full = memoized(("activity_provenance", tenant_key()), _load_all)
    return {rid: full[rid] for rid in raw_ids if rid in full}
