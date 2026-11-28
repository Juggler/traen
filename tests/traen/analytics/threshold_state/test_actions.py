from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.models import (
    ActionPriority,
    ActionType,
    AnchorConfidence,
    AnchorId,
    AuthoritativeAnchor,
    ConfidenceLevel,
    ConsistencyFlag,
    ConsistencyFlagSeverity,
    SelectionStatus,
    StalenessBand,
)


def _a(aid, status=SelectionStatus.AUTHORITATIVE, staleness=StalenessBand.FRESH):
    return AuthoritativeAnchor(
        anchor_id=aid,
        selection_status=status,
        value=268,
        unit="W",
        staleness_band=staleness,
        selection_reason="x",
    )


def _c(aid, level):
    return AnchorConfidence(
        anchor_id=aid, confidence_level=level, usable_for_zone_setting=True, usable_for_session_targeting=True
    )


def test_hold_anchor_for_authoritative_moderate_confidence():
    flags = build_action_flags(
        [_a(AnchorId.FTP)],
        [_c(AnchorId.FTP, ConfidenceLevel.MODERATE)],
        [],
    )
    types = [(f.action_type, f.about_anchor) for f in flags]
    assert (ActionType.HOLD_ANCHOR, AnchorId.FTP) in types


def test_retest_recommended_for_very_stale_upper_boundary():
    flags = build_action_flags(
        [_a(AnchorId.FTP, staleness=StalenessBand.VERY_STALE)],
        [_c(AnchorId.FTP, ConfidenceLevel.LOW)],
        [],
    )
    rt = [f for f in flags if f.action_type == ActionType.RETEST_RECOMMENDED]
    assert rt and rt[0].priority == ActionPriority.HIGH


def test_data_gap_high_priority():
    flags = build_action_flags(
        [],
        [],
        [
            ConsistencyFlag(
                flag_id="sport_data_gap", severity=ConsistencyFlagSeverity.MAJOR, about_anchors=[], description="x"
            )
        ],
    )
    dg = [f for f in flags if f.action_type == ActionType.DATA_GAP]
    assert dg and dg[0].priority == ActionPriority.HIGH


def test_coarse_use_only_when_provisional_and_stale():
    flags = build_action_flags(
        [_a(AnchorId.FTP, status=SelectionStatus.PROVISIONAL, staleness=StalenessBand.STALE)],
        [_c(AnchorId.FTP, ConfidenceLevel.LOW)],
        [],
    )
    assert any(f.action_type == ActionType.COARSE_USE_ONLY for f in flags)


def test_reject_candidate_follows_the_selectors_demotion_not_its_wording():
    """``reject_candidate`` reads the selector's own ``demoted_as_outlier`` (survey C-7): it was
    keyed on the word "demoted" in ``selection_reason``, so rewording that sentence stopped it."""
    from datetime import date, datetime

    from traen.analytics.threshold_state.models import AnchorCandidate, CandidateSourceType
    from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
    from traen.db.models import OutlierStatus, ProtocolQuality

    outlier = AnchorCandidate(
        anchor_id=AnchorId.FTP, value=330, unit="W", display_value="330", display_unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST, source_date=date(2026, 4, 4), recency_days=2,
        staleness_band=StalenessBand.FRESH, protocol_quality=ProtocolQuality.UNKNOWN,
        outlier_status=OutlierStatus.POSSIBLE_HIGH_OUTLIER,
    )
    as_of = datetime(2026, 4, 6)
    sel = select_authoritative(AnchorId.FTP, [outlier], as_of)
    assert sel.demoted_as_outlier and sel.selection_status is SelectionStatus.PROVISIONAL
    reworded = sel.model_copy(update={"selection_reason": "protocol_test (fresh), held provisional"})
    flags = build_action_flags([reworded], [score_confidence(AnchorId.FTP, sel, [outlier], as_of)], [])
    assert [f.action_type for f in flags if f.about_anchor is AnchorId.FTP] == [ActionType.REJECT_CANDIDATE]
