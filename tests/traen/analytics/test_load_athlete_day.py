"""Load days are the athlete's calendar days (audit §2.14).

A 22:30 UTC session in Copenhagen was done on the NEXT local day; charged to
the UTC date it moved a day of load one day early — a different CTL/ATL
trajectory and a different daily row from the one the athlete lived.
"""

from __future__ import annotations

import datetime as dt
import zoneinfo

from traen.analytics.load import compute_load_curve, get_load_history, seed_state
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import session_scope
from traen.enums import SportType
from traen.timezone import use_athlete_zone

_CPH = zoneinfo.ZoneInfo("Europe/Copenhagen")
LATE = dt.datetime(2026, 7, 5, 22, 30, tzinfo=dt.timezone.utc)  # 00:30 local on 6 July


def _activity(started_at: dt.datetime, load: float) -> ActivityResult:
    return ActivityResult(
        sport_type=SportType.BIKE, started_at=started_at, duration_minutes=60,
        load_score=load, data_tier="full", generated_by="t",
    )


def test_the_load_curve_charges_a_late_session_to_the_athletes_day():
    acts = [_activity(LATE, 100.0)]
    with use_athlete_zone(_CPH):
        local = compute_load_curve(acts, dt.date(2026, 7, 6), lookback_days=2)
        assert [(p.date, p.load) for p in local] == [(dt.date(2026, 7, 5), 0.0), (dt.date(2026, 7, 6), 100.0)]
        # The EMA seed at the END of 5 July has not seen the session yet on the
        # athlete's calendar — it happened on the 6th.
        assert seed_state(acts, dt.date(2026, 7, 5)) == (0.0, 0.0)
    with use_athlete_zone(dt.timezone.utc):
        utc = compute_load_curve(acts, dt.date(2026, 7, 6), lookback_days=2)
        assert [(p.date, p.load) for p in utc] == [(dt.date(2026, 7, 5), 100.0), (dt.date(2026, 7, 6), 0.0)]


def test_load_history_day_rows_and_window_follow_the_athletes_calendar(engine):
    with session_scope(engine) as s:
        raw = RawActivity(provider="garmin", provider_activity_id="late", raw_data={}, generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        s.add(_activity(LATE, 80.0).__class__(
            raw_activity_id=raw.id, sport_type=SportType.BIKE, started_at=LATE, duration_minutes=60,
            load_score=80.0, data_tier="full", generated_by="t",
        ))

    with use_athlete_zone(_CPH), session_scope(engine) as s:
        result = get_load_history(s, granularity="day", periods=2, end_date=dt.date(2026, 7, 6))
    assert result is not None
    assert [(r["period"], r["load"]) for r in result.rows] == [("2026-07-06", 80.0)]

    # A one-day window ending on 5 July must NOT pick the session up: the
    # window's UTC extent ends at local midnight, 22:00 UTC.
    with use_athlete_zone(_CPH), session_scope(engine) as s:
        assert get_load_history(s, granularity="day", periods=1, end_date=dt.date(2026, 7, 5)) is None

    with use_athlete_zone(dt.timezone.utc), session_scope(engine) as s:
        result = get_load_history(s, granularity="day", periods=2, end_date=dt.date(2026, 7, 6))
    assert [(r["period"], r["load"]) for r in result.rows] == [("2026-07-06", 0.0), ("2026-07-05", 80.0)]
