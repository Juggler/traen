"""Past rides' loads on the power curve (D311): what the transform and the hourly sync's last step write, and when a
load moves. The curve's own reading of a past day is ``tests/traen/analytics/test_ability_curve.py``; every value here
is invented."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select, update
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_raw
from tests.traen.transformers.fit_factory import make_bike_fit_data
from traen.cli import app
from traen.commands.db import mark_unprocessed
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, ActivityStream, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import LoadBasis
from traen.sync.service import SyncService
from traen.sync.settled_loads import settle

FIRST = dt.date(2030, 3, 4)
#: Two all-out twenty minutes a hundred days apart, a ride between them and one after.
FIRST_TEST, BETWEEN, SECOND_TEST, AFTER = "801", "802", "803", "804"
#: The day, the steady power and the seconds of each.
RIDES = {FIRST_TEST: (0, 250, 1200), BETWEEN: (50, 180, 3630), SECOND_TEST: (100, 280, 1200), AFTER: (120, 180, 3630)}


@pytest.fixture(autouse=True)
def rides(monkeypatch):
    """The four rides as Garmin has them, no threshold on file, transformed once; none is said to be all out."""
    fits = {key.encode(): make_bike_fit_data(duration_s=seconds, avg_power=watts, power_variance=0)
            for key, (_, watts, seconds) in RIDES.items()}
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    with open_session() as s:
        for key, (day, watts, seconds) in RIDES.items():
            add_raw(s, key=key, processed=False, fit_data=key.encode(), raw_data={
                "activityId": int(key), "activityName": "Ride", "activityType": {"typeKey": "cycling"},
                "startTimeGMT": f"{FIRST + dt.timedelta(day)} 09:00:00", "duration": float(seconds),
                "distance": 8.0 * seconds, "avgPower": watts, "normPower": watts})
    _transform()


def _transform(*, again: bool = False) -> None:
    with open_session() as s:
        if again:
            mark_unprocessed(s, None)
        assert SyncService(s, match_plan=True).retransform()["transform_failed"] == 0


def _say(key: str, label: str | None) -> None:
    with open_session() as s:
        raw = s.scalars(select(RawActivity.id).where(RawActivity.provider_activity_id == key)).one()
        report = s.scalars(select(SessionReport).where(SessionReport.raw_activity_id == raw)).one_or_none()
        if report is None:
            s.add(SessionReport(raw_activity_id=raw, source="dashboard", effort_label=label))
        else:
            report.effort_label = label


def _settle() -> int:
    with open_session() as s:
        return settle(s)


def _loads() -> dict[str, tuple[LoadBasis, float]]:
    with open_session() as s:
        return {key: (basis, load) for key, basis, load in s.execute(
            select(RawActivity.provider_activity_id, ActivityResult.load_basis, ActivityResult.load_score)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id))}


def test_a_later_all_out_effort_settles_the_rides_before_it_and_a_retransform_agrees():
    flat = _loads()
    assert {basis for basis, _ in flat.values()} == {LoadBasis.DURATION}
    assert _settle() == 0
    _say(FIRST_TEST, "all_out")
    assert _settle() == 0  # no effort has followed a ride yet
    _say(SECOND_TEST, "all_out")
    assert _settle() == 2
    settled = _loads()
    assert [settled[k][0] for k in (FIRST_TEST, BETWEEN)] == [LoadBasis.POWER_CURVE] * 2
    # 180 W for an hour against 0.95 x some 260 W: about 53, never the flat rate.
    assert settled[BETWEEN][1] == pytest.approx(53, abs=2)
    assert (settled[SECOND_TEST], settled[AFTER]) == (flat[SECOND_TEST], flat[AFTER])

    assert _settle() == 0
    _transform(again=True)
    assert _loads() == settled


def test_a_label_taken_back_gives_the_rides_their_old_load():
    flat = _loads()
    _say(FIRST_TEST, "all_out")
    _say(SECOND_TEST, "all_out")
    _settle()
    _say(SECOND_TEST, "hard")
    assert _settle() == 2
    assert _settle() == 0  # queued once, though no pull has transformed them yet
    _transform()
    assert _loads() == flat and _settle() == 0


def test_a_curve_that_cannot_be_read_costs_no_ride_its_transform():
    _say(FIRST_TEST, "all_out")
    _say(SECOND_TEST, "all_out")
    with open_session() as s:
        s.execute(update(ActivityStream).values(payload=b"not a stream"))
    _transform(again=True)
    assert {basis for basis, _ in _loads().values()} == {LoadBasis.DURATION}
    assert _settle() == 2  # the retransform wrote the streams again


def test_a_spiked_reading_is_left_alone():
    _say(FIRST_TEST, "all_out")
    _say(SECOND_TEST, "all_out")
    with open_session() as s:
        s.execute(update(ActivityResult).where(ActivityResult.weighted_power == 180).values(anomalies=["power_spikes"]))
    assert _settle() == 1 and _loads()[BETWEEN][0] == LoadBasis.DURATION


def test_the_hourly_sync_settles_them(monkeypatch):
    _say(FIRST_TEST, "all_out")
    _say(SECOND_TEST, "all_out")
    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", lambda days=None: {
        "new_activities": 0, "transformed": 0, "transform_failed": 0, "wellness_days": 0})
    monkeypatch.setattr("traen.commands.subject.athlete_targets", lambda subject: [("one", DEFAULT_ATHLETE_ID)])
    result = CliRunner().invoke(app, ["sync", "--all"])
    assert result.exit_code == 0, result.output
    with use_athlete(DEFAULT_ATHLETE_ID):
        assert _loads()[BETWEEN][0] == LoadBasis.POWER_CURVE
