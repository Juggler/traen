"""Peak selection keeps provenance and rejects without fetching the archive."""
from collections import Counter
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, select, text

from tests.traen.activity_fixtures import add_activity
from traen.analytics.duration_curve import _build_bike_curve, _build_run_curve, get_duration_curve, get_duration_curves
from traen.analytics.flagged_recording import flagged_count_sentence
from traen.db.models import ActivityResult, PeakEffort
from traen.db.session import get_engine, open_session, session_scope
from traen.enums import SportType


@pytest.mark.parametrize("sport", ["bike", "run"])
def test_peak_selection_materializes_winners_and_all_rejections_only(sport):
    engine = get_engine()
    now = datetime.now()
    with session_scope(engine) as session:
        for i in range(100):
            activity_id = add_activity(session, now - timedelta(days=i), sport=SportType(sport), minutes=60 + i,
                                       key=f"curve-{i}", provider="test").id
            if sport == "bike":
                entries = [(300, None, 200 + i), (1200, None, 190 + i), (777, None, 500)]
            else:
                # Include every rejection (not just the minimum), a nonstandard
                # distance, and a legitimate effort for each supported anchor.
                entries = [(None, 5000, 1000 + i), (None, 400, 40 if i < 2 else 60 + i),
                           (None, 777, 200)]
            session.add_all([
                PeakEffort(activity_result_id=activity_id, sport_type=SportType(sport),
                           effort_type="power" if sport == "bike" else "pace",
                           duration_seconds=duration, distance_meters=distance,
                           value=value, recorded_at=now - timedelta(days=i))
                for duration, distance, value in entries
            ])
    with session_scope(engine) as session:
        source = list(session.execute(
            select(PeakEffort, ActivityResult.duration_minutes)
            .join(ActivityResult, ActivityResult.id == PeakEffort.activity_result_id)
        ))
        expected, messages = (_build_bike_curve(source), []) if sport == "bike" else _build_run_curve(source)
        materialized = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if "peak_efforts" in statement:
                materialized.append(cursor.rowcount)

        event.listen(engine, "after_cursor_execute", capture)
        try:
            result = get_duration_curve(session, sport=sport, lookback_weeks=None)
        finally:
            event.remove(engine, "after_cursor_execute", capture)
    assert result.rows == expected
    # Neither source query promises a cross-query row order. Preserve every
    # rejection, including duplicates, without depending on the query plan.
    assert Counter(result.sanity_messages) == Counter(messages)
    assert result.coverage.startswith(f"100 {sport} activities with peak efforts")
    assert materialized == [len(expected) + len(messages)]


def _activity(session, sport, *, days_ago, peaks, max_speed_ms=None, anomalies=None, key=None):
    when = datetime.now() - timedelta(days=days_ago)
    activity = add_activity(session, when, sport=SportType(sport), minutes=40, key=key, provider="test",
                            max_speed_ms=max_speed_ms, anomalies=anomalies)
    for anchor, value in peaks:
        session.add(PeakEffort(
            activity_result_id=activity.id, sport_type=SportType(sport),
            effort_type="power" if sport == "bike" else "pace",
            duration_seconds=anchor if sport == "bike" else None,
            distance_meters=anchor if sport == "run" else None,
            value=value, recorded_at=when,
        ))


def test_a_gps_speed_spike_leaves_the_run_out_of_the_curve():
    """The owner's glitch shape: a 400 m in 0:46 is slower than world-record pace,
    so the WR check passes it, but the run's speed channel read 13.8 m/s — a GPS
    jump. A run with no max speed recorded is not an artefact and stays."""
    with open_session() as session:
        _activity(session, "run", days_ago=3, peaks=[(400.0, 80.0)], max_speed_ms=6.2)
        _activity(session, "run", days_ago=5, peaks=[(400.0, 46.0), (5000.0, 1100.0)], max_speed_ms=13.8)
        _activity(session, "run", days_ago=7, peaks=[(5000.0, 1300.0)], max_speed_ms=None)
    with open_session() as session:
        result = get_duration_curve(session, sport="run", lookback_weeks=None)
    best = {row["anchor"]: row["best_time"] for row in result.rows}
    assert best == {"400m": "1:20", "5km": "21:40"}
    assert result.sanity_messages == [
        "1 run activity with a GPS speed spike or a flagged sensor artefact left out of the curve"
    ]


def test_a_power_spike_flag_leaves_the_ride_out_of_the_curve():
    """The transformer's `power_spikes` flag is one the threshold pipeline already
    refuses to extract from; the curve honours the same set."""
    with open_session() as session:
        _activity(session, "bike", days_ago=2, peaks=[(5, 900.0), (1200, 280.0)])
        _activity(session, "bike", days_ago=4, peaks=[(5, 1600.0), (1200, 300.0)], anomalies=["power_spikes"])
    with open_session() as session:
        result = get_duration_curve(session, sport="bike", lookback_weeks=None)
    best = {row["anchor"]: row["best_power_w"] for row in result.rows}
    assert best == {"5s": 900, "20min": 280}
    assert result.sanity_messages == ["1 bike activity with a flagged sensor artefact left out of the curve"]


def test_a_recording_the_athlete_flagged_is_left_out_in_words_of_its_own():
    """WP11: the athlete's glitch flag is one of the blocking anomalies, but nothing measured it, so the
    curve says so apart from the sensor artefacts. One activity is counted once, under the flag."""
    with open_session() as session:
        _activity(session, "run", days_ago=3, peaks=[(1000.0, 260.0)], max_speed_ms=4.4)
        _activity(session, "run", days_ago=5, peaks=[(1000.0, 200.0)], max_speed_ms=6.1, anomalies=["athlete_flagged"])
        _activity(session, "run", days_ago=6, peaks=[(1000.0, 190.0)], max_speed_ms=14.0,
                  anomalies=["athlete_flagged"])  # a spike as well: still the athlete's flag
        _activity(session, "run", days_ago=7, peaks=[(1000.0, 180.0)], max_speed_ms=13.8)
        _activity(session, "bike", days_ago=2, peaks=[(1200, 300.0)], anomalies=["missing_hr_data", "athlete_flagged"])
    with open_session() as session:
        run = get_duration_curve(session, sport="run", lookback_weeks=None)
        bike = get_duration_curve(session, sport="bike", lookback_weeks=None)
    assert {row["anchor"]: row["best_time"] for row in run.rows} == {"1km": "4:20"}
    assert run.sanity_messages == [
        "1 run activity with a GPS speed spike or a flagged sensor artefact left out of the curve",
        flagged_count_sentence(2, "left out of the run curve"),
    ]
    assert run.flagged == 2
    # Counted apart, in the flag's words (WP34): never "the athlete flagged", since the operator may have.
    assert run.sanity_messages[1].startswith("2 recordings flagged as a glitch left out of the run curve: their time")
    assert bike.rows == []
    assert bike.sanity_messages == [flagged_count_sentence(1, "left out of the bike curve")]


def test_a_window_can_end_before_today():
    """Two periods (this block and the last) need a window with an end."""
    with open_session() as session:
        _activity(session, "bike", days_ago=20, peaks=[(1200, 300.0)])
        _activity(session, "bike", days_ago=2, peaks=[(1200, 350.0)])
    today = datetime.now().date()
    with open_session() as session:
        earlier = get_duration_curve(
            session, sport="bike", start=today - timedelta(days=30), end=today - timedelta(days=10),
        )
        recent = get_duration_curve(session, sport="bike", start=today - timedelta(days=9))
    assert [row["best_power_w"] for row in earlier.rows] == [300]
    assert [row["best_power_w"] for row in recent.rows] == [350]
    assert "to " + (today - timedelta(days=10)).isoformat() in earlier.coverage


def test_run_rejections_keep_no_data_semantics_and_nonstandard_coverage():
    with open_session() as session:
        activity = add_activity(session, datetime.now(), minutes=5, key="only-rejected", provider="test")
        session.add(PeakEffort(activity_result_id=activity.id, sport_type=SportType.RUN,
                               effort_type="pace", distance_meters=5000, value=700,
                               recorded_at=datetime.now()))
    with open_session() as session:
        result = get_duration_curve(session, sport="run")
    assert result.rows == [] and result.coverage == "no data"
    assert "5km" in result.missing
    assert len(result.sanity_messages) == 1


def test_a_tie_names_the_earliest_effort_as_the_stats_read_does():
    """B-4: equal efforts are common (run peaks are whole seconds), and the tie names the
    curve row's source run. The winners were numbered `row_number() OVER ()`, an order
    Postgres ties to nothing, while the Stats read orders by recorded_at, id. On a history
    a backfill wrote newest first the planner scans the heap, so the overview named the
    newest of three equal 5 km bests and Stats the oldest."""
    engine = get_engine()
    tied = (5, 50, 150)
    with session_scope(engine) as session:
        for days_ago in range(1, 200):  # newest first, as a backfill writes them
            best = 1500.0 if days_ago in tied else 1600.0 + days_ago
            _activity(session, "run", days_ago=days_ago, peaks=[(5000.0, best)], key=f"tie-{days_ago}")
    with session_scope(engine) as session:
        session.execute(text("ANALYZE activity_results"))
        session.execute(text("ANALYZE peak_efforts"))
    today = datetime.now().date()
    start = today - timedelta(days=365)
    with session_scope(engine) as session:
        overview = get_duration_curve(session, sport="run", lookback_weeks=None)
        stats = get_duration_curves(session, sport="run", starts=(start,), end=today)
    (row,) = overview.rows
    (stats_row,) = stats[start]
    assert row["source_activity_id"] == stats_row["source_activity_id"]
    assert row["source_date"] == (today - timedelta(days=max(tied))).isoformat()


def test_the_missing_anchors_are_named_in_anchor_order():
    """B-13: with no row at all the anchors were a set's order, which varies with the hash seed
    between processes; they are the curve's own order, as when some rows exist."""
    engine = get_engine()
    with session_scope(engine) as session:
        _activity(session, "bike", days_ago=2, peaks=[(1200, 300.0)], anomalies=["power_spikes"])
    with session_scope(engine) as session:
        result = get_duration_curve(session, sport="bike")
    assert result.rows == []
    assert result.missing == ["5s", "30s", "1min", "3min", "5min", "12min", "20min", "60min"]
