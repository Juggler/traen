"""Ramp section — per-sport planned volume beside history, and the running spike rule."""

from __future__ import annotations

import datetime as dt
import math

from tests.traen.audit_yaml import endurance_session, week_before, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.baselines import SportBaselines
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.forecast.models import SessionEstimate


def _week(sport: str, minutes: float, iso="2026-W28", workout_type=None, day="tue", sid="s_ramp000001"):
    wt = workout_type or {"run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[sport]
    text = week_yaml(iso, [endurance_session(sport=sport, day=day, minutes=minutes, workout_type=wt, sid=sid)])
    return parse_week_text(text)


def _baseline(sport: str, avg: float, longest_30d=None, last=None, series=None):
    return {
        sport: SportBaselines(
            sport=sport,
            weekly_avg_minutes_28d=avg,
            weekly_avg_load_28d=avg,
            longest_minutes_30d=longest_30d,
            last_day=last[0] if last else None,
            last_minutes=last[1] if last else None,
            weekly_minutes_52w=series or [],
        )
    }


def _estimates(week):
    return [(s, SessionEstimate(sport=s.sport, title=s.title, tss=50.0)) for s in week.sessions]


def _build(week, *, prev_week=None, baselines=None):
    return build_ramp_section(
        week=week,
        prev_week=prev_week or week_before(week),
        baselines=baselines or {},
        estimates=_estimates(week),
    )


def _codes(flags):
    return [f.code for f in flags]


def _against_prev(section, sport):
    row = next(s for s in section.sports if s.sport == sport)
    return row.planned_minutes, row.prev_week_minutes


def test_the_week_before_is_per_sport_context_a_number_and_raises_nothing():
    """The previous week's minutes stand beside the planned ones, and no ratio of the two is
    computed (E-S20, WORKLOG D227)."""
    prev = _week("run", 300, iso="2026-W27")
    # A 30-day longest run past the planned one, so the spike check has nothing to say.
    history = _baseline("run", 300.0, longest_30d=400.0)
    section, flags = _build(_week("run", 360), prev_week=prev, baselines=history)
    assert (_against_prev(section, "run"), flags) == ((360.0, 300.0), [])

    bike_prev = _week("bike", 300, iso="2026-W27")
    section, flags = _build(_week("bike", 360), prev_week=bike_prev)
    assert (_against_prev(section, "bike"), flags) == ((360.0, 300.0), [])
    section, _ = _build(_week("bike", 330))
    assert _against_prev(section, "bike") == (330.0, None)  # no previous week
    assert not {f for f in type(section.sports[0]).model_fields if "ratio" in f or "pct" in f}


def test_long_run_spike_rule():
    week = _week("run", 120, workout_type="long")
    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=80.0))
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert flag.severity == "warning"  # 1.5x > 1.3

    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=115.0))
    assert "LONG_RUN_SPIKE" not in _codes(flags)  # 1.04x

    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=110.0))
    assert "LONG_RUN_SPIKE" not in _codes(flags)  # 1.09x — still inside the 10% band


def test_long_run_spike_small_band_and_the_very_large_one():
    week = _week("run", 120, workout_type="long")
    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=105.0))
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert flag.severity == "warning"  # 1.14x in (1.10, 2.00]: one tier

    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=50.0))
    (flag,) = [f for f in flags if f.code == "LONG_RUN_SPIKE"]
    assert "over 100 % above it" in flag.message  # 2.4x > 2.0
    assert "redesign" not in flag.message  # the unsourced directive is gone (D176)


def _spike_flags(planned: float, longest_30d: float | None, last: tuple[dt.date, float] | None = None):
    week = _week("run", planned, workout_type="long")
    _, flags = _build(week, baselines=_baseline("run", 240.0, longest_30d=longest_30d, last=last))
    return [f for f in flags if f.code == "LONG_RUN_SPIKE"]


_SOURCE = ("(observational, and traumatic injuries rose too; adult runners with no problem at the start). "
           "Minutes are traen's proxy for it.")
#: The base rate and the share of injuries after runs that were no spike, said with each tier (E-S230).
_ABSOLUTE = ("(traen's arithmetic on the paper's counts); 85 % of its overuse injuries (1,117 of 1,311) followed runs "
             "at most 10 % above")
_ONE_TIER = (
    "Frandsen 2025 measured recorded distance: runs >10-100 % above the 30-day longest had about 1.5-1.6x the "
    f"overuse-injury rate of runs at most 10 % above it, roughly 3 against 2 per 1,000 runs {_ABSOLUTE} {_SOURCE}"
)


def test_exactly_1_10_is_no_flag_and_1_30_and_2_00_are_one_warning_tier():
    """The edges, each inclusive on its lower tier as Frandsen 2025 has them (E-S07: > 10 to
    <= 30 %, > 30 to <= 100 %, > 100 %), against a 100-minute longest of the last 30 days. The
    small and moderate spikes' injury-rate ratios (1.64 and 1.52) show no gradient, so above
    1.10 and up to 2.00 is one warning (science pre-review R1 item 9); over 2.00 stays its own."""
    assert _spike_flags(110.0, 100.0) == []
    for planned, ratio in ((111.0, "1.11"), (130.0, "1.30"), (131.0, "1.31"), (200.0, "2.00")):
        (flag,) = _spike_flags(planned, 100.0)
        assert flag.severity == "warning", planned
        assert flag.message.endswith(
            f"is {ratio}x the longest run in the last 30 days (100 min), by minutes. {_ONE_TIER}"
        )
    (over_200,) = _spike_flags(201.0, 100.0)
    assert over_200.severity == "warning" and over_200.message.endswith(
        "(100 min), by minutes: over 100 % above it. Frandsen 2025 measured recorded distance: runs over 100 % above "
        "the 30-day longest had about 2.3x the overuse-injury rate of runs at most 10 % above it, roughly 4-5 against "
        f"2 per 1,000 runs {_ABSOLUTE} {_SOURCE}"
    )


def test_the_spike_edges_by_ratio():
    """The tiers at their edges (E-S07, D176): 1.10 no flag, just past it the one warning tier up
    to and including 2.0, and just past 2.0 the over-100 % message."""
    assert _spike_flags(110.0, 100.0) == []
    (mid,) = _spike_flags(110.01, 100.0)
    assert mid.severity == "warning" and _ONE_TIER in mid.message
    (top,) = _spike_flags(200.0, 100.0)
    assert top.severity == "warning" and _ONE_TIER in top.message
    (severe,) = _spike_flags(200.01, 100.0)
    assert severe.severity == "warning" and "over 100 % above it" in severe.message and _ONE_TIER not in severe.message


def test_no_run_in_the_last_30_days_is_an_info_naming_the_last_run_on_record():
    """After a break an older run is longer, so a spike read against it reads low; the source's reference is
    undefined, and the longest planned run gets an info saying so (R1 item 9), with the last run on record at
    any age, 45 days or 200 days back, or none in the year read (E-S231): a fact, no instruction (D243)."""
    head = ("longest planned run 120 min (AUTHORED sessions only — a standing commitment is never the week's "
            "long run): no run on record in the last 30 days, so the single-session spike check has no reference; ")
    for back in (45, 200):
        day = dt.date(2026, 7, 6) - dt.timedelta(days=back)
        (flag,) = _spike_flags(120.0, None, (day, 52.0))
        assert (flag.severity, flag.message) == ("info", f"{head}the last run on record {day.isoformat()}, 52 min.")
    (flag,) = _spike_flags(120.0, None)
    assert flag.message == f"{head}no run on record in the year before."
    week = _week("run", 120, workout_type="long")
    section, flags = _build(week)
    assert [(f.severity, f.message) for f in flags if f.code == "LONG_RUN_SPIKE"] == [
        ("info", f"{head}no run on record in the year before.")]
    assert not any("treat" in n or "return" in n for n in section.notes)


def test_frandsens_absolute_figures_follow_from_its_counts():
    """E-S230: 1,311 overuse injuries over 588,071 runs is about 2 per 1,000; the hazard ratios against runs at
    most 10 % above the 30-day longest (1.64, 1.52 for >10-100 %, 2.28 over 100 %) put a spike at about 3 and
    a very large one at 4-5 per 1,000; 1,117 of the 1,311 followed runs at most 10 % above, 85 %."""
    crude = 1_311 / 588_071 * 1_000  # 2.2 per 1,000 runs
    from_incidence = -math.log(1 - 0.305) / 200 * 1_000  # 30.5 % injured by 200 runs: 1.8 per 1,000
    for base in (crude, from_incidence):
        assert round(base) == 2
        assert all(2.5 <= base * ratio < 3.7 for ratio in (1.52, 1.64))  # roughly 3
        assert round(base * 2.28) in (4, 5)
    assert round(1_117 / 1_311 * 100) == 85
    assert "roughly 3 against 2 per 1,000 runs" in _ONE_TIER and "1,117 of 1,311" in _ONE_TIER


def test_weeks_higher_rank_and_totals():
    week = _week("run", 300)
    section, _ = _build(week, baselines=_baseline("run", 240.0, series=[100.0, 350.0, 400.0, 200.0]))
    run = next(s for s in section.sports if s.sport == "run")
    assert run.weeks_higher_in_52 == 2
    assert section.total_planned_minutes == 300.0
    assert section.total_planned_tss == 50.0
