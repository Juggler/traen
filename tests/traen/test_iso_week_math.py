"""ISO-week and Monday math has one home (``traen/plan/dates.py``).

Each former copy, as it stood, is kept below and compared with what replaced it over every day of
late 2023 to early 2029: two years with a week 53 (2026, 2028), a leap day, and every year's edge,
where an ISO week's year is not the calendar's. The spans are every start in that range with ends
from ten days before it to nine weeks after: the four Monday walks agree wherever their callers can
reach (``end`` not before ``start``: each caller refuses or returns first), and the two that read
the days themselves agree everywhere, an empty span included.
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.week import _checked_iso_week, last_complete_iso_week
from traen.plan.dates import (
    WEEKDAY_ABBRS,
    WEEKDAY_CODES,
    WEEKDAY_NAMES,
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
from traen.plan.session_read import date_or_none

DAYS = [dt.date(2023, 12, 1) + dt.timedelta(days=n) for n in range((dt.date(2029, 1, 31) - dt.date(2023, 12, 1)).days)]
WEEKS = sorted({iso_week_of(day) for day in DAYS})


# ── the former copies, verbatim ──────────────────────────────────────────────
def _monday_copy(d):  # baselines, dashboard/_dates, checks, distribution, load, periods, plan_view, dispatch, …
    return d - dt.timedelta(days=d.weekday())


def _sunday_copy(d):  # app/tools/plan._date_range, periods.compute_window
    return d + dt.timedelta(days=6 - d.weekday())


def _label_copy(d):  # execution, execution_flags, plan_measures, week, retransform_dry_run
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _sliced_monday_copy(iso_week):  # brief._monday, plan_measures._week_days, rest.plan_weeks
    return dt.date.fromisocalendar(int(iso_week[:4]), int(iso_week[6:]), 1)


def _sliced_sunday_copy(iso_week):  # frozen._sunday, write._days_of_week
    return dt.date.fromisocalendar(int(iso_week[:4]), int(iso_week[6:]), 7)


def _monday_walk_copy(start, end):  # coach/read._weeks_between, audit weeks_holding, projection, plan_due
    weeks, day = [], start - dt.timedelta(days=start.weekday())
    while day <= end:
        weeks.append(iso_week_of(day))
        day += dt.timedelta(days=7)
    return weeks


def _window_copy(start, end):  # execution_flags._iso_weeks_in_window
    labels: list[str] = []
    cursor = start
    while cursor <= end:
        iso = cursor.isocalendar()
        label = f"{iso.year}-W{iso.week:02d}"
        if label not in labels:
            labels.append(label)
        cursor += dt.timedelta(days=7 - cursor.weekday())
    return labels


def _day_set_copy(start, end):  # plan_measures.done_of_planned_between
    return sorted({_label_copy(start + dt.timedelta(days=i)) for i in range((end - start).days + 1)})


def _weeks_back_copy(end_iso_week, count):  # execution.iso_weeks_back
    monday = week_monday(end_iso_week)
    weeks = []
    for i in range(count - 1, -1, -1):
        d = monday - dt.timedelta(weeks=i)
        iso = d.isocalendar()
        weeks.append(f"{iso.year}-W{iso.week:02d}")
    return weeks


def _last_complete_copy(today):  # week._last_complete_week, as last_complete_iso_week labelled it
    last_sunday = today - dt.timedelta(days=today.weekday() + 1)
    iso = last_sunday.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _planned_date_copy(iso_week, day):  # interactions.athlete_input._planned_date, now plan.session_read.date_or_none
    try:
        if day in WEEKDAY_CODES:
            year, week = iso_week.split("-W")
            return dt.date.fromisocalendar(int(year), int(week), WEEKDAY_CODES.index(day) + 1).isoformat()
        return dt.date.fromisoformat(day or "").isoformat()
    except ValueError:
        return None


def _periods_covering_copy(today, first):  # app/tools/reads._periods_covering, granularity "week"
    return (today - dt.timedelta(days=today.weekday()) - (first - dt.timedelta(days=first.weekday()))).days // 7 + 1


# ── each replacement against its copies ──────────────────────────────────────
def test_a_days_week_monday_sunday_label_and_weekday_are_what_every_copy_said():
    for day in DAYS:
        assert monday_of(day) == _monday_copy(day)
        assert sunday_of(day) == _sunday_copy(day)
        assert iso_week_of(day) == _label_copy(day)
        assert int(iso_week_of(day)[6:]) == day.isocalendar()[1]  # periods.period_label's "W45"
        assert last_complete_iso_week(day) == _last_complete_copy(day)
        assert weekday_code(day) == ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
        # session_analysis.context._WEEKDAYS and week._WEEKDAY_NAMES; plan.session_read._WEEKDAY_LABELS and
        # plan_view._WEEKDAY_ABBR
        assert weekday_name(day) == ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
                                     "Sunday")[day.weekday()]
        assert weekday_abbr(day) == ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day.weekday()]
    assert WEEKDAY_NAMES[0] == "Monday" and WEEKDAY_ABBRS[6] == "Sun"


def test_a_weeks_days_are_what_every_copy_said():
    for iso_week in WEEKS:
        assert week_monday(iso_week) == _sliced_monday_copy(iso_week)
        assert week_span(iso_week) == (_sliced_monday_copy(iso_week), _sliced_sunday_copy(iso_week))
        assert _checked_iso_week(iso_week) == iso_week
        assert _checked_iso_week(f" {iso_week}\n") == iso_week
        for count in (1, 2, 8, 13):
            assert iso_weeks_back(iso_week, count) == _weeks_back_copy(iso_week, count)


def test_the_weeks_a_span_holds_are_what_every_copy_said():
    for start in DAYS[::3]:
        for offset in range(-10, 64):
            end = start + dt.timedelta(days=offset)
            weeks = iso_weeks_between(start, end)
            assert weeks == _window_copy(start, end) == _day_set_copy(start, end)
            if end >= start:
                assert weeks == _monday_walk_copy(start, end)
            assert (monday_of(end) - monday_of(start)).days // 7 + 1 == _periods_covering_copy(end, start)


def _planned_date(iso_week, day):
    found = date_or_none(iso_week, day)
    return found.isoformat() if found is not None else None


def test_a_planned_sessions_date_is_what_the_input_read_said():
    for iso_week in WEEKS[::5]:
        for day in (*WEEKDAY_CODES, week_monday(iso_week).isoformat(), "2026-02-30", "", None, "monday", "Mon"):
            assert _planned_date(iso_week, day) == _planned_date_copy(iso_week, day)
    for broken in ("2026W10", "2026-W54", "2026-Wxx"):
        assert _planned_date(broken, "mon") == _planned_date_copy(broken, "mon") is None


@pytest.mark.parametrize(("iso_week", "message"), [
    ("2026-W54", "Invalid ISO week: '2026-W54' — week 54 does not exist in year 2026."),
    ("2027-W53", "Invalid ISO week: '2027-W53' — week 53 does not exist in year 2027."),
    ("2026-W00", "Invalid ISO week: '2026-W00' — week 0 does not exist in year 2026."),
    ("2026-W5", "Invalid ISO week format: '2026-W5'. Expected 'YYYY-Www' (e.g. '2026-W24')."),
])
def test_the_week_summary_refuses_a_week_as_it_did(iso_week, message):
    with pytest.raises(ValueError) as refused:
        _checked_iso_week(iso_week)
    assert str(refused.value) == message
