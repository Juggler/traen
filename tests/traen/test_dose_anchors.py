"""The dose state's ``anchors`` line (WORKLOG D230): each sport's load anchors with value, own date and the
pipeline's status, read through ``get_threshold_state`` only (``audit.anchors.target_anchor_statuses``), then
the run calibration when it has its pairs. Made-up anchors."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.audit.anchors import target_anchor_statuses
from traen.analytics.intensity_done import SportIntensity, ZoningAnchor
from traen.analytics.load_calibration import RunCalibration
from traen.coach.dose import LOAD_ANCHORS, anchors_line, sport_intensity
from traen.db.models import AnchorId, AnchorSport

TODAY = dt.date(2026, 12, 9)


def test_the_line_names_the_five_load_anchors_in_order():
    assert [(sport, [a.value for a in ids]) for sport, ids in LOAD_ANCHORS] == [
        ("run", ["threshold_pace", "lthr_running"]), ("bike", ["ftp", "lthr_cycling"]), ("swim", ["css"])]


def test_each_anchor_with_its_value_date_and_status_and_none_when_nothing_is_on_record(db_session):
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 4, 15))
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 251.0, "W", dt.date(2026, 11, 10))
    add_candidate(db_session, AnchorSport.SWIMMING, AnchorId.CSS, 1.2, "m/s", dt.date(2026, 10, 1))
    db_session.flush()
    statuses = target_anchor_statuses(db_session, evidence_date=TODAY)
    assert anchors_line(statuses, None) == (
        "run threshold_pace 4:16 min/km 2026-04-15 stale, lthr_run none; bike ftp 251 W 2026-11-10 current, "
        "lthr_bike none; swim css 1:23 min/100m 2026-10-01 current")


def test_the_run_calibration_closes_the_line():
    calibration = RunCalibration(n=18, median=0.87, q1=0.8, q3=0.95, recorded_bases={"pace": 12, "hr": 6},
                                 planned_bases={"rpe": 14, "pace": 4})
    assert anchors_line({}, calibration) == (
        "run threshold_pace none, lthr_run none; bike ftp none, lthr_bike none; swim css none; recorded run load "
        "median 0.87 of planned over 60 days (n 18, IQR 0.80-0.95; recorded on pace 12, hr 6; planned on rpe 14, "
        "pace 4)")


def test_week_review_names_a_zoning_anchor_in_full_and_the_dose_by_name_where_its_anchors_line_holds_it():
    """``week_review`` prints no anchors line, so its time in zone names each anchor with value and date
    (``sport_intensity`` with nothing held, WORKLOG D232); the dose names the one its ``anchors`` line holds
    by name alone (D230)."""
    ftp = ZoningAnchor(name="ftp", value=251.0, unit="W", source_date=dt.date(2026, 11, 10), band=None, status="fresh")
    row = SportIntensity(sport="bike", domains={"power": {"low": 60.0}}, anchors=[ftp])
    assert sport_intensity(row) == "bike power low 60 min, 0 min unzoned (zoned on ftp 251 W 2026-11-10)"
    held = {"ftp": SimpleNamespace(anchor=SimpleNamespace(value=251.0, source_date=dt.date(2026, 11, 10)))}
    assert sport_intensity(row, held) == "bike power low 60 min, 0 min unzoned (zoned on ftp)"
