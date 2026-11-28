"""A protocol_test that names no protocol is trusted as a manual entry (E-S170).

Such a row is a number carried over or declared without the test behind it: a re-dated
backfill, say. Read as a protocol test it outranked bare numbers, set zones and load, held the
provisional LTHR off, capped later tests as a possible high outlier, and held a fresh reviewed
test LOW as a "major disagreement between trustworthy sources", so the sport lost its LTHR
until a second test came. Every source decision now reads ``retest.effective_source_type``;
the row still shows as stored, labelled "protocol not recorded".
"""

from __future__ import annotations

from datetime import date, datetime

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import holds_off_provisional_lthr, max_stored_protocol_value
from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.retest import effective_source_type, source_label
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.db.models import OutlierStatus, ProtocolQuality

AS_OF = datetime(2026, 3, 10, 23)


def _lthr(value: float, day: date, *, protocol: str | None, quality=ProtocolQuality.HIGH) -> AnchorCandidate:
    ref = {"test_protocol_id": protocol, "activity_id": "a-1", "self_reported": False} if protocol else {}
    recency = (AS_OF.date() - day).days
    return AnchorCandidate(
        anchor_id=AnchorId.LTHR_CYCLING, value=value, unit="bpm", display_value=f"{value:.0f}", display_unit="bpm",
        source_type=CandidateSourceType.PROTOCOL_TEST, source_date=day, recency_days=recency,
        staleness_band=StalenessBand.FRESH, protocol_quality=quality, outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True, evidence_ref=ref, supporting_efforts_count=1 if protocol else None,
    )


def test_it_reads_as_a_manual_entry_and_shows_as_stored():
    bare = _lthr(163, date(2026, 1, 5), protocol=None, quality=ProtocolQuality.ACCEPTABLE)
    assert effective_source_type(bare) == CandidateSourceType.MANUAL_ENTRY
    assert source_label(bare) == "protocol_test (protocol not recorded)"
    tested = _lthr(171, date(2026, 3, 2), protocol="ftp_20min")
    assert effective_source_type(tested) == CandidateSourceType.PROTOCOL_TEST


def test_it_does_not_hold_a_fresh_reviewed_test_low():
    """The reviewed test 8 bpm above it reads HIGH and sets zones: the bare number is no
    trustworthy result to disagree with."""
    cands = [_lthr(171, date(2026, 3, 2), protocol="ftp_20min"),
             _lthr(163, date(2026, 1, 5), protocol=None, quality=ProtocolQuality.ACCEPTABLE)]
    sel = select_authoritative(AnchorId.LTHR_CYCLING, cands, AS_OF)
    conf = score_confidence(AnchorId.LTHR_CYCLING, sel, cands, AS_OF)
    assert sel.value == 171 and sel.selection_status == SelectionStatus.AUTHORITATIVE
    assert conf.confidence_level == ConfidenceLevel.HIGH
    assert conf.usable_for_zone_setting
    assert not any("major disagreement" in f for f in conf.limiting_factors)


def test_alone_it_is_provisional_and_labelled():
    cands = [_lthr(163, date(2026, 1, 5), protocol=None, quality=ProtocolQuality.ACCEPTABLE)]
    sel = select_authoritative(AnchorId.LTHR_CYCLING, cands, AS_OF)
    conf = score_confidence(AnchorId.LTHR_CYCLING, sel, cands, AS_OF)
    assert sel.selection_status == SelectionStatus.PROVISIONAL
    assert sel.source_type == CandidateSourceType.PROTOCOL_TEST
    assert "protocol not recorded" in sel.selection_reason
    assert conf.confidence_level == ConfidenceLevel.LOW and not conf.usable_for_zone_setting


def test_it_does_not_hold_the_provisional_lthr_off():
    assert not holds_off_provisional_lthr(_lthr(163, date(2026, 1, 5), protocol=None))
    assert holds_off_provisional_lthr(_lthr(171, date(2026, 3, 2), protocol="ftp_20min"))


def test_it_sets_no_outlier_cap(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 333.0, "W", date(2026, 1, 5), evidence_ref={})
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 271.0, "W", date(2026, 2, 5),
                  evidence_ref={"test_protocol_id": "ftp_20min"})
    db_session.flush()
    assert max_stored_protocol_value(db_session, AnchorSport.CYCLING, AnchorId.FTP, date(2026, 3, 1)) == 271.0
