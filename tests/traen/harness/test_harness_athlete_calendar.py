"""The ``athlete-calendar`` guard must catch what it claims, in both directions.

Red on a planted ``a.started_at.date()`` (and on each other shape it names), green on
the same read through ``traen.timezone``, green on the served tree. The check takes
``root`` (a directory standing for the repository) and ``allowlist`` for exactly this:
the served package is never edited by a test.

The last test is not about the guard but about why it exists: it measures the
``time_machine`` blind spot the guard's docstring describes.
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import time_machine

from scripts.harness import architecture

ROOT = Path(__file__).resolve().parents[3]


_MODELS = '''\
from traen.db.base import UTCDateTime, mapped_column


class ActivityResult:
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class SyncRun:
    completed_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    window_end: Mapped[date] = mapped_column(Date, nullable=False)
'''

_TIMEZONE = '''\
def athlete_day(started_at, tz=None):
    return started_at.replace(tzinfo=UTC).astimezone(tz or athlete_zone()).date()
'''


def _tree(tmp_path: Path, **modules: str) -> Path:
    """A scratch repository: the models the instant names come from, the timezone home,
    and ``modules`` (``analytics/week.py`` -> source) under ``traen/``."""
    (tmp_path / "traen" / "db").mkdir(parents=True)
    (tmp_path / "traen" / "db" / "models.py").write_text(_MODELS, encoding="utf-8")
    (tmp_path / "traen" / "timezone.py").write_text(_TIMEZONE, encoding="utf-8")
    for rel, source in modules.items():
        path = tmp_path / "traen" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return tmp_path


def _check(root: Path, allowlist: dict | None = None):
    return architecture.check_athlete_calendar(root=root, allowlist={} if allowlist is None else allowlist)


def test_the_served_tree_keys_days_and_clocks_on_the_athletes_calendar():
    result = architecture.check_athlete_calendar()
    assert result.ok, result.detail


def test_the_instant_names_are_read_off_the_models():
    names = architecture.stored_instant_names(ROOT / "traen" / "db")
    assert {"started_at", "completed_at", "created_at", "updated_at"} <= names
    assert "window_end" not in names  # a Date column is a day already


def test_a_utc_date_off_a_stored_instant_fails_the_build(tmp_path):
    root = _tree(tmp_path, **{"analytics/week.py": "def day(a):\n    return a.started_at.date()\n"})
    result = _check(root)
    assert not result.ok
    assert "traen/analytics/week.py:2 in day: `a.started_at.date()`" in result.detail
    assert "athlete_day" in result.detail


def test_the_same_read_through_the_athletes_calendar_passes(tmp_path):
    root = _tree(tmp_path, **{"analytics/week.py": (
        "from traen.timezone import athlete_day, athlete_local\n"
        "def day(a, zone):\n"
        "    return athlete_day(a.started_at, zone), athlete_local(a.started_at, zone).hour\n"
    )})
    assert _check(root).ok


@pytest.mark.parametrize("expression", [
    "a.started_at.weekday()",
    "a.started_at.isoweekday()",
    "a.started_at.isocalendar()",
    "a.started_at.toordinal()",
    "a.started_at.year",
    "a.started_at.month",
    "a.started_at.day",
    "a.started_at.time()",
    "a.started_at.hour",
    "a.started_at.minute",
    "a.started_at.replace(tzinfo=None).date()",
    "started_at.date()",
])
def test_every_calendar_read_off_the_utc_clock_face_fails(tmp_path, expression):
    root = _tree(tmp_path, **{"analytics/consistency.py": f"def bucket(a, started_at):\n    return {expression}\n"})
    result = _check(root)
    assert not result.ok and f"`{expression}`" in result.detail


@pytest.mark.parametrize("expression", [
    # BH-38's print with the conversion dropped: the UTC clock face, called local.
    "data.last_sync.finished.completed_at.strftime('%Y-%m-%d %H:%M')",
    "a.started_at.strftime('%H:%M')",
    "f'{a.started_at:%H:%M} local'",
    "format(a.started_at, '%Y-%m-%d')",
    "a.started_at.ctime()",
    "a.started_at.timetuple()",
])
def test_printing_the_utc_clock_face_fails(tmp_path, expression):
    root = _tree(tmp_path, **{"analytics/overview.py": f"def line(a, data):\n    return {expression}\n"})
    result = _check(root)
    assert not result.ok and f"`{expression}`" in result.detail
    assert "format athlete_local(x)" in result.detail


@pytest.mark.parametrize("expression", [
    "athlete_local(a.started_at, zone).strftime('%H:%M')",
    "f'{athlete_local(a.started_at, zone):%H:%M} local'",
    "format(athlete_local(a.started_at, zone), '%Y-%m-%d')",
    "athlete_local(a.started_at, zone).minute",
    "f'{a.started_at}'",  # an ISO text, not a format: the `.isoformat()` ceiling
])
def test_the_same_print_on_the_athletes_clock_passes(tmp_path, expression):
    root = _tree(tmp_path, **{"analytics/overview.py": (
        "from traen.timezone import athlete_local\n"
        f"def line(a, zone):\n    return {expression}\n"
    )})
    assert _check(root).ok


def test_a_naive_astimezone_fails_and_an_aware_one_passes(tmp_path):
    root = _tree(tmp_path, **{"analytics/overview.py": (
        "import datetime as dt\n"
        "def line(data, run, zone):\n"
        "    now = dt.datetime.now(dt.timezone.utc).astimezone(zone)\n"
        "    return now, run.completed_at.astimezone(zone), data.last_sync.finished.completed_at.astimezone(zone)\n"
    )})
    result = _check(root)
    assert not result.ok
    assert "`run.completed_at.astimezone(zone)`" in result.detail
    assert "`data.last_sync.finished.completed_at.astimezone(zone)`" in result.detail
    assert "now(dt.timezone.utc).astimezone" not in result.detail
    assert "athlete_local" in result.detail


def test_a_replace_before_astimezone_is_seen_through_unless_it_stamps_a_zone(tmp_path):
    """``.replace(tzinfo=None)`` or ``.replace(microsecond=0)`` leaves the value naive, so the
    conversion after it still reads the process zone; ``.replace(tzinfo=UTC)`` stamps it."""
    root = _tree(tmp_path, **{"analytics/clock.py": (
        "import datetime as dt\n"
        "def local(a, zone):\n"
        "    stamped = a.started_at.replace(tzinfo=dt.timezone.utc).astimezone(zone)\n"
        "    return stamped, a.started_at.replace(tzinfo=None).astimezone(zone), "
        "a.started_at.replace(microsecond=0).astimezone(zone)\n"
    )})
    result = _check(root)
    assert not result.ok
    assert "`a.started_at.replace(tzinfo=None).astimezone(zone)`" in result.detail
    assert "`a.started_at.replace(microsecond=0).astimezone(zone)`" in result.detail
    assert "replace(tzinfo=dt.timezone.utc).astimezone" not in result.detail


def test_an_astimezone_with_no_zone_is_the_process_zone_whatever_it_converts(tmp_path):
    root = _tree(tmp_path, **{"sync/manual.py": "def label(moment):\n    return moment.astimezone()\n"})
    result = _check(root)
    assert not result.ok and "`moment.astimezone()`" in result.detail


def test_the_timezone_module_is_the_one_place_that_converts(tmp_path):
    """The same conversion, read in ``traen/timezone.py`` and in any other module."""
    conversion = "def to_local(started_at, tz):\n    return started_at.astimezone(tz)\n"
    root = _tree(tmp_path)
    (root / "traen" / "timezone.py").write_text(conversion, encoding="utf-8")
    assert _check(root).ok
    (root / "traen" / "analytics").mkdir()
    (root / "traen" / "analytics" / "clock.py").write_text(conversion, encoding="utf-8")
    result = _check(root)
    assert not result.ok and "traen/analytics/clock.py:2 in to_local" in result.detail
    assert "traen/timezone.py" not in result.detail


def test_a_new_utc_instant_column_is_guarded_the_day_it_lands(tmp_path):
    root = _tree(tmp_path, **{
        "db/answers.py": (
            "class Answer:\n"
            "    answered_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=True)\n"
        ),
        "analytics/answers.py": "def day(row):\n    return row.answered_at.date()\n",
    })
    result = _check(root)
    assert not result.ok and "`row.answered_at.date()`" in result.detail


def test_an_allowlisted_site_passes_and_a_stale_entry_fails(tmp_path):
    root = _tree(tmp_path, **{"analytics/dose.py": "def days(activity):\n    return activity.started_at.date()\n"})
    site = ("traen/analytics/dose.py", "days", "activity.started_at.date()")
    assert _check(root, {site: "BH-60: deferred"}).ok
    stale = ("traen/analytics/dose.py", "gone", "activity.started_at.date()")
    result = _check(root, {site: "BH-60: deferred", stale: "fixed elsewhere"})
    assert not result.ok
    assert "no longer occurs" in result.detail and "gone" in result.detail


def test_an_allowlisted_expression_in_another_function_is_still_an_offence(tmp_path):
    root = _tree(tmp_path, **{"analytics/dose.py": (
        "def days(activity):\n    return activity.started_at.date()\n"
        "def weeks(activity):\n    return activity.started_at.date()\n"
    )})
    result = _check(root, {("traen/analytics/dose.py", "days", "activity.started_at.date()"): "BH-60: deferred"})
    assert not result.ok and "in weeks:" in result.detail and "in days:" not in result.detail


def test_every_allowlist_entry_says_why():
    assert all(reason.strip() for reason in architecture.ATHLETE_CALENDAR_ALLOWLIST.values())


def test_a_utc_travel_destination_hides_a_naive_astimezone():
    """The blind spot, measured: a naive 05:00 (UTC, as a column reads back) converted with
    a bare ``.astimezone`` reads 07:00 Copenhagen under a UTC-aware travel destination —
    the right answer, by accident — and 05:00 under a Copenhagen-zoned one, which is what
    the deployment's ``TZ=Europe/Copenhagen`` process prints. A test written the first
    way passes on the bug; only the static guard sees the shape in every zone."""
    if not hasattr(time, "tzset"):
        pytest.skip("time_machine cannot set the process zone on this platform")
    copenhagen = ZoneInfo("Europe/Copenhagen")
    naive_utc = dt.datetime(2026, 10, 14, 5, 0)
    with time_machine.travel(dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc), tick=False):
        under_utc = naive_utc.astimezone(copenhagen)
    with time_machine.travel(dt.datetime(2026, 10, 14, 12, 0, tzinfo=copenhagen), tick=False):
        under_copenhagen = naive_utc.astimezone(copenhagen)
    assert under_utc.strftime("%H:%M") == "07:00"
    assert under_copenhagen.strftime("%H:%M") == "05:00"
