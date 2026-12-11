"""Gap 6: what the coach actually reads.

Strings, not types. Gap 2's coverage model was correct while its CLI printed
"measured"; gap 9 shipped a model that said the right thing behind a UI that
erased data. `anchor_rows_for` feeds the `thresholds` tool's payload (`agent_view`),
so asserting it here covers what the athlete's Claude reads.

Readiness rides on the anchor (the service computes it where the candidates are,
the 2026-08-02 review). Every shipped repeat-error entry is an engineering
placeholder, and since WORKLOG D247 a placeholder or unestablished error is one
short field, `repeat_error: unmeasured`, not prose: only a measured error (the
athlete's certified spread, or a published test-retest term) earns a line.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from traen.analytics.threshold_state import measurement as measurement_module
from traen.analytics.threshold_state.measurement import ProtocolError, no_established_repeat_error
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
    def test_a_placeholder_error_is_one_short_field(self):
        """D247: the assumed 5 % shown "for scale" and the gap it would ask a later result
        to open decided nothing; the row now says so in one word, with no prose beside it."""
        row = _row()
        assert row["repeat_error"] == "unmeasured"
        assert "measurement" not in row
        assert "to_measure_it" not in row
        assert "for scale" not in str(row)
        assert "would have to differ" not in str(row)

    def test_an_observed_spread_is_not_a_measured_error(self):
        """Three administrations give a spread; nothing verifies the conditions, so it is unmeasured."""
        row = _row(retest=self._spread(confirmed=False, conditions=[]))
        assert row["repeat_error"] == "unmeasured"
        assert "measurement" not in row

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

    def _certified_row(self) -> dict:
        return _row(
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

    def test_a_certified_spread_keeps_its_text_and_says_what_was_matched(self):
        row = self._certified_row()
        line = row["measurement"]
        assert "repeat_error" not in row
        assert (
            "matched conditions verified: setting indoor on all 3, recording device edge-1 on all 3"
        ) in line
        # The bar is THIS athlete's. 250 W x 1.6 % = 4 W; x 1.96 x sqrt(2) = 11 W.
        assert "typical error 4 W (1.6%), this athlete's own over repeated ftp_20min tests" in line
        assert "a later result would have to differ from this one by more than 11 W to show a real change" in line
        assert "decides nothing" not in line
        assert "not measured" not in line
        assert "to_measure_it" not in row  # nothing left to measure

    def test_a_certified_spread_states_the_awkward_quadrant_in_words(self):
        line = self._certified_row()["measurement"]
        assert "a change worth acting on is 2.5 W (1%)" in line
        assert "one retest cannot confirm a change this small" in line

    def test_a_certified_spread_of_another_protocol_is_not_this_anchors_bar(self):
        """The readiness is for the DOMINANT protocol; a ramp anchor keeps the ramp's (unmeasured) error."""
        row = _row(
            protocol="ftp_ramp",
            retest=self._spread(confirmed=True, conditions=[]),  # protocol_id="ftp_20min"
        )
        assert row["repeat_error"] == "unmeasured"
        assert "measurement" not in row

    def test_a_published_test_retest_error_keeps_its_text(self, monkeypatch: pytest.MonkeyPatch):
        """None ships today; the branch a sourced term would take still prints its bar."""
        monkeypatch.setitem(
            measurement_module.PROTOCOL_TYPICAL_ERROR,
            ("ftp_20min", AnchorId.FTP),
            ProtocolError(
                typical_error_pct=0.02,
                basis="literature_test_retest",
                citation="fixture",
                what_it_is_about="fixture",
            ),
        )
        row = _row()
        assert "repeat_error" not in row
        assert "typical error 5 W (2.0%) for ftp_20min, from published repeat tests" in row["measurement"]
        assert "this athlete's own error is not measured yet (1 ftp_20min test(s) on record)" in row["measurement"]
        assert any("2 more administration(s) of ftp_20min" in s for s in row["to_measure_it"])

    def test_no_protocol_says_so_rather_than_inventing_a_bar(self):
        row = _row(protocol=None)
        assert row["repeat_error"] == "no protocol"
        assert "measurement" not in row

    def test_a_held_repeat_names_no_other_number_than_the_one_zones_are_built_from(self):
        """WP36: a repeat below the worthwhile change (248 -> 250 W) is held by the action
        flags, but the row names only the selected value, which the zones beside it use."""
        row = _row(superseded_value=248.0)
        assert row["value"] == 250.0
        assert "prescribing_basis" not in row
        assert "prescribed_from" not in row

    def test_a_measured_line_is_one_cp1252_safe_string(self):
        """`render`'s human path stringifies a cell (a dict would print as a repr), and a
        newline or tab would break the TSV table the agent payload ships as."""
        line = self._certified_row()["measurement"]
        assert isinstance(line, str)
        line.encode("cp1252")
        assert "\n" not in line
        assert "\t" not in line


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


def _repeat_error_by_anchor(rows: list[dict]) -> dict[str, str | None]:
    return {row["anchor_id"]: row.get("repeat_error") for row in rows}


class TestAnUncalibratedProtocolIsNotNoProtocol:
    """Issue #247. Missing uncertainty calibration is not missing provenance.

    `typical_error_for` returns None for two different reasons and the renderer
    once used one sentence for both, so an authoritative `protocol_test` from
    `lt1_power_talk` was reported as having no test protocol behind it, in the
    same row that prints `source_type=protocol_test`. The two stay apart as
    `unmeasured` and `no protocol` (D247).
    """

    def test_the_issues_offline_reproduction_keeps_the_protocol(self):
        assert _measurement_block(_lt1_power_talk(), None) == {"repeat_error": "unmeasured"}

    def test_the_promotion_rationales_sentence_names_the_protocol_and_no_number(self):
        """`actions.py::_promotion_rationale` still says the fact in a sentence: it names the
        protocol, says the error is unquantified rather than zero, and borrows no figure."""
        sentence = no_established_repeat_error("lt1_power_talk")
        assert "no repeat-test error is established for lt1_power_talk" in sentence
        assert "unquantified rather than zero" in sentence
        assert not any(ch.isdigit() for ch in sentence.replace("lt1_power_talk", ""))
        assert "%" not in sentence


class TestAllFourRendererPaths:
    """The four rows one `anchor_rows_for` call must tell apart."""

    def test_each_path_says_its_own_word(self):
        rows = anchor_rows_for(AnchorSport.CYCLING, _four_path_result().sport_states[AnchorSport.CYCLING])
        assert _repeat_error_by_anchor(rows) == {
            # 1. a protocol whose error term is a placeholder
            "ftp": "unmeasured",
            # 2. a protocol on record with no error term for this anchor
            "lt1_power": "unmeasured",
            # 3. no protocol at all
            "critical_power": "no protocol",
            # 4. no value: nothing to say about a number that does not exist
            "w_prime": None,
        }
        assert not any("measurement" in row for row in rows)


class TestTheServedPayload:
    """The `thresholds` tool renders `agent_view`, which walks `anchor_rows_for` (the one
    renderer; `traen tool thresholds` prints the same payload)."""

    def test_an_anchor_with_no_value_gets_no_field(self):
        result = _four_path_result()
        view = agent_view(result)
        assert "w_prime" not in {row["anchor_id"] for row in view["anchors"]}
        assert view["unsupported"] == {"bike": ["w_prime"]}
        fields = _repeat_error_by_anchor(view["anchors"])
        assert set(fields) == {"ftp", "lt1_power", "critical_power"}  # not vacuous
