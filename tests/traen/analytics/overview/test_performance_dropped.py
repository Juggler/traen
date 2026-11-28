"""``athlete_overview``'s performance section counts the runs a curve left out for an artefact,
and the runs with an effort dropped as faster than world-record pace, from the curve's own
counts, never from a number parsed out of its messages (D-2), each only when there is one."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics.duration_curve import DurationCurveResult
from traen.analytics.overview.collect import collect
from traen.analytics.overview.models import OverviewDepth
from traen.analytics.overview.prepare import prepare
from traen.analytics.overview.sections_training import performance
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.timezone import use_athlete_zone

UTC = dt.timezone.utc
CLOCK = dt.datetime(2026, 11, 25, 18, 0, tzinfo=UTC)


def test_the_runs_left_out_are_the_curves_artefact_count():
    """A window holding a 400 m effort dropped as faster than world-record pace carried a dated
    message, and its leading number was the year: the section printed "2026 2026"."""
    aid = provision_user(f"github|perf-dropped-{uuid.uuid4().hex[:8]}")
    with use_athlete_zone(UTC), time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        add_activity(s, CLOCK - dt.timedelta(days=3), sport=SportType.RUN, minutes=40, generated_by="test")
        data = collect(s, curves=False)
        prep = prepare(data)
        label = data.curve_windows[0].label
        curve = DurationCurveResult(
            sport="run",
            rows=[{"anchor": "5km", "best_time": "25:00", "source_date": "2026-11-22"}],
            coverage="3 run activities with peak efforts",
            sanity_messages=[
                "2026-11-20 400m effort dropped: faster than world-record pace",
                "1 run activity with a GPS speed spike or a flagged sensor artefact left out of the curve",
            ],
            artefacts=1,
            too_fast=1,
        )
        body = performance(data.model_copy(update={"curves": {("run", label): curve}}), prep, OverviewDepth()).body
    (line,) = [ln for ln in body.splitlines() if ln.startswith("runs left out of the curve")]
    assert line.endswith(f": {label} 1")


@pytest.mark.parametrize(("artefacts", "too_fast"), [(1, 1), (0, 2), (3, 0), (0, 0)])
def test_the_section_says_what_the_curve_left_out_each_only_when_there_is_one(artefacts, too_fast):
    """Counting the artefacts alone (the first fix of D-2) left the efforts dropped as faster than
    world-record pace unsaid: a window with one such run printed nothing about it."""
    aid = provision_user(f"github|perf-dropped-{uuid.uuid4().hex[:8]}")
    with use_athlete_zone(UTC), time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        add_activity(s, CLOCK - dt.timedelta(days=3), sport=SportType.RUN, minutes=40, generated_by="test")
        data = collect(s, curves=False)
        prep = prepare(data)
        label = data.curve_windows[0].label
        curve = DurationCurveResult(
            sport="run",
            rows=[{"anchor": "5km", "best_time": "25:00", "source_date": "2026-11-22"}],
            coverage="3 run activities with peak efforts",
            artefacts=artefacts,
            too_fast=too_fast,
        )
        body = performance(data.model_copy(update={"curves": {("run", label): curve}}), prep, OverviewDepth()).body
    left_out = [ln for ln in body.splitlines() if ln.startswith("runs left out of the curve")]
    dropped = [ln for ln in body.splitlines() if ln.startswith("runs with an effort dropped")]
    assert left_out == ([f"runs left out of the curve for a GPS speed spike or sensor artefact: {label} {artefacts}"]
                        if artefacts else [])
    assert dropped == ([f"runs with an effort dropped as faster than world-record pace: {label} {too_fast}"]
                       if too_fast else [])
