"""An activity's clock: when it ended, and whether it has a clock time at all (WORKLOG D237).

- **Its end** (:func:`activity_end`): its start plus the longer of its timer's minutes (``duration_minutes``)
  and the recording's elapsed time, pauses included: the listing's ``elapsedDuration``, else the detail's
  ``summaryDTO.elapsedDuration`` (the transformer fills the one from the other the same way,
  ``transformers.garmin._listing_with_detail``), an elapsed time beyond ``swim_load.SWIM_CLOCK_SANITY_SECONDS``
  ignored as the swim's load ignores it (``swim_load.swim_clock_seconds``, the one rule). The timer alone where
  neither is stored: every self-report.
- **No clock time** (:func:`untimed`): a self-report or an import logged with no start time
  (``ManualActivityLog.start_time`` None) is stored at local noon, a placeholder that keeps it on its day
  (``ManualActivityLog.started_at_utc``), not a time it happened. It has neither a start nor an end on the
  clock, and every reader of a clock time leaves it out: the overview's daily ``end`` and its sessions'
  ``start``, the evening's last finish (``evening_finish``), ``session_context``'s ``started_at``, the query
  snapshot's ``start_local`` and ``end_local`` and ``recent_activities``' ``start``. Every Garmin row, a session
  typed into Garmin Connect included, has its clock time.
- **One read** (:func:`raw_clocks`): what the raw rows say of both, two light columns each; the overview, the
  query snapshot, the evening's last finish and ``session_context`` read it. ``recent_activities`` needs no end,
  so it reads the stated start time and the provider in its page's own query
  (``activity_view.list_recent_activities``) and judges them by :func:`untimed`, the one rule.
- **On the athlete's clock** (:func:`clock_text`): ``HH:MM``, with ``+1`` when it ended on a day after the one
  given (a swim from 23:10 to 00:20 ends ``00:20+1``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.models import RawActivity
from traen.swim_load import swim_clock_seconds
from traen.timezone import athlete_local, naive_utc


class RawClock(NamedTuple):
    """What a raw row says of its activity's clock (:func:`raw_clocks`)."""

    #: False for a self-report or an import given no clock time (:func:`untimed`).
    timed: bool
    #: The recording's elapsed seconds, pauses included; None where none is stored (every self-report).
    elapsed_s: float | None


def untimed(provider: str, start_time: str | None) -> bool:
    """Whether a raw row has no clock time: a self-report or an import (provider ``manual``) given none."""
    return provider == "manual" and not start_time


def _seconds(text: str | None) -> float | None:
    """A stored JSON number, read back as text, in seconds; None for none or for anything that is no number."""
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def raw_clocks(session: Session, raw_ids: Iterable[uuid.UUID] | None = None) -> dict[uuid.UUID, RawClock]:
    """Each raw row's :class:`RawClock`, of ``raw_ids`` or, with None, of every row in scope: one read of the
    stated clock time and the elapsed time, the detail's read only where the listing has none (``COALESCE``
    stops at the first)."""
    data, detail = RawActivity.raw_data, RawActivity.detail_data
    query = select(
        RawActivity.id, RawActivity.provider, data["start_time"].as_string(),
        func.coalesce(data["elapsedDuration"].as_string(), detail[("summaryDTO", "elapsedDuration")].as_string()),
    )
    if raw_ids is not None:
        wanted = list(set(raw_ids))
        if not wanted:
            return {}
        query = query.where(RawActivity.id.in_(wanted))
    return {raw_id: RawClock(timed=not untimed(provider, start_time), elapsed_s=_seconds(elapsed))
            for raw_id, provider, start_time, elapsed in session.execute(query)}


def activity_end(activity: Any, elapsed_s: float | None) -> dt.datetime:
    """The activity's end, naive UTC as the store keeps its start: the start plus the longer of its timer and
    ``elapsed_s`` (the module docstring)."""
    timer = float(activity.duration_minutes or 0) * 60.0
    return naive_utc(activity.started_at) + dt.timedelta(seconds=swim_clock_seconds(timer, elapsed_s))


def clocked_end(activity: Any, clocks: Mapping[uuid.UUID, RawClock]) -> dt.datetime | None:
    """``activity``'s end (:func:`activity_end`) by its raw row's clock in ``clocks``; None when it has no clock
    time. A row ``clocks`` does not hold reads as a timed one with no elapsed time."""
    clock = clocks.get(activity.raw_activity_id)
    if clock is None:
        return activity_end(activity, None)
    return activity_end(activity, clock.elapsed_s) if clock.timed else None


def has_clock_time(activity: Any, clocks: Mapping[uuid.UUID, RawClock]) -> bool:
    """Whether ``activity`` has a clock time by ``clocks`` (a row they do not hold has)."""
    clock = clocks.get(activity.raw_activity_id)
    return clock is None or clock.timed


def clock_text(end: dt.datetime, day: dt.date, zone: dt.tzinfo | None = None) -> str:
    """``end`` (naive UTC) on the athlete's clock as ``HH:MM``, ``+1`` after when it fell on a day after
    ``day``."""
    local = athlete_local(end, zone)
    later = (local.date() - day).days
    return local.strftime("%H:%M") + (f"+{later}" if later > 0 else "")
