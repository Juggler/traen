"""Findings and corrections against a real Postgres (WP47 PR 1, items 1, 2 and 4).

The made-up ride (every key, date and number invented): a steady ride whose first minutes read high and then
fall at once. The transform finds it and writes one finding, once. A correction is stored and the one
recording re-transformed; undo withdraws it (the row stays) and re-transforms again, and every stored figure is
back exactly. A correction survives a retransform and a re-sync, and two overlapping ones are refused. The FIT
parse is the only stub.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_raw
from tests.traen.engines import create_db_engine
from tests.traen.hr_quality import series_factory as sf
from tests.traen.test_activity_flag import _blob, _Garmin
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    PeakEffort,
    ProtocolQuality,
    RawActivity,
    ThresholdAnchorCandidate,
)
from traen.db.session import session_scope
from traen.sync.service import SyncService

RIDE = "7300000011"  # the high start
SHORT = "7300000012"  # too little reference for an estimate
NO_POWER = "7300000013"  # nothing to read heart rate against
DRIFTING = "7300000014"  # a high start on a heart that drifts later
BINS_ONLY = "7300000015"  # a low reading only the 5 s bins find
DAY = dt.date(2025, 9, 14)

#: Columns a transform writes afresh on every row (identity and clock), never compared.
_VOLATILE = {"id", "created_at", "updated_at", "activity_result_id", "raw_activity_id"}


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
        _blob(DRIFTING): _drifting_fit(),
        _blob(BINS_ONLY): _bins_only_fit(),
    }


def _drifting_fit():
    power = sf.steady_power(3600)
    true = sf.drifting(sf.physiological_hr(power), bpm_per_min=0.25, from_s=600)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(true)]
    return sf.recording(power, hr=sf.with_artefact(ragged, 0, 780, lambda t: 23.0 + (t * 5) % 9 - 4))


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
            evidence_ref={"test_protocol_id": "ftp_20min"},
            protocol_quality=ProtocolQuality.HIGH, outlier_status=OutlierStatus.NONE, sport_specificity_ok=True,
        ))
        for key, n in ((RIDE, 2700), (SHORT, 1100)):
            add_raw(s, key=key, raw_data=_listing(key, n), fit_data=_blob(key), processed=False)
    with session_scope(engine) as s:
        assert SyncService(s, match_plan=True).retransform() == {"transformed": 2, "transform_failed": 0}
    yield engine
    engine.dispose()


def _row(s, key: str) -> ActivityResult:
    return s.execute(
        select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(RawActivity.provider_activity_id == key)
    ).scalar_one()


def _snapshot(engine, key: str = RIDE) -> dict:
    """Every stored figure of one recording: its row, its splits, its peaks and its stream's bytes."""
    with session_scope(engine) as s:
        row = _row(s, key)
        columns = {c.key: getattr(row, c.key) for c in ActivityResult.__table__.columns if c.key not in _VOLATILE}
        splits = [
            {c.key: getattr(sp, c.key) for c in ActivitySplit.__table__.columns if c.key not in _VOLATILE}
            for sp in s.execute(select(ActivitySplit).where(ActivitySplit.activity_result_id == row.id)
                                .order_by(ActivitySplit.split_order)).scalars()
        ]
        peaks = sorted(
            (p.effort_type, p.duration_seconds, p.distance_meters, p.value, p.start_offset_s)
            for p in s.execute(select(PeakEffort).where(PeakEffort.activity_result_id == row.id)).scalars()
        )
        stream = s.execute(
            select(ActivityStream.payload).where(ActivityStream.activity_result_id == row.id)
        ).scalar_one()
    return {"row": columns, "splits": splits, "peaks": peaks, "stream": bytes(stream)}


def _apply(engine, key=RIDE, start=0, end=780, method="estimate_same_output", finding=None):
    from traen.hr_quality.layer import CorrectionMethod
    from traen.hr_quality.service import CorrectionRequest, apply_correction

    with session_scope(engine) as s:
        return apply_correction(s, CorrectionRequest(
            activity=key, start_s=start, end_s=end, method=CorrectionMethod(method), made_by="operator",
            finding_id=finding,
        ))


def _withdraw(engine, correction_id, reason="the reading was right after all"):
    from traen.hr_quality.service import WithdrawRequest, withdraw_correction

    with session_scope(engine) as s:
        return withdraw_correction(s, WithdrawRequest(correction_id=correction_id, reason=reason))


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


def test_nothing_applies_by_itself(mirror):
    from traen.db.hr_quality_models import Correction

    with session_scope(mirror) as s:
        assert s.execute(select(func.count()).select_from(Correction)).scalar_one() == 0
        assert _row(s, RIDE).hr_layer is None


def test_apply_changes_only_the_allowed_columns_and_undo_restores_every_stored_figure(mirror):
    before = _snapshot(mirror)
    [(*_, finding_id)] = _findings(mirror)
    outcome = _apply(mirror, finding=finding_id)
    applied = _snapshot(mirror)
    changed = {k for k in before["row"] if before["row"][k] != applied["row"][k]}
    assert changed <= {
        "load_score", "hr_load_score", "hr_load_model", "load_basis", "intensity_ratio", "zone_distribution",
        "hr_pace_decoupling", "anomalies", "hr_layer", "session_intent",
    }, changed
    assert {"zone_distribution", "hr_layer", "anomalies"} <= changed
    # the label may move: under a correction the classifier reads no decoupling (test_layer_transform says why)
    assert applied["row"]["avg_hr"] == before["row"]["avg_hr"] and applied["row"]["max_hr"] == before["row"]["max_hr"]
    assert applied["peaks"] == before["peaks"]
    assert outcome.hr_layer.estimated_s == 780
    assert [row[4] for row in _findings(mirror)] == ["corrected"]

    _withdraw(mirror, outcome.correction.id)
    assert _snapshot(mirror) == before
    assert [row[4] for row in _findings(mirror)] == ["open"]


def test_a_withdrawn_correction_is_kept_with_its_reason_and_cannot_be_withdrawn_twice(mirror):
    from traen.db.hr_quality_models import Correction
    from traen.hr_quality.service import CorrectionError

    outcome = _apply(mirror, method="no_reading")
    _withdraw(mirror, outcome.correction.id, reason="made-up reason")
    with session_scope(mirror) as s:
        row = s.get(Correction, outcome.correction.id)
        assert row.withdrawn_at is not None and row.withdraw_reason == "made-up reason"
    with pytest.raises(CorrectionError):
        _withdraw(mirror, outcome.correction.id)


def test_a_correction_survives_a_retransform_and_a_resync(mirror):
    from traen.commands.db import mark_unprocessed

    _apply(mirror)
    applied = _snapshot(mirror)
    with session_scope(mirror) as s:
        mark_unprocessed(s, None)
        assert SyncService(s, match_plan=True).retransform() == {"transformed": 2, "transform_failed": 0}
    assert _snapshot(mirror) == applied
    renamed = {**_listing(RIDE, 2700), "activityName": "Renamed ride"}
    with session_scope(mirror) as s:
        assert SyncService(s, match_plan=True).sync(_Garmin([renamed]), days=2)["transformed"] == 1
    with session_scope(mirror) as s:
        row = _row(s, RIDE)
        assert row.title == "Renamed ride" and row.hr_layer["estimated_s"] == 780
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == RIDE)).scalar_one()
        assert raw.fit_data == _blob(RIDE)  # the recording as the device sent it


def test_two_overlapping_corrections_are_refused_and_disjoint_ones_are_not(mirror):
    from traen.hr_quality.service import CorrectionError

    _apply(mirror, start=0, end=600, method="no_reading")
    with pytest.raises(CorrectionError, match="overlap"):
        _apply(mirror, start=500, end=900, method="no_reading")
    _apply(mirror, start=1500, end=1600, method="no_reading")
    with session_scope(mirror) as s:
        assert _row(s, RIDE).hr_layer["no_reading_s"] == 700


def test_an_estimate_the_method_refuses_is_not_stored(mirror):
    from traen.db.hr_quality_models import Correction
    from traen.hr_quality.service import CorrectionError

    before = _snapshot(mirror, SHORT)
    with pytest.raises(CorrectionError, match="no_reading"):
        _apply(mirror, key=SHORT)
    with session_scope(mirror) as s:
        assert s.execute(select(func.count()).select_from(Correction)).scalar_one() == 0
    assert _snapshot(mirror, SHORT) == before


def test_the_dry_run_scan_writes_nothing_and_prints_counts_only(mirror):
    from traen.db.hr_quality_models import Finding
    from traen.hr_quality.service import scan_findings

    with session_scope(mirror) as s:
        s.execute(Finding.__table__.update().values(status="open"))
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


def test_the_holdout_measures_the_estimate_and_prints_numbers_only(mirror):
    from traen.hr_quality.service import measure_estimate

    with session_scope(mirror) as s:
        report = measure_estimate(s, hidden_s=600)
    assert report.usable >= 0 and sum(report.excluded.values()) >= 0
    text = report.render()
    assert RIDE not in text and DAY.isoformat() not in text


def test_the_holdout_says_why_it_leaves_each_recording_out(mirror):
    from traen.hr_quality.service import measure_estimate

    with session_scope(mirror) as s:
        report = measure_estimate(s, hidden_s=600)
    assert report.usable == 0
    assert report.excluded == {"a finding on it": 2}
    text = report.render()
    assert "## excluded, by reason" in text and "a finding on it\t2" in text
    assert "fewer than 30 usable recordings" in text


def test_a_drift_aware_correction_is_stored_and_undone_exactly(mirror):
    """The new method is a correction's method like the first (the schema holds it, with its parameters); it
    is never chosen by itself: only the operator's command names it."""
    from traen.db.hr_quality_models import Correction

    _store(mirror, DRIFTING, 3600)
    before = _snapshot(mirror, DRIFTING)
    outcome = _apply(mirror, key=DRIFTING, method="estimate_drift_aware")
    assert outcome.correction.method.value == "estimate_drift_aware"
    assert outcome.hr_layer.estimated_s == 780
    with session_scope(mirror) as s:
        row = s.get(Correction, outcome.correction.id)
        assert row.params["drift_from_s"] == row.params["t_ref_s"] and row.params["drift_bpm_per_min"] > 0
    _withdraw(mirror, outcome.correction.id)
    assert _snapshot(mirror, DRIFTING) == before


def test_the_scan_counts_low_readings_only_the_5_s_bins_find(mirror):
    from traen.hr_quality.service import scan_findings

    _store(mirror, BINS_ONLY, 2400)
    with session_scope(mirror) as s:
        report = scan_findings(s, dry_run=True)
    [cell] = report.low_reading
    assert (cell.sport, cell.output_channel) == ("bike", "power")
    assert (cell.at_1s, cell.also_at_5s_bins, cell.only_at_5s_bins) == (0, 0, 1)
    assert "at 5 s bins only" in report.render()


def test_the_correction_needs_a_known_activity(mirror):
    from traen.hr_quality.service import CorrectionError

    with pytest.raises(CorrectionError):
        _apply(mirror, key=str(uuid.uuid4()))


def test_the_operator_commands(mirror, cli_subject):
    """The two read-only forms the orchestrator runs on production, and apply and withdraw."""
    import json

    from typer.testing import CliRunner

    from traen.cli import app

    runner = CliRunner()
    scanned = runner.invoke(app, ["findings", "scan", "--dry-run"])
    assert scanned.exit_code == 0, scanned.output
    assert "start_plateau" in scanned.stdout and RIDE not in scanned.stdout and "wrote nothing" in scanned.stdout
    measured = runner.invoke(app, ["corrections", "holdout"])
    assert measured.exit_code == 0, measured.output
    assert RIDE not in measured.stdout
    applied = runner.invoke(app, ["corrections", "apply", RIDE, "--from", "0", "--to", "780", "--method",
                                  "no_reading", "--json"])
    assert applied.exit_code == 0, applied.output
    correction_id = json.loads(applied.stdout)["correction"]["id"]
    assert runner.invoke(app, ["corrections", "list"]).stdout.count(RIDE) == 1
    withdrawn = runner.invoke(app, ["corrections", "withdraw", correction_id, "--reason", "made-up"])
    assert withdrawn.exit_code == 0, withdrawn.output


def test_the_read_only_forms_run_in_a_read_only_transaction(mirror):
    """What the orchestrator runs on production's read-only role: a write would raise here."""
    from sqlalchemy import text

    from traen.hr_quality.service import measure_estimate, scan_findings

    with session_scope(mirror) as s:
        s.execute(text("SET LOCAL transaction_read_only = on"))
        assert scan_findings(s, dry_run=True).recordings == 2
        assert measure_estimate(s, hidden_s=600).hidden_s == 600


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
