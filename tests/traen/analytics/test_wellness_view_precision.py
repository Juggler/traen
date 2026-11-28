"""A served wellness figure keeps the precision its metric needs.

The view rounds its rolling means and its window summary for the reader. One decimal suits
minutes, beats and points, and destroys the one 0-1 ratio it serves: a week of sleep
efficiency between 0.95 and 0.98 read as a 7-day mean of 1.0, and its window as mean 1.0,
stddev 0.0, beside a latest value printed to sixteen digits. These drive the real entry point
(`get_wellness_view`) against seeded rows.
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.wellness_view import get_wellness_view
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import METRIC_ATTRIBUTES, WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.session import get_engine, session_scope

END = dt.date(2026, 3, 20)
DAYS = 14
#: Four nights repeating: a sleeper who is never quite at the ratio's 1.0 ceiling.
EFFICIENCIES = (0.95, 0.96, 0.97, 0.98)


def _seed(s) -> None:
    metric = WellnessMetric.SLEEP_EFFICIENCY
    unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
    for back in range(DAYS + 40):
        s.add(WellnessObservation(
            date=END - dt.timedelta(days=back), metric=metric, value=EFFICIENCIES[back % len(EFFICIENCIES)],
            unit=unit, status=WellnessStatus.OBSERVED, source_kind=source_kind, evidence_tier=evidence_tier,
            quality={"confidence": "high"}, source_endpoint="test",
        ))


@pytest.fixture
def view():
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _seed(s)
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            return get_wellness_view(s, days=DAYS, metrics=["sleep_efficiency"], end_date=END, today=END)
    finally:
        engine.dispose()


def test_the_window_summary_of_a_ratio_keeps_its_spread(view):
    summary = view.summary["sleep_efficiency_ratio"]
    assert summary["mean"] == pytest.approx(0.964, abs=0.001)
    assert summary["max"] == pytest.approx(0.98)
    assert summary["stddev"] > 0


def test_the_rolling_means_of_a_ratio_are_not_rounded_to_the_ceiling(view):
    last = view.days[-1].baselines["sleep_efficiency"]
    assert last.rolling_7d_mean == pytest.approx(0.963, abs=0.001)
    assert last.rolling_3d_mean < 0.98
    # The medians a band is read against keep the same precision.
    assert last.chronic_median == pytest.approx(0.965, abs=0.001)
