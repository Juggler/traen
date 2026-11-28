"""The conditions one threshold test was run in, from what the store already holds (#138).

Two functions and one projection, and the whole of it exists so that
``RetestSummary.conditions_confirmed`` can be TRUE for a reason rather than
hard-wired False: gap 6's measurement-error gate may only consume an observed
spread once the administrations it was measured over are certified
matched-condition, and until this landed nothing recorded a condition per
candidate to certify against.

Nothing new is stored and no migration was needed. Every axis is read from a
fact the transform already persisted, through the reader that already owns it:

- **setting** and **temperature** — gap 13's ``resolve_activity_conditions``,
  over the raw row's type key and position and the result row's ``weather``.
  One resolver, so the retest block and the activity page decide "indoor" from
  the same set.
- **pool length** — the FIT-derived ``length`` splits, whose distance IS the
  session's pool length (``transformers/garmin._build_length_splits``).
- **device** — Garmin's ``deviceId`` on the raw summary. The recording device
  only; see ``RetestConditions`` for what that does and does not certify.
- **course** — never derived. Nothing here names a route.

The projection follows ``db/scoped.activity_provenance_by_raw_id``: three JSON
keys pulled in SQL rather than loading ``raw_data``, because the blob is the
whole Garmin summary and the candidate derivation runs on every threshold read.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.environment import resolve_activity_conditions
from traen.analytics.threshold_state.models import (
    ConditionAbsence,
    ConditionAxis,
    RetestConditions,
)
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.schemas.conditions import ConditionsState
from traen.transformers.base import LENGTH_SPLIT_TYPE

__all__ = ["RawConditionFacts", "raw_condition_facts", "retest_conditions_for"]


@dataclass(frozen=True)
class RawConditionFacts:
    """The three raw-row facts the block needs, projected in SQL."""

    provider: str
    type_key: str | None
    has_gps: bool
    device_id: str | None


def raw_condition_facts(db: Session, raw_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, RawConditionFacts]:
    """``{raw_activity_id: RawConditionFacts}`` for a set of raw rows, RLS-scoped."""
    ids = list(raw_ids)
    if not ids:
        return {}
    type_key = RawActivity.raw_data["activityType"]["typeKey"].as_string()
    latitude = RawActivity.raw_data["startLatitude"].as_string()
    device = RawActivity.raw_data["deviceId"].as_string()
    rows = db.execute(
        select(RawActivity.id, RawActivity.provider, type_key, latitude, device).where(
            RawActivity.id.in_(ids)
        )
    ).all()
    # `has_gps` is not evidence of being outdoors (Zwift supplies coordinates);
    # the resolver lets the type decide first and uses it only to tell "no
    # lookup was possible" from "the lookup came back empty".
    return {
        row[0]: RawConditionFacts(
            provider=row[1], type_key=row[2], has_gps=row[3] is not None, device_id=row[4]
        )
        for row in rows
    }


def retest_conditions_for(activity: ActivityResult, facts: RawConditionFacts | None) -> RetestConditions:
    """The conditions block for one activity-backed candidate.

    A manual self-report has no device behind it, so every axis is the athlete's
    to declare (``undeclared()``); a raw row that cannot be found reads as
    ``unrecorded()`` rather than as anything certified.
    """
    if facts is None:
        return RetestConditions.unrecorded()
    if facts.provider == "manual":
        return RetestConditions.undeclared()

    observed = resolve_activity_conditions(
        type_key=facts.type_key, provider=facts.provider, weather=activity.weather, has_gps=facts.has_gps
    )
    indoor = observed.state is ConditionsState.NOT_OUTDOOR
    absent: dict[ConditionAxis, ConditionAbsence] = {}

    # A pool swim is a swim with no outdoor environment; an open-water swim is
    # outdoor by type and has no pool length.
    pool_length_m: float | None = None
    if activity.sport_type is SportType.SWIM and indoor:
        lengths = {
            float(s.distance_meters)
            for s in activity.splits
            if s.split_type == LENGTH_SPLIT_TYPE and s.distance_meters
        }
        if len(lengths) == 1:
            pool_length_m = lengths.pop()
        else:
            absent["pool_length_m"] = ConditionAbsence.NOT_RECORDED
    else:
        absent["pool_length_m"] = ConditionAbsence.NOT_APPLICABLE

    if facts.device_id is None:
        absent["device"] = ConditionAbsence.NOT_RECORDED

    # Indoors there is no route, and in a pool the pool length is the course.
    # Outdoors nothing in the store can name it, so it stays the athlete's to
    # declare — and "same setting" must never be read as "same course".
    absent["course"] = ConditionAbsence.NOT_APPLICABLE if indoor else ConditionAbsence.NOT_DECLARED

    # The model's validator refuses an axis that is neither valued nor explained,
    # so a builder that misses one fails here rather than storing a bare null.
    return RetestConditions(
        state=observed.state,
        setting="indoor" if indoor else "outdoor",
        temp_c=observed.temp_c,
        pool_length_m=pool_length_m,
        device=facts.device_id,
        absent=absent,
    )
