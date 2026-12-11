"""The heart rate of a talk test's LT1 stage, read off the test's own recording (WORKLOG D247).

A talk test (``lt1_power_talk``, ``lt1_pace_talk``) is ridden or run in equal stages, each a lap, and its LT1 is
one stage's power or pace, declared with the protocol and no recording (LT1 has no reviewed tier,
``declare.verify_against_activity``). The stage's mean heart rate (the lap's, which ``thresholds`` labels
``stage mean HR``, as ``config.TALK_TEST_RULE`` asks for it in the note) says where that stage sat: a stage whose
heart rate is well under the group's at VT1, 0.85-0.92 of the second threshold's (E-S205), reads the LT1 as a
floor (the science pre-review of D247). A lap's mean sits a few bpm under the HR at the stage's end (HR lags,
E-S63), so against E-S205 it leans toward the floor, the safe direction. ``thresholds`` names it beside the LT1,
never in a rule.

The rule, on stored rows only: the athlete's activities of the anchor's sport on its own day (``source_date``,
the athlete's calendar), their laps (a pool length is no lap); the lap whose output is the declared value within
:data:`STAGE_MATCH`, the nearest when several are; its mean heart rate. None when no lap matches, the lap has no
heart rate, or the anchor is not a talk test's: a DFA-alpha1 LT1 is no stage's output, and a bare number names no
day's test.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.threshold_state.config import TALK_TEST_PROTOCOLS
from traen.db.models import ActivitySplit, AnchorId
from traen.enums import SportType
from traen.transformers.base import is_length_split

#: How far a lap's output may sit from the declared value and still be its stage: 2 %, so a value declared
#: rounded to the watt or the second still finds its lap and the next stage (about 10 % up) never does.
STAGE_MATCH = 0.02
_SPORT: dict[AnchorId, SportType] = {AnchorId.LT1_POWER: SportType.BIKE, AnchorId.LT1_PACE: SportType.RUN}


def _output(lap: ActivitySplit, anchor_id: AnchorId) -> float | None:
    """A lap's output in the anchor's unit: watts, or speed in m/s."""
    if anchor_id is AnchorId.LT1_POWER:
        return float(lap.avg_power) if lap.avg_power else None
    if lap.distance_meters and lap.duration_seconds:
        return lap.distance_meters / lap.duration_seconds
    return None


def stage_hr(
    session: Session, anchor_id: AnchorId, value: float | None, day: dt.date | None, protocol_id: str | None,
) -> int | None:
    """The mean heart rate of the stage the LT1 ``value`` was declared from (the module docstring), or None. Read
    in the caller's athlete scope: one query for the day's laps, the day's activities from the request's history
    read."""
    sport = _SPORT.get(anchor_id)
    if sport is None or value is None or not value or day is None or protocol_id not in TALK_TEST_PROTOCOLS:
        return None
    ids = [a.id for a in activities_on_days(session, day, day) if a.sport_type is sport]
    if not ids:
        return None
    laps = session.execute(select(ActivitySplit).where(ActivitySplit.activity_result_id.in_(ids))).scalars().all()
    found = [
        (abs(output - value) / value, lap.activity_result_id.hex, lap.split_order, lap.avg_hr)
        for lap in laps
        if not is_length_split(lap.split_type) and lap.avg_hr
        and (output := _output(lap, anchor_id)) is not None and abs(output - value) / value <= STAGE_MATCH
    ]
    return min(found)[3] if found else None
