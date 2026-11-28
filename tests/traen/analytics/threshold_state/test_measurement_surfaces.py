"""Gap 6: what the coach actually reads.

Strings, not types. Gap 2's coverage model was correct while its CLI printed
"measured"; gap 9 shipped a model that said the right thing behind a UI that
erased data. `anchor_rows_for` feeds the `thresholds` tool's payload (`agent_view`),
so asserting it here covers what the athlete's Claude reads.

Rewritten after the 2026-08-02 review. Two things changed underneath:
readiness now rides on the anchor (the service computes it where the candidates
are, instead of the view guessing from a redacted `RawEvidence`), and every
shipped repeat-error entry is an engineering placeholder that must say so rather
than presenting itself as a detection threshold.
"""

from __future__ import annotations

from datetime import date, datetime

from traen.analytics.threshold_state.models import (
    AnchorConfidence,
    AnchorId,
    AnchorSport,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConditionFinding,
    ConditionFindingStatus,
    ConfidenceBlock,
    ConfidenceLevel,
    Interpretation,
    RawEvidence,
    RetestSummary,
    SelectionStatus,
    SportThresholdState,
    StalenessBand,
    ThresholdStateResult,
)
from traen.analytics.threshold_state.view import (
    _measurement_block,
    agent_view,
    anchor_rows_for,
)


def _state(
    *,
    protocol: str | None = "ftp_20min",
    retest: RetestSummary | None = None,
    superseded_value: float | None = None,
):
    anchor = AuthoritativeAnchor(
        anchor_id=AnchorId.FTP,
        selection_status=SelectionStatus.AUTHORITATIVE,
        value=250.0,
        unit="W",
        display_value="250 W",
        display_unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 3, 30),
        staleness_band=StalenessBand.FRESH,
        selection_reason="protocol_test (fresh)",
        selected_from_n_candidates=1,
        protocol_id=protocol,
        superseded_value=superseded_value,
        superseded_protocol_id=protocol if superseded_value is not None else None,
        retest=retest
        if retest is not None
        else RetestSummary(
            protocol_id=protocol,
            administrations=1,
            qualifying_administrations=1,
            missing=[
                "2 more administration(s) of ftp_20min, each at least 2 days after the last "
                "and all within 10 days, under matched conditions (same course or pool "
                "length, same indoor/outdoor setting)"
            ],
        ),
    )
    return SportThresholdState(
        raw_evidence=RawEvidence(candidate_sets={}, candidates_included=False),
        interpretation=Interpretation(authoritative_anchors=[anchor]),
        confidence=ConfidenceBlock(
            overall_confidence=ConfidenceLevel.HIGH,
            per_anchor=[
                AnchorConfidence(
                    anchor_id=AnchorId.FTP,
                    confidence_level=ConfidenceLevel.HIGH,
                    usable_for_zone_setting=True,
                    usable_for_session_targeting=True,
                )
            ],
        ),
    )


def _row(**kw):
    return anchor_rows_for(AnchorSport.CYCLING, _state(**kw))[0]


class TestTheMeasurementLine:
    def test_a_placeholder_bar_says_it_decides_nothing(self):
        """The review's central complaint, at the surface.

        The line must not read as a detection threshold when the number behind it
        is a guess — otherwise a reader takes "beyond 34.6 W" for a measurement.
        """
        line = _row()["measurement"]
        assert "typical error not measured for ftp_20min" in line
        # 250 W x 5 % placeholder; the gap two results must open, 250 x 5 % x 1.96 x sqrt(2).
        assert "an assumed 5.0% (12 W) is shown for scale and decides nothing" in line
        assert "a later result would have to differ from this one by more than 35 W to show a real change" in line
        assert "two results must differ" not in line

    def test_it_states_the_awkward_quadrant_in_words(self):
        line = _row()["measurement"]
        assert "a change worth acting on is 2.5 W (1%)" in line
        assert "one retest cannot confirm a change this small" in line
        assert "repeated tests" not in line

    def test_it_reports_the_administration_count_on_the_targeting_pass(self):
        """The `thresholds` read's targeting pass passes include_candidates=False.

        The previous fix made this print "not checked", which the review showed
        was also wrong: the service always builds the candidate sets and only
        redacts them from the payload. The count now rides on the anchor.
        """
        row = _row()
        assert "this athlete's own error is not measured yet (1 ftp_20min test(s) on record)" in row["measurement"]

    def test_the_route_to_a_measured_error_is_spelled_out(self):
        steps = _row()["to_measure_it"]
        assert any("2 more administration(s) of ftp_20min" in s for s in steps)
        assert any("matched conditions" in s for s in steps)

    def test_an_observed_spread_is_not_presented_as_certified(self):
        """Three administrations give a spread; nothing verifies the conditions."""
        row = _row(
            retest=RetestSummary(
                protocol_id="ftp_20min",
                administrations=3,
                qualifying_administrations=3,
                observed_spread_pct=1.6,
                conditions_confirmed=False,
                missing=[],
            )
        )
        assert "this athlete's repeat spread 1.6%" in row["measurement"]
        assert "over 3 administrations" in row["measurement"]
        assert "conditions not verified, so it decides nothing" in row["measurement"]
        assert "to_measure_it" not in row

    def _spread(self, *, confirmed: bool, conditions: list[ConditionFinding]) -> RetestSummary:
        return RetestSummary(
            protocol_id="ftp_20min",
            administrations=3,
            qualifying_administrations=3,
            observed_spread_pct=1.6,
            conditions_confirmed=confirmed,
            conditions=conditions,
            missing=[],
        )

    def test_a_blocked_certification_names_the_axis_and_the_administration(self):
        """#138: the line says WHICH axis, on WHICH administration, keeps the spread from deciding."""
        row = _row(
            retest=self._spread(
                confirmed=False,
                conditions=[
                    ConditionFinding(
                        axis="setting", status=ConditionFindingStatus.MATCHED, detail="outdoor on all 3"
                    ),
                    ConditionFinding(
                        axis="course",
                        status=ConditionFindingStatus.UNKNOWN,
                        detail="not declared on 2026-03-01, 2026-03-05, 2026-03-09",
                    ),
                ],
            )
        )
        assert (
            "(conditions not verified: course not declared on 2026-03-01, 2026-03-05, 2026-03-09, "
            "so it decides nothing)"
        ) in row["measurement"]
        # A matched axis is not what blocks, so it is not what the line reports.
        assert "outdoor on all 3" not in row["measurement"]
        row["measurement"].encode("cp1252")

    def test_a_certified_spread_says_what_was_matched(self):
        row = _row(
            retest=self._spread(
                confirmed=True,
                conditions=[
                    ConditionFinding(
                        axis="setting", status=ConditionFindingStatus.MATCHED, detail="indoor on all 3"
                    ),
                    ConditionFinding(
                        axis="recording device", status=ConditionFindingStatus.MATCHED, detail="edge-1 on all 3"
                    ),
                    ConditionFinding(
                        axis="course",
                        status=ConditionFindingStatus.NOT_APPLICABLE,
                        detail="not applicable to these efforts",
                    ),
                ],
            )
        )
        line = row["measurement"]
        assert (
            "matched conditions verified: setting indoor on all 3, recording device edge-1 on all 3"
        ) in line
        assert ", so it decides nothing)" not in line
        # The bar is now THIS athlete's, and the table's placeholder clause is
        # gone with it: a line must not say "not measured" beside a clause saying
        # the repeat was certified. 250 W x 1.6 % = 4 W; x 1.96 x sqrt(2) = 11 W.
        assert "typical error 4 W (1.6%), this athlete's own over repeated ftp_20min tests" in line
        assert "a later result would have to differ from this one by more than 11 W to show a real change" in line
        assert "decides nothing" not in line
        assert "not measured" not in line
        line.encode("cp1252")

    def test_a_certified_spread_of_another_protocol_is_not_this_anchors_bar(self):
        """The readiness is for the DOMINANT protocol; a ramp anchor keeps the ramp's table entry."""
        line = _row(
            protocol="ftp_ramp",
            retest=self._spread(confirmed=True, conditions=[]),  # protocol_id="ftp_20min"
        )["measurement"]
        assert "typical error not measured for ftp_ramp" in line
        assert "this athlete's own over" not in line

    def test_no_protocol_says_so_rather_than_inventing_a_bar(self):
        line = _row(protocol=None)["measurement"]
        # The fixture's source is protocol_test: the line says the row names no protocol,
        # in the same word as the source label beside it (M1).
        assert "no test protocol is recorded on this protocol_test value, so no repeat-test error applies" in line
        assert "administration" not in line and "test(s) on record" not in line
        # ...and does NOT borrow the sentence that belongs to a NAMED protocol.
        assert "no repeat-test error is established" not in line

    def test_a_held_repeat_names_no_other_number_than_the_one_zones_are_built_from(self):
        """WP36: a repeat below the worthwhile change (248 -> 250 W) is held by the action
        flags, but the row names only the selected value, which the zones beside it use."""
        row = _row(superseded_value=248.0)
        assert row["value"] == 250.0
        assert "prescribing_basis" not in row
        assert "prescribed_from" not in row

    def test_the_line_is_a_string_not_a_nested_object(self):
        """`render`'s human path stringifies a cell, so a dict would print as a repr."""
        assert isinstance(_row()["measurement"], str)

    def test_the_line_is_cp1252_safe(self):
        for protocol in ("ftp_20min", "cp_multi_trial", None):
            _row(protocol=protocol)["measurement"].encode("cp1252")

    def test_it_is_one_line(self):
        """A newline would break the TSV table the agent payload ships as."""
        assert "\n" not in _row()["measurement"]
        assert "\t" not in _row()["measurement"]


# ── the three protocol states, and the fourth row that has no value ──────────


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


def _lt1_power_talk() -> AuthoritativeAnchor:
    """Issue #247's reproduction, in its own words: an existing authoritative
    anchor with `anchor_id=LT1_POWER`, `value=180`, `unit="W"` and
    `protocol_id="lt1_power_talk"` — a protocol that IS in `config.py` and has no
    row in `PROTOCOL_TYPICAL_ERROR`."""
    return _anchor(anchor_id=AnchorId.LT1_POWER, value=180.0, protocol="lt1_power_talk")


def _four_path_result() -> ThresholdStateResult:
    """One cycling state carrying every path `_measurement_block` can take."""
    anchors = [
        # 1. a protocol WITH an error term for this anchor
        _anchor(anchor_id=AnchorId.FTP, value=250.0, protocol="ftp_20min"),
        # 2. a protocol on record with NO error term for this anchor
        _lt1_power_talk(),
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


def _measurement_by_anchor(rows: list[dict]) -> dict[str, str | None]:
    return {row["anchor_id"]: row.get("measurement") for row in rows}


class TestAnUncalibratedProtocolIsNotNoProtocol:
    """Issue #247. Missing uncertainty calibration is not missing provenance.

    `typical_error_for` returns None for two different reasons and the renderer
    used one sentence for both, so an authoritative `protocol_test` from
    `lt1_power_talk` was reported as having no test protocol behind it — in the
    same row that prints `source_type=protocol_test`. Four reflections in one
    20-trial groom cohort found the contradiction independently.
    """

    def test_the_issues_offline_reproduction_no_longer_erases_the_protocol(self):
        block = _measurement_block(_lt1_power_talk(), None)
        assert block is not None
        line = block["measurement"]
        assert not line.startswith("no test protocol behind this value")
        assert "no test protocol behind this value" not in line

    def test_it_names_the_protocol_and_says_the_error_is_not_established(self):
        line = _measurement_block(_lt1_power_talk(), None)["measurement"]
        assert "no repeat-test error is established for lt1_power_talk" in line

    def test_it_does_not_imply_zero_uncertainty(self):
        """The failure mode the wording must not trade one bug for.

        "no measurement error applies" reads as "this number is exact"; the
        honest claim is that the term is UNQUANTIFIED.
        """
        line = _measurement_block(_lt1_power_talk(), None)["measurement"]
        assert "unquantified rather than zero" in line

    def test_it_invents_no_number(self):
        """No borrowed typical error, no substituted bar, no percentage.

        Asserted structurally rather than by listing forbidden strings: the
        protocol clause is `parts[0]`, and once the protocol id is removed
        (`lt1` carries a digit of its own) it must contain no figure at all.
        """
        clause = _measurement_block(_lt1_power_talk(), None)["measurement"].split("; ")[0]
        assert not any(ch.isdigit() for ch in clause.replace("lt1_power_talk", ""))
        assert "%" not in clause
        assert "detects a change beyond" not in clause
        assert "engineering assumption" not in clause

    def test_it_claims_no_detectable_change_while_keeping_the_worthwhile_one(self):
        """The two questions stay separate (gap 6's whole point).

        A worthwhile change is established for `lt1_power` and is still reported;
        a DETECTABLE one is not established and must not be asserted — including
        the cross-clause "worth acting on is smaller than one retest could
        distinguish", which compares against a bar that does not exist here.
        """
        line = _measurement_block(_lt1_power_talk(), None)["measurement"]
        assert "a change worth acting on is 1.8 W (1%)" in line
        assert "one retest cannot confirm" not in line

    def test_the_line_stays_one_cp1252_safe_row(self):
        line = _measurement_block(_lt1_power_talk(), None)["measurement"]
        line.encode("cp1252")
        assert "\n" not in line
        assert "\t" not in line

    def test_the_promotion_rationale_and_the_measurement_line_use_ONE_wording(self):
        """`actions.py::_promotion_rationale` already said this honestly.

        The renderer converges on that sentence instead of inventing a third
        phrasing, so both surfaces move together when it is ever reworded.
        """
        from traen.analytics.threshold_state.measurement import no_established_repeat_error

        line = _measurement_block(_lt1_power_talk(), None)["measurement"]
        assert no_established_repeat_error("lt1_power_talk") in line


class TestAllFourRendererPaths:
    """The four rows one `anchor_rows_for` call must tell apart."""

    def test_each_path_renders_its_own_sentence(self):
        rows = anchor_rows_for(AnchorSport.CYCLING, _four_path_result().sport_states[AnchorSport.CYCLING])
        by_anchor = _measurement_by_anchor(rows)

        # 1. a protocol with an error term — unchanged, and it still says the
        #    bar is an assumption rather than a measurement.
        calibrated = by_anchor["ftp"]
        assert "typical error not measured for ftp_20min" in calibrated
        assert "decides nothing" in calibrated

        # 2. a protocol on record with no error term for this anchor.
        assert "no repeat-test error is established for lt1_power_talk" in by_anchor["lt1_power"]

        # 3. no protocol at all.
        assert by_anchor["critical_power"].startswith(
            "a vendor_estimate value names no test protocol, so no repeat-test error applies"
        )

        # 4. no value: nothing to say about a number that does not exist.
        assert by_anchor["w_prime"] is None

    def test_the_three_valued_paths_say_three_different_things(self):
        rows = anchor_rows_for(AnchorSport.CYCLING, _four_path_result().sport_states[AnchorSport.CYCLING])
        clauses = [
            line.split("; ")[0]
            for line in _measurement_by_anchor(rows).values()
            if line is not None
        ]
        assert len(clauses) == 3
        assert len(set(clauses)) == 3


class TestTheServedPayload:
    """The `thresholds` tool renders `agent_view`, which walks `anchor_rows_for` (the one
    renderer; `traen tool thresholds` prints the same payload)."""

    def test_an_anchor_with_no_value_gets_no_sentence(self):
        result = _four_path_result()
        view = agent_view(result)
        assert "w_prime" not in {row["anchor_id"] for row in view["anchors"]}
        assert view["unsupported"] == {"bike": ["w_prime"]}
        sentences = _measurement_by_anchor(view["anchors"])
        assert set(sentences) == {"ftp", "lt1_power", "critical_power"}  # not vacuous
