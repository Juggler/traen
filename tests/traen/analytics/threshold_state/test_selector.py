from datetime import date, datetime, timedelta

from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorId,
    CandidateSourceType,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.db.models import OutlierStatus, ProtocolQuality


def _c(**k):
    base = dict(
        unit="W",
        display_value="x",
        display_unit="W",
        protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True,
        recency_days=10,
        staleness_band=StalenessBand.FRESH,
    )
    base.update(k)
    return AnchorCandidate(**base)


AS_OF = datetime(2026, 4, 6)


def test_protocol_test_beats_vendor_estimate():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=289,
            source_type=CandidateSourceType.VENDOR_ESTIMATE,
            source_date=date(2026, 3, 29),
            protocol_quality=ProtocolQuality.UNKNOWN,
        ),
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 2, 23),
            recency_days=42,
            staleness_band=StalenessBand.AGING,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.value == 268
    assert sel.selection_status == SelectionStatus.AUTHORITATIVE


def test_unsupported_when_no_candidates():
    sel = select_authoritative(AnchorId.FTP, [], AS_OF)
    assert sel.selection_status == SelectionStatus.UNSUPPORTED


def test_only_outlier_returns_withheld():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=400,
            source_type=CandidateSourceType.WORKOUT_DERIVED,
            source_date=date(2026, 4, 1),
            outlier_status=OutlierStatus.SENSOR_ARTIFACT_SUSPECTED,
        )
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.selection_status == SelectionStatus.WITHHELD


def test_workout_observation_does_not_displace_protocol_test():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=255,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2025, 11, 1),
            recency_days=156,
            staleness_band=StalenessBand.VERY_STALE,
        ),
        _c(
            anchor_id=AnchorId.FTP,
            value=270,
            source_type=CandidateSourceType.WORKOUT_DERIVED,
            source_date=date(2026, 3, 30),
            recency_days=7,
            protocol_quality=ProtocolQuality.ACCEPTABLE,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.value == 255


def test_workout_observation_alone_is_low_confidence_and_not_usable():
    candidates = [
        _c(
            anchor_id=AnchorId.FTP,
            value=270,
            source_type=CandidateSourceType.WORKOUT_DERIVED,
            source_date=date(2026, 3, 30),
            protocol_quality=ProtocolQuality.ACCEPTABLE,
        )
    ]
    selected = select_authoritative(AnchorId.FTP, candidates, AS_OF)
    confidence = score_confidence(AnchorId.FTP, selected, candidates, AS_OF)
    assert selected.selection_status == SelectionStatus.PROVISIONAL
    assert confidence.confidence_level == ConfidenceLevel.LOW
    assert confidence.usable_for_zone_setting is False
    assert confidence.usable_for_session_targeting is False


def test_confidence_high_requires_corroboration():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 4, 1),
            recency_days=5,
        ),
        _c(
            anchor_id=AnchorId.FTP,
            value=270,
            source_type=CandidateSourceType.LAB_TEST,
            source_date=date(2026, 3, 28),
            recency_days=9,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.HIGH


def test_unknown_quality_caps_at_moderate():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 4, 1),
            recency_days=5,
            protocol_quality=ProtocolQuality.UNKNOWN,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.MODERATE
    assert "evidence quality unknown" in conf.limiting_factors


def test_acceptable_quality_still_high():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 4, 1),
            recency_days=5,
            protocol_quality=ProtocolQuality.ACCEPTABLE,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.HIGH


def test_poor_quality_caps_at_moderate_with_poor_factor():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 4, 1),
            recency_days=5,
            protocol_quality=ProtocolQuality.POOR,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.MODERATE
    assert "evidence quality is poor" in conf.limiting_factors


def test_vendor_disagreement_does_not_drop_to_low():
    cands = [
        _c(
            anchor_id=AnchorId.FTP,
            value=268,
            source_type=CandidateSourceType.PROTOCOL_TEST,
            source_date=date(2026, 2, 23),
            recency_days=42,
            staleness_band=StalenessBand.AGING,
        ),
        _c(
            anchor_id=AnchorId.FTP,
            value=289,
            source_type=CandidateSourceType.VENDOR_ESTIMATE,
            source_date=date(2026, 3, 29),
            recency_days=8,
            protocol_quality=ProtocolQuality.UNKNOWN,
            outlier_status=OutlierStatus.POSSIBLE_HIGH_OUTLIER,
        ),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.MODERATE
    assert "recent vendor disagreement" in conf.limiting_factors


def test_low_confidence_manual_anchor_is_not_usable_for_prescription():
    candidates = [
        _c(
            anchor_id=AnchorId.FTP,
            value=250,
            source_type=CandidateSourceType.MANUAL_ENTRY,
            source_date=date(2026, 4, 1),
            protocol_quality=ProtocolQuality.UNKNOWN,
        )
    ]
    selected = select_authoritative(AnchorId.FTP, candidates, AS_OF)

    confidence = score_confidence(AnchorId.FTP, selected, candidates, AS_OF)

    assert confidence.confidence_level == ConfidenceLevel.LOW
    assert confidence.usable_for_zone_setting is False
    assert confidence.usable_for_session_targeting is False


def test_confidence_is_scored_on_the_candidate_selection_chose():
    """Two rows of one day, type and value (a recorded test and its declaration): selection ranks
    the one with a supporting effort first, and the confidence is that row's (survey C-8). It used
    to re-find the selected candidate by type, day and value, take the first such row, the
    poor-quality one, and score the anchor moderate on a quality the selection never chose."""
    poor = _c(
        anchor_id=AnchorId.FTP, value=280, source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 4, 4), recency_days=2, protocol_quality=ProtocolQuality.POOR,
    )
    chosen = _c(
        anchor_id=AnchorId.FTP, value=280, source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 4, 4), recency_days=2, protocol_quality=ProtocolQuality.HIGH,
        supporting_efforts_count=1,
    )
    cands = [poor, chosen]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.candidate is chosen
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level == ConfidenceLevel.HIGH
    assert "evidence quality is poor" not in conf.limiting_factors


# ── The science review of 2026-11-28 (round 2, item 16) ─────────────────────────────────────────


def _test(value, days_ago, protocol="ftp_20min", **k):
    """One FTP result, ``days_ago`` before AS_OF, shown as its watts."""
    day = AS_OF.date() - timedelta(days=days_ago)
    fields = dict(
        anchor_id=AnchorId.FTP, value=value, display_value=f"{value:g}", source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=day, recency_days=days_ago, evidence_ref={"test_protocol_id": protocol} if protocol else None,
        staleness_band=StalenessBand.FRESH if days_ago <= 42 else StalenessBand.AGING,
    )
    return _c(**(fields | k))


def _confidence(cands):
    return score_confidence(AnchorId.FTP, select_authoritative(AnchorId.FTP, cands, AS_OF), cands, AS_OF)


def test_an_earlier_result_is_a_change_with_or_without_a_repeat_since():
    """WORKLOG D251 (reversing D174's "stays major without a repeat"): an earlier result beyond
    the band beside a selected protocol test is a change, moderate, named in a note; a repeat at
    the new level since (D174's confirmation) no longer decides anything."""
    for between in (247, 267, 277):
        conf = _confidence([_test(280, 2), _test(250, 60, "ftp_ramp"), _test(between, 30)])
        assert conf.confidence_level is ConfidenceLevel.MODERATE, between
        assert conf.usable_for_zone_setting is True
        assert conf.disagreeing_results is None
        assert "protocol_test 250 W (2026-02-05) to protocol_test 280 W (2026-04-04) is a change of +12.0%" in (
            conf.measurement_notes
        )
        assert not any("confirms the change" in n for n in conf.measurement_notes)


def test_a_placeholder_pair_claims_no_measurement_and_one_claim_with_the_promotion_s1():
    """C-3: the note said the two agree within the protocol's measurement error while the promotion
    beside it said the error is not measured. Both now say it is not measured, and both give the
    pair one percentage, of the earlier result (the note said 10.7 % beside the promotion's +12.0 %)."""
    from traen.analytics.threshold_state.actions import build_action_flags

    cands = [_test(280, 2), _test(250, 40)]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert conf.confidence_level is ConfidenceLevel.HIGH
    assert conf.measurement_notes == [
        "a second ftp_20min differs by 12.0%, within the 13.9% a change from the earlier 250 W must exceed to "
        "be real, at the typical error assumed for ftp_20min (not measured); whether that is test error or a "
        "change is not known"
    ]
    (promote,) = [f for f in build_action_flags([sel], [conf]) if f.action_type.value == "promote_candidate"]
    assert "ftp_20min's repeat error is not measured" in promote.rationale
    assert "a change of +12.0%" in promote.rationale


def test_a_measured_error_says_the_pair_agrees_and_decides_confirmation(monkeypatch):
    """With a decision-grade error the note may claim agreement, and its bar decides confirmation."""
    from traen.analytics.threshold_state import measurement

    monkeypatch.setitem(measurement.PROTOCOL_TYPICAL_ERROR, ("ftp_20min", AnchorId.FTP), measurement.ProtocolError(
        typical_error_pct=0.05, basis="literature_test_retest", citation="fixture", what_it_is_about="fixture",
    ))
    assert _confidence([_test(280, 2), _test(265, 30)]).measurement_notes == [
        "a second ftp_20min agrees to within the protocol's measurement error"
    ]
    # Beyond it, a later result's yardstick names the band that decided and the published bar, never
    # "measured" (an earlier one is a change, D251).
    assert _confidence([_test(280, 30, supporting_efforts_count=1), _test(230, 2)]).disagreeing_results == (
        "protocol_test 280 W (2026-03-07) to protocol_test 230 W (2026-04-04) is a change of -17.9%, beyond the "
        "5% disagreement band (and the 13.9% a change from the earlier 280 W would need at ftp_20min's published "
        "typical error)"
    )


def test_the_worst_disagreement_counts_in_every_order_s2():
    """S2: a mild result listed first masked a moderate one (HIGH where it is MODERATE), and the
    result named beside a major disagreement was the first major one, not the furthest."""
    from itertools import permutations

    selected, mild, moderate = _test(250, 2), _test(252, 20, "ftp_ramp"), _test(260, 30, "ftp_ramp")
    assert {_confidence(list(order)).confidence_level for order in permutations([selected, mild, moderate])} == {
        ConfidenceLevel.MODERATE
    }
    # Two later results, both major (an earlier one is a change, D251): the furthest is named.
    selected = _test(250, 30, supporting_efforts_count=1)
    near, far = _test(270, 20, "ftp_ramp"), _test(290, 2, "ftp_ramp")
    named = {_confidence(list(order)).disagreeing_results for order in permutations([selected, near, far])}
    assert named == {
        "protocol_test 250 W (2026-03-07) to protocol_test 290 W (2026-04-04) is a change of +16.0%, "
        "beyond the 5% disagreement band"
    }


def test_what_selection_excludes_moves_no_confidence_s3():
    """S3: another sport's result, a suspected sensor artifact and a possible high outlier the
    selector did not choose leave the confidence exactly as it is without them."""
    lab = _test(250, 2, None, source_type=CandidateSourceType.LAB_TEST)
    alone = _confidence([lab])
    for excluded in (
        _test(300, 10, outlier_status=OutlierStatus.SENSOR_ARTIFACT_SUSPECTED),
        _test(300, 10, sport_specificity_ok=False),
        _test(300, 10, outlier_status=OutlierStatus.POSSIBLE_HIGH_OUTLIER),
    ):
        assert _confidence([lab, excluded]) == alone, excluded
    # And where the single-source and vendor checks run (an aging lab test, MODERATE): an
    # unchosen possible high outlier counted as a second source (review of item 16).
    aging = _test(270, 60, None, source_type=CandidateSourceType.LAB_TEST)
    alone = _confidence([aging])
    assert alone.limiting_factors == ["evidence is aging", "single-source evidence"]
    vendor = dict(source_type=CandidateSourceType.VENDOR_ESTIMATE, protocol_quality=ProtocolQuality.UNKNOWN)
    for excluded in (
        _test(320, 10, outlier_status=OutlierStatus.SENSOR_ARTIFACT_SUSPECTED),
        _test(320, 10, sport_specificity_ok=False),
        _test(320, 10, outlier_status=OutlierStatus.POSSIBLE_HIGH_OUTLIER),
        _test(320, 10, None, outlier_status=OutlierStatus.SENSOR_ARTIFACT_SUSPECTED, **vendor),
        _test(320, 10, None, sport_specificity_ok=False, **vendor),
    ):
        assert _confidence([aging, excluded]) == alone, excluded


def test_a_test_and_its_declaration_are_one_administration_s4():
    """S4 (C-2): the recorded test was what its own declaration superseded, so the promotion
    compared the test with itself (+0.1 %) and held. The earlier test is what it supersedes."""
    from traen.analytics.threshold_state.actions import build_action_flags

    cands = [
        _test(280, 2, supporting_efforts_count=1),
        _test(279.75, 2, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1),
        _test(250, 40),
    ]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert (sel.value, sel.superseded_value) == (280, 250)
    (promote,) = [f for f in build_action_flags([sel], [conf]) if f.action_type.value == "promote_candidate"]
    assert "the earlier ftp_20min gave 250 W, a change of +12.0%" in promote.rationale
    assert not any("0.1%" in n for n in conf.measurement_notes)


def test_two_protocols_a_day_apart_are_two_results_s4():
    """A Saturday ramp and a Sunday 20-minute test are two administrations: still a major spread."""
    conf = _confidence([_test(260, 2), _test(300, 3, "ftp_ramp")])
    assert conf.confidence_level is ConfidenceLevel.LOW


def test_a_test_and_its_declaration_are_a_single_source_s4():
    conf = _confidence([
        _test(280, 60, supporting_efforts_count=1),
        _test(279.75, 60, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1),
    ])
    assert conf.confidence_level is ConfidenceLevel.MODERATE
    assert "single-source evidence" in conf.limiting_factors


# ── The reviews of the item 16 diff (2026-11-28) ────────────────────────────────────────────────


def _flags(cands):
    from traen.analytics.threshold_state.actions import build_action_flags

    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    flags = build_action_flags([sel], [score_confidence(AnchorId.FTP, sel, cands, AS_OF)])
    return [f.action_type.value for f in flags]


def test_a_first_test_recorded_and_declared_replaces_nothing():
    """The promotion counted rows: an athlete's first test, recorded at 280 W and declared at
    279.75 W, read "ftp is now 280 W ... zones and targets already use it", and so did a test
    beside only a suspected sensor artifact. It counts the other administrations selection
    chose among."""
    recorded = _test(280, 2, supporting_efforts_count=1)
    declared = _test(279.75, 2, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1)
    assert "promote_candidate" not in _flags([recorded, declared])
    artifact = _test(250, 40, outlier_status=OutlierStatus.SENSOR_ARTIFACT_SUSPECTED)
    assert "promote_candidate" not in _flags([recorded, artifact])
    # A result it does replace still raises it: an earlier test, or a vendor estimate.
    assert "promote_candidate" in _flags([recorded, declared, _test(250, 40)])
    vendor = _test(
        289, 9, None, source_type=CandidateSourceType.VENDOR_ESTIMATE, protocol_quality=ProtocolQuality.UNKNOWN
    )
    assert "promote_candidate" in _flags([recorded, vendor])
    sel = select_authoritative(AnchorId.FTP, [recorded, declared, artifact], AS_OF)
    assert (sel.selected_from_n_candidates, sel.other_administrations) == (3, 0)


def test_an_earlier_administration_held_twice_is_one_result():
    """An earlier ftp_20min recorded at 270 W and declared at 269.75 W made two notes beside a
    300 W test: one administration is one result."""
    conf = _confidence([
        _test(300, 2, supporting_efforts_count=1),
        _test(270, 30, supporting_efforts_count=1),
        _test(269.75, 30, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1),
    ])
    assert conf.confidence_level is ConfidenceLevel.HIGH
    assert len(conf.measurement_notes) == 1, conf.measurement_notes


def test_a_pair_is_banded_on_the_earlier_result():
    """The bands read a change from the earlier result (E-S152): 250 then 262.6 W is +5.04 %,
    major; 262.6 then 250 W is -4.80 %, moderate. Two methods, so the bands alone decide. The
    selected result is the earlier one here (ranked first on its effort count): a later result
    is the one that can be major (WORKLOG D251)."""
    rise = _confidence([_test(250, 30, supporting_efforts_count=1), _test(262.6, 2, "ftp_ramp")])
    assert rise.confidence_level is ConfidenceLevel.LOW
    assert "the selected 250 W (2026-03-07) to protocol_test 262.6 W (2026-04-04) is a change of +5.0%" in (
        rise.limiting_factors
    )
    fall = _confidence([_test(262.6, 30, supporting_efforts_count=1), _test(250, 2, "ftp_ramp")])
    assert fall.confidence_level is ConfidenceLevel.MODERATE
    assert "major disagreement between trustworthy sources" not in fall.limiting_factors


# ── One administration held twice: its rows ranked by protocol quality (E-S173) ──────────────────


def _recorded(value, **k):
    """The automatic extraction of a test two days before AS_OF: it names its recording."""
    ref = {"test_protocol_id": "ftp_20min", "activity_id": "a-fixture"}
    return _test(value, 2, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1, evidence_ref=ref, **k)


def _self_report(value):
    """The athlete's declaration of that test, its protocol named, no recording (count None)."""
    ref = {"test_protocol_id": "ftp_20min", "self_reported": True}
    return _test(value, 2, protocol_quality=ProtocolQuality.ACCEPTABLE, evidence_ref=ref)


def _reviewed(value):
    """A reviewed declaration: recomputed from the recording, quality high."""
    ref = {"test_protocol_id": "ftp_20min", "activity_id": "a-fixture", "self_reported": False}
    return _test(value, 2, protocol_quality=ProtocolQuality.HIGH, supporting_efforts_count=1, evidence_ref=ref)


def test_a_declaration_within_one_percent_of_its_recording_is_ranked_by_quality():
    """The extraction outranked the athlete's declaration of the same ride on its effort count,
    so the anchor read moderate, "evidence quality unknown", on a result declared acceptable."""
    cands = [_recorded(251.2), _self_report(251.9)]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert sel.value == 251.9
    assert conf.confidence_level is ConfidenceLevel.HIGH
    assert "evidence quality unknown" not in conf.limiting_factors


def test_a_declaration_further_off_lifts_nothing_and_is_named():
    cands = [_recorded(251.2), _self_report(262.0)]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert sel.value == 251.2
    assert conf.confidence_level is ConfidenceLevel.MODERATE
    assert any("251.2 W" in n and "262 W" in n and "1%" in n for n in conf.measurement_notes), conf.measurement_notes


def test_a_reviewed_declaration_and_its_recording_select_the_reviewed_row_in_any_order():
    for cands in ([_reviewed(251.2), _recorded(251.2)], [_recorded(251.2), _reviewed(251.2)]):
        sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
        assert sel.candidate.protocol_quality is ProtocolQuality.HIGH
        assert score_confidence(AnchorId.FTP, sel, cands, AS_OF).confidence_level is ConfidenceLevel.HIGH


def test_an_earlier_administration_is_represented_by_the_row_its_ranking_takes():
    """What a fresh test supersedes, and the pair a note names, is the earlier administration's
    row by quality when its rows agree: its declaration, not its extraction."""
    earlier_recorded = _test(240.0, 40, protocol_quality=ProtocolQuality.UNKNOWN, supporting_efforts_count=1,
                             evidence_ref={"test_protocol_id": "ftp_20min", "activity_id": "a-earlier"})
    earlier_declared = _test(240.5, 40, protocol_quality=ProtocolQuality.ACCEPTABLE,
                             evidence_ref={"test_protocol_id": "ftp_20min", "self_reported": True})
    cands = [_reviewed(247.0), _recorded(247.0), earlier_recorded, earlier_declared]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.superseded_value == 240.5
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    assert any("from the earlier 240.5 W" in n for n in conf.measurement_notes), conf.measurement_notes


def test_a_declaration_does_not_lift_past_a_possible_high_outlier():
    """A declaration stores no outlier status, so lifting one that agrees with an extraction held as
    a possible high outlier would undo that hold (E-S141): nothing is lifted, the hold stands."""
    cands = [_recorded(280.0, outlier_status=OutlierStatus.POSSIBLE_HIGH_OUTLIER), _self_report(281.0)]
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    assert sel.value == 280.0
    assert sel.selection_status is SelectionStatus.PROVISIONAL
    assert "possible high outlier" in sel.selection_reason


# ── WORKLOG D251: an earlier result is a change, not a disagreement (E-S246) ─────────────────────


def _lthr(value, day, protocol="ftp_20min", *, reviewed=True, **k):
    """An lthr_bike result on ``day``: reviewed (recomputed from its recording, high quality, one
    verified window) by default; ``protocol=None`` is a carried-over row naming no protocol."""
    ref = {"test_protocol_id": protocol, "activity_id": f"a-{day.isoformat()}", "self_reported": False} if (
        protocol and reviewed
    ) else ({"test_protocol_id": protocol} if protocol else None)
    fields = dict(
        anchor_id=AnchorId.LTHR_CYCLING, value=value, unit="bpm", display_value=f"{value:g}", display_unit="bpm",
        source_type=CandidateSourceType.PROTOCOL_TEST, source_date=day, recency_days=(AS_OF.date() - day).days,
        evidence_ref=ref, supporting_efforts_count=1 if (protocol and reviewed) else None,
        protocol_quality=ProtocolQuality.HIGH if (protocol and reviewed) else ProtocolQuality.UNKNOWN,
    )
    return _c(**(fields | k))


def _lthr_confidence(cands, as_of):
    sel = select_authoritative(AnchorId.LTHR_CYCLING, cands, as_of)
    return sel, score_confidence(AnchorId.LTHR_CYCLING, sel, cands, as_of)


def test_a_reviewed_lthr_beside_an_older_row_with_no_protocol_is_usable():
    """D251's production case, values invented: a reviewed ftp_20min's LTHR met an older carried-over
    row (no protocol, so the 5 bpm band judged it), read major, and every ride lost its HR zones for
    weeks. The older row is a change."""
    as_of = datetime(2026, 8, 18)
    test, carried = _lthr(178, date(2026, 7, 22)), _lthr(168, date(2026, 3, 18), protocol=None)
    sel, conf = _lthr_confidence([carried, test], as_of)
    assert sel.value == 178
    assert conf.confidence_level is ConfidenceLevel.MODERATE
    assert conf.usable_for_zone_setting is True and conf.usable_for_session_targeting is True
    assert conf.measurement_notes == [
        "protocol_test 168 bpm (2026-03-18) to protocol_test 178 bpm (2026-07-22) is a change of +10 bpm"
    ]
    assert conf.disagreeing_results is None
    assert "major disagreement between trustworthy sources" not in conf.limiting_factors


def test_two_reviewed_lthr_tests_beyond_the_detectable_change_are_a_change():
    """164 bpm, then 178 four months later, both reviewed ftp_20min: 14 bpm clears the protocol's
    detectable change, so it is a real change, not a conflict: moderate and usable."""
    as_of = datetime(2026, 8, 18)
    sel, conf = _lthr_confidence([_lthr(164, date(2026, 3, 18)), _lthr(178, date(2026, 7, 22))], as_of)
    assert sel.value == 178
    assert conf.confidence_level is ConfidenceLevel.MODERATE and conf.usable_for_zone_setting is True
    assert conf.measurement_notes == [
        "protocol_test 164 bpm (2026-03-18) to protocol_test 178 bpm (2026-07-22) is a change of +14 bpm"
    ]


def test_a_later_race_six_percent_from_a_protocol_test_is_still_major():
    """Major stays for a result dated on or after the selected one: a race (ranked below the test)
    three weeks after a 280 W ftp_20min and 6 % away holds the test LOW, names the race, and asks
    for a repeat."""
    from traen.analytics.threshold_state.actions import build_action_flags

    test = _test(280, 30, supporting_efforts_count=1)
    race = _test(296.8, 9, None, source_type=CandidateSourceType.RACE_DERIVED)
    sel = select_authoritative(AnchorId.FTP, [race, test], AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, [race, test], AS_OF)
    assert sel.value == 280
    assert conf.confidence_level is ConfidenceLevel.LOW and conf.usable_for_zone_setting is False
    assert conf.disagreeing_results.startswith(
        "protocol_test 280 W (2026-03-07) to race_derived 296.8 W (2026-03-28) is a change of +6.0%"
    )
    flags = build_action_flags([sel], [conf])
    assert any(f.action_type.value == "retest_recommended" and "a repeat settles which holds" in f.rationale
               for f in flags)


def test_an_earlier_result_under_two_days_before_is_still_a_disagreement():
    """Two results under ``MIN_SEPARATION_DAYS`` apart are one fitness measured twice (a ramp the
    day before a 20-minute test): their gap is a disagreement, as before D251."""
    conf = _confidence([_test(260, 2), _test(300, 3, "ftp_ramp")])
    assert conf.confidence_level is ConfidenceLevel.LOW
    assert conf.disagreeing_results is not None


def test_a_selected_row_naming_no_protocol_keeps_the_bands():
    """The change reading needs the selected result's provenance (a lab or protocol test naming its
    protocol): a carried-over row naming none, selected over an earlier test, stays major."""
    as_of = datetime(2026, 4, 3)
    carried = _lthr(168, date(2026, 3, 18), protocol=None, supporting_efforts_count=1)
    earlier = _lthr(178, date(2026, 1, 4), protocol=None)
    sel, conf = _lthr_confidence([carried, earlier], as_of)
    assert sel.value == 168
    assert conf.confidence_level is ConfidenceLevel.LOW
