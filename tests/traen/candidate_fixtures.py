"""A threshold anchor candidate on the store, for a test that needs an anchor in force.

Selection (``traen/analytics/threshold_state/``, AGENTS.md's threshold invariant) is the only reader
of these rows and judges each by its quality columns, so a test seeds a candidate here and lets the
pipeline choose it; a direct insert is test seeding only. The defaults are a protocol test that
selection takes as it stands: ``source_type`` protocol_test, ``protocol_quality`` high,
``outlier_status`` none, ``sport_specificity_ok``, and an ``evidence_ref`` naming the first declarable
protocol that measures the anchor (a protocol_test naming none is trusted as a manual entry, E-S170).
A test of selection names the column it varies.
"""

from __future__ import annotations

import datetime as dt

from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)


def add_candidate(s, sport: AnchorSport, anchor: AnchorId, value: float, unit: str, day: dt.date,
                  **columns) -> ThresholdAnchorCandidate:
    """One candidate dated ``day`` (its ``source_date``), added to ``s`` and not flushed; ``columns``
    sets any other column, a default among them."""
    columns = {"source_type": CandidateSourceType.PROTOCOL_TEST, "protocol_quality": ProtocolQuality.HIGH,
               "outlier_status": OutlierStatus.NONE, "sport_specificity_ok": True, **columns}
    if columns["source_type"] == CandidateSourceType.PROTOCOL_TEST and "evidence_ref" not in columns:
        columns["evidence_ref"] = {"test_protocol_id": _protocol_measuring(anchor)}
    row = ThresholdAnchorCandidate(sport=sport, anchor_id=anchor, value=value, unit=unit, source_date=day, **columns)
    s.add(row)
    return row


def _protocol_measuring(anchor: AnchorId) -> str:
    """The first declarable protocol that measures ``anchor`` (``config.DECLARABLE_TEST_PROTOCOLS``)."""
    from traen.analytics.threshold_state.config import DECLARABLE_TEST_PROTOCOLS

    return next(protocol for protocol, (_, anchors) in DECLARABLE_TEST_PROTOCOLS.items() if anchor in anchors)


def seed_candidate(sport: AnchorSport, anchor: AnchorId, value: float, unit: str, *,
                   source_date: dt.date | None = None) -> None:
    """:func:`add_candidate` in a session of its own, committed, dated ``source_date`` (default: two
    weeks before today). A test that travels to a fixed clock dates its anchor against THAT clock: a
    write reads the anchors in force on the travelled day, so a candidate dated by the real clock drops
    out of force once the real today is two weeks past it."""
    from traen.db.session import open_session

    with open_session() as s:
        add_candidate(s, sport, anchor, value, unit, source_date or dt.date.today() - dt.timedelta(days=14))
