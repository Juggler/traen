"""Ten synthetic years for the Years cards and the overview's yearly table, on a far calendar.

The athlete lives on Pacific/Kiritimati (UTC+14), so the athlete's New Year falls on the UTC
morning of 31 December: a session at 00:30 on their 1 January is stored on the UTC 31 December,
and belongs to the new year. Today is Tuesday 2026-09-29 at midday there.

- 2016 to 2018: the athlete's own log, imported (``raw_data.source`` "import", ``load_basis``
  duration): a run and a swim with a distance, strength and other with none, on the 15th of each
  month. Their load is the flat per-hour fallback.
- 2019 on: recorded sessions on the 10th and 20th of each month, a run, a ride and a swim with a
  distance and a measured basis, and strength with none, through today.
- Two sessions either side of the far New Year 2019/2020.

Every value is invented. Not a test module: it defines no ``test_*``.
"""
from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

from traen.db.models import ActivityResult, RawActivity
from traen.enums import LoadBasis, SportType

FAR = ZoneInfo("Pacific/Kiritimati")
TODAY = dt.date(2026, 9, 29)
CLOCK = dt.datetime(2026, 9, 29, 12, 0, tzinfo=FAR)
FIRST_YEAR = 2016
IMPORTED_YEARS = (2016, 2017, 2018)
#: The far New Year's two sessions: 23:30 on 31 December 2019 and 00:30 on 1 January 2020, local.
OLD_YEAR_EVE = dt.datetime(2019, 12, 31, 23, 30, tzinfo=FAR)
NEW_YEAR_NIGHT = dt.datetime(2020, 1, 1, 0, 30, tzinfo=FAR)


def add(
    s, at: dt.datetime, sport: SportType, *, minutes: float, km: float | None, load: float | None,
    basis: LoadBasis | None, imported: bool = False,
) -> ActivityResult:
    """One activity started at the athlete's ``at``, stored as naive UTC."""
    raw = RawActivity(provider="manual" if imported else "t", provider_activity_id=uuid.uuid4().hex,
                      raw_data={"source": "import"} if imported else {}, generated_by="t")
    s.add(raw)
    s.flush()
    row = ActivityResult(
        raw_activity_id=raw.id, sport_type=sport, started_at=at.astimezone(dt.UTC).replace(tzinfo=None),
        duration_minutes=minutes, distance_km=km, load_score=load, load_basis=basis, generated_by="t",
    )
    s.add(row)
    return row


def seed_years(s) -> None:
    for year in IMPORTED_YEARS:
        for month in range(1, 13):
            at = dt.datetime(year, month, 15, 7, 0, tzinfo=FAR)
            add(s, at, SportType.RUN, minutes=50 + month, km=10.0, load=35.0 * (50 + month) / 60,
                basis=LoadBasis.DURATION, imported=True)
            add(s, at.replace(hour=9), SportType.SWIM, minutes=45, km=2.2, load=26.3, basis=LoadBasis.DURATION,
                imported=True)
            add(s, at.replace(hour=18), SportType.STRENGTH, minutes=40, km=None, load=20.0,
                basis=LoadBasis.DURATION, imported=True)
            if month % 3 == 0:
                add(s, at.replace(hour=20), SportType.OTHER, minutes=30, km=None, load=7.5,
                    basis=LoadBasis.DURATION, imported=True)
    day = dt.date(2019, 1, 10)
    while day <= TODAY:
        if day.day in (10, 20):
            at = dt.datetime.combine(day, dt.time(7, 0), tzinfo=FAR)
            add(s, at, SportType.RUN, minutes=55, km=11.5 + day.month / 10, load=62.0, basis=LoadBasis.PACE)
            add(s, at.replace(hour=12), SportType.BIKE, minutes=95, km=41.0, load=88.0, basis=LoadBasis.POWER)
            add(s, at.replace(hour=17), SportType.SWIM, minutes=50, km=2.6, load=40.0, basis=LoadBasis.CSS)
            add(s, at.replace(hour=19), SportType.STRENGTH, minutes=35, km=None, load=24.0, basis=LoadBasis.RPE)
        day += dt.timedelta(days=1)
    add(s, OLD_YEAR_EVE, SportType.RUN, minutes=30, km=6.0, load=30.0, basis=LoadBasis.PACE)
    add(s, NEW_YEAR_NIGHT, SportType.RUN, minutes=40, km=8.0, load=40.0, basis=LoadBasis.PACE)
    s.flush()
