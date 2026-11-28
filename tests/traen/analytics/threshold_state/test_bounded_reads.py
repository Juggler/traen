"""Request-local batching preserves exact scientific windows and stream evidence."""
from datetime import date, datetime, timedelta

from sqlalchemy import event

from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import (
    derive_workout_candidates,
    prime_threshold_reads,
    stored_candidates_for_sport,
)
from traen.db.models import (
    AnchorId,
    AnchorSport,
)
from traen.enums import SportType
from traen.memo import analytics_memo, bounded_reads, memoized, tenant_key


def test_protocol_stream_payloads_are_fetched_in_one_query(db_session):
    for value in (280.0, 290.0, 300.0):
        protocol_activity(
            db_session, sport=SportType.BIKE, protocol_id="ftp_20min",
            main_duration_seconds=1200, channel="power", main_value=value,
        )
    db_session.expire_all()
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if "activity_streams" in statement and statement.lstrip().startswith("SELECT"):
            statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        with analytics_memo(), bounded_reads():
            candidates = derive_workout_candidates(db_session, AnchorSport.CYCLING, datetime(2026, 4, 6))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(candidates) == 3
    assert sorted(c.value for c in candidates) == [266.0, 275.5, 285.0]
    assert len(statements) == 1, "Deferred payload access must not add one SELECT per protocol test"
    assert "payload" in statements[0]


def test_batched_candidates_keep_order_boundaries_and_unprimed_horizons(db_session):
    early, late = datetime(2021, 4, 6), datetime(2026, 4, 6)
    dates = [early.date() - timedelta(days=366), early.date() - timedelta(days=365), early.date(),
             date(2023, 4, 6), late.date() - timedelta(days=365), late.date(), late.date(),
             late.date() + timedelta(days=1)]
    for index, day in enumerate(dates):
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250 + index, "W", day,
                      created_at=late + timedelta(seconds=index))
    db_session.flush()
    with analytics_memo(), bounded_reads():
        expected = {day: stored_candidates_for_sport(db_session, AnchorSport.CYCLING, day)
                    for day in (early, late, late + timedelta(days=1))}
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        with analytics_memo(), bounded_reads():
            prime_threshold_reads(db_session, [late, early, late])
            after_prime = len(statements)
            for day in (early, late):
                for sport in AnchorSport:
                    result = stored_candidates_for_sport(db_session, sport, day)
                    assert result == (expected[day] if sport == AnchorSport.CYCLING else [])
            # The stored candidates, their 120-day presence, the protocol links and the
            # provisional LTHR's pool (no LTHR is stored): one statement each.
            assert len(statements) == after_prime == 4
            # No upper bound is the existing presence-flag contract; a future candidate
            # may count here while remaining excluded from the actual anchor candidates.
            count = memoized(("any_candidate_in_120", tenant_key(), AnchorSport.CYCLING, late), lambda: -1)
            assert count == 3
            later = late + timedelta(days=1)
            assert stored_candidates_for_sport(db_session, AnchorSport.CYCLING, later) == expected[later]
            assert len(statements) == after_prime + 1
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert [c.source_date for c in expected[early]] == [early.date(), early.date() - timedelta(days=365)]
    assert [c.value for c in expected[late]][:2] == [256, 255]
    assert " OR " in statements[0], "Distant dates must keep distinct source windows, not load the intervening years"


def test_batched_protocol_links_keep_full_window_and_date_replay(db_session):
    inside = protocol_activity(
        db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
        channel="power", main_value=300.0,
    )
    before = datetime(2026, 4, 1, 16)
    after = datetime(2026, 4, 6)
    with analytics_memo(), bounded_reads():
        expected = {day: derive_workout_candidates(db_session, AnchorSport.CYCLING, day) for day in (before, after)}
    with analytics_memo(), bounded_reads():
        prime_threshold_reads(db_session, [before, after])
        actual = {day: derive_workout_candidates(db_session, AnchorSport.CYCLING, day) for day in (before, after)}
    assert actual == expected
    assert not actual[before] and len(actual[after]) == 1
    assert actual[after][0].evidence_ref["activity_id"] == str(inside.id)


def test_batched_sources_remain_athlete_scoped_inside_one_memo():
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user

    athletes = [(provision_user("batch-alice@example.com"), 250.0),
                (provision_user("batch-bob@example.com"), 300.0)]
    horizon = datetime(2026, 4, 6)
    for athlete, value in athletes:
        with use_athlete(athlete), open_session() as db:
            add_candidate(db, AnchorSport.CYCLING, AnchorId.FTP, value, "W", horizon.date())
    with analytics_memo(), bounded_reads():
        for athlete, value in athletes:
            with use_athlete(athlete), open_session() as db:
                prime_threshold_reads(db, [horizon])
                candidates = stored_candidates_for_sport(db, AnchorSport.CYCLING, horizon)
                assert [candidate.value for candidate in candidates] == [value]
