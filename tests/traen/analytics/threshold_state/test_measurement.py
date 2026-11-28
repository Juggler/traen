"""Gap 6: the measurement-error tables and the arithmetic over them."""

from __future__ import annotations

import math

import pytest

from traen.analytics.threshold_state.measurement import (
    CONSTRUCT_PAIRS,
    MDC_DIFFERENCE_FACTOR,
    PROTOCOL_TYPICAL_ERROR,
    SMALLEST_WORTHWHILE_CHANGE,
    Detectability,
    Worthwhileness,
    construct_relation,
    interpret_change,
    minimum_detectable_change,
    smallest_worthwhile_change,
    typical_error_for,
)
from traen.db.models import AnchorId


class TestTypicalError:
    def test_known_protocol_resolves(self):
        err = typical_error_for("ftp_20min", AnchorId.FTP)
        assert err is not None
        assert 0.0 < err.typical_error_pct < 0.20

    @pytest.mark.parametrize("missing", [None, "", "not_a_protocol", "ftp_20min_v2"])
    def test_absent_protocol_is_none_not_a_default(self, missing):
        """An absent yardstick is reported, never guessed."""
        assert typical_error_for(missing, AnchorId.FTP) is None


class TestMinimumDetectableChange:
    def test_carries_the_sqrt_two_for_a_difference(self):
        """A change is a difference of two measurements, so both errors enter it.

        Dropping the sqrt(2) understates the bar by ~41 %, in exactly the
        direction that lets zone churn through.
        """
        assert MDC_DIFFERENCE_FACTOR == pytest.approx(1.96 * math.sqrt(2.0))
        err = PROTOCOL_TYPICAL_ERROR[("ftp_20min", AnchorId.FTP)].typical_error_pct
        mdc = minimum_detectable_change(250.0, "ftp_20min", AnchorId.FTP)
        assert mdc == pytest.approx(250.0 * err * 1.96 * math.sqrt(2.0))
        # and it is strictly larger than the single-measurement error
        assert mdc > 250.0 * err

    def test_scales_with_the_value(self):
        assert minimum_detectable_change(500.0, "ftp_20min", AnchorId.FTP) == pytest.approx(
            2 * minimum_detectable_change(250.0, "ftp_20min", AnchorId.FTP)
        )

    def test_unknown_protocol_gives_none(self):
        assert minimum_detectable_change(250.0, None, AnchorId.FTP) is None
        assert minimum_detectable_change(250.0, "vendor_guess", AnchorId.FTP) is None

    def test_negative_or_zero_value_is_handled(self):
        assert minimum_detectable_change(0.0, "ftp_20min", AnchorId.FTP) == 0.0
        assert minimum_detectable_change(-250.0, "ftp_20min", AnchorId.FTP) > 0.0


class TestSmallestWorthwhileChange:
    def test_one_percent_for_the_upper_anchors(self):
        assert smallest_worthwhile_change(250.0, AnchorId.FTP) == pytest.approx(2.5)
        assert smallest_worthwhile_change(4.0, AnchorId.THRESHOLD_PACE) == pytest.approx(0.04)

    @pytest.mark.parametrize(
        "anchor",
        [
            AnchorId.W_PRIME,
            AnchorId.D_PRIME,
            AnchorId.LTHR_CYCLING,
            AnchorId.LTHR_RUNNING,
            AnchorId.HR_MAX_CYCLING,
            AnchorId.HR_MAX_RUNNING,
        ],
    )
    def test_deliberately_absent_anchors_give_none(self, anchor):
        """W'/D' and the HR anchors are excluded on purpose, not overlooked.

        Karsten et al. measured the reserve's own SEE at 13.8 % against CP's
        2.9 %, so a 1 % worthwhile change would sit an order of magnitude inside
        the estimate's own precision.
        """
        assert smallest_worthwhile_change(20.0, anchor) is None


class TestTheAwkwardQuadrant:
    """SWC below MDC is the NORMAL case here, and the tables must show it."""

    @pytest.mark.parametrize(
        ("value", "anchor", "protocol"),
        [
            (250.0, AnchorId.FTP, "ftp_20min"),
            (4.0, AnchorId.THRESHOLD_PACE, "threshold_pace_30min"),
            (1.3, AnchorId.CSS, "css_400_200"),
            (250.0, AnchorId.CRITICAL_POWER, "cp_multi_trial"),
        ],
    )
    def test_worthwhile_is_smaller_than_detectable(self, value, anchor, protocol):
        swc = smallest_worthwhile_change(value, anchor)
        mdc = minimum_detectable_change(value, protocol, anchor)
        assert swc is not None and mdc is not None
        assert swc < mdc, (
            "if this ever inverts, the gap's headline claim — that a worthwhile change is "
            "routinely too small to detect from one pair of tests — needs restating"
        )


class TestConstructRelations:
    def test_cp_and_ftp_are_not_interchangeable(self):
        rel = construct_relation(AnchorId.CRITICAL_POWER, AnchorId.FTP)
        assert rel is not None
        assert "not interchangeable" in rel.summary
        assert "Karsten" in rel.citation

    def test_lookup_is_order_independent(self):
        """'CP vs FTP' and 'FTP vs CP' are one fact."""
        assert construct_relation(AnchorId.FTP, AnchorId.CRITICAL_POWER) is construct_relation(
            AnchorId.CRITICAL_POWER, AnchorId.FTP
        )

    def test_an_anchor_against_itself_is_not_a_pair(self):
        assert construct_relation(AnchorId.FTP, AnchorId.FTP) is None

    def test_unknown_pair_gives_none(self):
        assert construct_relation(AnchorId.FTP, AnchorId.HR_MAX_CYCLING) is None

    def test_every_key_is_a_two_anchor_pair(self):
        for key in CONSTRUCT_PAIRS:
            assert len(key) == 2, f"{key} is not a pair"
            assert all(isinstance(a, AnchorId) for a in key)


class TestProvenanceDiscipline:
    """A rule stated in a docstring can be violated in the lookup table below it.

    Gap 9 did exactly that with its own one-counter-per-construct rule, so the
    rule that every constant is either cited or labelled a placeholder gets the
    test that would catch its violation.
    """

    @pytest.mark.parametrize("key", sorted(PROTOCOL_TYPICAL_ERROR, key=lambda k: (k[0], k[1].value)))
    def test_protocol_error_provenance(self, key):
        protocol_id = key
        err = PROTOCOL_TYPICAL_ERROR[key]
        assert err.basis in ("measured_test_retest", "literature_test_retest", "engineering_placeholder")
        if err.basis != "engineering_placeholder":
            assert err.citation, f"{protocol_id} claims literature basis with no citation"
        else:
            assert err.citation is None, (
                f"{protocol_id} is a placeholder but carries a citation — one or the other is wrong"
            )
        assert err.what_it_is_about.strip(), f"{protocol_id} does not say what its error is ABOUT"

    @pytest.mark.parametrize("anchor", sorted(SMALLEST_WORTHWHILE_CHANGE, key=lambda a: a.value))
    def test_worthwhile_change_provenance(self, anchor):
        swc = SMALLEST_WORTHWHILE_CHANGE[anchor]
        assert swc.basis in ("measured_test_retest", "literature_test_retest", "engineering_placeholder")
        if swc.basis != "engineering_placeholder":
            assert swc.citation
        else:
            assert swc.citation is None
        assert swc.what_it_is_about.strip()

    def test_every_construct_pair_is_cited(self):
        for key, rel in CONSTRUCT_PAIRS.items():
            assert rel.citation.strip(), f"{key} has no citation"
            assert rel.bias_note.strip() and rel.loa_note.strip()

    def test_no_coverage_level_is_asserted(self):
        """The invariant: no '95 %' label without an estimator that earns one."""
        import traen.analytics.threshold_state.measurement as mod

        assert not hasattr(mod, "MDC95")
        for name in dir(mod):
            assert "95" not in name, f"{name} names a coverage level the estimator has not earned"


class TestReservedVocabulary:
    def test_significant_is_reserved(self):
        """Nothing here runs a hypothesis test, so nothing may claim one."""
        import traen.analytics.threshold_state.measurement as mod

        banned = ("significant", "p_value", "pvalue", "confidence_interval")
        for name in dir(mod):
            lowered = name.lower()
            for word in banned:
                assert word not in lowered, f"{name} uses the reserved word {word!r}"

    def test_detectability_and_worthwhileness_are_separate_enums(self):
        """They are two questions and must never collapse into one verdict."""
        assert set(Detectability) & set(Worthwhileness) == set()
        assert len(Detectability) == 4  # + no_repeatability_evidence
        assert len(Worthwhileness) == 3  # incl. unestablished, likewise


class TestInterpretChange:
    """All quadrants, asserted as STRINGS.

    A MEASURED error is passed wherever detectability has to be decidable, because
    every shipped table entry is an engineering placeholder and a placeholder
    deliberately decides nothing - see TestPlaceholdersDoNotDecide.
    """

    MEASURED = 0.02  # 2 % repeat error -> MDC about 5.5 % of the value

    def test_detectable_and_worthwhile(self):
        got = interpret_change(
            from_value=250.0,
            to_value=290.0,
            anchor_id=AnchorId.FTP,
            protocol_id="ftp_20min",
            measured_error_pct=self.MEASURED,
        )
        assert got.detectability is Detectability.EXCEEDS_MEASUREMENT_ERROR
        assert got.worthwhileness is Worthwhileness.WORTHWHILE
        assert got.decides is True
        assert "act on it" in got.readout
        assert "+16.0%" in got.readout

    def test_within_error_but_worthwhile_is_the_awkward_and_common_case(self):
        """The quadrant this gap exists for. Its readout must say 'repeat'."""
        got = interpret_change(
            from_value=250.0,
            to_value=255.0,
            anchor_id=AnchorId.FTP,
            protocol_id="ftp_20min",
            measured_error_pct=self.MEASURED,
        )
        assert got.detectability is Detectability.WITHIN_MEASUREMENT_ERROR
        assert got.worthwhileness is Worthwhileness.WORTHWHILE
        assert "repeat the protocol before moving zones or targets" in got.readout

    def test_within_error_and_trivial_confirms_the_anchor(self):
        got = interpret_change(
            from_value=250.0,
            to_value=251.0,
            anchor_id=AnchorId.FTP,
            protocol_id="ftp_20min",
            measured_error_pct=self.MEASURED,
        )
        assert got.detectability is Detectability.WITHIN_MEASUREMENT_ERROR
        assert got.worthwhileness is Worthwhileness.TRIVIAL
        assert "confirms the standing anchor rather than replacing it" in got.readout

    def test_detectable_but_trivial(self):
        """Reachable only with a very precise measured error."""
        got = interpret_change(
            from_value=250.0,
            to_value=251.0,
            anchor_id=AnchorId.FTP,
            protocol_id="ftp_20min",
            measured_error_pct=0.001,
        )
        assert got.detectability is Detectability.EXCEEDS_MEASUREMENT_ERROR
        assert got.worthwhileness is Worthwhileness.TRIVIAL
        assert "real, and not worth a change of plan" in got.readout

    def test_unknown_protocol_still_answers_the_worthwhile_question(self):
        """The axes are independent: losing one yardstick must not lose the other."""
        got = interpret_change(
            from_value=250.0, to_value=280.0, anchor_id=AnchorId.FTP, protocol_id=None
        )
        assert got.detectability is Detectability.UNKNOWN_PROTOCOL
        assert got.worthwhileness is Worthwhileness.WORTHWHILE
        assert got.minimum_detectable_change is None
        assert got.smallest_worthwhile_change is not None
        assert "no test protocol is recorded" in got.readout

    def test_unestablished_worthwhileness_for_the_reserve(self):
        got = interpret_change(
            from_value=20.0, to_value=25.0, anchor_id=AnchorId.W_PRIME, protocol_id="ftp_20min"
        )
        assert got.worthwhileness is Worthwhileness.UNESTABLISHED
        assert "no smallest worthwhile change is established" in got.readout

    def test_the_reserve_never_borrows_the_asymptote_error(self):
        """A CP protocol resolves CP and the reserve; only CP has a term.

        The review caught the protocol-only lookup handing the reserve the CP
        figure while the table comment said it is excluded because its precision
        is an order of magnitude worse.
        """
        assert typical_error_for("cp_multi_trial", AnchorId.CRITICAL_POWER) is not None
        assert typical_error_for("cp_multi_trial", AnchorId.W_PRIME) is None
        assert typical_error_for("cs_multi_trial", AnchorId.D_PRIME) is None
        # The LTHR a 20-minute ride yields has its OWN term (WORKLOG D174), not FTP's 5 %.
        lthr = typical_error_for("ftp_20min", AnchorId.LTHR_CYCLING)
        assert lthr is not None and lthr.typical_error_pct == 0.025
        assert typical_error_for("ftp_20min", AnchorId.FTP).typical_error_pct == 0.05


class TestPlaceholdersDoNotDecide:
    """An unsourced guess may annotate a readout and may not veto a real move.

    The review example: with a 5 % placeholder the detectable bar is 13.9 %, so a
    250 W to 280 W retest (+12 %) was called confirmation and its promotion was
    suppressed. A +30 W FTP gain is exactly what must not be swallowed by a
    constant nobody measured.
    """

    def test_every_shipped_protocol_entry_is_a_placeholder_today(self):
        assert all(not err.decision_grade for err in PROTOCOL_TYPICAL_ERROR.values()), (
            "a decision-grade entry appeared; make sure it is a real test-retest source"
        )

    def test_a_placeholder_yields_no_repeatability_evidence(self):
        got = interpret_change(
            from_value=250.0, to_value=280.0, anchor_id=AnchorId.FTP, protocol_id="ftp_20min"
        )
        assert got.detectability is Detectability.NO_REPEATABILITY_EVIDENCE
        assert got.decides is False
        assert got.worthwhileness is Worthwhileness.WORTHWHILE
        assert "no measured repeat-test error" in got.readout

    def test_the_bar_is_still_reported_for_scale(self):
        """Annotation-only does not mean absent - a reader still gets the number."""
        got = interpret_change(
            from_value=250.0, to_value=280.0, anchor_id=AnchorId.FTP, protocol_id="ftp_20min"
        )
        assert got.minimum_detectable_change is not None

    def test_a_measured_error_supersedes_the_table_and_decides(self):
        got = interpret_change(
            from_value=250.0,
            to_value=280.0,
            anchor_id=AnchorId.FTP,
            protocol_id="ftp_20min",
            measured_error_pct=0.02,
        )
        assert got.error_basis == "measured_test_retest"
        assert got.decides is True
        assert got.detectability is Detectability.EXCEEDS_MEASUREMENT_ERROR


class TestInterpretChangeMechanics:
    def test_percentage_is_against_the_reference_and_is_signed(self):
        up = interpret_change(
            from_value=200.0, to_value=210.0, anchor_id=AnchorId.FTP, protocol_id="ftp_20min"
        )
        down = interpret_change(
            from_value=210.0, to_value=200.0, anchor_id=AnchorId.FTP, protocol_id="ftp_20min"
        )
        assert up.difference_pct == pytest.approx(5.0)
        assert down.difference_pct == pytest.approx(-100 / 21)
        assert up.difference == pytest.approx(10.0)
        assert down.difference == pytest.approx(-10.0)

    def test_error_basis_travels_with_the_verdict(self):
        """A reader must be able to see the verdict rested on a placeholder."""
        placeholder = interpret_change(
            from_value=250.0, to_value=260.0, anchor_id=AnchorId.FTP, protocol_id="ftp_20min"
        )
        measured = interpret_change(
            from_value=250.0,
            to_value=260.0,
            anchor_id=AnchorId.CRITICAL_POWER,
            protocol_id="cp_multi_trial",
            measured_error_pct=0.012,
        )
        assert placeholder.error_basis == "engineering_placeholder"
        assert placeholder.decides is False
        assert measured.error_basis == "measured_test_retest"
        assert measured.decides is True

    def test_readouts_are_cp1252_safe(self):
        """CLI output must survive a Windows console."""
        for pid in (None, "ftp_20min"):
            for to in (240.0, 250.5, 300.0):
                got = interpret_change(
                    from_value=250.0, to_value=to, anchor_id=AnchorId.FTP, protocol_id=pid
                )
                got.readout.encode("cp1252")
