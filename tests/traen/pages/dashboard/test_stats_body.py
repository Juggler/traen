"""HRV, resting heart rate, sleep and weight, on Tue 2026-09-29.

Each night is a point; the bold line is a 7-day figure, the wellness read's rolling mean, and the
baseline is the reference a 7-day figure is read against, the read's median of the 28 nights before
the seven. Weight is readings only, with no line bridging them (``DESIGN.md``'s chart rule 8). The
number a card leads with is the Profile's too (``BodyFigure``).
"""
from __future__ import annotations

import datetime as dt
from unittest.mock import Mock

import pytest
import time_machine

from tests.traen.dashboard_plots import trend_points
from tests.traen.pages.dashboard.stats_seed import CLOCK, TODAY, add_wellness, option, snapshot
from traen.analytics import wellness_view
from traen.db.models import WellnessMetric
from traen.db.session import open_session
from traen.pages.dashboard._text import no_data


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _seed_nights(metric: WellnessMetric, value, *, days: int = 60, first_back: int = 0) -> None:
    """``value(back)`` on each of the ``days`` nights back from ``first_back``."""
    with open_session() as s:
        for back in range(first_back, first_back + days):
            add_wellness(s, TODAY - dt.timedelta(days=back), metric, value(back))


def _by_day(points) -> dict[dt.date, float | None]:
    return {p.date: p.value for p in points}


def _along(plot, series) -> dict[dt.date, float | None]:
    """An average's or a baseline's values by the night they ride with."""
    return {p.date: value for p, value in zip(trend_points(plot), series, strict=True)}


# ── well.hrv ─────────────────────────────────────────────────────────────────


def test_hrv_is_each_night_traens_own_7_day_mean_and_the_baseline():
    """The bold line is the mean of the athlete's own nights, the figure the coach reads. The watch's own
    7-day average stands beside them in the mirror, its method not disclosed, and is never read (WORKLOG
    D130, E-S86)."""
    _seed_nights(WellnessMetric.OVERNIGHT_HRV, lambda back: 50.0 + back % 3)
    _seed_nights(WellnessMetric.HRV_7DAY_AVG, lambda back: 90.0)
    card = option(snapshot(), "well.hrv")
    plot = card.plot
    assert plot.kind == "trend" and plot.unit == "ms" and not plot.sparse
    assert (plot.start, plot.end) == (TODAY - dt.timedelta(days=89), TODAY)
    assert len(trend_points(plot)) == 90 and trend_points(plot)[-1].date == TODAY
    nights = _by_day(trend_points(plot))
    assert nights[TODAY] == 50.0
    assert nights[TODAY - dt.timedelta(days=61)] is None  # before the first night: a gap
    averages = _along(plot, plot.averages)
    assert averages[TODAY] == 50.9  # of 50, 51, 52, 50, 51, 52 and 50, to one decimal as the read gives it
    # Five nights of the seven, the read's floor: the fifth night has a mean, the fourth none.
    assert averages[TODAY - dt.timedelta(days=55)] is not None and averages[TODAY - dt.timedelta(days=56)] is None
    assert plot.baselines is not None and _along(plot, plot.baselines)[TODAY] == pytest.approx(51.0, abs=0.5)
    assert (card.value, card.unit, card.caption) == ("51", "ms", "7-day mean")
    assert card.takeaway == "Last night 50 ms, baseline 51 ms."


@pytest.mark.parametrize(("nights", "value", "caption", "row"), [
    # The watch lay off last night: the week to the newest night, dated by it.
    ([(1, 14, 60.0)], "60", "7-day mean, Mon 28 Sep", ("HRV, 7 nights", dt.date(2026, 9, 28))),
    # Four nights of last night's seven are too few for a mean; one of that week's earlier nights has it.
    ([(0, 1, 90.0), (4, 7, 60.0)], "60", "7-day mean, Fri 25 Sep", ("HRV, 7 nights", dt.date(2026, 9, 25))),
    # Back after a break: a mean from before it never stands for the night after it.
    ([(0, 1, 90.0), (10, 14, 60.0)], "90", "Last night", ("HRV", TODAY)),
], ids=["last-night-missing", "too-few-to-last-night", "after-a-break"])
def test_the_number_is_the_newest_7_day_mean_of_the_week_and_the_profile_shows_the_same(nights, value, caption, row):
    """``nights``: (nights back to the newest, how many, their value)."""
    for first_back, days, hrv in nights:
        _seed_nights(WellnessMetric.OVERNIGHT_HRV, lambda back, hrv=hrv: hrv, days=days, first_back=first_back)
    snap = snapshot()
    card = option(snap, "well.hrv")
    assert (card.value, card.caption) == (value, caption)
    (shown,) = snap.profile.body
    assert (shown.value, shown.unit, (shown.label, shown.on)) == (value, "ms", row)


def test_with_too_few_nights_for_a_mean_the_number_is_the_latest_night():
    _seed_nights(WellnessMetric.OVERNIGHT_HRV, lambda back: 48.0, days=3, first_back=2)
    card = option(snapshot(), "well.hrv")
    assert card.plot.averages is None and card.plot.baselines is None
    assert (card.value, card.caption) == ("48", "Sun 27 Sep")
    assert card.takeaway == "48 ms on Sun 27 Sep, the mean of 3 nights is 48 ms."


def test_hrv_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "well.hrv")
    assert card.plot is None and card.takeaway == no_data("HRV")


# ── well.rhr ─────────────────────────────────────────────────────────────────


def test_resting_hr_is_each_night_a_computed_7_day_mean_and_the_baseline():
    _seed_nights(WellnessMetric.RESTING_HR, lambda back: 50.0 if back else 57.0)
    card = option(snapshot(), "well.rhr")
    plot = card.plot
    assert plot.unit == "bpm" and len(trend_points(plot)) == 90
    assert _by_day(trend_points(plot))[TODAY] == 57.0
    assert _along(plot, plot.averages)[TODAY] == 51.0  # (6 × 50 + 57) / 7
    assert _along(plot, plot.averages)[TODAY - dt.timedelta(days=1)] == 50.0
    assert _along(plot, plot.baselines)[TODAY] == 50.0
    assert (card.value, card.unit, card.caption) == ("51", "bpm", "7-day mean")
    assert card.takeaway == "Last night 57 bpm, baseline 50 bpm."


def test_the_7_day_line_is_drawn_against_the_reference_today_reads_it_on():
    """Resting HR up to 56 bpm for the last 16 nights, 50 before. Today reads the 7-day mean against
    the 28 nights before its seven (median 50): above the range. The card's baseline is that reference,
    so its bold line stands above the dashed one as Today says. It was the night's own reference, the
    28 nights to the one before, whose median had already risen to 56: the 7-day line sat on the
    baseline while Today said it was above (PR 1's review)."""
    from traen.pages.dashboard.readiness import build_readiness

    _seed_nights(WellnessMetric.RESTING_HR, lambda back: 56.0 if back < 16 else 50.0)
    card = option(snapshot(), "well.rhr")
    plot = card.plot
    assert _along(plot, plot.averages)[TODAY] == 56.0
    assert _along(plot, plot.baselines)[TODAY] == 50.0
    assert card.takeaway == "Last night 56 bpm, baseline 50 bpm."
    with open_session() as s:
        today = build_readiness(s, as_of=TODAY)
    assert "Resting HR: 7-day average above your usual range." in today.summary


def test_a_7_day_mean_needs_most_of_a_week_and_a_gap_stays_a_gap():
    """Five nights of seven, the read's own floor for a 7-day figure."""
    with open_session() as s:
        for back in (0, 1, 2, 3):  # four nights
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.RESTING_HR, 50.0)
    plot = option(snapshot(), "well.rhr").plot
    assert plot.averages is None
    with open_session() as s:
        add_wellness(s, TODAY - dt.timedelta(days=4), WellnessMetric.RESTING_HR, 50.0)
    plot = option(snapshot(), "well.rhr").plot
    means = _along(plot, plot.averages)
    assert means[TODAY] == 50.0 and means[TODAY - dt.timedelta(days=1)] is None


# ── well.sleep ───────────────────────────────────────────────────────────────


def test_sleep_is_hours_per_night_with_a_computed_7_day_mean_the_baseline_and_no_score():
    _seed_nights(WellnessMetric.SLEEP_DURATION, lambda back: 450.0 if back else 408.0)
    _seed_nights(WellnessMetric.SLEEP_SCORE, lambda back: 80.0)
    card = option(snapshot(), "well.sleep")
    plot = card.plot
    assert plot.unit == "h"
    assert _along(plot, plot.baselines)[TODAY] == 7.5
    assert _by_day(trend_points(plot))[TODAY] == 6.8
    assert _along(plot, plot.averages)[TODAY] == pytest.approx(444.0 / 60, abs=0.01)
    assert (card.value, card.unit, card.caption) == ("7:24", "h", "7-day mean")
    assert card.takeaway == "Last night 6:48 h, baseline 7:30 h."


def test_a_night_under_an_hour_reads_in_minutes():
    with open_session() as s:
        add_wellness(s, TODAY, WellnessMetric.SLEEP_DURATION, 45.0)
    card = option(snapshot(), "well.sleep")
    assert (card.value, card.unit, card.caption) == ("45", "min", "Last night")
    assert card.takeaway == "45 min, the only night in the last 3 months."


def test_sleep_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "well.sleep")
    assert card.plot is None and card.takeaway == no_data("sleep")


# ── well.weight ──────────────────────────────────────────────────────────────


def test_weight_is_sparse_readings_over_180_days():
    with open_session() as s:
        add_wellness(s, dt.date(2026, 9, 24), WellnessMetric.WEIGHT, 74.2)
        add_wellness(s, dt.date(2026, 6, 1), WellnessMetric.WEIGHT, 75.0)
        add_wellness(s, dt.date(2026, 3, 1), WellnessMetric.WEIGHT, 80.0)  # past 180 days: out
    card = option(snapshot(), "well.weight")
    plot = card.plot
    assert plot.kind == "trend" and plot.sparse and plot.unit == "kg"
    assert (plot.start, plot.end) == (TODAY - dt.timedelta(days=179), TODAY)
    readings = [(p.date, p.value) for p in trend_points(plot)]
    assert readings == [(dt.date(2026, 6, 1), 75.0), (dt.date(2026, 9, 24), 74.2)]
    assert plot.averages is None and plot.baselines is None
    assert (card.value, card.unit, card.caption) == ("74.2", "kg", "Latest reading, Thu 24 Sep")
    assert card.takeaway == "−0.8 kg over 2 readings in the last 6 months."


def test_one_weigh_in_agrees_with_its_noun():
    with open_session() as s:
        add_wellness(s, TODAY, WellnessMetric.WEIGHT, 74.2)
    card = option(snapshot(), "well.weight")
    assert card.caption == "Latest reading, today"
    assert card.takeaway == "1 reading in the last 6 months."


def test_weight_with_nothing_yet_is_one_option_with_no_plot():
    card = option(snapshot(), "well.weight")
    assert card.plot is None and card.takeaway == no_data("weight")


# ── what it costs ────────────────────────────────────────────────────────────


def test_the_body_cards_compute_baselines_for_their_three_metrics_only(monkeypatch):
    _seed_nights(WellnessMetric.OVERNIGHT_HRV, lambda back: 50.0)
    _seed_nights(WellnessMetric.STRESS_SCORE, lambda back: 30.0)
    baseline = Mock(wraps=wellness_view.compute_one_baseline)
    monkeypatch.setattr(wellness_view, "compute_one_baseline", baseline)
    snapshot()
    # HRV, resting HR and sleep, over 90 days, on the cards' one read. The stress row costs none.
    assert baseline.call_count == 3 * 90
