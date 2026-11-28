"""The caller's ``max_candidates_per_anchor`` caps what a read publishes, never what it selects
from (survey C-1, 2026-11-28).

The service once sliced each anchor's newest-first list to the cap before selecting, so a newer,
lower-tier candidate (a bare ``manual_entry``) pushed an older protocol test out of reach: Profile
(cap 1) showed a declared bare number as the FTP where Zones and the tools (cap 5) showed the
test, and every cap-5 reader lost the test once five newer entries existed.
"""

from __future__ import annotations

from datetime import date, timedelta

from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.status import AnchorStatus, anchor_statuses
from traen.analytics.zones_view import normalise_as_of
from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.pages.dashboard.profile import _load_anchors

TODAY = date(2026, 11, 20)


def _ftp(session, value: float, days_ago: int, source: CandidateSourceType) -> None:
    protocol = source is CandidateSourceType.PROTOCOL_TEST
    session.add(
        ThresholdAnchorCandidate(
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=value,
            unit="W",
            source_type=source,
            source_date=TODAY - timedelta(days=days_ago),
            derivation_method="test fixture",
            evidence_ref={"test_protocol_id": "ftp_20min"} if protocol else {"self_reported": True},
            evidence_summary="fixture",
            protocol_quality=ProtocolQuality.HIGH if protocol else ProtocolQuality.UNKNOWN,
            outlier_status=OutlierStatus.NONE,
            sport_specificity_ok=True,
        )
    )
    session.flush()


def test_profile_shows_the_test_a_newer_bare_number_does_not_replace(db_session):
    """Profile reads with cap 1: the bare 300 W declared two days ago was all it selected from."""
    _ftp(db_session, 280.0, 20, CandidateSourceType.PROTOCOL_TEST)
    _ftp(db_session, 300.0, 2, CandidateSourceType.MANUAL_ENTRY)

    status = anchor_statuses(db_session, as_of=normalise_as_of(TODAY))[AnchorId.FTP]
    assert (status.status, status.anchor.value) == (AnchorStatus.CURRENT, 280.0)

    profile = _load_anchors(db_session, TODAY)[(AnchorSport.CYCLING, AnchorId.FTP)]
    assert (profile.value, profile.prescribing, profile.limiting) == (280.0, True, ())


def test_five_newer_entries_do_not_push_the_test_out_of_selection(db_session):
    """A cap-5 reader (zones, targets, the thresholds tool): five bare entries on days 1-5 left
    the 30-day-old test sixth, and 291 W was selected provisional."""
    _ftp(db_session, 280.0, 30, CandidateSourceType.PROTOCOL_TEST)
    for days_ago, value in zip(range(1, 6), (291.0, 292.0, 293.0, 294.0, 295.0), strict=True):
        _ftp(db_session, value, days_ago, CandidateSourceType.MANUAL_ENTRY)

    status = anchor_statuses(db_session, as_of=normalise_as_of(TODAY))[AnchorId.FTP]
    assert (status.status, status.anchor.value) == (AnchorStatus.CURRENT, 280.0)
    assert status.anchor.selected_from_n_candidates == 6

    # The cap still bounds what is published: the five newest, which the selected test is not among.
    state = get_threshold_state(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None,
        as_of=normalise_as_of(TODAY), include_candidates=True, max_candidates_per_anchor=5,
        include_stale_candidates=False, session=db_session, include_execution_flags=False,
    ).sport_states[AnchorSport.CYCLING]
    published = state.raw_evidence.candidate_sets[AnchorId.FTP]
    assert [c.value for c in published] == [291.0, 292.0, 293.0, 294.0, 295.0]
    (ftp,) = state.interpretation.authoritative_anchors
    assert ftp.value == 280.0
