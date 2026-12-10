"""An activity's clock: when it ended, and whether it has a clock time at all (WORKLOG D237).

- **Its end** (:func:`activity_end`): its start plus its timer's minutes (``duration_minutes``), the span the
  matching and the supersession take it to fill; a pause inside it is not counted, so a paused session ended
  that much later than this says.
- **No clock time** (:func:`untimed`): a self-report or an import logged with no start time
  (``ManualActivityLog.start_time`` None) is stored at local noon, a placeholder that keeps it on its day
  (``ManualActivityLog.started_at_utc``), not a time it happened. It has neither a start nor an end on the
  clock, and every reader of a clock time leaves it out: the overview's daily ``end`` and its sessions'
  ``start``, the evening's last finish (``evening_finish``) and the query snapshot's ``start_local`` and
  ``end_local``. Every Garmin row, a session typed into Garmin Connect included, has its clock time.
- **On the athlete's clock** (:func:`clock_text`): ``HH:MM``, with ``+1`` when it ended on a day after the one
  it started (a swim from 23:10 to 00:20 ends ``00:20+1``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import RawActivity
from traen.timezone import athlete_local, naive_utc


def activity_end(activity: Any) -> dt.datetime:
    """The activity's end, naive UTC as the store keeps its start: the start plus its timer's minutes."""
    return naive_utc(activity.started_at) + dt.timedelta(minutes=activity.duration_minutes or 0)


def stated_start_time() -> Any:
    """The raw row's stated clock time, as a column: a self-report's ``start_time`` (null when none was given).
    A Garmin payload has no such key, and every Garmin row has its clock time."""
    return RawActivity.raw_data["start_time"].as_string()


def untimed(provider: str, start_time: str | None) -> bool:
    """Whether a raw row has no clock time: a self-report or an import (provider ``manual``) given none."""
    return provider == "manual" and not start_time


def untimed_raw_ids(session: Session, raw_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """Of ``raw_ids``, those with no clock time (:func:`untimed`): one read of two light columns."""
    wanted = list(set(raw_ids))
    if not wanted:
        return set()
    rows = session.execute(
        select(RawActivity.id, RawActivity.provider, stated_start_time()).where(RawActivity.id.in_(wanted))
    )
    return {raw_id for raw_id, provider, start_time in rows if untimed(provider, start_time)}


def clock_text(end: dt.datetime, day: dt.date, zone: dt.tzinfo | None = None) -> str:
    """``end`` (naive UTC) on the athlete's clock as ``HH:MM``, ``+1`` after when it fell on a day after ``day``,
    the day its activity started."""
    local = athlete_local(end, zone)
    later = (local.date() - day).days
    return local.strftime("%H:%M") + (f"+{later}" if later > 0 else "")
