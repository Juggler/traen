"""The stored heart-rate findings of a set of recordings: the stretches the detector (``traen.hr_quality``) found the
sensor wrong over."""

from __future__ import annotations

import uuid
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.hr_quality_models import Finding
from traen.db.models import RawActivity

FINDING_TYPE = "hr_stretch"


class StoredFinding(NamedTuple):
    """One stored finding as a reader names it: its shape and its stretch in elapsed seconds."""

    shape: str
    start_s: int
    end_s: int


def findings_by_raw(db: Session, raw_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[StoredFinding]]:
    """The stored findings of the raw rows ``raw_ids``, by raw id, earliest stretch first: one query, in the
    caller's athlete scope (row-level security), joined on the provider's key as the findings are keyed. A
    recording keeps the findings of the newest detector version stored for it, so a retransform after a
    version change is not read twice. A raw with none is left out."""
    if not raw_ids:
        return {}
    rows = db.execute(
        select(RawActivity.id, Finding.shape, Finding.start_s, Finding.end_s, Finding.detector_version)
        .join(Finding, (Finding.provider == RawActivity.provider)
              & (Finding.provider_activity_id == RawActivity.provider_activity_id))
        .where(RawActivity.id.in_(raw_ids), Finding.finding_type == FINDING_TYPE)
    ).all()
    newest: dict[uuid.UUID, int] = {}
    for raw_id, *_, version in rows:
        newest[raw_id] = max(version, newest.get(raw_id, version))
    out: dict[uuid.UUID, list[StoredFinding]] = {}
    for raw_id, shape, start_s, end_s, version in rows:
        if version == newest[raw_id]:
            out.setdefault(raw_id, []).append(StoredFinding(shape=shape, start_s=start_s, end_s=end_s))
    return {raw_id: sorted(found, key=lambda f: (f.start_s, f.end_s, f.shape)) for raw_id, found in out.items()}
