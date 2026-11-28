"""Foster's monotony and strain are one rule (``monotony.monotony_strain``, E-S136): the executed
load rows, the overview's weeks and the audit's planned week read the same function, strain
on the unrounded monotony, rounded only where it is shown.

Loads 100, 0, 100, 0, 100, 0, 100: monotony 57.14 ÷ 49.49 = 1.1547 (shown 1.2), strain
400 × 1.1547 = 461.9. The load rows and the planned week multiplied by the rounded 1.2 and
read 480.0, while the overview multiplied by the unrounded one, so ``training_load`` and
``athlete_overview`` disagreed about the same week by 3.9 %.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.recovery import build_recovery_section
from traen.analytics.load import get_load_history
from traen.analytics.monotony import monotony_strain
from traen.analytics.overview.collect import collect
from traen.analytics.overview.models import OverviewDepth
from traen.analytics.overview.prepare import period_totals, prepare
from traen.analytics.overview.sections_training import weekly
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import LoadBasis, SportType
from traen.timezone import use_athlete_zone

UTC = dt.timezone.utc
MONDAY = dt.date(2026, 11, 16)  # 2026-W47, ended by the clock below
CLOCK = dt.datetime(2026, 11, 25, 18, 0, tzinfo=UTC)
LOADS = (100.0, 0.0, 100.0, 0.0, 100.0, 0.0, 100.0)
MONOTONY, STRAIN = 1.1547005, 461.8802154
#: One session and six rest days: monotony 1/sqrt(6) = 0.408 (shown 0.4), strain 40.8, never the
#: 100 x 0.4 = 40.0 the rounded monotony gave (the science post review's case).
SINGLE = (100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
WEEKS = [
    # loads, the shown (monotony, strain), the unrounded pair, the overview's cells
    (LOADS, (1.2, 461.9), (MONOTONY, STRAIN), ("1.2", "462")),
    (SINGLE, (0.4, 40.8), (0.4082483, 40.8248290), ("0.4", "41")),
]


def test_the_rule_is_unrounded():
    assert monotony_strain(LOADS) == (pytest.approx(MONOTONY), pytest.approx(STRAIN))
    assert monotony_strain((50.0,) * 7) == (None, None)  # days that do not differ
    assert monotony_strain((50.0,)) == (None, None)


@pytest.mark.parametrize(("loads", "shown", "unrounded", "cells"), WEEKS)
def test_the_planned_week_reads_the_rule(loads, shown, unrounded, cells):
    week = parse_week_text(week_yaml("2026-W47", []))
    daily = {MONDAY + dt.timedelta(days=i): load for i, load in enumerate(loads)}
    section = build_recovery_section(week=week, prev_week=week_before(week), daily_tss=daily)
    assert (section.planned_monotony, section.planned_strain) == shown


@pytest.mark.parametrize(("loads", "shown", "unrounded", "cells"), WEEKS)
def test_the_executed_rows_and_the_overview_read_the_same_week_alike(loads, shown, unrounded, cells):
    aid = provision_user(f"github|monotony-{uuid.uuid4().hex[:8]}")
    with use_athlete_zone(UTC), time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        for i, load in enumerate(loads):
            if load:
                add_activity(s, dt.datetime.combine(MONDAY + dt.timedelta(days=i), dt.time(10), tzinfo=UTC),
                             sport=SportType.STRENGTH, minutes=45, generated_by="test", load_score=load,
                             load_basis=LoadBasis.EXPLICIT)
        s.flush()
        history = get_load_history(s, granularity="week", periods=2, end_date=CLOCK.date())
        data = collect(s, curves=False)
        prep = prepare(data)
        ended = period_totals(data, prep, label="w47", start=MONDAY, end=MONDAY + dt.timedelta(days=6),
                              with_monotony=True)
        body = weekly(data, prep, OverviewDepth()).body
    row = next(r for r in history.rows if r["period"].startswith(MONDAY.isoformat()))
    assert (row["monotony"], row["strain"]) == shown
    assert (ended.monotony, ended.strain) == (pytest.approx(unrounded[0]), pytest.approx(unrounded[1]))
    header, *rows = [line.split("\t") for line in body.split("\n")[1:]]
    printed = {r[0]: dict(zip(header, r)) for r in rows}["2026-W47"]
    assert (printed["mono"], printed["strain"]) == cells
