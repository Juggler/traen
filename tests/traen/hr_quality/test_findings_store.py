"""Findings against a real Postgres (WP47 PR 1, items 1 and 2).

The made-up ride (every key, date and number invented): a steady ride whose first minutes read high and then
fall at once. The transform finds it and writes one finding, once; the operator's scan counts what the detector
finds over the stored recordings and, as a dry run, writes nothing. The FIT parse is the only stub.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_raw
from tests.traen.engines import create_db_engine
from tests.traen.hr_quality import series_factory as sf
from tests.traen.test_activity_flag import _blob
from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
    RawActivity,
    ThresholdAnchorCandidate,
)
from traen.db.session import session_scope
from traen.sync.service import SyncService

RIDE = "7300000011"  # the high start
SHORT = "7300000012"  # a shorter ride with the same high start
NO_POWER = "7300000013"  # nothing to read heart rate against
BINS_ONLY = "7300000015"  # a low reading only the 5 s bins find
DAY = dt.date(2025, 9, 14)


def _listing(key: str, seconds: int) -> dict:
    return {
        "activityId": int(key),
        "activityName": "Made-up ride",
        "startTimeGMT": f"{DAY.isoformat()} 07:15:00",
        "activityType": {"typeKey": "cycling"},
        "duration": float(seconds),
        "distance": seconds * 8.4,
        "averageHR": 139.0,
        "maxHR": 171.0,
    }


def _fits() -> dict:
    power, device, _true = sf.dry_strap_start(seconds=2700, plateau_end=780)
    short_power, short_device, _ = sf.dry_strap_start(seconds=1100, plateau_end=780)
    return {
        _blob(RIDE): sf.recording(power, hr=device),
        _blob(SHORT): sf.recording(short_power, hr=short_device),
        # stored only by the test that needs it: a ride with no power and no speed
        _blob(NO_POWER): sf.recording([None] * 1800, hr=short_device[:1100] + [128.0] * 700, speed=[None] * 1800),
        _blob(BINS_ONLY): _bins_only_fit(),
    }


def _bins_only_fit():
    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    return sf.recording(power, hr=[(70.0 if t % 30 == 0 else 44.0) if 1200 <= t < 1290 else h
                                   for t, h in enumerate(ragged)])


def _store(engine, key: str, seconds: int) -> None:
    """Store one more made-up recording and transform it."""
    with session_scope(engine) as s:
        add_raw(s, key=key, raw_data=_listing(key, seconds), fit_data=_blob(key), processed=False)
    with session_scope(engine) as s:
        SyncService(s, match_plan=True).retransform()


@pytest.fixture
def mirror(monkeypatch):
    fits = _fits()
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    monkeypatch.setattr("traen.hr_quality.service.parse_fit", lambda blob: fits[blob])
    engine = create_db_engine()
    with session_scope(engine) as s:
        s.add(ThresholdAnchorCandidate(  # sanctioned direct insert: test seeding only
            sport=AnchorSport.CYCLING, anchor_id=AnchorId.LTHR_CYCLING, value=162.0, unit="bpm",
            source_type=CandidateSourceType.PROTOCOL_TEST, source_date=DAY - dt.timedelta(days=20),
            protocol_quality=ProtocolQuality.HIGH, outlier_status=OutlierStatus.NONE, sport_specificity_ok=True,
        ))
        for key, n in ((RIDE, 2700), (SHORT, 1100)):
            add_raw(s, key=key, raw_data=_listing(key, n), fit_data=_blob(key), processed=False)
    with session_scope(engine) as s:
        assert SyncService(s, match_plan=True).retransform() == {"transformed": 2, "transform_failed": 0}
    yield engine
    engine.dispose()


def _findings(engine, key=RIDE):
    from traen.db.hr_quality_models import Finding

    with session_scope(engine) as s:
        return [
            (f.finding_type, f.shape, f.start_s, f.end_s, f.status, f.detector_version, f.id)
            for f in s.execute(select(Finding).where(Finding.provider_activity_id == key)).scalars()
        ]


def test_the_transform_writes_one_finding_and_a_retransform_keeps_it_once(mirror):
    [(kind, shape, start, end, status, version, _id)] = _findings(mirror)
    assert (kind, shape, start, status) == ("hr_stretch", "start_plateau", 0, "open")
    assert abs(end - 780) <= 10 and version >= 1
    from traen.commands.db import mark_unprocessed

    with session_scope(mirror) as s:
        mark_unprocessed(s, None)
        SyncService(s, match_plan=True).retransform()
    assert len(_findings(mirror)) == 1


def test_the_dry_run_scan_writes_nothing_and_prints_counts_only(mirror):
    from traen.db.hr_quality_models import Finding
    from traen.hr_quality.service import scan_findings

    with session_scope(mirror) as s:
        count_before = s.execute(select(func.count()).select_from(Finding)).scalar_one()
    with session_scope(mirror) as s:
        report = scan_findings(s, dry_run=True)
    with session_scope(mirror) as s:
        assert s.execute(select(func.count()).select_from(Finding)).scalar_one() == count_before
    assert report.recordings == 2
    [group] = [g for g in report.groups if g.shape == "start_plateau"]
    assert (group.sport, group.output_channel, group.recordings, group.findings) == ("bike", "power", 2, 2)
    text = report.render()
    assert RIDE not in text and DAY.isoformat() not in text


def test_the_scan_counts_low_readings_only_the_5_s_bins_find(mirror):
    from traen.hr_quality.service import scan_findings

    _store(mirror, BINS_ONLY, 2400)
    with session_scope(mirror) as s:
        report = scan_findings(s, dry_run=True)
    [cell] = report.low_reading
    assert (cell.sport, cell.output_channel) == ("bike", "power")
    assert (cell.at_1s, cell.also_at_5s_bins, cell.only_at_5s_bins) == (0, 0, 1)
    assert "at 5 s bins only" in report.render()


def test_the_operator_command(mirror, cli_subject):
    """The read-only form the orchestrator runs on production."""
    from typer.testing import CliRunner

    from traen.cli import app

    scanned = CliRunner().invoke(app, ["findings", "scan", "--dry-run"])
    assert scanned.exit_code == 0, scanned.output
    assert "start_plateau" in scanned.stdout and RIDE not in scanned.stdout and "wrote nothing" in scanned.stdout


def test_the_dry_run_scan_runs_in_a_read_only_transaction(mirror):
    """What the orchestrator runs on production's read-only role: a write would raise here."""
    from sqlalchemy import text

    from traen.hr_quality.service import scan_findings

    with session_scope(mirror) as s:
        s.execute(text("SET LOCAL transaction_read_only = on"))
        assert scan_findings(s, dry_run=True).recordings == 2


def test_the_scan_counts_what_it_could_not_check_and_the_low_reading_at_5_s_bins(mirror):
    from traen.hr_quality.service import scan_findings

    with session_scope(mirror) as s:
        s.add(RawActivity(provider="garmin", provider_activity_id=NO_POWER, raw_data=_listing(NO_POWER, 1800),
                          fit_data=_blob(NO_POWER), generated_by="sync"))
    with session_scope(mirror) as s:
        SyncService(s, match_plan=True).retransform()
    with session_scope(mirror) as s:
        report = scan_findings(s, dry_run=True)
    assert report.recordings == 3
    unchecked = {(n.shape, n.reason): n.recordings for n in report.not_checked}
    assert unchecked == {
        ("start_plateau", "no power"): 1, ("sudden_change", "no power"): 1,
        ("low_reading", "no power and no speed"): 1,
    }
    text = report.render()
    for heading in ("## findings", "## low reading: 1 s records against 5 s bins", "## not checked"):
        assert heading in text
    assert "not checked: no power" in text and NO_POWER not in text
