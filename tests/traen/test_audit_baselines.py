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
    assert (run.last_day, run.last_minutes) == (dt.date(2026, 6, 28), 60.0)


def test_the_last_session_is_on_record_at_any_age_and_of_one_day_the_longest():
    """The spike check's info names the last run when the 30 days hold none (D243): one older than any window."""
    acts = [_act("run", dt.date(2025, 9, 2), 40), _act("run", dt.date(2025, 9, 2), 75),
            _act("run", dt.date(2025, 3, 1), 90)]
    run = compute_baselines(acts, end_date=_END, sports=["run"])["run"]
    assert run.longest_minutes_30d is None
    assert (run.last_day, run.last_minutes) == (dt.date(2025, 9, 2), 75.0)


def test_a_past_week_names_the_last_run_before_it_not_one_inside_or_after_it():
    """A past audited week (end_date the Sunday before it) with runs inside and after it and none in the 30 days
    before: the last run is the one before the window (D243)."""
    acts = [_act("run", dt.date(2026, 4, 20), 50), _act("run", dt.date(2026, 7, 1), 30),
            _act("run", dt.date(2026, 7, 20), 90)]
    run = compute_baselines(acts, end_date=_END, sports=["run"])["run"]
    assert run.longest_minutes_30d is None
    assert (run.last_day, run.last_minutes) == (dt.date(2026, 4, 20), 50.0)


def test_a_run_of_0_minutes_is_never_the_last_run():
    acts = [_act("run", dt.date(2026, 3, 2), 45), _act("run", dt.date(2026, 4, 1), 0)]
    run = compute_baselines(acts, end_date=_END, sports=["run"])["run"]
    assert (run.last_day, run.last_minutes) == (dt.date(2026, 3, 2), 45.0)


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
    assert (bike.last_day, bike.last_minutes) == (None, None)
    assert bike.weekly_minutes_52w == []
