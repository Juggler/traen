"""A calendar period's END is a label; its OBSERVED-THROUGH date is the evidence.

Issue #264. `get_load_history` used the newest period's CALENDAR end as three
different things at once: the activity window's upper bound, the
`compute_load_curve(as_of=…)` horizon, and the day whose EMA point the row
reported. Read on a Saturday, a weekly row therefore modelled one unelapsed day
at zero load; a monthly row modelled twenty-five. Sixty consecutive days of
`load_score=60` through 5 September read three ways for ONE evidence date —
TSB −14.1 by day, −6.6 by week, **+23.8** by month — and the month said
`1/1 months (complete)` while doing it. An athlete training daily read as
deeply rested, because a forecast of future inactivity had been substituted for
their history.

Every test here therefore pins the athlete's zone explicitly (`use_athlete_zone`)
and passes an explicit `end_date`, except the one that is about the default —
which freezes the clock and pins the PROCESS zone to UTC, so an answer on the
host calendar is a failure by construction (the #206 rule).
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

import traen.timezone as tzmod
from tests.traen.activity_fixtures import add_activity
from traen.analytics.load import LOAD_COLUMNS, LoadPeriod, compute_load_curve, get_load_history
from traen.db.models import ActivityResult
from traen.db.session import get_engine, session_scope
from traen.enums import LoadBasis, SportType
from traen.timezone import athlete_today, use_athlete_zone

UTC = dt.timezone.utc
KIRITIMATI = "Pacific/Kiritimati"  # UTC+14
MIDWAY = "Pacific/Midway"  # UTC−11

#: The issue's anchor: a Saturday, five days into September.
END = dt.date(2026, 9, 5)
HISTORY_DAYS = 60


def _seed(session, day: dt.date, load: float, *, minutes: int = 60) -> None:
    add_activity(session, dt.datetime.combine(day, dt.time(12, 0), tzinfo=UTC), sport=SportType.BIKE,
                 minutes=minutes, load_score=load, load_basis=LoadBasis.EXPLICIT)


@pytest.fixture
def sixty_days():
    """The issue's corpus: 60 consecutive days of load 60, through 2026-09-05."""
    engine = get_engine()
    with session_scope(engine) as s:
        for i in range(HISTORY_DAYS):
            _seed(s, END - dt.timedelta(days=HISTORY_DAYS - 1 - i), 60.0)
    yield engine


def _state(result) -> tuple:
    row = result.rows[0]
    return row["ctl"], row["atl"], row["tsb"]


# ── the issue's table ────────────────────────────────────────────────────────


def test_day_week_and_month_agree_on_the_state_at_one_evidence_date(sixty_days):
    """The reproduction, as a regression: identical evidence, identical `end_date`.

    Before the fix these three rows reported CTL 45.9/44.8/25.1 and TSB
    −14.1/−6.6/+23.8. The day read was always right; week and month were the
    same read advanced through days that had not happened.
    """
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        by_gran = {
            gran: get_load_history(s, granularity=gran, periods=1, end_date=END)
            for gran in ("day", "week", "month")
        }

    # The LABEL is still the calendar period — that is what a row is named for.
    assert [r.rows[0]["period"] for r in by_gran.values()] == [
        "2026-09-05",
        "2026-08-31/2026-09-06",
        "2026-09-01/2026-09-30",
    ]
    # The modelled state is one answer, because there is one evidence date.
    assert {gran: _state(r) for gran, r in by_gran.items()} == {
        "day": (45.9, 60.0, -14.1),
        "week": (45.9, 60.0, -14.1),
        "month": (45.9, 60.0, -14.1),
    }
    # Aggregation is the ONLY thing granularity is allowed to change.
    assert [r.rows[0]["load"] for r in by_gran.values()] == [60.0, 360.0, 300.0]
    assert [r.rows[0]["hours"] for r in by_gran.values()] == [1.0, 6.0, 5.0]


def test_a_uniform_week_has_no_variability_once_the_padding_is_gone(sixty_days):
    """A running week has no monotony (D176), nor a month row.

    Padding the week out to Sunday with a zero manufactured a spread out of
    nothing and reported monotony 2.4 / strain 864.0 — a number about the
    future; over its six identical days alone it was undefined.
    """
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        week = get_load_history(s, granularity="week", periods=1, end_date=END)
        month = get_load_history(s, granularity="month", periods=1, end_date=END)
    assert (week.rows[0]["monotony"], week.rows[0]["strain"]) == (None, None)
    assert (month.rows[0]["monotony"], month.rows[0]["strain"]) == (None, None)


# ── partial period vs missing data: two claims, two fields ───────────────────


def test_the_open_period_reports_its_own_horizon(sixty_days):
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        month = get_load_history(s, granularity="month", periods=1, end_date=END)

    partial = month.partial_period
    assert partial is not None
    assert partial.period == "2026-09-01/2026-09-30"
    assert (partial.period_end, partial.observed_through) == (dt.date(2026, 9, 30), END)
    assert (partial.observed_days, partial.period_days) == (5, 30)

    payload = month.agent_view()
    assert payload["partial_period"]["observed_through"] == "2026-09-05"
    assert "partial_period" in payload["definitions"]
    (note,) = [n for n in month.notes if "has not elapsed" in n]
    assert "observed through 2026-09-05 (5 of 30 days)" in note


@pytest.mark.parametrize(("granularity", "periods"), [("week", 3), ("month", 3)])
def test_the_open_period_says_what_it_covers(granularity, periods):
    """BH-26: the newest row's load runs to `observed_through` and the row before it is
    whole, so a change against it compared part of a period with all of one: read on a
    Wednesday, a perfectly flat 50 a day read -57.1 % (and about -86 % on a Monday). No row
    prints a change any more (WORKLOG D227); the note that scopes the open row's numbers
    says what it covers and that it has no monotony or strain."""
    wednesday = dt.date(2026, 10, 14)
    engine = get_engine()
    with session_scope(engine) as s:
        for i in range(120):
            _seed(s, wednesday - dt.timedelta(days=i), 50.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        result = get_load_history(s, granularity=granularity, periods=periods, end_date=wednesday)
    open_row, *whole = result.rows
    assert result.partial_period is not None and result.partial_period.period == open_row["period"]
    assert open_row["load"] < whole[0]["load"]  # part of a period, beside a whole one
    (note,) = [n for n in result.notes if "has not elapsed" in n]
    assert "monotony or strain" in note
    assert "monotony or strain" in result.definitions["partial_period"]


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
def test_no_row_prints_a_change_or_a_ratio_against_a_baseline(granularity):
    """WORKLOG D227: the change against the period before (``load_change_pct``) and the
    acute:chronic ratio (``acwr``) left every row and the definitions; a percentage depends on
    its direction and divisor (E-S193) and neither predicts injury (E-S20, E-S35)."""
    wednesday = dt.date(2026, 10, 14)
    engine = get_engine()
    with session_scope(engine) as s:
        for i in range(0, 60, 2):
            _seed(s, wednesday - dt.timedelta(days=i), 50.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        result = get_load_history(s, granularity=granularity, periods=3, end_date=wednesday)
    assert all(list(row) == LOAD_COLUMNS for row in result.rows)
    assert not {key for key in result.definitions if "acwr" in key or "change" in key}


def test_still_running_and_has_gaps_are_separate_claims():
    """`coverage` counts periods holding data. `partial_period` says a period is
    not finished. Neither implies the other, so each is asserted where the other
    is false."""
    engine = get_engine()
    # A week that HAS data but has not finished, and a completed one before it.
    with session_scope(engine) as s:
        for day in range(24, 31):  # 2026-08-24..30, a full elapsed week
            _seed(s, dt.date(2026, 8, day), 50.0)
        _seed(s, dt.date(2026, 8, 31), 50.0)  # Monday of the open week
    with use_athlete_zone(UTC), session_scope(engine) as s:
        open_week = get_load_history(s, granularity="week", periods=2, end_date=END)
    assert open_week.coverage == "2/2 weeks with data"  # no gaps at all …
    assert open_week.partial_period is not None  # … and still not finished

    # A window whose newest period HAS elapsed but which holds an empty week.
    with session_scope(engine) as s:
        _seed(s, dt.date(2026, 9, 20), 50.0)  # 2026-09-14/20, elapsed
    with use_athlete_zone(UTC), session_scope(engine) as s:
        gapped = get_load_history(
            s, granularity="week", periods=4, end_date=dt.date(2026, 9, 20)
        )
    assert gapped.coverage == "3/4 weeks with data"  # a gap …
    assert gapped.partial_period is None  # … and nothing still running


def test_an_activity_with_no_load_is_data_all_the_same():
    """B-12: `coverage` says how many periods hold any activity, but it counted (and the trim
    dropped) a period whose only activity scored no load: a strength session read as no
    training, and the oldest such week was trimmed as empty."""
    engine = get_engine()
    with session_scope(engine) as s:
        add_activity(s, dt.datetime(2026, 8, 26, 12, tzinfo=UTC), sport=SportType.STRENGTH, minutes=45,
                     load_score=None)
        _seed(s, dt.date(2026, 9, 2), 50.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        result = get_load_history(s, granularity="week", periods=2, end_date=dt.date(2026, 9, 6))
    assert result.coverage == "2/2 weeks with data"
    assert [row["load"] for row in result.rows] == [50.0, 0.0]
    assert not [n for n in result.notes if "trimmed" in n]


def test_no_history_before_the_evidence_date_is_no_history_not_a_fitness_of_zero():
    """B-12: with every activity after `as_of` the curve seeded at the window and read CTL 0.0,
    where an athlete with no activity at all reads None."""
    later = ActivityResult(started_at=dt.datetime(2026, 9, 10, 12, tzinfo=UTC), sport_type=SportType.RUN,
                           load_score=80.0)
    with use_athlete_zone(UTC):
        curve = compute_load_curve([later], dt.date(2026, 9, 5), lookback_days=14)
        none = compute_load_curve([], dt.date(2026, 9, 5), lookback_days=14)
    assert curve == none
    assert {point.ctl for point in curve} == {None}


def test_coverage_no_longer_calls_a_running_period_complete(sixty_days):
    """The word that carried the conflation is gone: `coverage` says only how
    many periods hold data."""
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        month = get_load_history(s, granularity="month", periods=1, end_date=END)
    assert month.coverage == "1/1 months with data"
    assert "complete" not in month.coverage
    assert "says nothing about a period having elapsed" in month.definitions["coverage"]


# ── middle and end of week / month ───────────────────────────────────────────


@pytest.mark.parametrize(
    "granularity,end_date,observed_days,period_days",
    [
        ("week", dt.date(2026, 9, 3), 4, 7),  # Thursday — mid-week
        ("month", dt.date(2026, 9, 15), 15, 30),  # mid-month (past the last session)
    ],
)
def test_a_period_read_from_inside_is_partial(
    sixty_days, granularity, end_date, observed_days, period_days
):
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        result = get_load_history(s, granularity=granularity, periods=1, end_date=end_date)
        # A day period is never partial, so it is the reference reading of the
        # same evidence date. Enough periods to reach the seeded history.
        day = get_load_history(s, granularity="day", periods=30, end_date=end_date)
    partial = result.partial_period
    assert partial is not None
    assert (partial.observed_through, partial.observed_days, partial.period_days) == (
        end_date,
        observed_days,
        period_days,
    )
    assert _state(result) == _state(day)


@pytest.mark.parametrize(
    "granularity,end_date",
    [
        ("week", dt.date(2026, 9, 6)),  # Sunday — the week has elapsed
        ("week", dt.date(2026, 8, 30)),  # the Sunday before
        ("month", dt.date(2026, 8, 31)),  # end of month
        ("month", dt.date(2026, 7, 31)),  # end of the month before
        ("day", END),  # a day is elapsed the moment it is asked about
    ],
)
def test_a_period_read_at_its_end_is_not_partial(sixty_days, granularity, end_date):
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        result = get_load_history(s, granularity=granularity, periods=1, end_date=end_date)
    assert result.partial_period is None
    assert not any("has not elapsed" in note for note in result.notes)
    assert "partial_period" not in result.agent_view()


# ── completed-period values did not move ─────────────────────────────────────


def test_a_completed_period_reads_the_same_from_any_later_evidence_date(sixty_days):
    """August is finished. Reading it as the newest row on 31 August and as the
    second row of a 5 September read must produce the SAME row — the horizon a
    caller happens to ask through cannot reach back into an elapsed period."""
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        at_month_end = get_load_history(
            s, granularity="month", periods=1, end_date=dt.date(2026, 8, 31)
        )
        from_september = get_load_history(s, granularity="month", periods=2, end_date=END)
    assert at_month_end.partial_period is None
    assert from_september.rows[1] == at_month_end.rows[0]


def test_completed_weekly_rows_hold_their_published_values(sixty_days):
    """The four weeks ending Sunday 2026-09-06 are all elapsed, so every number
    here is what this read produced BEFORE issue #264 was fixed — pinned so a
    later change to the open-period arithmetic cannot quietly move history."""
    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        weeks = get_load_history(
            s, granularity="week", periods=4, end_date=dt.date(2026, 9, 6)
        )
    assert weeks.partial_period is None
    assert [
        (r["period"], r["load"], r["ctl"], r["atl"], r["tsb"], r["monotony"], r["strain"])
        for r in weeks.rows
    ] == [
        ("2026-08-31/2026-09-06", 360.0, 44.8, 51.4, -6.6, 2.4, 881.8),
        ("2026-08-24/2026-08-30", 420.0, 43.7, 60.0, -16.3, None, None),
        ("2026-08-17/2026-08-23", 420.0, 40.7, 60.0, -19.3, None, None),
        ("2026-08-10/2026-08-16", 420.0, 37.1, 59.9, -22.8, None, None),
    ]
    # The Sunday row keeps monotony 2.4: its zero day is a REST day that happened,
    # not a day the read invented. Its strain is 360 x 2.449 = 881.8, the one
    # deliberate move: it was 360 x 2.4 = 864.0 while strain multiplied the
    # rounded monotony (E-S136).


# ── future-dated stored records ──────────────────────────────────────────────


def test_a_future_dated_activity_is_not_read_as_completed_evidence(sixty_days):
    """A row stored ahead of the evidence date — a device clock, a bulk import —
    used to be swept into the monthly row's total AND into the EMA, because the
    query's upper bound was 30 September."""
    with session_scope(sixty_days) as s:
        _seed(s, dt.date(2026, 9, 20), 500.0, minutes=300)

    with use_athlete_zone(UTC), session_scope(sixty_days) as s:
        month = get_load_history(s, granularity="month", periods=1, end_date=END)
        day = get_load_history(s, granularity="day", periods=1, end_date=END)

    assert month.rows[0]["load"] == 300.0  # the five observed days, not 800.0
    assert month.rows[0]["hours"] == 5.0
    assert month.rows[0]["session_count_per_sport"] == {"bike": 5}
    assert _state(month) == _state(day) == (45.9, 60.0, -14.1)
    # …and the basis mix describes the load the rows actually sum.
    assert [(s.basis, s.load_score) for s in month.load_basis_mix] == [("explicit", 300.0)]


@pytest.mark.parametrize(
    "granularity,end_date",
    [
        ("month", END),  # September, read on the 5th
        ("week", dt.date(2026, 9, 15)),  # the week of the 14th, read on the 15th
    ],
)
def test_a_future_dated_activity_cannot_resurrect_an_empty_window(granularity, end_date):
    """Evidence after the horizon is not evidence: a window holding only
    future-dated rows reports NO history, where it used to report a period of
    training that had not happened yet."""
    engine = get_engine()
    with session_scope(engine) as s:
        _seed(s, dt.date(2026, 9, 20), 500.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        assert (
            get_load_history(s, granularity=granularity, periods=1, end_date=end_date)
            is None
        )


def test_the_last_day_of_a_month_is_still_the_future_on_the_day_before():
    """The one-day version of the same defect: asking about August through the
    30th used to read the 31st, because the window's bound was the month end."""
    engine = get_engine()
    with session_scope(engine) as s:
        _seed(s, dt.date(2026, 8, 31), 90.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        assert (
            get_load_history(
                s, granularity="month", periods=1, end_date=dt.date(2026, 8, 30)
            )
            is None
        )
        through_the_end = get_load_history(
            s, granularity="month", periods=1, end_date=dt.date(2026, 8, 31)
        )
    assert through_the_end.rows[0]["load"] == 90.0
    assert through_the_end.partial_period is None


# ── daily variability over the days that happened ────────────────────────────


@pytest.fixture
def uneven_week():
    """Mon 100, Tue 20, Wed 60 in the week of 2026-08-31, and nothing after."""
    engine = get_engine()
    with session_scope(engine) as s:
        _seed(s, dt.date(2026, 8, 31), 100.0)
        _seed(s, dt.date(2026, 9, 1), 20.0)
        _seed(s, dt.date(2026, 9, 2), 60.0)
    yield engine


def test_a_running_week_has_no_monotony_or_strain(uneven_week):
    """Read on the Wednesday, the week has three days of seven: Foster's monotony and strain
    are a whole week's (E-S136, D176), so the row has neither. It read 1.8 / 324.0 over the
    three days (and 0.7 / 126.0 padded with four zeroes before that), numbers about no week."""
    with use_athlete_zone(UTC), session_scope(uneven_week) as s:
        result = get_load_history(
            s, granularity="week", periods=1, end_date=dt.date(2026, 9, 2)
        )
    assert (result.rows[0]["monotony"], result.rows[0]["strain"]) == (None, None)
    assert result.partial_period.observed_days == 3


def test_monotony_is_the_elapsed_weeks_mean_over_its_population_sd():
    """Loads 100, 0, 100, 0, 100, 0, 100: mean 57.14 ÷ pstdev 49.49 = 1.1547, shown 1.2;
    strain 400 × 1.1547 = 461.9, never 400 × the rounded 1.2 (E-S136). The month holding the
    week has neither, and nor does a day row."""
    engine = get_engine()
    with session_scope(engine) as s:
        for offset in (0, 2, 4, 6):
            _seed(s, dt.date(2026, 8, 31) + dt.timedelta(days=offset), 100.0)
    with use_athlete_zone(UTC), session_scope(engine) as s:
        week = get_load_history(s, granularity="week", periods=1, end_date=dt.date(2026, 9, 6))
        month = get_load_history(s, granularity="month", periods=1, end_date=dt.date(2026, 9, 30))
        day = get_load_history(s, granularity="day", periods=1, end_date=dt.date(2026, 9, 6))
    assert week.partial_period is None
    assert (week.rows[0]["monotony"], week.rows[0]["strain"]) == (1.2, 461.9)
    assert month.partial_period is None
    assert (month.rows[0]["monotony"], month.rows[0]["strain"]) == (None, None)
    assert (day.rows[0]["monotony"], day.rows[0]["strain"]) == (None, None)


def test_an_elapsed_week_still_divides_by_its_real_rest_days(uneven_week):
    """The same week read once it has finished DOES count Thu–Sun, because those
    days happened and were rest. This is the number the fix must not move."""
    with use_athlete_zone(UTC), session_scope(uneven_week) as s:
        result = get_load_history(
            s, granularity="week", periods=1, end_date=dt.date(2026, 9, 6)
        )
    assert result.partial_period is None
    assert (result.rows[0]["monotony"], result.rows[0]["strain"]) == (0.7, 126.5)


@pytest.mark.parametrize("end_date", [None, dt.date(2026, 9, 6)], ids=["today", "named"])
def test_read_on_its_sunday_the_week_is_still_running(uneven_week, end_date):
    """The week holding today is still running on its Sunday too, by the overview's rule
    (``monotony.week_ended``, D176): no monotony or strain, though the evidence reaches the week's
    last day, whether the read defaults to today or names it. A Sunday read printed 0.7 / 126.5,
    a number the overview's weekly table did not print. Read back on the Monday, the week has both."""
    sunday_evening = dt.datetime(2026, 9, 6, 20, 0, tzinfo=UTC)
    with (use_athlete_zone(UTC), time_machine.travel(sunday_evening, tick=False),
          session_scope(uneven_week) as s):
        sunday = get_load_history(s, granularity="week", periods=1, end_date=end_date)
    with (use_athlete_zone(UTC), time_machine.travel(sunday_evening + dt.timedelta(hours=12), tick=False),
          session_scope(uneven_week) as s):
        monday = get_load_history(s, granularity="week", periods=2)
    assert sunday.partial_period is None  # the evidence reaches its Sunday
    assert (sunday.rows[0]["monotony"], sunday.rows[0]["strain"]) == (None, None)
    assert "none for the week holding today" in sunday.definitions["monotony"]
    ended = monday.rows[1]
    assert ended["period"] == "2026-08-31/2026-09-06"
    assert (ended["monotony"], ended["strain"]) == (0.7, 126.5)


# ── the default horizon is the ATHLETE'S today ───────────────────────────────


@pytest.fixture(autouse=False)
def utc_process_zone(monkeypatch):
    monkeypatch.setattr(tzmod, "local_zone", lambda: dt.timezone.utc)


@pytest.mark.parametrize(
    "zone,expected",
    [
        (MIDWAY, dt.date(2026, 9, 1)),
        (None, dt.date(2026, 9, 2)),  # UTC, the pinned process zone
        (KIRITIMATI, dt.date(2026, 9, 3)),
    ],
)
def test_the_default_horizon_is_the_athletes_today(sixty_days, utc_process_zone, zone, expected):
    """One instant, three calendars. 10:30 UTC on 2 September is 1 September in
    Midway (−11), 2 September in UTC and 3 September in Kiritimati (+14), so the
    open week is observed three days deep depending only on whose calendar it
    is. A read that took the host's day would answer 2 September for all three.
    """
    with time_machine.travel(dt.datetime(2026, 9, 2, 10, 30, tzinfo=UTC), tick=False):
        with use_athlete_zone(zone), session_scope(sixty_days) as s:
            result = get_load_history(s, granularity="week", periods=1)
            assert athlete_today() == expected
    assert result.partial_period is not None
    assert result.partial_period.observed_through == expected
    assert result.partial_period.observed_days == expected.weekday() + 1


# ── the period model's own contract ──────────────────────────────────────────


def test_a_period_cannot_be_observed_outside_itself():
    with pytest.raises(ValueError, match="outside the period"):
        LoadPeriod(
            start=dt.date(2026, 9, 1),
            end=dt.date(2026, 9, 30),
            observed_through=dt.date(2026, 10, 1),
        )
    with pytest.raises(ValueError, match="outside the period"):
        LoadPeriod(
            start=dt.date(2026, 9, 1),
            end=dt.date(2026, 9, 30),
            observed_through=dt.date(2026, 8, 31),
        )
