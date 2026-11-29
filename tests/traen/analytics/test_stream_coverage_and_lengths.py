"""Every served stream read carries its coverage block, and a pool swim's
lengths sit beside the laps without becoming laps (#319).

Two surfaces serve stream data — the agent's `activity_detail` and the REST
activity page — and both go through `analytics.streams.read_stream`, so a
channel the row does not carry is a stated absence on each.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from traen.analytics.activity_view import activity_detail_view
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream
from traen.enums import HrSource, SportType
from traen.pages.dashboard.activity_detail import build_activity_detail_payload
from traen.schemas.streams import ChannelState, StreamPayload, encode_stream


def _activity(session, *, sport: SportType, hr_source=None, decoupling=None) -> ActivityResult:
    return add_activity(session, dt.datetime(2026, 9, 1, 7, tzinfo=dt.timezone.utc), sport=sport, minutes=60,
                        raw_data={"activityType": {"typeKey": "x"}}, processed=False, generated_by="test",
                        hr_source=hr_source, hr_pace_decoupling=decoupling)


def _stream(session, row, channels) -> None:
    # Stored WITHOUT a grade channel and without the interpolation count — the
    # shape of every row transformed before 2026-09-13.
    session.add(ActivityStream(
        activity_result_id=row.id, step_s=5, start_ts=row.started_at,
        payload=encode_stream(StreamPayload(step_s=5, channels=channels)),
    ))
    session.flush()


def _run_channels(n: int = 720) -> dict:
    # The 60 min run's 5 s bins: a flat first half, a climb in the second, at 2 m/s (10 m per bin).
    # No power.
    return {
        "hr": [140.0] * n,
        "altitude": [10.0] * (n // 2) + [10.0 + 0.5 * i for i in range(n - n // 2)],
        "distance": [10.0 * i for i in range(n)],
    }


def test_the_agent_detail_names_power_as_not_carried_and_serves_no_zero_series(db_session):
    """The measurable claim on the agent surface: a run with no power stream
    reads `power: not_carried` — a statement, never a zero series — and the
    grade derived at read from the stored bins is marked as such."""
    run = _activity(db_session, sport=SportType.RUN, hr_source=HrSource.WRIST_OPTICAL, decoupling=4.2)
    _stream(db_session, run, _run_channels())

    detail = activity_detail_view(run, db_session)

    stream = detail["stream"]
    assert stream["channels"]["power"] == "not_carried" and "power" in stream["not_carried"]
    assert stream["channels"]["hr"] == "present"
    assert stream["channels"]["grade"] == "derived"
    assert stream["channels_present"] == ["hr", "altitude", "distance", "grade"]
    assert stream["hr_source"] == "wrist_optical"
    assert stream["interpolated_fraction"] is None and "not recorded" in stream["statement"]
    assert stream["samples"] == 720 and stream["step_s"] == 5
    # …and the grade caveat became a measurement on the derived channel.
    ctx = detail["grade_context"]
    assert ctx["basis"] == "grade_channel"
    assert ctx["second_half_mean_grade_pct"] > ctx["first_half_mean_grade_pct"]


def test_the_rest_payload_carries_coverage_beside_the_arrays(db_session):
    run = _activity(db_session, sport=SportType.RUN, hr_source=HrSource.PAIRED_SENSOR, decoupling=2.0)
    _stream(db_session, run, _run_channels())
    srow = db_session.query(ActivityStream).filter_by(activity_result_id=run.id).one()

    p = build_activity_detail_payload(run, key="k", stream_row=srow, peaks=[], report=None)

    assert p.streams.coverage.channels["power"] is ChannelState.NOT_CARRIED
    assert "power" not in p.streams.channels  # never a zero series
    assert p.streams.coverage.channels["grade"] is ChannelState.DERIVED
    assert len(p.streams.channels["grade"]) == len(p.streams.channels["hr"])
    assert p.streams.coverage.hr_source is HrSource.PAIRED_SENSOR
    assert p.headline.grade_context.basis == "grade_channel"


def test_a_row_without_a_stream_has_no_coverage_block(db_session):
    """No stream is a different statement from a stream with nothing in it."""
    run = _activity(db_session, sport=SportType.RUN)
    assert activity_detail_view(run, db_session)["stream"] is None


def _pool_swim(session) -> ActivityResult:
    swim = _activity(session, sport=SportType.SWIM)
    session.add(ActivitySplit(
        activity_result_id=swim.id, split_order=0, duration_seconds=600, distance_meters=400.0,
        avg_hr=140, split_type="work", lap_trigger="manual",
    ))
    rows = [("length", 25.0, 18, "freestyle"), ("length", 25.0, 19, "freestyle"), ("length_idle", None, None, None)]
    for order, (kind, dist, strokes, stroke) in enumerate(rows, start=1):
        session.add(ActivitySplit(
            activity_result_id=swim.id, split_order=order, duration_seconds=25, distance_meters=dist,
            split_type=kind, stroke_count=strokes, swim_stroke=stroke, stream_offset_s=25 * (order - 1),
        ))
    session.flush()
    return swim


def test_lengths_are_served_beside_the_laps_on_both_surfaces(db_session):
    swim = _pool_swim(db_session)

    detail = activity_detail_view(swim, db_session)
    assert [s["split_type"] for s in detail["splits"]] == ["work"]  # laps stay laps
    assert [s["split_type"] for s in detail["lengths"]] == ["length", "length", "length_idle"]
    assert detail["lengths"][0] == {
        "split_order": 1, "split_type": "length", "duration_seconds": 25, "distance_meters": 25.0,
        "stroke_count": 18, "swim_stroke": "freestyle", "stream_offset_s": 0,
    }
    assert detail["lengths"][2] == {
        "split_order": 3, "split_type": "length_idle", "duration_seconds": 25, "stream_offset_s": 50,
    }

    p = build_activity_detail_payload(swim, key="s", stream_row=None, peaks=[], report=None)
    assert [lap.split_type for lap in p.laps] == ["work"]
    assert [ln.split_type for ln in p.lengths] == ["length", "length", "length_idle"]
    assert p.lengths[0].stroke_count == 18 and p.lengths[2].distance_m is None


def test_a_sport_without_lengths_serves_an_empty_list(db_session):
    run = _activity(db_session, sport=SportType.RUN)
    assert activity_detail_view(run, db_session)["lengths"] == []
