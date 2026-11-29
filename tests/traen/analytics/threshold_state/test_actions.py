from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.models import (
    ActionFlag,
    ActionPriority,
    ActionType,
    AnchorConfidence,
    AnchorId,
    AuthoritativeAnchor,
    ConfidenceLevel,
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
    )
    types = [(f.action_type, f.about_anchor) for f in flags]
    assert (ActionType.HOLD_ANCHOR, AnchorId.FTP) in types


def test_retest_recommended_for_very_stale_upper_boundary():
    flags = build_action_flags(
        [_a(AnchorId.FTP, staleness=StalenessBand.VERY_STALE)],
        [_c(AnchorId.FTP, ConfidenceLevel.LOW)],
    )
    rt = [f for f in flags if f.action_type == ActionType.RETEST_RECOMMENDED]
    assert rt and rt[0].priority == ActionPriority.HIGH


def test_a_sport_with_no_recent_evidence_closes_its_list_with_one_data_gap():
    """The exact flag the ``thresholds`` read publishes as the sport's ``data_gap`` row."""
    flags = build_action_flags(
        [_a(AnchorId.FTP, staleness=StalenessBand.VERY_STALE)],
        [_c(AnchorId.FTP, ConfidenceLevel.LOW)],
        data_gap_sport="bike",
    )
    assert flags[-1] == ActionFlag(
        action_type=ActionType.DATA_GAP,
        priority=ActionPriority.HIGH,
        about_anchor=None,
        rationale="no candidates in last 120 days for bike",
    )
    assert [f.action_type for f in flags].count(ActionType.DATA_GAP) == 1


def test_no_data_gap_without_the_sport_word():
    assert build_action_flags([], []) == []


def test_coarse_use_only_when_provisional_and_stale():
    flags = build_action_flags(
        [_a(AnchorId.FTP, status=SelectionStatus.PROVISIONAL, staleness=StalenessBand.STALE)],
        [_c(AnchorId.FTP, ConfidenceLevel.LOW)],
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
    flags = build_action_flags([reworded], [score_confidence(AnchorId.FTP, sel, [outlier], as_of)])
    assert [f.action_type for f in flags if f.about_anchor is AnchorId.FTP] == [ActionType.REJECT_CANDIDATE]


# ── A change and its bar in the unit the anchor is read in (E-S174) ─────────────────────────────


def _repeat(anchor_id, unit, earlier, later, protocol):
    """Two administrations of one protocol, 40 days apart, the later selected: its action flags."""
    from datetime import date, datetime

    from traen.analytics.threshold_state.models import AnchorCandidate, CandidateSourceType
    from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
    from traen.db.models import OutlierStatus, ProtocolQuality

    as_of = datetime(2026, 5, 20, 22)

    def cand(value, day):
        return AnchorCandidate(
            anchor_id=anchor_id, value=value, unit=unit, display_value=f"{value:g}", display_unit=unit,
            source_type=CandidateSourceType.PROTOCOL_TEST, source_date=day, recency_days=(as_of.date() - day).days,
            staleness_band=StalenessBand.FRESH, protocol_quality=ProtocolQuality.HIGH,
            outlier_status=OutlierStatus.NONE, sport_specificity_ok=True, evidence_ref={"test_protocol_id": protocol},
        )

    cands = [cand(later, date(2026, 5, 18)), cand(earlier, date(2026, 4, 8))]
    sel = select_authoritative(anchor_id, cands, as_of)
    return build_action_flags([sel], [score_confidence(anchor_id, sel, cands, as_of)])


def test_a_heart_rate_change_is_said_in_whole_bpm_with_the_percentage_beside_it():
    (promote,) = [f for f in _repeat(AnchorId.LTHR_RUNNING, "bpm", 166, 171, "threshold_pace_30min")
                  if f.action_type == ActionType.PROMOTE_CANDIDATE]
    assert "a change of +5 bpm (+3.0 %)" in promote.rationale


def test_a_pace_bar_is_said_in_seconds_of_pace():
    """A repeat inside the smallest worthwhile change is held, and the bar it was held on is read in
    seconds per km, never as a bare speed."""
    (hold,) = [f for f in _repeat(AnchorId.THRESHOLD_PACE, "m/s", 3.61, 3.62, "threshold_pace_30min")
               if f.action_type == ActionType.HOLD_ANCHOR]
    assert "below the 2.8 s per km worth acting on" in hold.rationale


def test_the_readout_says_a_heart_rate_change_in_bpm():
    from traen.analytics.threshold_state.measurement import interpret_change

    got = interpret_change(from_value=166, to_value=171, anchor_id=AnchorId.LTHR_RUNNING,
                           protocol_id="threshold_pace_30min")
    assert got.readout.startswith("+5 bpm (+3.0 %):")


def test_a_pace_change_is_said_in_seconds_of_pace_beside_its_bar():
    """3.61 to 3.62 m/s is 0.8 s per km faster: the change reads in the unit of the 2.8 s bar it is
    held on, signed as a pace (minus is faster), never as a speed percentage beside seconds."""
    (hold,) = [f for f in _repeat(AnchorId.THRESHOLD_PACE, "m/s", 3.61, 3.62, "threshold_pace_30min")
               if f.action_type == ActionType.HOLD_ANCHOR]
    assert "moved threshold_pace -0.8 s per km (-0.3 %), which is below the 2.8 s per km" in hold.rationale


def test_a_css_change_is_said_in_seconds_per_100_m():
    from traen.analytics.threshold_state.measurement import change_size

    assert change_size(AnchorId.CSS, 1.25, 1.20) == "+3.3 s per 100 m (+4.2 %)"


def test_a_heart_rate_change_is_the_difference_of_the_values_shown():
    """The whole bpm and their percentage are taken between the rounded values the rationale shows
    beside them (166.4 shows as 166 and 170.6 as 171: +5 bpm, 5/166), never from the raw values."""
    from traen.analytics.threshold_state.measurement import change_size

    assert change_size(AnchorId.LTHR_RUNNING, 166.4, 170.6) == "+5 bpm (+3.0 %)"
    assert change_size(AnchorId.LTHR_RUNNING, 166.4, 166.1) == "+0 bpm (+0.0 %)"
