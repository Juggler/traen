"""Gap 6: the pipeline stops calling test error a disagreement.

Before this, one flat pair of bands (2 % / 5 %) judged both "two runs of the same
protocol" and "two different methods for one anchor". A pair of `ftp_20min`
results 6 % apart — comfortably inside what a 20-minute test can resolve — scored
`major`, dropped confidence to LOW, and LOW propagates to
`usable_for_zone_setting`. So the pipeline could strip an athlete's zones because
a retest landed where a retest lands.
"""

from __future__ import annotations

from datetime import date, datetime

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.consistency import cp_vs_ftp_gap
from traen.analytics.threshold_state.measurement import minimum_detectable_change
from traen.analytics.threshold_state.models import (
    ActionType,
    AnchorCandidate,
    AnchorId,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.db.models import OutlierStatus, ProtocolQuality

AS_OF = datetime(2026, 4, 6)


def _c(**k):
    base = dict(
        unit="W",
        display_value=f"{k['value']:g}" if "value" in k else "x",
        display_unit="W",
        protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True,
        recency_days=10,
        staleness_band=StalenessBand.FRESH,
        source_type=CandidateSourceType.PROTOCOL_TEST,
        anchor_id=AnchorId.FTP,
    )
    base.update(k)
    return AnchorCandidate(**base)


def _ftp(value: float, protocol: str | None, day: int, **k):
    return _c(
        value=value,
        source_date=date(2026, 3, day),
        evidence_ref={"test_protocol_id": protocol} if protocol else None,
        **k,
    )


def _score(cands):
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    return sel, score_confidence(AnchorId.FTP, sel, cands, AS_OF)


class TestSameProtocolIsReliabilityNotDisagreement:
    def test_a_repeat_inside_measurement_error_no_longer_drops_confidence(self):
        """The headline behaviour change.

        250 W after 265 W is 5.7 % of the earlier result — 'major' under the old flat bands.
        The 20-minute protocol's minimum detectable change is far wider than that, so the two
        results agree as well as the protocol permits.
        """
        assert minimum_detectable_change(250.0, "ftp_20min", AnchorId.FTP) > 15.0
        _sel, conf = _score([_ftp(250, "ftp_20min", 30), _ftp(265, "ftp_20min", 10)])

        assert conf.confidence_level is ConfidenceLevel.HIGH
        assert conf.usable_for_zone_setting is True
        assert "major disagreement between trustworthy sources" not in conf.limiting_factors
        # Its own field: a confirmation is not a limitation. And ftp_20min's error is a
        # placeholder, so the note claims no measurement (the science review of 2026-11-28).
        assert conf.measurement_notes == [
            "a second ftp_20min differs by 5.7%, within the 13.9% a change from the earlier 265 W must "
            "exceed to be real, at the typical error assumed for ftp_20min (not measured); whether that is "
            "test error or a change is not known"
        ]
        assert not any("measurement error" in f for f in conf.limiting_factors)

    def test_a_repeat_outside_measurement_error_still_drops_confidence(self):
        """The gate must not swallow a real disagreement.

        250 W vs 340 W is 36 %, far outside anything the protocol can excuse.
        """
        assert abs(340 - 250) > minimum_detectable_change(250.0, "ftp_20min", AnchorId.FTP)
        _sel, conf = _score([_ftp(250, "ftp_20min", 30), _ftp(340, "ftp_20min", 10)])

        assert conf.confidence_level is ConfidenceLevel.LOW
        assert "major disagreement between trustworthy sources" in conf.limiting_factors

    def test_two_different_methods_are_named_as_a_method_difference(self):
        """An ftp_20min against an ftp_ramp is not a repeat of one protocol."""
        _sel, conf = _score([_ftp(250, "ftp_20min", 30), _ftp(340, "ftp_ramp", 10)])

        assert any("method difference rather than test error" in n for n in conf.measurement_notes)
        assert any("ftp_20min vs ftp_ramp" in n for n in conf.measurement_notes)

    def test_a_candidate_with_no_protocol_is_unaffected(self):
        """No protocol means no yardstick — the old bands still apply, unchanged. Two lab tests: a
        protocol_test naming no protocol is a manual entry and disagrees with nothing (E-S170)."""
        _sel, conf = _score(
            [
                _ftp(250, None, 30, source_type=CandidateSourceType.LAB_TEST),
                _ftp(340, None, 10, source_type=CandidateSourceType.LAB_TEST),
            ]
        )
        assert conf.confidence_level is ConfidenceLevel.LOW
        assert "major disagreement between trustworthy sources" in conf.limiting_factors
        assert conf.measurement_notes == []

    def test_a_same_protocol_lthr_pair_just_beyond_its_measurement_error_is_major(self):
        """A same-protocol LTHR pair is judged by the protocol's error (WORKLOG D174), its bar
        taken on the earlier result, as a promotion's is (review of item 16): 170 after 183 bpm
        is 13 bpm, just beyond the ~12.7 bpm MDC at 2.5 % on 183, so it falls back to the bpm
        bands and is a major disagreement. 170 after 182 bpm (12 bpm) is inside 182's ~12.6."""
        cands = [
            _c(
                anchor_id=AnchorId.LTHR_RUNNING,
                value=170,
                unit="bpm",
                source_date=date(2026, 3, 30),
                evidence_ref={"test_protocol_id": "threshold_pace_30min"},
            ),
            _c(
                anchor_id=AnchorId.LTHR_RUNNING,
                value=183,
                unit="bpm",
                source_date=date(2026, 3, 10),
                evidence_ref={"test_protocol_id": "threshold_pace_30min"},
            ),
        ]
        sel = select_authoritative(AnchorId.LTHR_RUNNING, cands, AS_OF)
        conf = score_confidence(AnchorId.LTHR_RUNNING, sel, cands, AS_OF)
        assert conf.confidence_level is ConfidenceLevel.LOW
        assert "major disagreement between trustworthy sources" in conf.limiting_factors
        inside = [cands[0], cands[1].model_copy(update={"value": 182})]
        sel = select_authoritative(AnchorId.LTHR_RUNNING, inside, AS_OF)
        assert score_confidence(AnchorId.LTHR_RUNNING, sel, inside, AS_OF).confidence_level is ConfidenceLevel.HIGH


class TestConstructNotesOnCrossAnchorGaps:
    """CP vs FTP is a construct question, and it lives in the cross-anchor flags."""

    def _anchors(self, cp: float, ftp: float):
        return [
            AuthoritativeAnchor(
                anchor_id=AnchorId.CRITICAL_POWER,
                selection_status=SelectionStatus.AUTHORITATIVE,
                value=cp,
                selection_reason="x",
            ),
            AuthoritativeAnchor(
                anchor_id=AnchorId.FTP,
                selection_status=SelectionStatus.AUTHORITATIVE,
                value=ftp,
                selection_reason="x",
            ),
        ]

    def test_the_gap_flag_carries_the_published_relationship(self):
        flag = cp_vs_ftp_gap(self._anchors(cp=280.0, ftp=250.0))
        assert flag is not None
        assert "CP and FTP differ by 12.0%" in flag.description
        assert "not interchangeable" in flag.description
        assert "Karsten" in flag.description
        assert "-19 to +33 W" in flag.description

    def test_a_small_gap_still_emits_nothing(self):
        """Gap 6 annotates an existing flag; it does not make the flag fire more."""
        assert cp_vs_ftp_gap(self._anchors(cp=252.0, ftp=250.0)) is None

    def test_description_is_cp1252_safe(self):
        flag = cp_vs_ftp_gap(self._anchors(cp=280.0, ftp=250.0))
        flag.description.encode("cp1252")


class TestPromotionGate:
    """The safety-critical half: promotion must not fire on an unresolvable move.

    Every zone boundary and every percent-mode session target is anchored to the
    selected value, so `promote_candidate` is the one flag through which noise
    reaches the plan. It used to say "supersedes prior data" without ever looking
    at the data it superseded.
    """

    def _flags(self, cands):
        sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
        conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
        return sel, build_action_flags([sel], [conf], [])

    def _types(self, flags):
        return {f.action_type for f in flags}

    def test_a_repeat_inside_measurement_error_holds_instead_of_promoting(self):
        sel, flags = self._flags([_ftp(252, "ftp_20min", 30), _ftp(250, "ftp_20min", 2)])

        assert sel.superseded_value == 250
        assert sel.protocol_id == "ftp_20min"
        assert ActionType.PROMOTE_CANDIDATE not in self._types(flags)

        holds = [f for f in flags if f.action_type is ActionType.HOLD_ANCHOR]
        confirming = [f for f in holds if "does not call for adopting the new number" in f.rationale]
        assert confirming, [f.rationale for f in holds]
        assert "+0.8%" in confirming[0].rationale
        # The LIVE gate is the smallest worthwhile change, not the measurement
        # error: a guessed repeat error must not veto a real move, so it is the
        # sourced 1 % worthwhile change that holds the anchor here.
        assert "below the" in confirming[0].rationale
        assert "worth acting on" in confirming[0].rationale
        confirming[0].rationale.encode("cp1252")

    def test_a_real_move_still_promotes_and_now_says_how_big(self):
        sel, flags = self._flags([_ftp(280, "ftp_20min", 30), _ftp(250, "ftp_20min", 2)])

        promotes = [f for f in flags if f.action_type is ActionType.PROMOTE_CANDIDATE]
        assert promotes, "a 12% move must still be promoted"
        assert "the earlier ftp_20min gave 250 W, a change of +12.0%" in promotes[0].rationale
        # The bar is not claimed as a measured error: every table entry is an
        # engineering placeholder today (2026-08-02 review).
        assert "repeat error is not measured" in promotes[0].rationale
        promotes[0].rationale.encode("cp1252")

    def test_a_move_beyond_the_disagreement_band_promotes_nothing(self):
        """A 28 % jump is a major disagreement, so the anchor reads provisional and sets no
        zones; a promotion beside it would urge adopting a value the same read says sets
        nothing (M1, 2026-11-23). The limiting factor names the result it disagrees with."""
        cands = [_ftp(320, "ftp_20min", 30), _ftp(250, "ftp_20min", 2)]
        sel, flags = self._flags(cands)
        conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
        assert conf.usable_for_zone_setting is False
        assert "protocol_test 250 W (2026-03-02) to the selected 320 W (2026-03-30) is a change of +28.0%" in (
            conf.limiting_factors
        )
        assert ActionType.PROMOTE_CANDIDATE not in self._types(flags)

    def test_a_different_method_is_never_treated_as_a_repeat(self):
        """A method change is not the same measurement again (gap 6's construct answer)."""
        _sel, flags = self._flags([_ftp(252, "ftp_ramp", 30), _ftp(250, "ftp_20min", 2)])
        assert ActionType.PROMOTE_CANDIDATE in self._types(flags)

    def test_first_trustworthy_evidence_promotes_with_nothing_to_compare(self):
        """No prior trustworthy candidate means nothing is being superseded."""
        cands = [
            _ftp(250, "ftp_20min", 30),
            _ftp(
                240,
                None,
                2,
                source_type=CandidateSourceType.VENDOR_ESTIMATE,
                protocol_quality=ProtocolQuality.UNKNOWN,
            ),
        ]
        sel, flags = self._flags(cands)
        assert sel.superseded_value is None
        assert ActionType.PROMOTE_CANDIDATE in self._types(flags)

    def test_the_gate_does_not_touch_usability(self):
        """A confirmed anchor must keep its zones — that is the whole argument."""
        sel = select_authoritative(
            AnchorId.FTP, [_ftp(252, "ftp_20min", 30), _ftp(250, "ftp_20min", 2)], AS_OF
        )
        conf = score_confidence(
            AnchorId.FTP, sel, [_ftp(252, "ftp_20min", 30), _ftp(250, "ftp_20min", 2)], AS_OF
        )
        assert conf.usable_for_zone_setting is True
        assert conf.usable_for_session_targeting is True
