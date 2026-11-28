# tests/traen/analytics/threshold_state/test_models.py
from datetime import date

from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorId,
    CandidateSourceType,
    ProtocolQuality,
    SportThresholdState,
    StalenessBand,
)


def test_anchor_candidate_canonical_fields():
    c = AnchorCandidate(
        anchor_id=AnchorId.FTP,
        value=268.0,
        unit="W",
        display_value="268",
        display_unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 2, 23),
        recency_days=42,
        staleness_band=StalenessBand.AGING,
        derivation_method="95% of 20-min mean power",
        protocol_quality="high",
        outlier_status="none",
        supporting_efforts_count=1,
        sport_specificity_ok=True,
    )
    assert c.value == 268.0
    assert c.staleness_band == StalenessBand.AGING
    assert c.protocol_quality == ProtocolQuality.HIGH  # string coerced to enum


def test_threshold_state_result_field_order():
    fields = list(SportThresholdState.model_fields.keys())
    assert fields == ["raw_evidence", "interpretation", "confidence"]
