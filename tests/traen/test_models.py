from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session, session_scope
from traen.enums import SportType


def test_all_tables_created(engine):
    tables = set(inspect(engine).get_table_names())
    assert {
        "raw_activities",
        "activity_results",
        "activity_splits",
        "peak_efforts",
        "wellness_observations",
        "threshold_anchor_candidates",
        "sync_runs",
    } <= tables


def test_every_scoped_table_has_athlete_id(engine):
    """Every data table carries athlete_id (2b); only the tenant registry lacks it."""
    insp = inspect(engine)
    for table in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns(table)}
        if table in ("athletes", "alembic_version"):
            assert "athlete_id" not in cols, f"{table} should not be athlete-scoped"
        else:
            assert "athlete_id" in cols, f"{table} is missing athlete_id"


def test_raw_activity_roundtrip_and_result_link(engine):
    with session_scope(engine) as session:
        raw = RawActivity(
            provider="garmin",
            provider_activity_id="12345",
            raw_data={"activityName": "Morning Run"},
            generated_by="garmin_sync",
        )
        session.add(raw)
        session.flush()
        session.add(
            ActivityResult(
                raw_activity_id=raw.id,
                sport_type=SportType.RUN,
                started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
                duration_minutes=45,
                generated_by="garmin_sync",
            )
        )
    with session_scope(engine) as session:
        result = session.query(ActivityResult).one()
        assert result.sport_type == SportType.RUN


def test_raw_activity_unique_constraint_raises(engine):
    """Duplicate (provider, provider_activity_id) must raise IntegrityError on flush/commit."""
    with pytest.raises(IntegrityError):
        with session_scope(engine) as session:
            for _ in range(2):
                session.add(
                    RawActivity(
                        provider="garmin",
                        provider_activity_id="dup-id",
                        raw_data={},
                        generated_by="test",
                    )
                )
            session.flush()


def test_activity_result_started_at_tz_stripped(engine):
    """SQLite strips tzinfo on read-back; values are UTC by convention (see TimestampMixin note)."""
    aware_dt = datetime(2026, 6, 8, 7, 0, tzinfo=UTC)
    with session_scope(engine) as session:
        raw = RawActivity(
            provider="garmin",
            provider_activity_id="tz-test",
            raw_data={},
            generated_by="test",
        )
        session.add(raw)
        session.flush()
        session.add(
            ActivityResult(
                raw_activity_id=raw.id,
                sport_type=SportType.RUN,
                started_at=aware_dt,
                duration_minutes=30,
                generated_by="test",
            )
        )
    with session_scope(engine) as session:
        result = session.query(ActivityResult).one()
        # SQLite strips tz; treat as UTC by convention
        assert result.started_at.tzinfo is None


def test_activity_result_rich_columns_roundtrip(tmp_path):
    from traen.db.models import ActivityStream

    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="1", raw_data={},
                          generated_by="t", detail_data={"summaryDTO": {"directWorkoutRpe": 30}},
                          weather_data={"temp": 64})
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.RUN,
            started_at=datetime(2026, 5, 13, 7, 14, tzinfo=UTC),
            duration_minutes=34, generated_by="t", data_tier="full",
            garmin_load=63.4, aerobic_te=2.6, anaerobic_te=0.0, te_label="AEROBIC_BASE",
            vo2max=49.0, calories=447, bmr_calories=51, water_estimated_ml=612,
            avg_respiration=31.8, elevation_gain_m=31.0, avg_gct_ms=247.6,
            gct_balance_pct=50.42, avg_vertical_oscillation_cm=8.86,
            avg_stride_length_cm=104.92, avg_cadence=164.25, max_cadence=171.0,
            feel=75, workout_rpe=30, location_name="Riverside",
            garmin_hr_zones={"Z2": 26.8}, weather={"temp_c": 17.8}, steps=5583,
        )
        s.add(ar)
        s.flush()
        s.add(ActivityStream(activity_result_id=ar.id, step_s=5,
                             start_ts=datetime(2026, 5, 13, 7, 14, tzinfo=UTC),
                             payload=b"x"))
    with open_session() as s:
        got = s.query(ActivityResult).one()
        assert got.aerobic_te == 2.6 and got.workout_rpe == 30 and got.steps == 5583
        assert s.query(ActivityStream).one().payload == b"x"
        assert s.query(RawActivity).one().weather_data == {"temp": 64}


def test_same_provider_activity_id_allowed_across_athletes():
    """The uniqueness backstop is per athlete: a shared/family Garmin account
    (or copied legacy data) must not make the second athlete's insert fail —
    the sync dedupe SELECT is RLS-scoped, so a global constraint would brick
    that athlete's every sync."""
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user

    a_alice = provision_user("alice-shared@example.com")
    a_bob = provision_user("bob-shared@example.com")
    for aid in (a_alice, a_bob):
        with use_athlete(aid), open_session() as session:
            session.add(
                RawActivity(
                    provider="garmin",
                    provider_activity_id="shared-9999",
                    raw_data={},
                    generated_by="test",
                )
            )

    # ...while the same id twice for the SAME athlete still refuses.
    with pytest.raises(IntegrityError):
        with use_athlete(a_alice), open_session() as session:
            session.add(
                RawActivity(
                    provider="garmin",
                    provider_activity_id="shared-9999",
                    raw_data={},
                    generated_by="test",
                )
            )
            session.flush()
