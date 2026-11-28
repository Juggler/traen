"""The week summary groups on the athlete's calendar (audit §2.14).

A 23:30 Sunday session west of Greenwich is already Monday in UTC; keyed on the
UTC date it left its own week and opened the next one. CI runs UTC and cannot
see this without pinning a zone.
"""

from __future__ import annotations

import datetime as dt
import zoneinfo

from tests.traen.activity_fixtures import add_activity
from traen.analytics.week import get_week_summary
from traen.db.session import session_scope
from traen.timezone import use_athlete_zone

_NYC = zoneinfo.ZoneInfo("America/New_York")


def _seed(session, key: str, started_at: dt.datetime) -> None:
    add_activity(session, started_at, minutes=45, key=key, load_score=50.0)


def test_a_late_sunday_session_lands_in_its_own_iso_week(engine):
    # Sunday 2026-07-05 23:30 in New York == Monday 2026-07-06 03:30 UTC.
    sunday_night = dt.datetime(2026, 7, 6, 3, 30, tzinfo=dt.timezone.utc)
    # And a control mid-day Monday run, the same on every calendar.
    monday_noon = dt.datetime(2026, 7, 6, 16, 0, tzinfo=dt.timezone.utc)
    with session_scope(engine) as s:
        _seed(s, "sun", sunday_night)
        _seed(s, "mon", monday_noon)

    with use_athlete_zone(_NYC), session_scope(engine) as s:
        w27 = get_week_summary(s, "2026-W27")
        w28 = get_week_summary(s, "2026-W28")
    days27 = {d.date: [a.minutes for a in d.activities] for d in w27.days if d.activities}
    days28 = {d.date: [a.minutes for a in d.activities] for d in w28.days if d.activities}
    assert days27 == {dt.date(2026, 7, 5): [45]}  # Sunday's week keeps Sunday's run
    assert days28 == {dt.date(2026, 7, 6): [45]}  # Monday's week has only Monday's
    assert w27.totals.session_count == 1 and w28.totals.session_count == 1

    # The UTC calendar is the negative control: both runs read as Monday.
    with use_athlete_zone(dt.timezone.utc), session_scope(engine) as s:
        utc27 = get_week_summary(s, "2026-W27")
        utc28 = get_week_summary(s, "2026-W28")
    assert utc27.totals.session_count == 0
    assert utc28.totals.session_count == 2
