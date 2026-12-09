"""Port of tests/services/test_load_metrics.py for the traen analytics module.

Rewrites app.* imports to traen.* and uses traen ORM stubs
(SimpleNamespace, since compute_load_curve only reads started_at,
load_score, and sport_type).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from traen.analytics.load import (
    ALPHA_ATL,
    ALPHA_CTL,
    WARMUP_DAYS_DEFAULT,
    DailyLoadPoint,
    compute_load_curve,
    ema_alpha,
    of_sport,
    project_load_curve,
    seed_state,
    sport_seed_states,
)
from traen.enums import SportType


def _activity(day: date, load: float, sport: SportType = SportType.RUN):
    """Build a minimal ActivityResult stand-in.

    compute_load_curve only reads `started_at`, `load_score`, and `sport_type`.
    """
    return SimpleNamespace(
        started_at=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc),
        load_score=load,
        sport_type=sport,
    )


def test_empty_input_returns_zero_curve_with_none_emas():
    curve = compute_load_curve(
        activities=[],
        as_of=date(2026, 4, 17),
        lookback_days=7,
    )
    assert len(curve) == 7
    assert all(isinstance(p, DailyLoadPoint) for p in curve)
    assert [p.date for p in curve] == [date(2026, 4, 11 + i) for i in range(7)]
    assert all(p.load == 0.0 for p in curve)
    assert all(p.ctl is None and p.atl is None for p in curve)
    assert all(p.tsb is None for p in curve)


def test_ema_converges_on_constant_load():
    # 300 days of constant 50-load (> 7 CTL time constants) → CTL and ATL both
    # asymptote to 50. Under the PMC constant (alpha 1/42) 60 days reaches only
    # 38.2 — see test_pmc_convention_ctl_after_one_time_constant.
    as_of = date(2026, 4, 1)
    earliest = as_of - timedelta(days=299)
    acts = [_activity(earliest + timedelta(days=i), 50.0) for i in range(300)]
    curve = compute_load_curve(acts, as_of, lookback_days=7)
    last = curve[-1]
    assert last.date == as_of
    assert last.load == 50.0
    assert last.ctl == pytest.approx(50.0, abs=0.1)
    assert last.atl == pytest.approx(50.0, abs=0.1)
    assert last.tsb == pytest.approx(last.ctl - last.atl, abs=0.01)


def test_warmup_masks_early_points_as_none():
    # Very short history: only 3 days of activity.
    # The curve's first points should have ctl/atl=None until at least ATL_DAYS steps elapsed.
    earliest = date(2026, 4, 10)
    as_of = date(2026, 4, 17)
    acts = [_activity(earliest + timedelta(days=i), 100.0) for i in range(3)]
    curve = compute_load_curve(acts, as_of, lookback_days=8)
    non_none = [p for p in curve if p.ctl is not None]
    assert non_none, "at least the as_of point should have populated EMAs"
    for p in curve:
        if p.date < earliest + timedelta(days=WARMUP_DAYS_DEFAULT):
            assert p.ctl is None and p.atl is None and p.tsb is None


def test_a_curve_point_carries_no_acute_chronic_ratio():
    """The ratio left the load model (WORKLOG D227; E-S35): a point is load, CTL, ATL and TSB."""
    assert set(DailyLoadPoint.model_fields) == {"date", "load", "ctl", "atl", "tsb"}


def test_per_sport_filter_drops_other_sports_before_ema():
    # 40 days of run + 40 days of bike at identical load, the last day on as_of.
    # Running the service with sport=RUN must yield CTL matching the all-run curve.
    as_of = date(2026, 4, 1)
    earliest = as_of - timedelta(days=39)
    acts = []
    for i in range(40):
        d = earliest + timedelta(days=i)
        acts.append(_activity(d, 50.0, SportType.RUN))
        acts.append(_activity(d, 50.0, SportType.BIKE))

    all_sport = compute_load_curve(acts, as_of, lookback_days=7)
    run_only = compute_load_curve(acts, as_of, lookback_days=7, sport=SportType.RUN)
    bike_only = compute_load_curve(acts, as_of, lookback_days=7, sport=SportType.BIKE)

    # 40 days at 50/day under alpha = 1/42: 50 * (1 - (41/42)**40) = 30.93 per
    # sport. The all-sport curve sums both sports' load BEFORE smoothing, and the
    # EMA is linear in load, so it is exactly twice that (points round to 0.1).
    expected = 50.0 * (1 - (1 - ALPHA_CTL) ** 40)
    assert run_only[-1].ctl == pytest.approx(expected, abs=0.06)
    assert bike_only[-1].ctl == pytest.approx(expected, abs=0.06)
    assert all_sport[-1].ctl == pytest.approx(2 * expected, abs=0.06)


# ---------------------------------------------------------------------------
# Additional hand-verified expected values
# ---------------------------------------------------------------------------


def test_single_day_load_atl_formula():
    """One activity on day 0; check ATL on day 7 by hand.

    alpha_atl = 1 / 7 (PMC convention).
    ATL after one step from 0: 0 * (6/7) + 100 * (1/7) = 14.29 — but the warmup
    threshold is day0 + 7 days, so the day-0 point has atl=None. The day-7 point
    (the first past warmup) is that impulse decayed seven more times:
    100 * (1/7) * (6/7)**7 = 4.86 (3.34 under the old 2/8 constant).
    """
    d0 = date(2026, 1, 1)
    acts = [_activity(d0, 100.0)]
    as_of = d0 + timedelta(days=7)
    curve = compute_load_curve(acts, as_of, lookback_days=8)
    # The last point (as_of = day 7) is at the warmup boundary — atl populated.
    last = curve[-1]
    assert last.atl is not None
    assert last.atl == pytest.approx(100.0 * ALPHA_ATL * (1 - ALPHA_ATL) ** 7, abs=0.06)


def test_ctl_tsb_relationship():
    """TSB must always equal CTL - ATL when both are non-None."""
    earliest = date(2026, 3, 1)
    as_of = date(2026, 4, 15)
    acts = [_activity(earliest + timedelta(days=i), float(30 + i % 5 * 10)) for i in range(45)]
    curve = compute_load_curve(acts, as_of, lookback_days=14)
    for p in curve:
        if p.ctl is not None and p.atl is not None and p.tsb is not None:
            assert p.tsb == pytest.approx(p.ctl - p.atl, abs=0.2)


def test_seed_state_matches_curve_internal_state():
    # 60 days @50 ending at anchor; seed_state's unrounded CTL/ATL, once rounded,
    # must equal compute_load_curve's last point at the same date.
    earliest = date(2026, 2, 1)
    anchor = date(2026, 4, 1)
    acts = [_activity(earliest + timedelta(days=i), 50.0) for i in range(60)]
    curve = compute_load_curve(acts, anchor, lookback_days=7)
    seed_ctl, seed_atl = seed_state(acts, anchor)
    assert round(seed_ctl, 1) == curve[-1].ctl
    assert round(seed_atl, 1) == curve[-1].atl


def test_seed_state_empty_history_is_zero():
    assert seed_state([], date(2026, 4, 1)) == (0.0, 0.0)


def test_every_sports_seed_from_one_pass_is_its_own_curve():
    """``sport_seed_states`` builds the daily loads once, by sport and day: each sport's state is
    exactly the seed of its activities alone, its curve (``compute_load_curve(sport=...)``, the
    ``fitness`` table's per-sport columns) once rounded, zero for a sport with none, and the sports
    sum to the all-sport seed (the recurrence is linear). A load after the anchor is in none."""
    start, anchor = date(2026, 2, 1), date(2026, 4, 1)
    acts = [_activity(start + timedelta(days=i), 50.0 + i % 3) for i in range(60)]
    acts += [_activity(start + timedelta(days=i), 80.0, SportType.BIKE) for i in range(20, 60, 2)]
    acts += [_activity(start + timedelta(days=i), 20.0, SportType.STRENGTH) for i in range(3, 60, 7)]
    acts += [_activity(start + timedelta(days=i), 15.0 + i, SportType.BIKE) for i in range(20, 60, 5)]  # two a day
    acts.append(_activity(anchor + timedelta(days=1), 500.0))
    seeds = sport_seed_states(acts, anchor)
    assert list(seeds) == list(SportType)
    for sport, state in seeds.items():
        assert state == seed_state(of_sport(acts, sport), anchor), sport
        point = compute_load_curve(acts, anchor, lookback_days=1, sport=sport)[-1]
        if sport in (SportType.RUN, SportType.BIKE, SportType.STRENGTH):
            assert (round(state[0], 1), round(state[1], 1)) == (point.ctl, point.atl), sport
        else:
            assert state == (0.0, 0.0) and point.ctl is None, sport
    total = seed_state(acts, anchor)
    assert sum(ctl for ctl, _ in seeds.values()) == pytest.approx(total[0], abs=1e-9)
    assert sum(atl for _, atl in seeds.values()) == pytest.approx(total[1], abs=1e-9)


def test_projection_equals_execution():
    # The core invariant: projecting load X equals having executed X.
    earliest = date(2026, 2, 1)
    anchor = date(2026, 4, 1)
    hist = [_activity(earliest + timedelta(days=i), 50.0) for i in range(60)]
    future = [60.0] * 14

    seed_ctl, seed_atl = seed_state(hist, anchor)
    proj = project_load_curve(seed_ctl, seed_atl, anchor + timedelta(days=1), future)

    future_acts = [_activity(anchor + timedelta(days=1 + i), 60.0) for i in range(14)]
    ref = compute_load_curve(hist + future_acts, anchor + timedelta(days=14), lookback_days=14)

    assert [p.date for p in proj] == [r.date for r in ref]
    # Exact equality (not approx): projection and execution follow the identical code path.
    for p, r in zip(proj, ref):
        assert p.ctl == r.ctl
        assert p.atl == r.atl
        assert p.tsb == r.tsb


def test_projection_empty_future_decays_ctl_lifts_tsb():
    proj = project_load_curve(50.0, 50.0, date(2026, 4, 2), [0.0] * 7)
    assert proj[-1].ctl < 50.0
    assert proj[-1].tsb > 0.0


def test_extra_strength_load_raises_ctl():
    # An extra strength load on as_of (the shape a completed-strength synthetic
    # contribution takes) must raise CTL. Warm the EMA with an activity 10 days
    # before as_of so the as_of point is past the warmup boundary.
    as_of = date(2026, 7, 4)
    base = [_activity(as_of - timedelta(days=10), 50.0), _activity(as_of, 50.0)]
    plus = base + [_activity(as_of, 40.0, SportType.STRENGTH)]
    c0 = compute_load_curve(base, as_of=as_of, lookback_days=20)
    c1 = compute_load_curve(plus, as_of=as_of, lookback_days=20)
    assert c0[-1].ctl is not None and c1[-1].ctl is not None
    assert c1[-1].ctl > c0[-1].ctl


# ---------------------------------------------------------------------------
# The smoothing convention itself (agent data pipeline audit 2026-09-02, §2.3)
# ---------------------------------------------------------------------------


def test_pmc_convention_alpha_is_one_over_tau():
    # Banister/Coggan PMC: alpha = 1/tau — not the finance-EMA 2/(N+1) the curve
    # used until 2026-09-02, which doubled alpha and halved both time constants
    # (about 21 and 3.5 days instead of 42 and 7).
    assert ALPHA_CTL == pytest.approx(1 / 42)
    assert ALPHA_ATL == pytest.approx(1 / 7)
    assert ema_alpha(42) == ALPHA_CTL
    assert ema_alpha(7) == ALPHA_ATL


def test_pmc_convention_ctl_after_one_time_constant():
    # 42 days of constant load L from zero: CTL = L * (1 - (1 - 1/42)**42),
    # about 0.637 L. The old 2/43 constant reached 0.865 L on the same history.
    as_of = date(2026, 4, 1)
    acts = [_activity(as_of - timedelta(days=41 - i), 100.0) for i in range(42)]
    ctl, atl = seed_state(acts, as_of)  # unrounded EMA state
    assert ctl == pytest.approx(100.0 * (1 - (1 - 1 / 42) ** 42), rel=1e-9)
    assert ctl == pytest.approx(63.65, abs=0.01)
    assert atl == pytest.approx(100.0 * (1 - (1 - 1 / 7) ** 42), rel=1e-9)


def test_pmc_convention_atl_halves_in_about_four_and_a_half_days():
    # A step to zero load from a steady state decays ATL by (6/7) per day, so
    # the half-life is ln(0.5) / ln(6/7) = 4.50 days (2.4 under the old 2/8).
    proj = project_load_curve(100.0, 100.0, date(2026, 4, 2), [0.0] * 7)
    atl = [p.atl for p in proj]
    assert atl[3] > 50.0 > atl[4]  # day 4: 54.0, day 5: 46.3
    half_life = math.log(0.5) / math.log(1 - ALPHA_ATL)
    assert 4.4 < half_life < 4.6
