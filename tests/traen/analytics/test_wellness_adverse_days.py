"""The adverse wellness day, on the store (m007 finding F-1).

``execution_flags.adverse_wellness_days`` is the one reading behind the headroom gate (and was
behind the load watch's persistent-fatigue sign until the load watch went with the in-app
agents, 2026-10-29). These tests store wellness rows and read the verdicts back through the
product's own entry points — ``get_week_summary``, ``build_execution_flags`` — so the claim is
checked where it is stored, not in a model of it.

- Ordinary nights beyond the band are noise, even when every channel has one on the same night:
  no adverse day, so the headroom gate stays open. Before F-1 each such
  night was an adverse day, and the gate never opened.
- A sustained shift on two independent channels (resting HR up, HRV down) is a pattern: adverse
  days carrying both channels' flags, headroom withheld.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tests.traen.adherence_fixtures import seed_done_reps
from traen.analytics.execution_flags import adverse_wellness_days, build_execution_flags
from traen.analytics.week import get_week_summary
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.timezone import athlete_today

#: Each metric's level and two step sizes. Every 7-day stretch of the cycle below sums to zero,
#: so a 7-day mean sits exactly on the athlete's level, while the larger step is one night beyond
#: the band: 1.35 robust SD (the chronic MAD is the smaller step), or 1.2 where the metric's
#: spread floor is wider than that (``wellness_view.SPREAD_FLOORS``: stress, Body Battery high).
#: Body Battery moves by 6 and 12: a 6-point dip is an ordinary day against its floor.
LEVELS = {
    WellnessMetric.RESTING_HR: (42.0, 1.0, 2.0),
    WellnessMetric.SLEEP_DURATION: (470.0, 30.0, 60.0),
    WellnessMetric.SLEEP_SCORE: (84.0, 3.0, 6.0),
    WellnessMetric.STRESS_SCORE: (26.0, 3.0, 6.0),
    WellnessMetric.BODY_BATTERY_HIGH: (88.0, 6.0, 12.0),
    WellnessMetric.BODY_BATTERY_LOW: (26.0, 6.0, 12.0),
    WellnessMetric.OVERNIGHT_HRV: (62.0, 4.0, 8.0),
}
#: The cycle in units of the steps: 0, +small, -small, 0, +large, -large, 0. The large step
#: lands in each metric's ADVERSE direction on the same night — a bad night on every channel.
CYCLE = (0, 1, -1, 0, 2, -2, 0)
ADVERSE_SIGN = {
    WellnessMetric.RESTING_HR: 1, WellnessMetric.STRESS_SCORE: 1,
    WellnessMetric.SLEEP_DURATION: -1, WellnessMetric.SLEEP_SCORE: -1, WellnessMetric.BODY_BATTERY_HIGH: -1,
    WellnessMetric.BODY_BATTERY_LOW: -1, WellnessMetric.OVERNIGHT_HRV: -1,
}
HISTORY_DAYS = 84
SHIFT_DAYS = 14


def _value(metric: WellnessMetric, index: int) -> float:
    level, small, large = LEVELS[metric]
    step = CYCLE[index % len(CYCLE)]
    size = {0: 0.0, 1: small, -1: -small, 2: large, -2: -large}[step]
    return level + ADVERSE_SIGN[metric] * size


def _store(aid, as_of: dt.date, *, shifted: bool) -> None:
    """``HISTORY_DAYS`` of the cycle ending ``as_of``; with ``shifted``, the last ``SHIFT_DAYS``
    carry resting HR 4 bpm up and HRV 25 % down — two independent channels, persistently."""
    first = as_of - dt.timedelta(days=HISTORY_DAYS - 1)
    with use_athlete(aid), open_session() as s:
        for index in range(HISTORY_DAYS):
            day = first + dt.timedelta(days=index)
            late = shifted and index >= HISTORY_DAYS - SHIFT_DAYS
            for metric in LEVELS:
                value = _value(metric, index)
                if late and metric is WellnessMetric.RESTING_HR:
                    value += 4.0
                if late and metric is WellnessMetric.OVERNIGHT_HRV:
                    value = round(value * math.exp(-0.29))
                unit, source_kind, tier = METRIC_ATTRIBUTES[metric]
                s.add(WellnessObservation(
                    date=day, metric=metric, value=value, unit=unit, status=WellnessStatus.OBSERVED,
                    source_kind=source_kind, evidence_tier=tier, quality={"confidence": "high"},
                    source_endpoint="test",
                ))


def _headroom_sessions(aid, as_of: dt.date) -> None:
    """Four planned bike sessions in two ISO weeks, each beating its power targets at low RPE: the
    execution half of ``headroom_candidate`` holds, so only wellness decides it."""
    with use_athlete(aid):
        seed_done_reps(
            [as_of - dt.timedelta(days=back) for back in (3, 5, 10, 12)], [0.05] * 4,  # each rep 5 % over
            minutes=60, provider="test", workout_rpe=30, intensity_ratio=0.85,  # the watch's 3 (OD-1)
            session_intent={"primary": "threshold", "structure": "intervals", "work_intensity_basis": "avg_power/ftp"},
        )


def _window_flags(aid, as_of: dt.date) -> list:
    """Every week-summary wellness flag in the 28 days ending ``as_of``."""
    start = as_of - dt.timedelta(days=27)
    labels = sorted({f"{d.isocalendar()[0]}-W{d.isocalendar()[1]:02d}"
                     for d in (start + dt.timedelta(days=k) for k in range(28))})
    with use_athlete(aid), open_session() as s:
        return [f for label in labels for f in get_week_summary(s, label).wellness_flags if start <= f.date <= as_of]


@pytest.fixture
def aid(seed_coach_db):
    seed_coach_db()
    return DEFAULT_ATHLETE_ID


@pytest.fixture
def as_of(aid) -> dt.date:
    """Last week's Sunday, so the 14-day shift fills two whole ISO weeks on any weekday."""
    with use_athlete(aid):
        today = athlete_today()
    return today - dt.timedelta(days=today.weekday() + 1)


def test_bad_nights_on_every_channel_are_noise_and_the_headroom_gate_opens(aid, as_of):
    _store(aid, as_of, shifted=False)
    _headroom_sessions(aid, as_of)
    flags = _window_flags(aid, as_of)

    # The noise is there: a night beyond the band, in its adverse direction, on every channel —
    # each of which used to make an adverse day on its own.
    nights = {(f.metric, f.date) for f in flags if f.basis == "daily_point"
              and f.level.startswith("high" if f.metric in ("resting_hr", "stress_score") else "low")}
    assert {m for m, _ in nights} >= {"resting_hr", "sleep_duration", "sleep_score", "stress_score",
                                      "body_battery_high", "body_battery_low"}
    assert len({d for _, d in nights}) >= 4
    # ...and it never persists: no 7-day mean leaves the band, no HRV concern, no adverse day.
    assert [f for f in flags if f.basis != "daily_point"] == []
    assert adverse_wellness_days(flags) == {}

    with use_athlete(aid), open_session() as s:
        result = build_execution_flags(s, as_of=as_of)
    assert "headroom_candidate" in {f.flag for f in result.flags}


def test_two_channels_persistently_off_are_adverse_days_and_withhold_headroom(aid, as_of):
    _store(aid, as_of, shifted=True)
    _headroom_sessions(aid, as_of)
    flags = _window_flags(aid, as_of)

    days = adverse_wellness_days(flags)
    assert len(days) >= 4
    for day_flags in days.values():  # each adverse day carries both channels' persistent flags
        assert {f.basis for f in day_flags} == {"7d_mean", "hrv_7d_trend"}
        assert {f.metric for f in day_flags if f.basis == "7d_mean"} == {"resting_hr"}

    with use_athlete(aid), open_session() as s:
        result = build_execution_flags(s, as_of=as_of)
    assert "headroom_candidate" not in {f.flag for f in result.flags}
