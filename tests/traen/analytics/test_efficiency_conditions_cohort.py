"""Gap 13 review — the conditions must describe the EF COHORT, not the sport.

PR #87's review, finding 1 (P1), reproduced verbatim:

> `week_efs` and `base_efs` include only activities with a derivable efficiency
> factor, but `_temp_summary()` receives every activity of the sport and also
> excludes indoor activities whose EF remains in the median. I reproduced this
> with one EF-valid 30 C run plus nine EF-invalid 10 C runs: the output reports
> the EF from the hot run alongside a 10 C median and `1.0` coverage.

Two independent mismatches, and they pull in opposite directions:

1. **EF-invalid sessions leak INTO the temperature median.** A run with no HR
   contributes no EF, so the EF median describes one session — while the
   temperature median describes ten.
2. **EF-valid INDOOR sessions leak OUT of it.** A virtual ride has power and HR,
   so its EF is in the median; but it is `NOT_OUTDOOR`, so it is excluded from
   the temperature side. The conditions then describe a subset of the cohort
   while reading as though they describe all of it.

A median over a cohort that is not the cohort being compared is the failure this
whole gap exists to prevent, one layer in from where I was looking.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from traen.analytics.week import get_week_summary
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import SportType
from traen.db.session import get_engine, session_scope

_MONDAY = dt.date(2026, 7, 6)
_WEEK = "2026-W28"


def _act(
    s, *, day, temp_c, type_key="running", sport=SportType.RUN,
    hr=None, km=10.0, minutes=50, power=None, tag="",
):
    """One activity. ``hr=None`` makes the efficiency factor underivable."""
    # A steady aerobic session as the transformer stores one (audit 2.9) — the
    # EF trend medians only these, and the cohort rule under test is about
    # which of THOSE the conditions describe.
    basis, ratio = ("avg_power/ftp", 0.68) if sport == SportType.BIKE else ("avg_speed/threshold_speed", 0.83)
    add_activity(
        s, dt.datetime.combine(day, dt.time(9, 0), tzinfo=dt.timezone.utc), sport=sport, minutes=minutes,
        key=f"c-{type_key}-{day.isoformat()}-{minutes}-{temp_c}{tag}",
        raw_data={
            "activityType": {"typeKey": type_key},
            **({"startLatitude": 55.6761} if type_key in ("running", "road_biking") else {}),
        },
        distance_km=km, avg_hr=hr, weighted_power=power, title=f"{type_key} {day}",
        weather=None if temp_c is None else {"temp_c": temp_c, "humidity_pct": 60},
        session_intent={"primary": "endurance", "structure": "continuous", "work_intensity_basis": basis},
        intensity_ratio=ratio,
    )


def _summary(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        return get_week_summary(s, _WEEK)


def test_EF_invalid_sessions_do_not_leak_into_the_temperature_median():
    """The reviewer's reproduction: 1 EF-valid 30 C run + 9 EF-invalid 10 C runs.

    Before the fix this reported the hot run's EF beside a 10 C median and 1.0
    coverage — a temperature describing nine sessions that contributed nothing
    to the number it sits next to.
    """
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            # The one session that produces an efficiency factor.
            _act(s, day=_MONDAY, temp_c=30.0, hr=150, minutes=50)
            # Nine that do not: no HR, so `efficiency_factor` returns None.
            for i in range(9):
                _act(s, day=_MONDAY + dt.timedelta(days=i % 6), temp_c=10.0,
                     hr=None, minutes=40 + i, tag=f"-x{i}")
            # A baseline so the comparison is produced at all.
            for w in range(1, 5):
                _act(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=12.0,
                     hr=150, minutes=45 + w)
        run = _summary(engine).efficiency.by_sport["run"]
    finally:
        engine.dispose()

    assert run.n_week == 1, "only one session contributes an efficiency factor"
    assert run.week_temp_c_median == 30.0, (
        "the temperature median described nine sessions that contributed no EF — "
        f"got {run.week_temp_c_median}"
    )


def test_EF_valid_INDOOR_sessions_do_not_vanish_from_the_coverage_denominator():
    """The other direction, and the one the reviewer's example does not cover.

    A virtual ride has power and HR, so its EF IS in the median — but it has no
    outdoor environment, so it was dropped from the temperature side entirely.
    Coverage then read 1.0 while half the compared sessions had no conditions at
    all. `n_week` beside `week_temp_eligible_n` is what makes that visible.
    """
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _act(s, day=_MONDAY, temp_c=26.0, type_key="road_biking",
                 sport=SportType.BIKE, hr=150, power=220, minutes=60)
            _act(s, day=_MONDAY + dt.timedelta(days=1), temp_c=None,
                 type_key="virtual_ride", sport=SportType.BIKE, hr=150, power=225,
                 minutes=61)
            for w in range(1, 5):
                _act(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=12.0,
                     type_key="road_biking", sport=SportType.BIKE, hr=150,
                     power=215, minutes=60 + w)
        bike = _summary(engine).efficiency.by_sport["bike"]
    finally:
        engine.dispose()

    assert bike.n_week == 2, "both rides contribute an efficiency factor"
    assert bike.week_temp_eligible_n == 1, (
        "the indoor ride is in the EF median but has no outdoor environment — "
        "the eligible count is what stops 1.0 reading as 'all of them'"
    )
    assert bike.week_temp_described_share == 1.0
    assert bike.week_temp_c_median == 26.0


def test_the_eligible_count_makes_a_partial_denominator_visible():
    """`share == 1.0` over 1 of 10 must not look like `share == 1.0` over 10 of 10."""
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _act(s, day=_MONDAY, temp_c=30.0, hr=150, minutes=50)
            for i in range(9):
                _act(s, day=_MONDAY + dt.timedelta(days=i % 6), temp_c=None,
                     type_key="treadmill_running", hr=150, minutes=40 + i,
                     tag=f"-t{i}")
            for w in range(1, 5):
                _act(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=12.0,
                     hr=150, minutes=45 + w)
        run = _summary(engine).efficiency.by_sport["run"]
    finally:
        engine.dispose()

    assert run.n_week == 10, "every treadmill run still contributes an EF"
    assert run.week_temp_eligible_n == 1
    assert run.week_temp_described_share == 1.0
    assert run.week_temp_c_median == 30.0


def test_a_cohort_with_no_outdoor_session_reports_None_not_zero():
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            for i in range(3):
                _act(s, day=_MONDAY + dt.timedelta(days=i), temp_c=None,
                     type_key="treadmill_running", hr=150, minutes=50 + i)
            for w in range(1, 5):
                _act(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=12.0,
                     hr=150, minutes=45 + w)
        run = _summary(engine).efficiency.by_sport["run"]
    finally:
        engine.dispose()

    assert run.week_temp_eligible_n == 0
    assert run.week_temp_described_share is None
    assert run.week_temp_c_median is None
