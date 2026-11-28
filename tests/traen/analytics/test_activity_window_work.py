"""A window lookup must not rescan a whole archive on each consumer call."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from traen.analytics.activity_history import activities_between
from traen.memo import analytics_memo


def test_activity_dates_are_indexed_once_and_bounds_stay_inclusive(monkeypatch):
    reads = []

    class Activity(SimpleNamespace):
        def __getattribute__(self, name):
            if name == "started_at":
                reads.append(1)
            return super().__getattribute__(name)

    start = datetime(2016, 1, 1)
    rows = [Activity(started_at=start + timedelta(days=i)) for i in range(3000)]
    monkeypatch.setattr("traen.analytics.activity_history.all_activities", lambda session: rows)
    with analytics_memo():
        for offset in range(2900, 2950):
            lo = (start + timedelta(days=offset)).replace(tzinfo=timezone.utc)
            hi = lo + timedelta(days=6)
            assert activities_between(None, lo, hi) == rows[offset:offset + 7]
    assert len(reads) == len(rows), "Every weekly read scanned the entire history again"


def test_history_defers_details_and_hydrates_only_requested_detached_rows():
    from sqlalchemy import event, inspect

    from traen.analytics.activity_history import all_activities, hydrate_activity_columns
    from traen.db.models import ActivityResult, RawActivity
    from traen.db.session import get_engine, session_scope
    from traen.enums import SportType

    engine = get_engine()
    with session_scope(engine) as s:
        for i in range(100):
            raw = RawActivity(provider="test", provider_activity_id=f"details-{i}",
                              raw_data={}, generated_by="test")
            s.add(raw)
            s.flush()
            s.add(ActivityResult(
                raw_activity_id=raw.id, sport_type=SportType.BIKE,
                started_at=datetime(2020, 1, 1) + timedelta(days=i),
                duration_minutes=60, generated_by="test",
                weather={"temperature": i}, interval_analysis={"detail": "x" * 2048},
            ))

    with analytics_memo():
        with session_scope(engine) as s:
            history = all_activities(s)
            assert all({"weather", "interval_analysis"} <= inspect(a).unloaded for a in history)
        # The request memo legitimately outlives this short session.
        assert all(inspect(a).detached for a in history)
        reads = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT") and "activity_results" in statement:
                reads.append(cursor.rowcount)

        event.listen(engine, "after_cursor_execute", capture)
        try:
            with session_scope(engine) as s:
                hydrate_activity_columns(s, history[-10:], ActivityResult.interval_analysis)
                hydrate_activity_columns(s, history[-5:], ActivityResult.interval_analysis)
                hydrate_activity_columns(s, history[-3:], ActivityResult.weather)
                assert not s.dirty
        finally:
            event.remove(engine, "after_cursor_execute", capture)
        assert reads == [10, 3]
        assert all(a.interval_analysis == {"detail": "x" * 2048} for a in history[-10:])
        assert [a.weather for a in history[-3:]] == [{"temperature": i} for i in range(97, 100)]
        assert all({"weather", "interval_analysis"} <= inspect(a).unloaded for a in history[:-10])
