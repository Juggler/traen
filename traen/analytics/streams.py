"""The one way to read a stored activity stream for serving (#319).

Every toolkit result that serves stream data — arrays or metadata — goes
through :func:`read_stream`, so it always carries the coverage block beside
the channels: which channels it read, which were derived at read, which the
row does not carry. The two are produced together on purpose; a reader that
decodes the payload itself and serves the channels bare is the reader that
reports "no power" where the truth is "no power meter".

Anchor extraction (``threshold_state/``) still decodes with ``decode_stream``
directly: it reads one named channel over one window and never serves a
stream, so a coverage block would have no reader there. It also reads the
payload as stored, so it decides itself what a 0 W bin means
(``StreamPayload.pause_masked``).
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, ActivityStream
from traen.enums import HrSource
from traen.memo import memoized, tenant_key
from traen.schemas.streams import (
    UNMARKED_ZERO_GAP_CHANNELS,
    StreamCoverage,
    StreamPayload,
    decode_stream,
    stream_coverage,
)
from traen.transformers.stream_builder import complete_derived_channels


class StreamRead(BaseModel):
    """A decoded, completed payload and the coverage block that describes it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    payload: StreamPayload
    coverage: StreamCoverage


def _pause_zeros_as_gaps(payload: StreamPayload) -> StreamPayload:
    """A payload stored before pause masking, with its HR and cadence zeros read as gaps.

    Until 2026-10 the builder binned a device pause's rest samples as HR 0 and
    cadence 0 (BH-17), and every toolkit statistic counted them. An HR of 0 is
    never a reading; a cadence of 0 may be a coast, but at read it cannot be told
    from a pause, and it is read as no value too (``UNMARKED_ZERO_GAP_CHANNELS``
    says what that costs). Power and speed are left as stored: there a 0 is as
    often a coast or a standing second. A bin that straddled a pause holds a
    diluted mean that cannot be repaired either; the retransform rebuilds both.
    """
    if payload.pause_masked:
        return payload
    channels = dict(payload.channels)
    repaired = False
    for name in UNMARKED_ZERO_GAP_CHANNELS:
        series = channels.get(name)
        if series is not None and any(v is not None and v <= 0 for v in series):
            channels[name] = [None if v is not None and v <= 0 else v for v in series]
            repaired = True
    return StreamPayload(**{**dict(payload), "channels": channels}) if repaired else payload


def read_stream(stream_row: ActivityStream, *, hr_source: HrSource | None) -> StreamRead:
    """Decode a stored stream, complete its derived channels, and describe it.

    ``hr_source`` is the owning ``ActivityResult.hr_source`` — the payload does
    not carry provenance, the row does — and it reaches the coverage block so
    a reader has the sensor beside the channel list. A payload stored before
    pause masking reads its HR and cadence zeros as gaps
    (:func:`_pause_zeros_as_gaps`).
    """
    stored = _pause_zeros_as_gaps(decode_stream(stream_row.payload))
    payload, derived = complete_derived_channels(stored)
    return StreamRead(payload=payload, coverage=stream_coverage(payload, hr_source=hr_source, derived=derived))


def activity_stream(db: Session, activity: ActivityResult) -> StreamRead | None:
    """The activity's stored stream (:func:`read_stream`), None without one. Read once a request: an activity's
    detail, its session's expected heart rate and its key part all read the same row."""

    def load() -> StreamRead | None:
        row = db.execute(
            select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
        ).scalar_one_or_none()
        return read_stream(row, hr_source=activity.hr_source) if row is not None else None

    return memoized(("activity_stream", tenant_key(), activity.id), load)
