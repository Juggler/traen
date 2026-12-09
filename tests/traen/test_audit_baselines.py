"""compute_baselines — per-sport executed-history aggregations."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from traen.analytics.audit.baselines import compute_baselines
from traen.enums import SportType

# end_date is the Sunday before the audited week's Monday.
_END = dt.date(2026, 6, 28)


def _act(sport: str, day: dt.date, minutes: int, load: float = 50.0):
    return SimpleNamespace(
        sport_type=SportType(sport),
        started_at=dt.datetime.combine(day, dt.time(8), tzinfo=dt.timezone.utc),
        duration_minutes=minutes,
        load_score=load,
        distance_km=None,
        distance_meters=None,
    )


def _four_june_runs():
    return [
        _act("run", dt.date(2026, 6, 2), 60),
        _act("run", dt.date(2026, 6, 9), 60),
        _act("run", dt.date(2026, 6, 16), 60),
        _act("run", dt.date(2026, 6, 28), 60),
    ]


def test_28d_weekly_averages_window_edges():
    acts = _four_june_runs() + [
        _act("run", dt.date(2026, 5, 31), 90),  # day before the 28d window (starts 06-01)
        _act("run", dt.date(2026, 6, 29), 999),  # after end_date — excluded everywhere
    ]
    out = compute_baselines(acts, end_date=_END, sports=["run"])
    run = out["run"]
    assert run.weekly_avg_minutes_28d == 60.0  # 240 min / 4 weeks
    assert run.weekly_avg_load_28d == 50.0  # 200 / 4


def test_longest_session_windows():
    acts = _four_june_runs() + [_act("run", dt.date(2026, 4, 15), 100)]
    run = compute_baselines(acts, end_date=_END, sports=["run"])["run"]
    assert run.longest_minutes_30d == 60.0
    assert run.longest_minutes_90d == 100.0


def test_weekly_series_buckets_mon_sun_oldest_first():
    acts = _four_june_runs()
    run = compute_baselines(acts, end_date=_END, sports=["run"])["run"]
    series = run.weekly_minutes_52w
    assert len(series) <= 52
    # Newest bucket is the week 2026-06-22..28 (contains the 06-28 run).
    assert series[-1] == 60.0
    assert series[-2] == 60.0  # week of 06-15..21
    assert sum(series) == 240.0
    # Leading all-zero weeks before the first activity are trimmed.
    assert series[0] > 0.0


def test_sport_with_no_history():
    out = compute_baselines(_four_june_runs(), end_date=_END, sports=["run", "bike"])
    bike = out["bike"]
    assert bike.weekly_avg_minutes_28d == 0.0
    assert bike.longest_minutes_30d is None
    assert bike.longest_minutes_90d is None
    assert bike.weekly_minutes_52w == []
