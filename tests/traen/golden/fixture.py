"""Deterministic fixture builder for the golden-master corpus.

Everything here is fixed — no randomness, no wall-clock. UUIDs are derived from
a counter (`uuid.UUID(int=n)`), every timestamp is an explicit constant, and the
data is seeded relative to a fixed "today". Combined with a frozen clock in the
corpus test, this makes every refactored command's output byte-stable across runs,
so `test_corpus.py` can regression-test the extraction commit-by-commit.

Scope: the activity and wellness reads the corpus runs through `traen tool`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from traen.db.models import (
    ActivityResult,
    RawActivity,
    WellnessEvidenceTier,
    WellnessMetric,
    WellnessObservation,
    WellnessSourceKind,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.enums import SportType

# The frozen "today" the corpus test travels to. 2026-07-06 is a Monday, so the
# last complete ISO week is 2026-W27 (Mon 2026-06-29 .. Sun 2026-07-05).
FROZEN_TODAY = date(2026, 7, 6)
FROZEN_INSTANT = "2026-07-06 12:00:00+00:00"
LAST_COMPLETE_SUNDAY = date(2026, 7, 5)

# A fixed audit timestamp for every row, so server-side func.now() defaults never
# leak wall-clock into output.
_FIXED_TS = datetime(2026, 7, 6, 6, 0, 0, tzinfo=UTC)

# One deterministic weekly microcycle: (weekday_offset, sport, minutes, km, load).
_WEEK_TEMPLATE = [
    (0, SportType.RUN, 55, 10.0, 70.0),   # Mon easy run
    (1, SportType.SWIM, 45, 2.0, 50.0),   # Tue swim
    (2, SportType.BIKE, 90, 35.0, 110.0),  # Wed bike
    (4, SportType.RUN, 40, 7.0, 55.0),    # Fri short run
    (6, SportType.RUN, 90, 18.0, 130.0),  # Sun long run
]
_WEEKS = 10  # chronic-load warmup depth


def _counter():
    # Shift the counter into the top 32 bits so each UUID differs in its first
    # 8 hex chars — the prefix the `activity` command displays/looks up by.
    n = 0
    while True:
        n += 1
        yield uuid.UUID(int=n << 96)


def seed_corpus() -> None:
    """Seed the default athlete's fully deterministic activities and wellness.

    Activities span the ten ISO weeks ending Sun 2026-07-05; wellness spans the
    35 days ending the same Sunday.
    """
    ids = _counter()
    first_monday = LAST_COMPLETE_SUNDAY - timedelta(days=6) - timedelta(weeks=_WEEKS - 1)

    with open_session() as session:
        for w in range(_WEEKS):
            monday = first_monday + timedelta(weeks=w)
            for offset, sport, minutes, km, load in _WEEK_TEMPLATE:
                day = monday + timedelta(days=offset)
                started = datetime(day.year, day.month, day.day, 7, 30, tzinfo=UTC)
                raw_id = next(ids)
                act_id = next(ids)
                session.add(
                    RawActivity(
                        id=raw_id,
                        provider="garmin",
                        provider_activity_id=f"g{str(raw_id)[:8]}",
                        raw_data={},
                        generated_by="corpus",
                        ingested_at=_FIXED_TS,
                        processed=True,
                    )
                )
                session.flush()
                session.add(
                    ActivityResult(
                        id=act_id,
                        raw_activity_id=raw_id,
                        sport_type=sport,
                        started_at=started,
                        duration_minutes=minutes,
                        distance_km=km,
                        load_score=load,
                        data_tier="full",
                        generated_by="corpus",
                        created_at=_FIXED_TS,
                        updated_at=_FIXED_TS,
                    )
                )
                session.flush()

        # Wellness: 35 days of HRV / resting-HR / sleep ending the last Sunday.
        start = LAST_COMPLETE_SUNDAY - timedelta(days=34)
        for i in range(35):
            obs_date = start + timedelta(days=i)
            # Deterministic gentle wave — no randomness.
            hrv = 64.0 + (i % 7) - 3
            rhr = 48.0 + (i % 5) - 2
            sleep_h = 7.5 + ((i % 3) - 1) * 0.5
            for metric, value, unit in (
                (WellnessMetric.OVERNIGHT_HRV, hrv, "ms"),
                (WellnessMetric.RESTING_HR, rhr, "bpm"),
                (WellnessMetric.SLEEP_DURATION, sleep_h, "h"),
            ):
                session.add(
                    WellnessObservation(
                        date=obs_date,
                        metric=metric,
                        value=value,
                        unit=unit,
                        status=WellnessStatus.OBSERVED,
                        source_kind=WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
                        evidence_tier=WellnessEvidenceTier.PRIMARY_OBSERVED,
                        quality={},
                        source_endpoint="corpus",
                    )
                )
