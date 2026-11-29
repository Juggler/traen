"""The horizon a threshold read is taken at, and the one rule for the reads that score an activity.

``get_threshold_state`` reads every source up to its ``as_of`` instant: the stored candidates dated on or
before its day (their recency counted on that day), and the two activity-derived sources, protocol
extraction from completed planned tests and the provisional LTHR's pool, from the activities started by
the instant itself. A read of the threshold now (``thresholds``, Profile, the overview, the zone
distribution) takes ``as_of`` at the end of the athlete's day (``zones_view.normalise_as_of``). A read that
SCORES an activity takes :func:`scoring_horizon` instead, which ends the activity-derived evidence earlier.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from pydantic import BaseModel, ConfigDict

from traen.timezone import utc_bounds_for_local_days


class ScoringHorizon(BaseModel):
    """The horizon an activity on one athlete-local day is scored at (:func:`scoring_horizon`). Both
    instants are naive UTC, what a bound over a ``UTCDateTime`` column must be."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: The last microsecond of the day: stored candidates dated on or before it count, and every
    #: candidate's recency is counted on it, as on any read of the day (``zones_view.normalise_as_of``).
    as_of: datetime
    #: The last microsecond before the local midnight that opens the day: an activity-derived candidate
    #: reads only activities started by it.
    activity_horizon: datetime


def scoring_horizon(day: date) -> ScoringHorizon:
    """The horizon an activity on athlete-local ``day`` is scored at (E-S185).

    Scoring it (the sync transform, the interval adherence it stores, and every read that promises to
    equal what the transform stored) reads protocol extraction and the provisional LTHR only from
    activities started before the local midnight that opens ``day``; the pool's lookback ends at the same
    instant, so it is the days before ``day``. A stored declaration dated ``day`` still counts, and recency
    and staleness are counted on ``day``. So an activity never scores itself, a full retransform run in
    start order (``traen.sync.service.in_start_order``) is a fixed point, and it repeats a first sync that
    held every earlier activity: a test day is scored on the threshold before the test, and the next day
    on the test. A declaration dated ``day``, even one naming that day's recording, still scores ``day``:
    the stated asymmetry. A read of the threshold now, and a forecast of any later day, keeps ``as_of``
    alone, today included.

    Both instants come from ``day`` itself, never one from the other: east of UTC the midnight that opens
    the day is still the day before on UTC's calendar.
    """
    opens, ends = utc_bounds_for_local_days(day, day)
    return ScoringHorizon(
        as_of=ends.replace(tzinfo=None),
        activity_horizon=(opens - timedelta(microseconds=1)).replace(tzinfo=None),
    )
