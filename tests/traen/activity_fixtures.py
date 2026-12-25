"""One stored activity for a test fixture: a ``RawActivity`` and the ``ActivityResult`` derived from it.

A test that needs activities on the store for something to read (a page, a tool's answer, an
analytics reader) writes them here instead of spelling out the raw row, its flush and the result
row again. The defaults are the shape a finished Garmin sync leaves: ``provider="garmin"``,
``generated_by="sync"`` on both rows, the raw ``processed`` and the result's ``data_tier`` at its
server default (``full``). Every other column is a keyword: ``add_activity(s, started_at,
sport=SportType.BIKE, minutes=60, load_score=55.0, avg_power=210)``.

**Not a write path.** These rows skip the transform, so they hold only what the test says. A test
of a write path goes through it: a device row through ``SyncService`` (:func:`sync_listing`, a
fake client's sync, ``retransform``), a self-report through ``log_activity`` or the dashboard's
tick, which store it as ``RawActivity(provider="manual")`` and derive the result through
``traen/sync/manual.py`` (AGENTS.md, "Manual activities share the device write path"). A fixture
that writes ``provider="manual"`` here is a stored self-report for a reader to read, never a
second way to record one.

Two defaults are read by little, so a copy that wrote other values could take these where nothing
it runs reads them: ``generated_by`` reaches the activity page's payload and the un-tick's search
for a dashboard self-report (``traen/sync/manual.py``); ``processed`` reaches the sync's transform
queue and ``sync_health`` (the doctor, ``sync_status`` and the overview). A test that runs one of
those states them.

The caller opens the session and enters the athlete's scope (``use_athlete``); both rows take
their ``athlete_id`` from it, as every write does.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType


def add_raw(
    s: Session,
    *,
    key: str | None = None,
    provider: str = "garmin",
    raw_data: dict | None = None,
    generated_by: str = "sync",
    processed: bool = True,
    **fields: Any,
) -> RawActivity:
    """One raw row, added and flushed (so its ``id`` is set). ``key`` is the ``provider_activity_id``,
    a fresh hex string when omitted; ``fields`` are any other ``RawActivity`` columns."""
    raw = RawActivity(
        provider=provider,
        provider_activity_id=key or uuid.uuid4().hex,
        raw_data={} if raw_data is None else raw_data,
        generated_by=generated_by,
        processed=processed,
        **fields,
    )
    s.add(raw)
    s.flush()
    return raw


def add_activity(
    s: Session,
    started_at: dt.datetime,
    *,
    sport: SportType = SportType.RUN,
    minutes: float = 30,
    key: str | None = None,
    provider: str = "garmin",
    raw_data: dict | None = None,
    raw_fields: dict[str, Any] | None = None,
    generated_by: str = "sync",
    processed: bool = True,
    **fields: Any,
) -> ActivityResult:
    """One activity, its raw row first: both added and flushed, the result returned.

    ``started_at`` is stored as given (``UTCDateTime``: naive is UTC, an aware value keeps its
    instant). ``key``, ``provider``, ``raw_data``, ``processed`` and ``raw_fields`` go to the raw
    row (:func:`add_raw`), ``generated_by`` to both, and ``fields`` are any other
    ``ActivityResult`` columns (``distance_km``, ``load_score``, ``planned_session_id``, ...).
    """
    raw = add_raw(
        s, key=key, provider=provider, raw_data=raw_data, generated_by=generated_by, processed=processed,
        **(raw_fields or {}),
    )
    row = ActivityResult(
        raw_activity_id=raw.id,
        sport_type=sport,
        started_at=started_at,
        duration_minutes=minutes,
        generated_by=generated_by,
        **fields,
    )
    s.add(row)
    s.flush()
    return row


def lifted_set(
    index: int, load: float | None, reps: int, *, title: str = "Back squat", exercise: str = "back-squat",
    left: int | None = 2, unit: str = "kg", side: str = "bilateral",
) -> dict[str, Any]:
    """One set of a strength log (``ActivityResult.strength_sets``) as the app stores it: done, with ``left`` reps
    left, or not said. No ``load`` is an exercise at bodyweight."""
    return {
        "block_index": 0, "item_index": 0, "set_index": index, "title": title, "program_exercise_id": exercise,
        "mode": "reps", "actual_reps": reps, "actual_load": load,
        "load_unit": "bodyweight" if load is None else unit,
        "load_semantics": "bodyweight" if load is None else "external", "side": side, "status": "done",
        "actual_effort": None if left is None else {"mode": "rir", "value": left},
    }


def garmin_listing(activity_id: int, start_gmt: str, *, type_key: str, seconds: float, name: str,
                   distance_m: float | None = None, avg_hr: float | None = None) -> dict:
    """One Garmin activity-listing row with the keys the census found the transformer reading, for
    :func:`sync_listing`. ``start_gmt`` is Garmin's ``"YYYY-MM-DD HH:MM:SS"`` in UTC."""
    row = {
        "activityId": activity_id,
        "activityName": name,
        "startTimeGMT": start_gmt,
        "activityType": {"typeKey": type_key},
        "duration": seconds,
        "elapsedDuration": seconds + 40.0,
        "movingDuration": seconds - 30.0,
        "calories": round(seconds / 6.0),
        "manualActivity": False,
    }
    if distance_m is not None:
        row |= {"distance": distance_m, "averageSpeed": round(distance_m / seconds, 3)}
    if avg_hr is not None:
        row |= {"averageHR": avg_hr, "maxHR": avg_hr + 23.0}
    return row


def sync_listing(athlete_id: uuid.UUID, listing: dict, *, detail: dict | None = None) -> str:
    """The device sync's write path for one Garmin listing row, in the athlete's scope: the raw as a
    pull stores it (unprocessed), then ``SyncService.transform_one`` with plan matching. Returns the
    activity key."""
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.sync.service import SyncService

    key = str(listing["activityId"])
    with use_athlete(athlete_id), open_session() as s:
        raw = add_raw(s, key=key, raw_data=listing, detail_data=detail, processed=False)
        SyncService(s, match_plan=True).transform_one(raw)
    return key
