"""hr_source reaches the row, and `traen db retransform` backfills it.

The classification itself is covered in tests/traen/transformers/test_hr_source.py;
this is the other half of the phase-1 claim — that the value survives the
transform pipeline into activity_results, and that history can be backfilled
from the FIT bytes already stored on raw_activities.fit_data without a Garmin
re-download.

parse_fit is patched rather than fixtured: what is under test is the wiring
downstream of the parse, so the bytes are arbitrary. (The parse itself is
covered against a real file — tests/traen/transformers/test_hr_source.py runs
the committed Zwift FIT through the unpatched path.)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select

from traen.db.models import ActivityResult, RawActivity
from traen.db.session import session_scope
from traen.enums import HrSource
from traen.sync.service import SyncService
from traen.transformers.fit_parser import FitData, FitDeviceInfo, FitRecord, FitSession

_START = datetime(2026, 7, 31, 6, 0, tzinfo=timezone.utc)


def _fit_with(*, paired: bool) -> FitData:
    devices = [
        FitDeviceInfo(
            device_type="fitness_equipment", antplus_device_type=None,
            ant_device_type=None, source_type="local", manufacturer="garmin",
            product=3121,
        )
    ]
    if paired:
        devices.append(
            FitDeviceInfo(
                device_type="heart_rate", antplus_device_type="heart_rate",
                ant_device_type=None, source_type="antplus",
                manufacturer="garmin", product=None,
            )
        )
    records = [
        FitRecord(
            timestamp=_START + timedelta(seconds=i), hr=150, power=None,
            speed=3.0, cadence=170, position=None, altitude=None,
        )
        for i in range(600)
    ]
    return FitData(
        records=records, laps=[],
        session=FitSession(sport="running", total_time_s=600, total_distance_m=1800.0),
        device_infos=devices,
        creator_manufacturer="garmin",
    )


def _raw(session, activity_id: str) -> None:
    session.add(
        RawActivity(
            provider="garmin",
            provider_activity_id=activity_id,
            raw_data={
                "activityId": activity_id,
                "activityType": {"typeKey": "running"},
                "startTimeGMT": "2026-07-31T06:00:00.0",
                "duration": 600.0,
                "distance": 1800.0,
                "averageHR": 150.0,
                "maxHR": 165.0,
            },
            generated_by="sync",
            processed=False,
            # Arbitrary — parse_fit is patched. Non-empty is what matters: the
            # transform loop only parses when fit_data is present.
            fit_data=b"fit-bytes",
        )
    )


@pytest.mark.parametrize(
    ("paired", "expected"),
    [(True, HrSource.PAIRED_SENSOR), (False, HrSource.WRIST_OPTICAL)],
)
def test_retransform_writes_hr_source_onto_the_activity_row(engine, paired, expected):
    with session_scope(engine) as session:
        _raw(session, "a-1")

    with patch("traen.sync.transform.parse_fit", return_value=_fit_with(paired=paired)):
        with session_scope(engine) as session:
            report = SyncService(session).retransform()

    assert report["transform_failed"] == 0
    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalars().one()
        assert activity.hr_source == expected


def test_retransform_backfills_a_row_that_predates_the_column(engine):
    """The backfill case. A row transformed before this landed carries NULL;
    re-running the transform over the FIT bytes already on raw_activities fills
    it in — and does not duplicate the activity."""
    with session_scope(engine) as session:
        _raw(session, "a-2")

    with patch("traen.sync.transform.parse_fit", return_value=_fit_with(paired=True)):
        with session_scope(engine) as session:
            SyncService(session).retransform()

    # Simulate the pre-feature row: the transform ran, but the column did not
    # exist yet, so it is NULL. Then re-queue exactly as `db retransform` does.
    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalars().one()
        activity.hr_source = None
        session.execute(select(RawActivity)).scalars().one().processed = False

    with patch("traen.sync.transform.parse_fit", return_value=_fit_with(paired=True)):
        with session_scope(engine) as session:
            SyncService(session).retransform()

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalars().one()
        assert activity.hr_source == HrSource.PAIRED_SENSOR


def test_activity_detail_exposes_hr_source_to_the_agent(engine):
    """It is only useful if the coaching agent can see it — activity_detail
    previously carried no sensor provenance at all.

    Gap 8 replaced the bare enum with a judgement: the value is still there, but
    it now travels with the state and the sentence saying what it licenses,
    because a bare ``"paired_sensor"`` made the reader supply the sports science.
    """
    from traen.analytics.activity_view import activity_detail_view

    with session_scope(engine) as session:
        _raw(session, "a-3")

    with patch("traen.sync.transform.parse_fit", return_value=_fit_with(paired=True)):
        with session_scope(engine) as session:
            SyncService(session).retransform()

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalars().one()
        provenance = activity_detail_view(activity, session)["hr_provenance"]

    assert provenance["source"] == "paired_sensor"
    assert provenance["state"] == "observed_trusted"
    assert "against a chest strap" in provenance["statement"] and "against ECG" not in provenance["statement"]
