"""ISO-week and Monday math has one home (``traen/plan/dates.py``).

The dated cases are where an ISO week is not the calendar's: a year with a week 53, a 1 January
that belongs to the previous year's last week, a leap day, a span across the year's edge, an
empty span, and the weeks that do not exist.
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.week import _checked_iso_week, last_complete_iso_week
from traen.interactions.athlete_input import _planned_date
from traen.plan.dates import (
    iso_week_of,
    iso_weeks_back,
    iso_weeks_between,
    monday_of,
    sunday_of,
    week_monday,
    week_span,
    weekday_abbr,
    weekday_code,
    weekday_name,
)


def test_a_year_with_a_week_53():
    assert iso_week_of(dt.date(2026, 12, 31)) == "2026-W53"
    assert week_span("2026-W53") == (dt.date(2026, 12, 28), dt.date(2027, 1, 3))
    assert iso_weeks_back("2027-W01", 3) == ["2026-W52", "2026-W53", "2027-W01"]
    assert _checked_iso_week(" 2026-W53\n") == "2026-W53"


def test_1_january_can_be_in_the_previous_years_last_week():
    new_year = dt.date(2027, 1, 1)  # a Friday
    assert iso_week_of(new_year) == "2026-W53"
    assert (monday_of(new_year), sunday_of(new_year)) == (dt.date(2026, 12, 28), dt.date(2027, 1, 3))
    assert (weekday_code(new_year), weekday_name(new_year), weekday_abbr(new_year)) == ("fri", "Friday", "Fri")
    assert iso_week_of(dt.date(2023, 1, 1)) == "2022-W52"  # a Sunday
    assert iso_week_of(dt.date(2025, 12, 29)) == "2026-W01"  # and a December Monday in the next year's first


def test_a_leap_day():
    leap = dt.date(2028, 2, 29)  # a Tuesday
    assert iso_week_of(leap) == "2028-W09"
    assert week_span("2028-W09") == (dt.date(2028, 2, 28), dt.date(2028, 3, 5))
    assert _planned_date("2028-W09", "tue") == "2028-02-29"
    assert _planned_date("2028-W09", "2028-02-29") == "2028-02-29"  # an older row's ISO date


def test_a_span_across_the_years_edge_and_the_last_complete_week():
    assert iso_weeks_between(dt.date(2026, 12, 30), dt.date(2027, 1, 11)) == ["2026-W53", "2027-W01", "2027-W02"]
    assert iso_weeks_between(dt.date(2027, 1, 3), dt.date(2027, 1, 3)) == ["2026-W53"]
    assert last_complete_iso_week(dt.date(2027, 1, 4)) == "2026-W53"  # a Monday: the week just ended
    assert last_complete_iso_week(dt.date(2027, 1, 3)) == "2026-W52"  # a Sunday: its own week is not done


def test_an_empty_span_holds_no_week():
    assert iso_weeks_between(dt.date(2026, 3, 10), dt.date(2026, 3, 9)) == []


@pytest.mark.parametrize(("iso_week", "message"), [
    ("2026-W54", "Invalid ISO week: '2026-W54' — week 54 does not exist in year 2026."),
    ("2027-W53", "Invalid ISO week: '2027-W53' — week 53 does not exist in year 2027."),
    ("2026-W00", "Invalid ISO week: '2026-W00' — week 0 does not exist in year 2026."),
    ("2026-W5", "Invalid ISO week format: '2026-W5'. Expected 'YYYY-Www' (e.g. '2026-W24')."),
])
def test_a_week_that_does_not_exist_is_refused(iso_week, message):
    with pytest.raises(ValueError) as refused:
        _checked_iso_week(iso_week)
    assert str(refused.value) == message
    if "format" not in message:
        with pytest.raises(ValueError):
            week_monday(iso_week)


@pytest.mark.parametrize(("iso_week", "day"), [
    ("2026-W54", "mon"), ("2026W10", "mon"), ("2026-Wxx", "mon"),
    ("2026-W10", "2026-02-30"), ("2026-W10", ""), ("2026-W10", None), ("2026-W10", "monday"),
])
def test_a_planned_date_that_names_no_day_is_none(iso_week, day):
    assert _planned_date(iso_week, day) is None
