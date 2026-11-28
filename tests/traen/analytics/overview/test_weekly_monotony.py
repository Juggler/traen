"""``athlete_overview``'s weekly table gives Foster's monotony and strain for ended weeks only
(E-S136, WORKLOG D176): the running week's mean and SD say nothing about a week."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics.overview.collect import collect
from traen.analytics.overview.models import OverviewDepth
from traen.analytics.overview.prepare import period_totals, prepare
from traen.analytics.overview.sections_training import weekly
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.timezone import use_athlete_zone

UTC = dt.timezone.utc
#: A Wednesday: the week of 2026-11-23 is running, the week of 2026-11-16 has ended.
CLOCK = dt.datetime(2026, 11, 25, 18, 0, tzinfo=UTC)
LAST_MONDAY = dt.date(2026, 11, 16)
LOADS = (100.0, 0.0, 50.0, 0.0, 100.0, 0.0, 50.0)


@pytest.fixture
def athlete():
    aid = provision_user(f"github|weekly-mono-{uuid.uuid4().hex[:8]}")
    with use_athlete_zone(UTC), time_machine.travel(CLOCK, tick=False):
        with use_athlete(aid), open_session() as s:
            days = [(LAST_MONDAY + dt.timedelta(days=i), load) for i, load in enumerate(LOADS) if load]
            days += [(dt.date(2026, 11, 23), 80.0), (dt.date(2026, 11, 24), 20.0)]
            for day, load in days:
                add_activity(s, dt.datetime.combine(day, dt.time(10), tzinfo=UTC), sport=SportType.STRENGTH,
                             minutes=45, processed=False, generated_by="test", load_score=load)
        yield aid


def test_only_the_ended_week_has_monotony_and_strain(athlete):
    with use_athlete_zone(UTC), time_machine.travel(CLOCK, tick=False):
        with use_athlete(athlete), open_session() as s:
            data = collect(s)
            prep = prepare(data)
            body = weekly(data, prep, OverviewDepth()).body
            ended = period_totals(data, prep, label="w47", start=LAST_MONDAY,
                                  end=LAST_MONDAY + dt.timedelta(days=6), with_monotony=True)
    # Loads 100, 0, 50, 0, 100, 0, 50 (kept as stored): mean 42.86 / pstdev 41.65 = 1.029.
    assert ended.fixed_load == 300.0
    assert ended.monotony == pytest.approx(1.029, abs=1e-3)
    header, *rows = [line.split("\t") for line in body.split("\n")[1:]]
    by_week = {row[0]: dict(zip(header, row)) for row in rows}
    assert (by_week["2026-W47"]["mono"], by_week["2026-W47"]["strain"]) == ("1", "309")  # r1(1.029)
    assert (by_week["2026-W48"]["mono"], by_week["2026-W48"]["strain"]) == ("", "")
