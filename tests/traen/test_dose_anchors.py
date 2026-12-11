"""The dose state's ``anchors`` line (WORKLOG D230): each load anchor with value, own date, the pipeline's status
and its staleness band where not fresh, read through ``get_threshold_state`` only
(``audit.anchors.target_anchor_statuses``); the run calibration and the easy runs' HR at pace are the brief's own
(D235). Each is contained: one that raises answers its own line and the dose stands. Made-up anchors."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from structlog.testing import capture_logs

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics import hr_at_pace, load_calibration
from traen.analytics.audit import anchors as audit_anchors
from traen.analytics.audit.anchors import target_anchor_statuses
from traen.analytics.intensity_done import SportIntensity, ZoningAnchor
from traen.analytics.threshold_state.status import anchor_statuses
from traen.analytics.zones_view import normalise_as_of
from traen.coach import dose
from traen.coach.dose import LOAD_ANCHORS, anchors_line, sport_intensity
from traen.db.models import AnchorId, AnchorSport

TODAY = dt.date(2026, 12, 9)


def test_the_line_names_the_five_load_anchors_in_order():
    assert [a.value for a in LOAD_ANCHORS] == ["threshold_pace", "lthr_running", "ftp", "lthr_cycling", "css"]


def test_each_anchor_with_its_value_date_status_and_band_and_unsupported_when_nothing_is_selected(db_session):
    """The band follows the status where the evidence is not fresh and it says more (the science post-review's
    should 7): a 69-day CSS is current but aging, a 238-day threshold pace stale and past every band."""
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 4, 15))
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 251.0, "W", dt.date(2026, 11, 10))
    add_candidate(db_session, AnchorSport.SWIMMING, AnchorId.CSS, 1.2, "m/s", dt.date(2026, 10, 1))
    db_session.flush()
    statuses = target_anchor_statuses(db_session, evidence_date=TODAY)
    assert anchors_line(statuses) == (
        "threshold_pace 4:16/km 2026-04-15 stale very_stale, lthr_run unsupported, ftp 251 W 2026-11-10 current, "
        "lthr_bike unsupported, css 1:23/100m 2026-10-01 current aging")


def test_a_current_lt1_prints_beside_its_upper_anchor_and_a_stale_one_does_not(db_session):
    """D250: ``lt1 186 W talk`` beside the FTP, its source the talk test's protocol; an LT1 past its band (a 2025
    talk test of the run) is no current value and prints nothing. Read in the same passes as the five
    (``target_anchor_statuses``), which select what they select alone."""
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 251.0, "W", dt.date(2026, 11, 10))
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.LT1_POWER, 186.0, "W", dt.date(2026, 10, 20),
                  evidence_ref={"test_protocol_id": "lt1_power_talk"})
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 11, 1))
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.LT1_PACE, 3.2, "m/s", dt.date(2025, 9, 1),
                  evidence_ref={"test_protocol_id": "lt1_pace_talk"})
    db_session.flush()
    five = anchor_statuses(db_session, as_of=normalise_as_of(TODAY), anchor_ids=list(LOAD_ANCHORS))
    statuses = target_anchor_statuses(db_session, evidence_date=TODAY)
    assert {a: s.status for a, s in statuses.items() if a in five} == {a: s.status for a, s in five.items()}
    line = anchors_line(statuses)
    assert "ftp 251 W 2026-11-10 current, lt1 186 W talk, lthr_bike unsupported" in line
    assert line.startswith("threshold_pace 4:16/km 2026-11-01 current, lthr_run unsupported, ")
    assert anchors_line(five).count("lt1") == 0


def test_an_anchors_read_that_raises_answers_its_own_line_and_the_state_stands(db_session, monkeypatch):
    def broken(session, *, evidence_date):
        raise ValueError("a stored title the log must not hold")

    monkeypatch.setattr(audit_anchors, "target_anchor_statuses", broken)
    with capture_logs() as logs:
        state = dose.read_state(db_session, today=TODAY)
    assert state.anchors == dose.ANCHORS_UNREADABLE == "the anchors could not be read"
    assert state.latest and state.time_in_zone_28d
    (event,) = [e for e in logs if e["event"] == "dose anchors read failed"]
    assert event["error_type"] == "ValueError" and "stored title" not in str(event)


def test_a_calibration_read_that_raises_answers_its_own_line_and_the_state_stands(db_session, monkeypatch):
    def broken(session, *, today):
        raise ZeroDivisionError("float division by zero")

    monkeypatch.setattr(load_calibration, "run_load_calibration", broken)
    with capture_logs() as logs:
        state = dose.read_state(db_session, today=TODAY, brief=True)
    assert state.calibration == dose.CALIBRATION_UNREADABLE == "the run calibration could not be read"
    assert state.anchors.startswith("threshold_pace ")
    assert [e["error_type"] for e in logs if e["event"] == "dose calibration read failed"] == ["ZeroDivisionError"]


def test_the_calibration_is_the_brief_s_alone(db_session, monkeypatch):
    """A write's answer leaves it out: it moves with runs done, not with a write, and reads each run day's
    thresholds (the C2 code review's cost)."""
    called = []
    monkeypatch.setattr(load_calibration, "run_load_calibration", lambda session, *, today: called.append(today))
    assert dose.read_state(db_session, today=TODAY).calibration is None and called == []
    assert dose.read_state(db_session, today=TODAY, brief=True).calibration is None and called == [TODAY]


def test_the_easy_runs_hr_at_pace_is_the_brief_s_alone(db_session, monkeypatch):
    """As the calibration, and for its reason: a write cannot move it, and its read is the pipeline's anchors, a
    resting-HR band and 77 days of runs (the code review's nit 4, 2026-12-10). The brief's ``latest`` prints it
    before the check-in answer; a write's answer neither reads nor prints it."""
    called = []
    real = hr_at_pace.read_hr_at_pace
    monkeypatch.setattr(hr_at_pace, "read_hr_at_pace",
                        lambda session, *, as_of: called.append(as_of) or real(session, as_of=as_of))
    written = dose.read_state(db_session, today=TODAY).latest
    assert "easy runs HR at pace" not in written and called == []
    briefed = dose.read_state(db_session, today=TODAY, brief=True).latest
    assert called == [TODAY]
    assert " · easy runs HR at pace none: no threshold pace · check-in answer " in briefed
    assert briefed.replace(" · easy runs HR at pace none: no threshold pace", "") == written


def test_an_hr_at_pace_read_that_raises_answers_its_own_line_and_the_state_stands(db_session, monkeypatch):
    """Its read reaches the pipeline, illness, the wellness band and 77 days of runs: one that raises costs its own
    line, logged by type alone, and the dose keeps its goal, phase, anchors and the rest of ``latest`` (the code
    review's finding 1, 2026-12-10), as ``anchors`` and ``calibration`` do."""
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 3.9, "m/s", dt.date(2026, 4, 15))
    db_session.flush()

    def broken(session, as_of, ill):
        raise ValueError("a stored title the log must not hold")

    monkeypatch.setattr(hr_at_pace, "_resting_hr_median", broken)
    with capture_logs() as logs:
        state = dose.read_state(db_session, today=TODAY, brief=True)
    assert hr_at_pace.UNREADABLE == "easy runs HR at pace could not be read"
    assert f" · {hr_at_pace.UNREADABLE} · check-in answer " in state.latest
    assert state.latest.startswith("no illness in 28d · ")
    assert state.anchors.startswith("threshold_pace ") and state.goal and state.phase and state.time_in_zone_28d
    (event,) = [e for e in logs if e["event"] == "dose hr at pace read failed"]
    assert event["error_type"] == "ValueError" and "stored title" not in str(event)


def test_week_review_names_a_zoning_anchor_in_full_and_the_dose_by_name_where_its_anchors_line_holds_it():
    """``week_review`` prints no anchors line, so its time in zone names each anchor with value and date
    (``sport_intensity`` with nothing held, WORKLOG D232); the dose names the one its ``anchors`` line holds
    by name alone (D230)."""
    ftp = ZoningAnchor(name="ftp", value=251.0, unit="W", source_date=dt.date(2026, 11, 10), band=None, status="fresh")
    row = SportIntensity(sport="bike", domains={"power": {"low": 60.0}}, anchors=[ftp])
    # No minute unzoned: the count is left out at 0, as the planned line leaves a domain out (D235).
    assert sport_intensity(row) == "bike power low 60 min (zoned on ftp 251 W 2026-11-10)"
    held = {"ftp": SimpleNamespace(anchor=SimpleNamespace(value=251.0, source_date=dt.date(2026, 11, 10)))}
    assert sport_intensity(row, held) == "bike power low 60 min (zoned on ftp)"
