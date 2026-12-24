"""Builder maps ORM rows → the activity-detail payload, honestly per sport."""
from datetime import UTC, datetime

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType
from traen.pages.dashboard.activity_detail import (
    build_activity_detail_payload,
    build_activity_index_entry,
    humanize_enum,
)
from traen.schemas.streams import StreamPayload, encode_stream
from traen.swim_load import swim_load
from traen.timezone import use_athlete_zone


def _run(session) -> ActivityResult:
    ar = add_activity(
        session, datetime(2026, 5, 13, 7, 14, tzinfo=UTC), minutes=34, key="4410", generated_by="t",
        data_tier="full", distance_km=5.87, avg_hr=148, max_hr=163, load_score=63.4,
        aerobic_te=2.6, anaerobic_te=0.0, te_label="AEROBIC_BASE",
        aerobic_te_message="MAINTAINING_AEROBIC_FITNESS_1",
        anaerobic_te_message="NO_ANAEROBIC_BENEFIT_0", vo2max=49.0,
        calories=447, bmr_calories=51, water_estimated_ml=612,
        avg_respiration=31.8, max_respiration=40.6, min_respiration=23.0,
        elevation_gain_m=31.0, elevation_loss_m=29.0,
        avg_gct_ms=247.6, gct_balance_pct=50.42, avg_vertical_oscillation_cm=8.86,
        avg_vertical_ratio_pct=8.4, avg_stride_length_cm=104.9,
        avg_cadence=164.25, max_cadence=171.0, steps=5583,
        feel=75, workout_rpe=30, location_name="Riverside",
        weather={"temp_c": 17.8, "description": "Partly Cloudy", "wind_speed_ms": 4.0},
        zone_distribution={"Z1": 2.4, "Z2": 26.8, "Z3": 4.9},
        garmin_hr_zones={"Z1": 2.4, "Z2": 26.8, "Z3": 4.9},
        interval_summary="6 × 1 km", interval_analysis={"sets": [{"bouts": []}]},
        anomalies=[],
    )
    session.add(ActivitySplit(
        activity_result_id=ar.id, split_order=1, duration_seconds=341,
        distance_meters=1000.0, avg_hr=141, max_hr=152, avg_power=297,
        normalized_power=301, avg_cadence=164, max_cadence=171,
        elevation_gain_m=12.0, elevation_loss_m=7.0, avg_gct_ms=247.0,
        avg_vertical_oscillation_cm=8.8, avg_stride_length_cm=104.9,
        split_type="interval_active", dominant_zone="Z2",
    ))
    session.add(PeakEffort(
        activity_result_id=ar.id, sport_type=SportType.RUN, effort_type="pace",
        distance_meters=1000.0, value=252.0, recorded_at=datetime(2026, 5, 13, tzinfo=UTC),
    ))
    return ar


def test_humanize_enum():
    assert humanize_enum("MAINTAINING_AEROBIC_FITNESS_1") == "Maintaining aerobic fitness"
    assert humanize_enum("AEROBIC_BASE") == "Aerobic base"
    assert humanize_enum(None) is None


def test_run_payload_is_complete_and_typed(tmp_path):
    with open_session() as s:
        ar = _run(s)
        s.flush()
        stream = encode_stream(StreamPayload(step_s=5, channels={
            "hr": [140.0, 141.0], "power": [300.0, 305.0], "distance": [10.0, 20.0]}))
        s.add(ActivityStream(activity_result_id=ar.id, step_s=5,
                             start_ts=datetime(2026, 5, 13, 7, 14, tzinfo=UTC), payload=stream))
        s.flush()
        peaks = list(ar.peak_efforts)
        srow = s.query(ActivityStream).filter_by(activity_result_id=ar.id).one()
        p = build_activity_detail_payload(ar, key="4410", stream_row=srow, peaks=peaks)

    assert p.key == "4410" and p.sport == "run"
    assert p.headline.aerobic_te == 2.6
    assert p.headline.te_label_human == "Aerobic base"
    assert p.headline.vo2max == 49.0
    # The watch's raw effort encodings stay off the page: the record card shows them on its own scales.
    assert "feel" not in p.headline.model_dump() and "workout_rpe" not in p.headline.model_dump()
    assert p.weather.temp_c == 17.8 and p.weather.description == "Partly Cloudy"
    assert p.zones.hr == {"Z1": 2.4, "Z2": 26.8, "Z3": 4.9}
    assert len(p.laps) == 1 and p.laps[0].normalized_power == 301
    assert p.laps[0].avg_stride_length_cm == 104.9
    assert p.streams.channels["hr"] == [140.0, 141.0]
    assert p.peaks[0].effort_type == "pace" and p.peaks[0].value == 252.0
    assert p.interval_summary == "6 × 1 km"
    assert p.dynamics.avg_gct_ms == 247.6  # HRM run → dynamics present
    assert p.session_id is None and p.parts == []  # no planned session behind it


@pytest.mark.parametrize(("low_s", "said"), [(600, 600), (30, None)])
def test_a_heart_rate_the_power_contradicts_is_said(low_s, said):
    """Ten minutes at 200 W and 45 bpm are the sensor's; thirty seconds are a stray reading."""
    with open_session() as s:
        ride = add_activity(s, datetime(2026, 7, 3, 6, 0, tzinfo=UTC), sport=SportType.BIKE, minutes=60, key="4412",
                            avg_hr=120)
        low = low_s // 5
        stream = encode_stream(StreamPayload(step_s=5, channels={
            "hr": [45.0] * low + [140.0] * (720 - low), "power": [200.0] * 720}))
        row = ActivityStream(activity_result_id=ride.id, step_s=5, start_ts=ride.started_at, payload=stream)
        s.add(row)
        s.flush()
        dropout = build_activity_detail_payload(ride, key="4412", stream_row=row, peaks=[]).headline.hr_dropout
    assert (dropout.affected_seconds if dropout else None) == said


def test_bike_no_hr_has_no_te_or_dynamics(tmp_path):
    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="44", raw_data={},
                          generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.BIKE,
            started_at=datetime(2026, 4, 14, 17, 0, tzinfo=UTC),
            duration_minutes=60, generated_by="t", data_tier="full",
            avg_power=210, weighted_power=225, load_score=70.0,
        )
        s.add(ar)
        s.flush()
        p = build_activity_detail_payload(ar, key="44", stream_row=None, peaks=[])
    assert p.sport == "bike"
    assert p.headline.aerobic_te is None  # no HR → honestly absent
    assert p.dynamics is None            # bike → no run dynamics
    assert p.streams is None and p.laps == []


def test_swim_volume_only_minimal(tmp_path):
    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="77", raw_data={},
                          generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.SWIM,
            started_at=datetime(2026, 7, 1, 9, 1, tzinfo=UTC),
            duration_minutes=45, generated_by="t", data_tier="volume_only",
            load_basis=LoadBasis.DURATION, distance_km=2.0, load_score=30.0,
        )
        s.add(ar)
        s.flush()
        e = build_activity_index_entry(ar, key="77")
        p = build_activity_detail_payload(ar, key="77", stream_row=None, peaks=[])
    assert e.estimated_load is True
    assert e.load_basis == "duration" and p.load_basis == "duration" and p.estimated_load is True
    assert p.dynamics is None and p.streams is None and p.zones.hr is None
    assert p.headline.distance_km == 2.0


@pytest.mark.parametrize("fill_version", [1, None])
def test_every_swims_load_is_badged_estimated(fill_version):
    """A swim's load is its clock times one rate (``traen/swim_load.py``), which measures no
    intensity: the detail and the index badge it, whether or not its report was filled in."""
    with open_session() as s:
        raw = RawActivity(provider="manual", provider_activity_id="m_swim1",
                          raw_data={"swim_report": {"text": "x", "sets": [], "fill_version": fill_version}},
                          generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.SWIM,
            started_at=datetime(2026, 7, 1, 9, 1, tzinfo=UTC), duration_minutes=60, generated_by="t",
            data_tier="volume_only", load_basis=LoadBasis.DURATION, distance_km=1.8, load_score=swim_load(3600.0),
        )
        s.add(ar)
        s.flush()
        e = build_activity_index_entry(ar, key="m_swim1")
        p = build_activity_detail_payload(ar, key="m_swim1", stream_row=None, peaks=[], raw_row=raw)
    assert e.estimated_load is True
    assert p.estimated_load is True


def test_the_start_is_the_athletes_clock_and_none_for_a_self_report_given_no_time():
    """The card says when a session started. A self-report without a time is stored at a fixed hour
    of its day (``activity_clock.untimed``), which is no start time to show."""
    with use_athlete_zone("Europe/Copenhagen"), open_session() as s:
        device = add_activity(s, datetime(2026, 7, 2, 5, 5, tzinfo=UTC), sport=SportType.RUN, minutes=40, key="4411")
        raw = s.get(RawActivity, device.raw_activity_id)
        p = build_activity_detail_payload(device, key="4411", stream_row=None, peaks=[], raw_row=raw)
        assert p.start == "07:05"
        for start_time, shown in ((None, None), ("18:30", "18:30")):
            key = f"man_{shown}"
            manual = add_activity(s, datetime(2026, 7, 2, 16, 30, tzinfo=UTC), sport=SportType.RUN, minutes=40,
                                  key=key, provider="manual")
            raw = s.get(RawActivity, manual.raw_activity_id)
            raw.raw_data = {**(raw.raw_data or {}), "start_time": start_time}
            p = build_activity_detail_payload(manual, key=key, stream_row=None, peaks=[], raw_row=raw)
            assert p.start == shown


@pytest.mark.parametrize(
    "basis, estimated",
    [
        (LoadBasis.POWER, False),
        (LoadBasis.HR, False),
        (LoadBasis.PACE, False),
        (LoadBasis.CSS, False),
        (LoadBasis.RPE, True),
        (LoadBasis.PLANNED, True),
        (LoadBasis.EXPLICIT, True),
        (LoadBasis.POWER_CURVE, True),
        (LoadBasis.DURATION, True),  # a fallback, and every swim by rule
        (None, False),  # not derived yet is not "estimated"
    ],
)
def test_estimated_load_badge_is_derived_from_the_basis(basis, estimated):
    """The dashboard's boolean survives the column change as a derivation, so
    web/ renders the same badge: a measured basis and NULL are not estimated."""
    from traen.pages.dashboard.activity_detail import estimated_load_flag

    assert estimated_load_flag(basis) is estimated


def test_a_self_report_with_no_plan_is_named_by_its_stored_title():
    """F-1: the list row and the activity page read the stored title (the athlete's name for a
    self-report). They gave the row no title, so it read only its sport: "Other"."""
    with open_session() as s:
        ar = add_activity(s, datetime(2026, 7, 2, 18, 0, tzinfo=UTC), sport=SportType.OTHER, minutes=60,
                          key="man_paddle", provider="manual", title="Paddle match")
        e = build_activity_index_entry(ar, key="man_paddle")
        p = build_activity_detail_payload(ar, key="man_paddle", stream_row=None, peaks=[])
        assert (e.title, p.title, p.session_id, p.interval_summary) == ("Paddle match", "Paddle match", None, None)
        # An intervals summary still names the row first, as the activity's page reads it.
        run = _run(s)
        run.title = "Riverside Running"
        assert build_activity_index_entry(run, key="4410").title == "6 × 1 km"


@pytest.mark.parametrize(
    ("sport", "stored", "intent", "figure", "basis"),
    [
        # A run written before item 29b: its cost ratio is served converted, on speed_hr.
        (SportType.RUN, 5.26, {"structure": "continuous", "decoupling_basis": "hr_speed"}, 5.0, "speed_hr"),
        (SportType.RUN, 5.26, {"structure": "continuous"}, 5.0, "speed_hr"),
        (SportType.RUN, 5.0, {"structure": "continuous", "decoupling_basis": "speed_hr"}, 5.0, "speed_hr"),
        # A ride figure with no basis is served with none (`efficiency.decoupling_basis`).
        (SportType.BIKE, 41.0, {"structure": "continuous"}, 41.0, None),
        (SportType.BIKE, 3.1, {"structure": "continuous", "decoupling_basis": "power_hr"}, 3.1, "power_hr"),
    ],
)
def test_the_decoupling_basis_is_the_served_figures(sport, stored, intent, figure, basis):
    """The screen captions the headline's decoupling with the stored session intent's basis: it is
    the one the served figure is on, never a legacy run's stored ``hr_speed`` beside a figure
    converted to speed per heartbeat. The rest is as stored."""
    with open_session() as s:
        ar = add_activity(s, datetime(2026, 7, 3, 7, 0, tzinfo=UTC), sport=sport, minutes=60,
                          hr_pace_decoupling=stored, session_intent=intent)
        p = build_activity_detail_payload(ar, key="k", stream_row=None, peaks=[])
        assert p.headline.hr_pace_decoupling == figure
        assert p.session_intent.get("decoupling_basis") == basis
        assert {k: v for k, v in p.session_intent.items() if k != "decoupling_basis"} == {"structure": "continuous"}
        assert ar.session_intent == intent  # the stored row is unchanged
