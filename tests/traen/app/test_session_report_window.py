"""The athlete's session reports in ``list_interactions``, by when they wrote them, and the
record's instants on their clock (the bug hunt's BH-15 and BH-38's session-report sites).

``list_interactions`` promises the athlete's own input since a date, but selected session
reports by when the ACTIVITY started: words written today about a run a month ago — and the
health flag they raise — were missing from the default read. A report is listed now when it
was written in the window, on the athlete's days, or when its activity started in it; the
row keeps the activity's own date. ``recorded_at`` and ``updated_at`` were naive UTC text,
which reads as local time two hours early in a Copenhagen summer; they carry the offset now.

The database stamps a record with its own clock, which ``time_machine`` does not move, so a
test that needs a record written at a given moment sets the stamp itself.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import select, update

from tests.traen.activity_fixtures import add_activity
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.timezone import use_athlete_zone

SUBJECT = "wp8-window@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 14 October 2026, midday on the athlete's clock.
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)


@pytest.fixture(autouse=True)
def _the_athletes_own_claude():
    with time_machine.travel(NOW, tick=False), use_tool_caller("mcp"):
        yield


@pytest.fixture
def aid():
    return provision_user(SUBJECT)


def _activity(aid, day: dt.date, key: str) -> None:
    """A watch run at 07:00 on the athlete's clock that day."""
    start = dt.datetime.combine(day, dt.time(7, 0), tzinfo=CPH).astimezone(dt.UTC)
    with use_athlete(aid), open_session() as s:
        add_activity(s, start, minutes=45, key=key, title="Easy run", distance_km=8.0,
                     raw_data={"activityId": key, "activityType": {"typeKey": "running"}})


def _written_at(aid, key: str, moment: dt.datetime) -> None:
    """Stamp the record on ``key`` as written at ``moment`` (the DB's clock does not travel)."""
    with use_athlete(aid), open_session() as s:
        raw_id = s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == key)).scalar_one()
        s.execute(update(SessionReport).where(SessionReport.raw_activity_id == raw_id)
                  .values(created_at=moment, updated_at=moment))


def _report(key: str, fields: dict) -> dict:
    with use_subject(SUBJECT):
        return tools.record_session_report(key, fields)


def _cph_offset_at(stored: dt.datetime) -> dt.timedelta | None:
    """Copenhagen's offset at a stored instant (naive UTC, as the column reads back)."""
    return stored.replace(tzinfo=dt.UTC).astimezone(CPH).utcoffset()


def test_a_report_written_today_on_a_run_a_month_ago_is_in_the_default_read(aid):
    """The hunt's P11, inverted."""
    with use_athlete_zone("Europe/Copenhagen"):
        _activity(aid, dt.date(2026, 9, 14), "g-old")
        _report("g-old", {"notes": "my achilles has hurt since this run"})
        _written_at(aid, "g-old", NOW)
        with use_subject(SUBJECT):
            out = tools.list_interactions()
    [report] = out["session_reports"]
    assert (report["activity_key"], report["date"]) == ("g-old", "2026-09-14")  # the activity's own day
    assert [(f["flag"], f["source"], f["ref"], f["words"]) for f in out["flags"]] == [
        ("health", "session_report", "g-old", ["hurt"]),
    ]


def test_an_old_report_on_an_old_run_stays_out_of_the_window(aid):
    with use_athlete_zone("Europe/Copenhagen"):
        _activity(aid, dt.date(2026, 9, 14), "g-old")
        _report("g-old", {"session_rpe": 4})
        _written_at(aid, "g-old", dt.datetime(2026, 9, 14, 18, 0, tzinfo=CPH))
        with use_subject(SUBJECT):
            assert tools.list_interactions()["session_reports"] == []
            assert [r["activity_key"] for r in tools.list_interactions(since="2026-09-14")["session_reports"]] == [
                "g-old"
            ]


@pytest.mark.parametrize("zone, inside, outside", [
    # 00:30 and 23:30 on the athlete's clock either side of the window's first local midnight.
    ("Europe/Copenhagen", dt.datetime(2026, 10, 13, 22, 30, tzinfo=dt.UTC),
     dt.datetime(2026, 10, 13, 21, 30, tzinfo=dt.UTC)),
    ("America/New_York", dt.datetime(2026, 10, 14, 4, 30, tzinfo=dt.UTC),
     dt.datetime(2026, 10, 14, 3, 30, tzinfo=dt.UTC)),
])
def test_the_window_is_the_athletes_days(aid, zone, inside, outside):
    with use_athlete_zone(zone):
        _activity(aid, dt.date(2026, 9, 1), "g-inside")
        _activity(aid, dt.date(2026, 9, 2), "g-outside")
        _report("g-inside", {"notes": "late words"})
        _report("g-outside", {"notes": "earlier words"})
        _written_at(aid, "g-inside", inside)
        _written_at(aid, "g-outside", outside)
        with use_subject(SUBJECT):
            listed = tools.list_interactions(since="2026-10-14")["session_reports"]
    assert [r["activity_key"] for r in listed] == ["g-inside"]


def test_the_records_instants_carry_the_athletes_offset(aid):
    """BH-38: an ISO time with no offset asserts local time; the stored instant is UTC.

    The database stamps both instants with its own clock, which ``time_machine`` does not
    move, so the offset to expect is the athlete's zone's at the stamped instant: +02:00 in a
    Copenhagen summer, +01:00 in winter, never UTC's. A written-down +02:00 went red when the
    clocks went back on 25 October 2026 (#571).
    """
    with use_athlete_zone("Europe/Copenhagen"):
        _activity(aid, dt.date(2026, 10, 13), "g-recent")
        written = _report("g-recent", {"session_rpe": 6})
        with use_athlete(aid), open_session() as s:
            stored = s.execute(select(SessionReport.created_at, SessionReport.updated_at)).one()
        with use_subject(SUBJECT):
            [listed] = tools.list_interactions()["session_reports"]
    for view in (written, listed):
        recorded = dt.datetime.fromisoformat(view["recorded_at"])
        updated = dt.datetime.fromisoformat(view["updated_at"])
        assert recorded.utcoffset() == _cph_offset_at(stored.created_at)
        assert recorded == stored.created_at.replace(tzinfo=dt.UTC)
        assert updated.utcoffset() == _cph_offset_at(stored.updated_at)
        assert updated == stored.updated_at.replace(tzinfo=dt.UTC)
