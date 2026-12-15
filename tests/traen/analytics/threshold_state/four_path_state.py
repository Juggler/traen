"""A cycling threshold state carrying every path the measurement sentence can take, for the
threshold read's tests (``test_measurement_surfaces.py``) and the label test
(``test_honest_estimates.py``)."""

from __future__ import annotations

from datetime import date, datetime

from traen.analytics.threshold_state.models import (
    AnchorConfidence,
    AnchorId,
    AnchorSport,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConfidenceBlock,
    ConfidenceLevel,
    Interpretation,
    RawEvidence,
    SelectionStatus,
    SportThresholdState,
    StalenessBand,
    ThresholdStateResult,
)


def _anchor(
    *,
    anchor_id: AnchorId,
    value: float | None,
    protocol: str | None,
    unit: str = "W",
) -> AuthoritativeAnchor:
    """One authoritative anchor in the shape `select_authoritative` returns."""
    return AuthoritativeAnchor(
        anchor_id=anchor_id,
        selection_status=(
            SelectionStatus.AUTHORITATIVE if value is not None else SelectionStatus.UNSUPPORTED
        ),
        value=value,
        unit=unit if value is not None else None,
        display_value=f"{value:g} {unit}" if value is not None else None,
        display_unit=unit if value is not None else None,
        source_type=(
            None
            if value is None
            else CandidateSourceType.PROTOCOL_TEST
            if protocol
            else CandidateSourceType.VENDOR_ESTIMATE
        ),
        source_date=date(2026, 3, 30) if value is not None else None,
        staleness_band=StalenessBand.FRESH if value is not None else None,
        selection_reason="fixture",
        selected_from_n_candidates=1 if value is not None else 0,
        protocol_id=protocol,
    )


def lt1_power_talk() -> AuthoritativeAnchor:
    """Issue #247's reproduction, in its own words: an existing authoritative
    anchor with `anchor_id=LT1_POWER`, `value=180`, `unit="W"` and
    `protocol_id="lt1_power_talk"` — a protocol that IS in `config.py` and has no
    row in `PROTOCOL_TYPICAL_ERROR`."""
    return _anchor(anchor_id=AnchorId.LT1_POWER, value=180.0, protocol="lt1_power_talk")


def four_path_result() -> ThresholdStateResult:
    """One cycling state carrying every path `_measurement_block` can take."""
    anchors = [
        # 1. a protocol WITH an error term for this anchor
        _anchor(anchor_id=AnchorId.FTP, value=250.0, protocol="ftp_20min"),
        # 2. a protocol on record with NO error term for this anchor
        lt1_power_talk(),
        # 3. no protocol at all — a vendor estimate
        _anchor(anchor_id=AnchorId.CRITICAL_POWER, value=265.0, protocol=None),
        # 4. unsupported: no value, so no measurement sentence may be invented
        _anchor(anchor_id=AnchorId.W_PRIME, value=None, protocol=None, unit="kJ"),
    ]
    state = SportThresholdState(
        raw_evidence=RawEvidence(candidate_sets={}, candidates_included=False),
        interpretation=Interpretation(authoritative_anchors=anchors),
        confidence=ConfidenceBlock(
            overall_confidence=ConfidenceLevel.MODERATE,
            per_anchor=[
                AnchorConfidence(
                    anchor_id=a.anchor_id,
                    confidence_level=ConfidenceLevel.MODERATE,
                    usable_for_zone_setting=a.value is not None,
                    usable_for_session_targeting=a.value is not None,
                )
                for a in anchors
            ],
        ),
    )
    return ThresholdStateResult(
        as_of=datetime(2026, 4, 6, 12, 0),
        requested_sports=[AnchorSport.CYCLING],
        sport_states={AnchorSport.CYCLING: state},
    )
