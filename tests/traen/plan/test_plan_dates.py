"""The date boundary (``traen.plan.dates``): tools speak ISO dates, storage keeps
``(iso_week, day)``, and a stored ``day`` is never rewritten — it is part of the
activity-link id (``iso_week:position:day:sport:slug``)."""

from __future__ import annotations

import datetime as dt

import pytest

from traen.plan.dates import (
    WEEKDAY_CODES,
    iso_week_of,
    parse_iso_date,
    session_date,
    storage_pair,
    week_monday,
    weekday_code,
)


def test_the_week_and_weekday_of_a_date_and_back():
    tuesday = dt.date(2026, 10, 20)
    assert iso_week_of(tuesday) == "2026-W43"
    assert weekday_code(tuesday) == "tue"
    assert week_monday("2026-W43") == dt.date(2026, 10, 19)
    assert session_date("2026-W43", "tue") == tuesday
    # Every weekday code resolves inside its week, Monday first.
    assert [session_date("2026-W43", code) for code in WEEKDAY_CODES] == [
        dt.date(2026, 10, 19) + dt.timedelta(days=i) for i in range(7)
    ]


def test_a_legacy_iso_date_day_resolves_as_itself():
    assert session_date("2026-W43", "2026-10-21") == dt.date(2026, 10, 21)


def test_the_iso_year_is_not_the_calendar_year():
    """31 December 2026 is a Thursday in 2026-W53; 1 January 2027 is in it too."""
    assert iso_week_of(dt.date(2026, 12, 31)) == "2026-W53"
    assert iso_week_of(dt.date(2027, 1, 1)) == "2026-W53"
    assert storage_pair(dt.date(2027, 1, 1)) == ("2026-W53", "fri")


def test_a_new_or_moved_session_is_stored_under_its_dates_week_and_weekday():
    assert storage_pair(dt.date(2026, 10, 20)) == ("2026-W43", "tue")
    # Stored on Tuesday, moved to Thursday of the next week.
    assert storage_pair(dt.date(2026, 10, 29), ("2026-W43", "tue")) == ("2026-W44", "thu")


def test_a_session_that_keeps_its_date_keeps_its_stored_pair_verbatim():
    """Rewriting ``tue`` as ``2026-10-20`` (or the reverse) would dangle every activity
    link the session has: the stored form wins whenever it already names the date."""
    assert storage_pair(dt.date(2026, 10, 20), ("2026-W43", "tue")) == ("2026-W43", "tue")
    assert storage_pair(dt.date(2026, 10, 21), ("2026-W43", "2026-10-21")) == ("2026-W43", "2026-10-21")
    # A legacy ISO day that moves is placed by its new date, as a weekday code.
    assert storage_pair(dt.date(2026, 10, 22), ("2026-W43", "2026-10-21")) == ("2026-W43", "thu")


def test_an_iso_date_is_parsed_strictly():
    assert parse_iso_date("2026-10-20", what="day") == dt.date(2026, 10, 20)
    assert parse_iso_date(dt.date(2026, 10, 20), what="day") == dt.date(2026, 10, 20)  # an unquoted YAML date
    with pytest.raises(ValueError, match=r"day must be an ISO date \(YYYY-MM-DD\), got 'tue' — a weekday names no"):
        parse_iso_date("tue", what="day")
    with pytest.raises(ValueError, match="not a date and time"):
        parse_iso_date(dt.datetime(2026, 10, 20, 8, 0), what="day")
    for junk in ("20-10-2026", "2026-10-32", "", None, "2026/10/20"):
        with pytest.raises(ValueError, match="must be an ISO date"):
            parse_iso_date(junk, what="day")
