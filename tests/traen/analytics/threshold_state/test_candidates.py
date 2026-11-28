from __future__ import annotations

import uuid
from datetime import date, datetime

from tests.traen.activity_fixtures import add_raw
from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import derive_workout_candidates, load_stored_candidates
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
)
from traen.enums import SportType

# ---------------------------------------------------------------------------
# Helper: create the RawActivity FK prerequisite for ActivityResult
# ---------------------------------------------------------------------------


def _raw(db, *, raw_data: dict | None = None) -> uuid.UUID:
    return add_raw(db, provider="test", raw_data=raw_data).id


def test_load_stored_candidates_filters_and_orders(db_session):
    for v, d in [(260, date(2026, 1, 1)), (268, date(2026, 2, 23)), (270, date(2025, 11, 1))]:
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, v, "W", d)
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 3
    assert [c.source_date for c in out] == [date(2026, 2, 23), date(2026, 1, 1), date(2025, 11, 1)]
    assert all(c.recency_days >= 0 for c in out)


def test_load_excludes_rows_older_than_lookback(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 280.0, "W", date(2026, 1, 1))  # within the lookback
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", date(2024, 1, 1))  # before its cutoff
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].source_date == date(2026, 1, 1)


def test_load_excludes_future_dated_rows(db_session):
    """Fix 7: historical replay must not be poisoned by future candidates."""
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 260.0, "W", date(2025, 12, 1))  # past
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 290.0, "W", date(2026, 4, 5))  # future
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=datetime(2026, 1, 1),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].source_date == date(2025, 12, 1)


def test_load_filters_by_sport(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 290.0, "W", date(2026, 3, 1))
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 3, 1))
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].anchor_id == AnchorId.FTP


def test_load_assigns_staleness_bands(db_session):
    as_of = datetime(2026, 4, 6)
    # STALENESS_BANDS[FTP] == (42, 98, 168)
    # FRESH:      recency <= 42        → as_of - 10 days
    # AGING:      43 <= recency <= 98  → as_of - 70 days
    # STALE:      99 <= recency <= 168 → as_of - 130 days
    # VERY_STALE: recency > 168        → as_of - 200 days
    from datetime import timedelta

    offsets = [
        (10, "fresh"),
        (70, "aging"),
        (130, "stale"),
        (200, "very_stale"),
    ]
    for offset, _ in offsets:
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, float(200 + offset), "W",
                      (as_of - timedelta(days=offset)).date())
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=as_of,
        lookback_days=365,
    )
    assert len(out) == 4

    # Sort by recency_days ascending to match expected band order
    out_sorted = sorted(out, key=lambda c: c.recency_days)
    expected_bands = ["fresh", "aging", "stale", "very_stale"]
    for candidate, expected_band in zip(out_sorted, expected_bands):
        assert candidate.staleness_band.value == expected_band, (
            f"recency_days={candidate.recency_days} expected {expected_band}, got {candidate.staleness_band.value}"
        )


def test_load_formats_run_pace_as_min_per_km(db_session):
    # 4.0 m/s → 1000/4.0 = 250 s/km → 4:10/km
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 3, 1))
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.RUNNING,
        [AnchorId.THRESHOLD_PACE],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].display_value == "4:10"
    assert out[0].display_unit == "min/km"


def test_load_formats_css_as_min_per_100m(db_session):
    # 1.25 m/s → 100/1.25 = 80 s/100m → 1:20/100m
    add_candidate(db_session, AnchorSport.SWIMMING, AnchorId.CSS, 1.25, "m/s", date(2026, 3, 1))
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.SWIMMING,
        [AnchorId.CSS],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].display_value == "1:20"
    assert out[0].display_unit == "min/100m"


def test_load_passthrough_for_power_anchor(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 3, 1))
    db_session.flush()

    out = load_stored_candidates(
        db_session,
        AnchorSport.CYCLING,
        [AnchorId.FTP],
        as_of=datetime(2026, 4, 6),
        lookback_days=365,
    )
    assert len(out) == 1
    assert out[0].display_value == "268"
    assert out[0].display_unit == "W"


# ---------------------------------------------------------------------------
# Protocol-aware automatic candidate extraction
# ---------------------------------------------------------------------------


def test_ordinary_stable_threshold_intervals_never_emit_ftp(db_session):
    raw_id = _raw(db_session)
    activity = ActivityResult(
        raw_activity_id=raw_id,
        sport_type=SportType.BIKE,
        started_at=datetime(2026, 3, 30, 17, 0),
        duration_minutes=60,
        distance_km=30.0,
        avg_power=240,
        weighted_power=255,
        load_score=80.0,
        intensity_ratio=0.95,
        session_intent={"primary": "threshold"},
        generated_by="test",
    )
    db_session.add(activity)
    db_session.flush()

    # This is deliberately stable but contains recoveries and no formal protocol.
    work_powers = [263, 266, 268, 264]
    for i, p in enumerate(work_powers):
        db_session.add(
            ActivitySplit(
                activity_result_id=activity.id,
                split_order=i * 2,
                duration_seconds=600,
                distance_meters=4500.0,
                avg_power=p,
                avg_hr=160,
                max_hr=165,
                split_type="work",
            )
        )
        db_session.add(
            ActivitySplit(
                activity_result_id=activity.id,
                split_order=i * 2 + 1,
                duration_seconds=180,
                distance_meters=900.0,
                avg_power=140,
                avg_hr=130,
                max_hr=140,
                split_type="recovery",
            )
        )
    db_session.flush()

    out = derive_workout_candidates(
        db_session,
        AnchorSport.CYCLING,
        as_of=datetime(2026, 4, 6),
    )
    assert out == []


def test_explicit_ftp_20min_protocol_emits_scaled_candidate(db_session):
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
    )
    out = derive_workout_candidates(
        db_session,
        AnchorSport.CYCLING,
        as_of=datetime(2026, 4, 6),
    )
    assert len(out) == 1
    candidate = out[0]
    assert candidate.anchor_id == AnchorId.FTP
    assert candidate.value == 285
    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
    assert candidate.protocol_quality == ProtocolQuality.UNKNOWN
    assert candidate.supporting_efforts_count == 1
    assert candidate.evidence_ref["test_protocol_id"] == "ftp_20min"
    assert "0.95 × 20-min mean power" in (candidate.derivation_method or "")


def test_protocol_uses_wall_clock_split_offset_across_pause(db_session):
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        pause_before_main_seconds=120,
    )
    out = derive_workout_candidates(
        db_session, AnchorSport.CYCLING, as_of=datetime(2026, 4, 6)
    )
    assert len(out) == 1
    assert out[0].value == 285


def test_garmin_workout_rpe_is_normalized_from_10_to_100_scale(db_session):
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        rpe=None,
        workout_rpe=30,
    )
    assert derive_workout_candidates(
        db_session, AnchorSport.CYCLING, as_of=datetime(2026, 4, 6)
    ) == []


def test_protocol_refuses_missing_stream_or_low_rpe(db_session):
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        rpe=7,
    )
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        include_stream=False,
    )
    assert (
        derive_workout_candidates(
            db_session,
            AnchorSport.CYCLING,
            as_of=datetime(2026, 4, 6),
        )
        == []
    )


def test_protocol_refuses_material_pacing_fade(db_session):
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        second_half_value=275,
    )
    assert (
        derive_workout_candidates(
            db_session,
            AnchorSport.CYCLING,
            as_of=datetime(2026, 4, 6),
        )
        == []
    )


def test_explicit_run_30min_protocol_emits_full_window_speed(db_session):
    protocol_activity(
        db_session,
        sport=SportType.RUN,
        protocol_id="threshold_pace_30min",
        main_duration_seconds=1800,
        channel="speed",
        main_value=4.0,
    )
    out = derive_workout_candidates(
        db_session,
        AnchorSport.RUNNING,
        as_of=datetime(2026, 4, 6),
    )
    assert len(out) == 1
    assert out[0].anchor_id == AnchorId.THRESHOLD_PACE
    assert out[0].value == 4.0
    assert out[0].source_type == CandidateSourceType.PROTOCOL_TEST


def test_unsupported_run_20min_protocol_does_not_inherit_cycling_formula(db_session):
    protocol_activity(
        db_session,
        sport=SportType.RUN,
        protocol_id="threshold_pace_20min",
        main_duration_seconds=1200,
        channel="speed",
        main_value=4.2,
    )
    assert (
        derive_workout_candidates(
            db_session,
            AnchorSport.RUNNING,
            as_of=datetime(2026, 4, 6),
        )
        == []
    )


def test_derive_workout_skips_swim_sport(db_session):
    """Swim is a no-op for v1 — CSS workout-derived extraction is deferred."""
    # No SQL should be issued against activity tables for swim — just returns []
    out = derive_workout_candidates(
        db_session,
        AnchorSport.SWIMMING,
        as_of=datetime(2026, 4, 6),
    )
    assert out == []


# ---------------------------------------------------------------------------
# The conditions block on an activity-backed candidate (#138)
# ---------------------------------------------------------------------------


def test_an_indoor_ftp_protocol_records_its_conditions_from_the_raw_row(db_session):
    """The block every activity-backed candidate carries: setting from gap 13's
    resolver, the recording device from the raw summary, and the two axes that
    have no meaning on a trainer named as such rather than left null."""
    protocol_activity(
        db_session,
        sport=SportType.BIKE,
        protocol_id="ftp_20min",
        main_duration_seconds=1200,
        channel="power",
        main_value=300,
        raw_data={"activityType": {"typeKey": "indoor_cycling"}, "deviceId": 3400000003},
    )
    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=datetime(2026, 4, 6))
    assert candidate.evidence_ref["conditions"] == {
        "state": "not_outdoor",
        "setting": "indoor",
        "temp_c": None,
        "pool_length_m": None,
        "device": "3400000003",
        "course": None,
        "absent": {"pool_length_m": "not_applicable", "course": "not_applicable"},
    }


def test_an_outdoor_run_protocol_records_the_temperature_and_leaves_the_course_to_the_athlete(db_session):
    protocol_activity(
        db_session,
        sport=SportType.RUN,
        protocol_id="threshold_pace_30min",
        main_duration_seconds=1800,
        channel="speed",
        main_value=4.0,
        raw_data={"activityType": {"typeKey": "running"}, "startLatitude": 55.67},
        weather={"temp_c": 12.5, "humidity_pct": 80},
    )
    (candidate,) = derive_workout_candidates(db_session, AnchorSport.RUNNING, as_of=datetime(2026, 4, 6))
    block = candidate.evidence_ref["conditions"]
    assert block["state"] == "observed"
    assert block["setting"] == "outdoor"
    assert block["temp_c"] == 12.5
    assert block["course"] is None
    # Nothing in the store names a route, and no deviceId came with this row:
    # two different absences, each with its own name.
    assert block["absent"] == {
        "pool_length_m": "not_applicable",
        "device": "not_recorded",
        "course": "not_declared",
    }


# ---------------------------------------------------------------------------
# The order protocol evidence reaches selection in (WP19)
# ---------------------------------------------------------------------------


def test_same_day_protocol_tests_reach_selection_latest_first(db_session):
    """Two tests of one day tie on every rank component, so the order the extractor returns
    them in decides which is selected: the service sorts candidates by day and
    ``select_authoritative`` by rank, both stably. That order is the evidence query's own,
    the latest start first and inside one instant the higher id, never the table's physical
    order, so a batched or memoised read cannot change which test stands. The ids and the
    insertion order here run against it."""
    from traen.analytics.threshold_state.service import get_threshold_state

    def ride(value: float, hour: int, id_int: int) -> ActivityResult:
        return protocol_activity(
            db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
            channel="power", main_value=value, started_at=datetime(2026, 4, 1, hour),
            activity_id=uuid.UUID(int=id_int),
        )

    morning, evening, twin = ride(280.0, 9, 1), ride(300.0, 18, 2), ride(290.0, 18, 3)
    db_session.expire_all()
    as_of = datetime(2026, 4, 6)
    out = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=as_of)
    assert [c.evidence_ref["activity_id"] for c in out] == [str(twin.id), str(evening.id), str(morning.id)]
    state = get_threshold_state(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None, as_of=as_of,
        include_candidates=False, max_candidates_per_anchor=5,
        include_stale_candidates=False, session=db_session, include_execution_flags=False,
    )
    (anchor,) = state.sport_states[AnchorSport.CYCLING].interpretation.authoritative_anchors
    assert anchor.value == 0.95 * 290.0


def test_a_reading_is_held_against_the_tests_known_on_the_day_it_is_read(db_session):
    """Survey C-13 (E-S141): the outlier cap took every stored test at any date, so a selection
    replayed on an earlier day (the Stats history) judged a reading against a test done after it.
    Stored 250 W ten days before a 285 W test reading, stored 300 W ten days after: read between
    the two it is a possible high outlier (above 1.10 x 250 W), read after the second it is not."""
    from traen.analytics.threshold_state.candidates import _stored_protocol_caps
    from traen.memo import analytics_memo

    for day, value in ((date(2026, 3, 22), 250.0), (date(2026, 4, 11), 300.0)):
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, value, "W", day)
    protocol_activity(
        db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
        channel="power", main_value=300,
    )
    with analytics_memo():
        between, after = (
            derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=datetime(2026, 4, day))
            for day in (6, 16)
        )
        caps = [_stored_protocol_caps(db_session, date(2026, 4, day)) for day in (6, 16)]
    assert [(c.value, c.outlier_status) for c in (*between, *after)] == [
        (285.0, OutlierStatus.POSSIBLE_HIGH_OUTLIER), (285.0, OutlierStatus.NONE),
    ]
    assert [cap[(AnchorSport.CYCLING, AnchorId.FTP)] for cap in caps] == [250.0, 300.0]


def test_a_recorded_test_is_read_for_the_year_stored_candidates_are_and_aged_by_its_band(db_session):
    """The extraction read only the last 90 days, so a test never declared left selection while
    the FTP bands still called it aging; it now reads the stored candidates' year and the band
    alone ages it (E-S178). The provisional LTHR keeps its own 90 days."""
    from traen.analytics.threshold_state import config

    protocol_activity(db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
                      channel="power", main_value=280, started_at=datetime(2025, 9, 3, 17, 0))
    (stale,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=datetime(2026, 1, 15))
    assert (stale.value, stale.staleness_band.value) == (266, "stale")
    assert derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=datetime(2026, 9, 20)) == []
    assert config.PROVISIONAL_LTHR_LOOKBACK_DAYS == 90
