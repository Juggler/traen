from __future__ import annotations

from datetime import date, datetime

import psycopg
import pytest
import structlog
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics import execution_flags
from traen.analytics.threshold_state.models import (
    AnchorSport as PA,
)
from traen.analytics.threshold_state.models import (
    ConfidenceLevel,
    SelectionStatus,
)
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.view import agent_view, served_zone_rows
from traen.analytics.zones_view import get_current_training_zones
from traen.db.models import (
    AnchorId,
    AnchorSport,
    ProtocolQuality,
)


def _insert_ftp_only(session, source_date):
    add_candidate(session, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", source_date,
                  derivation_method="test fixture", evidence_ref={"test_protocol_id": "ftp_20min"},
                  evidence_summary="fixture",
                  protocol_quality=ProtocolQuality.ACCEPTABLE)
    session.commit()


def test_service_returns_authoritative_ftp_for_cyclist(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268, "W", date(2026, 3, 30))
    db_session.flush()

    result = get_threshold_state(
        sports=[PA.CYCLING],
        anchor_ids=None,
        anchor_families=None,
        as_of=datetime(2026, 4, 6),
        include_candidates=True,
        max_candidates_per_anchor=5,
        include_stale_candidates=True,
        session=db_session,
    )
    state = result.sport_states[PA.CYCLING]
    ftp_auth = [a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.FTP][0]
    assert ftp_auth.selection_status == SelectionStatus.AUTHORITATIVE
    assert ftp_auth.value == 268
    # The served zones are built from the selected value (the row `thresholds` publishes).
    (ftp_row,) = [r for r in served_zone_rows(
        get_current_training_zones(db_session, as_of=datetime(2026, 4, 6)), ["bike"]) if r["of"] == "ftp"]
    assert ftp_row["anchor"] == "268 W"
    assert "Z4\t90-105%\t241-281 W" in ftp_row["bands"]
    assert "zone_sets" not in agent_view(result)


def test_overall_confidence_uses_set_zones_anchor(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", date(2026, 4, 5),
                  derivation_method="test fixture", evidence_ref={"test_protocol_id": "ftp_20min"},
                  evidence_summary="fixture",
                  protocol_quality=ProtocolQuality.ACCEPTABLE)
    db_session.commit()

    result = get_threshold_state(
        sports=[PA.CYCLING],
        anchor_ids=None,
        anchor_families=None,
        as_of=datetime(2026, 4, 7),
        include_candidates=True,
        max_candidates_per_anchor=10,
        include_stale_candidates=False,
        session=db_session,
    )
    cycling = result.sport_states[PA.CYCLING]
    # FTP is high+usable; CP/W'/HRmax are unsupported. Rollup must follow the
    # set_zones recommendation, not the worst per-anchor level.
    assert cycling.confidence.overall_confidence == ConfidenceLevel.HIGH


def test_severe_domain_falls_back_to_ftp_when_cp_missing(db_session):
    _insert_ftp_only(db_session, date(2026, 4, 5))
    result = get_threshold_state(
        sports=[PA.CYCLING],
        anchor_ids=None,
        anchor_families=None,
        as_of=datetime(2026, 4, 7),
        include_candidates=False,
        max_candidates_per_anchor=10,
        include_stale_candidates=False,
        session=db_session,
    )
    recs = result.sport_states[PA.CYCLING].interpretation.recommended_anchor_by_use_case
    severe = next(r for r in recs if r.use_case == "severe_domain_reasoning")
    assert severe.recommended_anchor == AnchorId.FTP
    assert "fallback" in severe.rationale.lower() or "proxy" in severe.rationale.lower()


def test_severe_domain_emitted_for_running(db_session):
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 4, 5),
                  derivation_method="test fixture", evidence_ref={"test_protocol_id": "threshold_pace_30min"},
                  evidence_summary="fixture",
                  protocol_quality=ProtocolQuality.ACCEPTABLE)
    db_session.commit()
    result = get_threshold_state(
        sports=[AnchorSport.RUNNING],
        anchor_ids=None,
        anchor_families=None,
        as_of=datetime(2026, 4, 7),
        include_candidates=False,
        max_candidates_per_anchor=10,
        include_stale_candidates=False,
        session=db_session,
    )
    recs = result.sport_states[AnchorSport.RUNNING].interpretation.recommended_anchor_by_use_case
    use_cases = {r.use_case for r in recs}
    assert "severe_domain_reasoning" in use_cases
    severe = next(r for r in recs if r.use_case == "severe_domain_reasoning")
    assert severe.recommended_anchor == AnchorId.THRESHOLD_PACE


def test_swim_zone_recommendation_never_uses_lower_boundary_anchor(db_session):
    for anchor_id, value in ((AnchorId.CSS, 1.4), (AnchorId.LT1_PACE_SWIM, 1.1)):
        add_candidate(db_session, AnchorSport.SWIMMING, anchor_id, value, "m/s", date(2026, 4, 5))
    db_session.flush()
    result = get_threshold_state(
        sports=[AnchorSport.SWIMMING],
        anchor_ids=None,
        anchor_families=None,
        as_of=datetime(2026, 4, 7),
        include_candidates=False,
        max_candidates_per_anchor=10,
        include_stale_candidates=False,
        session=db_session,
    )
    recommendations = result.sport_states[
        AnchorSport.SWIMMING
    ].interpretation.recommended_anchor_by_use_case
    assert {rec.recommended_anchor for rec in recommendations} == {AnchorId.CSS}


def _read_with_flags(session):
    return get_threshold_state(
        sports=[PA.CYCLING], anchor_ids=None, anchor_families=None, as_of=datetime(2026, 4, 7),
        include_candidates=False, max_candidates_per_anchor=5, include_stale_candidates=False,
        session=session, include_execution_flags=True,
    )


def test_a_failing_overshoot_enrichment_is_logged_and_a_database_error_surfaces(db_session, monkeypatch):
    """The enrichment is advisory: a bug in it is logged and the read survives. A database error
    surfaces as itself, as every threshold reader expects; swallowed, it left the transaction
    aborted and the next candidate read failed in its place."""
    _insert_ftp_only(db_session, date(2026, 3, 30))

    def broken(*_args, **_kwargs):
        raise RuntimeError("made-up flag failure")

    monkeypatch.setattr(execution_flags, "chronic_overshoot_sports", broken)
    with structlog.testing.capture_logs() as logs:
        assert PA.CYCLING in _read_with_flags(db_session).sport_states
    assert [e["error_type"] for e in logs if e["log_level"] == "warning"] == ["RuntimeError"]

    def failing_read(session, **_kwargs):
        session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(execution_flags, "chronic_overshoot_sports", failing_read)
    with pytest.raises(DBAPIError) as failure:
        _read_with_flags(db_session)
    assert isinstance(failure.value.orig, psycopg.errors.DivisionByZero)


_ONE_ANCHOR_PER_SPORT = (
    (AnchorSport.SWIMMING, AnchorId.CSS, 1.4, "m/s"),
    (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s"),
    (AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W"),
)


@pytest.mark.parametrize("reads", ["one-shot", "whole-table", "bounded"])
def test_the_sports_come_in_the_enums_order_whatever_order_the_rows_come_back(db_session, reads):
    # Neither read orders its rows, so the sports used to follow the rows' order, and with it every
    # per-sport list a tool prints (`thresholds` answered swim before run on one read and run
    # before swim on another). Stored swim first, run, then bike, they come back bike, run, swim.
    from contextlib import ExitStack

    from traen.memo import analytics_memo, bounded_reads

    for sport, anchor_id, value, unit in _ONE_ANCHOR_PER_SPORT:
        add_candidate(db_session, sport, anchor_id, value, unit, date(2026, 4, 5), derivation_method="test fixture",
                      evidence_ref={"test_id": f"fixture-{sport.value}"}, evidence_summary="fixture",
                      protocol_quality=ProtocolQuality.ACCEPTABLE)
        db_session.commit()
    with ExitStack() as stack:
        if reads != "one-shot":
            stack.enter_context(analytics_memo())
        if reads == "bounded":
            stack.enter_context(bounded_reads())
        result = get_threshold_state(
            sports=None,
            anchor_ids=None,
            anchor_families=None,
            as_of=datetime(2026, 4, 7),
            include_candidates=False,
            max_candidates_per_anchor=10,
            include_stale_candidates=False,
            session=db_session,
        )
    assert list(result.sport_states) == [AnchorSport.CYCLING, AnchorSport.RUNNING, AnchorSport.SWIMMING]
