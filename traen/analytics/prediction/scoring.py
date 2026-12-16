"""Reading the prediction record in force when an activity started (session stimulus
W2c; the doc's W2 item 6, "Scored against what was recorded").

After the session, a scorer reads the record in force when the activity started: the
record on the session's latest revision issued before its start. ``plan_compare``'s
planned class, its planned load and ``hr_vs_expected`` read that record, never a
recomputation, so no later change to an anchor, a zone set or a table (and no W3 fix to
the forecast) moves an earlier session's expectation or its score. One exception: on a
record from before the flat swim rule (WORKLOG D146) a swim's planned load is that rule on
the session's minutes, never today's anchors (``execution._swim_planned_load``); the
record still gives the planned class.

- **Not predicted.** A session whose revision in force carries no record (written before
  records existed, or by the importer), or whose record says it could not predict, reads
  "not predicted", never a retrospective recomputation. A session written only after its
  activity started has no record in force either.
- **An anchor that changed** between the prediction and the session is said beside the
  score (:func:`anchors_changed`), and the score is left alone.
- **No activity yet** (a planned or missed session): the record in force is the latest
  issued, the one the athlete would execute.

The read loads whole ``PlanRevision`` entities and filters in Python: a census run at
production's schema before the migration (``traen.db.live_schema``) then reads every
record as absent instead of failing on a named missing column.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.prediction.record import SPORT_ANCHOR_FIELDS
from traen.analytics.threshold_state.vocabulary import field_name
from traen.db.coach_models import PlanRevision
from traen.plan.drift import is_removal, marked_removed

#: The reason a revision without a record reads "not predicted".
NO_RECORD = "written before prediction records existed"
#: The reason a session with no revision issued before the activity's start reads it.
NO_REVISION_BEFORE = "no revision of the session was issued before the activity started"
#: The note beside a prediction whose recorded load left work untimed
#: (``PlannedLoad.untimed``): its planned load is not compared.
UNTIMED_LOAD = "planned load not compared: the forecast could not time all of the session's work"

class RevisionStamp(BaseModel):
    """One session revision, as much of it as the scorer reads, plus who cut it and why: the
    session page lists its changes from this same read (``traen.pages.dashboard.session_changes``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    session_id: str
    revision: int
    issued: dt.datetime
    #: A removal (``drift.is_removal``).
    tombstone: bool = False
    prediction: dict | None = None
    #: The stored ``plan_revisions.author`` (a surface name, ``mcp`` today) and ``reason``, verbatim.
    author: str | None = None
    reason: str | None = None


class RecordInForce(BaseModel):
    """The prediction record a score reads, and the revision it rides on."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    #: ``s:<session_id>@<n>``, the revision in force; None when none was issued before.
    ref: str | None = None
    issued: dt.datetime | None = None
    record: PredictionRecord | None = None
    #: Why there is no prediction, when there is none.
    reason: str | None = None

    @property
    def predicted(self) -> bool:
        return self.record is not None and self.record.predicted


def _aware(when: dt.datetime) -> dt.datetime:
    """Naive is UTC, by the repo's convention."""
    return when if when.tzinfo is not None else when.replace(tzinfo=dt.timezone.utc)


def session_revisions(db: Session, session_ids: Iterable[str]) -> dict[str, list[RevisionStamp]]:
    """Every revision of each session in ``session_ids``, oldest first, in one query."""
    ids = sorted({sid for sid in session_ids if sid})
    if not ids:
        return {}
    rows = db.execute(
        select(PlanRevision)
        .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id.in_(ids))
        .options(defer(PlanRevision.content))
        .order_by(PlanRevision.entity_id, PlanRevision.revision)
    ).scalars().all()
    out: dict[str, list[RevisionStamp]] = {}
    for i, row in enumerate(rows):
        before = rows[i - 1] if i and rows[i - 1].entity_id == row.entity_id else None
        out.setdefault(row.entity_id, []).append(
            RevisionStamp(
                session_id=row.entity_id,
                revision=row.revision,
                issued=_aware(dt.datetime.fromisoformat(row.ts)),
                # The content stays deferred except for a marked revision and the one before it.
                tombstone=marked_removed(row) and is_removal(row, before),
                prediction=row.prediction,
                author=row.author,
                reason=row.reason,
            )
        )
    return out


def record_in_force(revisions: Iterable[RevisionStamp], *, at: dt.datetime | None) -> RecordInForce:
    """The record in force at ``at`` (an activity's start; naive is UTC): the one on the
    latest revision issued before it. ``at`` None reads the latest revision."""
    ordered = sorted(revisions, key=lambda r: r.revision)
    if at is not None:
        cutoff = _aware(at)
        ordered = [r for r in ordered if r.issued < cutoff]
    if not ordered:
        return RecordInForce(reason=NO_REVISION_BEFORE if at is not None else NO_RECORD)
    latest = ordered[-1]
    ref = f"s:{latest.session_id}@{latest.revision}"
    if latest.tombstone:
        return RecordInForce(ref=ref, issued=latest.issued, reason="the session was removed")
    if latest.prediction is None:
        return RecordInForce(ref=ref, issued=latest.issued, reason=NO_RECORD)
    try:
        record = PredictionRecord.model_validate(latest.prediction)
    except ValidationError:
        return RecordInForce(ref=ref, issued=latest.issued, reason="the record cannot be read")
    return RecordInForce(
        ref=ref, issued=latest.issued, record=record, reason=None if record.predicted else record.reason,
    )


def anchors_changed(record: PredictionRecord, sport: str, anchors_then: Mapping[str, float | None]) -> str | None:
    """What changed among ``sport``'s anchors between the prediction and the session, as
    one line ("ftp 250 -> 262"), or None. ``anchors_then`` are the usable anchors in force
    on the activity's day (the targeting pass). A score is never adjusted for it. Each anchor
    is named as every tool names it (``threshold_pace 3.8 -> 3.85``, not the record's
    ``threshold_speed`` key: ``vocabulary.field_name``)."""
    if record.inputs is None:
        return None
    recorded = {k: v.value for k, v in record.inputs.anchors.items()}
    changes = []
    for field in SPORT_ANCHOR_FIELDS.get(sport, ()):
        before, after = recorded.get(field), anchors_then.get(field)
        if before is None and after is None:
            continue
        if before is not None and after is not None and abs(before - after) <= 1e-6 * max(abs(before), 1.0):
            continue
        changes.append(f"{field_name(field)} {_value(before)} -> {_value(after)}")
    return "; ".join(changes) or None


def _value(value: float | None) -> str:
    return "none" if value is None else f"{value:.4g}"
