"""A recorded prediction for a test week that was imported rather than written (session
stimulus W2c).

``plan_compare`` reads a run, bike or swim session's planned class, planned load and
expected HR from the prediction recorded on the session's revision in force when the
activity started, never from a recomputation. A test that seeds its week through the
importer (``tests.traen.plan_import``, which records no prediction) and asserts a planned load
therefore has to say when the plan was written, and with what anchors:
:func:`issue_predictions` cuts one more revision of each of the week's run, bike and swim
sessions at ``at``, carrying the record a write would have issued then
(``prediction.record.prediction_for_write``), as a write that states something new on
unchanged content does. The record is never added to an existing revision: the database
refuses that (the migration's trigger).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select

from traen.analytics.prediction.record import PREDICTED_SPORTS, prediction_for_write
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.db.coach import next_plan_revision
from traen.db.coach_models import PlanRevision, PlanSession
from traen.db.session import open_session
from traen.plan.schema import PlannedSession
from traen.plan.session_row import CONTENT_FIELDS


def issue_predictions(
    iso_week: str,
    anchors: dict[str, Any],
    *,
    at: dt.datetime,
    zone_sets: dict | None = None,
) -> dict[str, dict]:
    """Record a prediction, issued at ``at`` against ``anchors``, for every run, bike and
    swim session of ``iso_week``; returns the stored records by session id."""
    issued: dict[str, dict] = {}
    with open_session() as s:
        rows = s.execute(select(PlanSession).where(PlanSession.iso_week == iso_week)).scalars().all()
        for row in rows:
            if row.sport not in PREDICTED_SPORTS:
                continue
            content = {field: getattr(row, field) for field in CONTENT_FIELDS}
            model = PlannedSession.model_validate(
                {"id": row.id, **{k: v for k, v in content.items() if k not in ("iso_week", "ordinal")}}
            )
            snapshot = AnchorSnapshot.from_values(anchors, zone_sets, read_on=at.date(), build="test")
            record = prediction_for_write(model, snapshot, failed=None)
            revision = next_plan_revision(s, "session", row.id)
            row.revision = revision
            s.add(PlanRevision(
                entity_kind="session", entity_id=row.id, revision=revision, content={"id": row.id, **content},
                author="test", reason="test: the write that issued the prediction", prediction=record,
                ts=at.isoformat(),
            ))
            issued[row.id] = record
    return issued
