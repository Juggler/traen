"""M1 (read-tool survey, 2026-11-23): the `thresholds` read must not contradict itself.

Synthetic fixtures for each finding: a same-day duplicate of the selected result is not a
newer candidate; a promotion is never raised beside a provisional status, and says the new
value is already in use; a major disagreement names the result behind it; a bike anchor's
route to a measured error never asks for a pool length, and cites its latest
administrations; a pace anchor's measurement line is in pace, not m/s; a zone system with
no bounds says why.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.formatters import format_change
from traen.analytics.threshold_state.models import (
    ActionType,
    AnchorCandidate,
    AnchorConfidence,
    AnchorId,
    AnchorSport,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConfidenceBlock,
    ConfidenceLevel,
    Interpretation,
    RawEvidence,
    RetestConditions,
    SelectionStatus,
    SportThresholdState,
    StalenessBand,
)
from traen.analytics.threshold_state.retest import retest_readiness
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.analytics.threshold_state.status import AnchorStanding, AnchorStatus
from traen.analytics.threshold_state.view import (
    _measurement_block,
    anchor_rows_for,
    distinct_evidence,
    served_zone_rows,
)
from traen.db.models import OutlierStatus, ProtocolQuality

AS_OF = datetime(2026, 11, 25)


def _cand(
    value: float,
    day: date,
    *,
    anchor: AnchorId = AnchorId.FTP,
    unit: str = "W",
    source: CandidateSourceType = CandidateSourceType.PROTOCOL_TEST,
    quality: ProtocolQuality = ProtocolQuality.HIGH,
    protocol: str | None = "ftp_20min",
    band: StalenessBand = StalenessBand.FRESH,
    conditions: RetestConditions | None = None,
) -> AnchorCandidate:
    ref: dict | None = {"test_protocol_id": protocol} if protocol else None
    if conditions is not None:
        ref = {**(ref or {}), "conditions": conditions.model_dump(mode="json")}
    return AnchorCandidate(
        anchor_id=anchor,
        value=value,
        unit=unit,
        display_value=f"{value:g}",
        display_unit=unit,
        source_type=source,
        source_date=day,
        recency_days=(AS_OF.date() - day).days,
        staleness_band=band,
        protocol_quality=quality,
        outlier_status=OutlierStatus.NONE,
        evidence_ref=ref,
    )


def _state(anchor_id: AnchorId, cands: list[AnchorCandidate]) -> SportThresholdState:
    sel = select_authoritative(anchor_id, cands, AS_OF)
    conf = score_confidence(anchor_id, sel, cands, AS_OF)
    return SportThresholdState(
        raw_evidence=RawEvidence(candidate_sets={anchor_id: cands}, candidates_included=True),
        interpretation=Interpretation(
            authoritative_anchors=[sel], action_flags=build_action_flags([sel], [conf], [])
        ),
        confidence=ConfidenceBlock(overall_confidence=conf.confidence_level, per_anchor=[conf]),
    )


class TestSameDayDuplicates:
    """Finding 1: the recorded test and its reviewed declaration are one result."""

    def test_a_same_day_copy_of_the_selected_value_is_not_a_newer_candidate(self):
        day = date(2026, 10, 28)
        reviewed = _cand(299.0, day)
        unreviewed = _cand(299.0, day, quality=ProtocolQuality.UNKNOWN)
        older = _cand(290.0, date(2026, 10, 1))
        (row,) = anchor_rows_for(AnchorSport.CYCLING, _state(AnchorId.FTP, [unreviewed, reviewed, older]))
        assert "newer_candidates" not in row

    def test_a_different_value_on_the_same_day_is_still_named(self):
        day = date(2026, 10, 28)
        bare = _cand(305.0, day, source=CandidateSourceType.MANUAL_ENTRY, protocol=None)
        (row,) = anchor_rows_for(AnchorSport.CYCLING, _state(AnchorId.FTP, [_cand(299.0, day), bare]))
        assert row["newer_candidates"] == ["manual_entry 305 W (2026-10-28) not selected"]

    def test_distinct_evidence_keeps_the_best_evidenced_row_once(self):
        day = date(2026, 7, 30)
        test = _cand(1.176, day, anchor=AnchorId.CSS, unit="m/s", protocol="css_400_200")
        bare_same = _cand(1.176, day, anchor=AnchorId.CSS, unit="m/s",
                          source=CandidateSourceType.MANUAL_ENTRY, protocol=None)
        bare_other = _cand(1.2, day, anchor=AnchorId.CSS, unit="m/s",
                           source=CandidateSourceType.MANUAL_ENTRY, protocol=None)
        kept = distinct_evidence([bare_same, test, bare_other])
        assert kept == [test, bare_other]


class TestPromotionAgreesWithTheStatus:
    """Findings 2 and 3: a promotion reports a value already in use, and only one the
    pipeline stands behind."""

    def test_the_rationale_says_the_new_value_is_already_in_use(self):
        cands = [
            _cand(192.0, date(2026, 10, 24), anchor=AnchorId.LT1_POWER, protocol="lt1_power_talk"),
            _cand(200.0, date(2026, 9, 2), anchor=AnchorId.LT1_POWER, protocol="lt1_power_talk"),
        ]
        state = _state(AnchorId.LT1_POWER, cands)
        (promote,) = [
            f for f in state.interpretation.action_flags if f.action_type is ActionType.PROMOTE_CANDIDATE
        ]
        assert promote.rationale.startswith(
            "lt1_power is now 192 W from a fresh protocol_test, and zones and targets already use it; "
            "the earlier lt1_power_talk gave 200 W, a change of -4.0%"
        )

    def test_no_promotion_beside_a_provisional_anchor(self):
        """A fresh ftp_20min of 340 W against an earlier 250 W on the same protocol: 36 % apart,
        beyond the 14 % the protocol's assumed error can resolve, with no repeat since. The
        anchor is held provisional, so nothing urges adopting it; the limiting factor names the
        result that disagrees, and a retest is called for to settle it."""
        cands = [_cand(340.0, date(2026, 10, 28)), _cand(250.0, date(2026, 8, 1))]
        state = _state(AnchorId.FTP, cands)
        conf = state.confidence.per_anchor[0]
        assert conf.usable_for_zone_setting is False
        assert conf.limiting_factors == [
            "major disagreement between trustworthy sources",
            "protocol_test 250 W (2026-08-01) to the selected 340 W (2026-10-28) is a change of +36.0%",
        ]
        flags = state.interpretation.action_flags
        assert ActionType.PROMOTE_CANDIDATE not in {f.action_type for f in flags}
        (retest,) = [f for f in flags if f.action_type is ActionType.RETEST_RECOMMENDED]
        assert retest.priority.value == "medium"
        assert retest.rationale == (
            "protocol_test 250 W (2026-08-01) to protocol_test 340 W (2026-10-28) is a change of +36.0%, "
            "beyond the 5% disagreement band (and the 13.9% a change from the earlier 250 W would need at the "
            "typical error assumed for ftp_20min, not measured); a repeat settles which holds"
        )
        # 250 W is 26.5 % below 340 W: no sentence may say it is 36.0 % from anything.
        (row,) = anchor_rows_for(AnchorSport.CYCLING, state)
        published = [*conf.limiting_factors, *conf.measurement_notes, *(f.rationale for f in flags), str(row)]
        assert not any("250 W is 36.0% from" in text or "250 W (2026-08-01) is 36.0%" in text for text in published)


class TestAConfirmedLevelAndHeartRateError:
    """WORKLOG D174: a same-protocol LTHR pair is judged by measurement error, and a newer
    level a second result confirms supersedes an older test it disagrees with."""

    def _lthr(self, value: float, day: date, protocol: str | None = "ftp_20min", band=StalenessBand.FRESH):
        return _cand(value, day, anchor=AnchorId.LTHR_CYCLING, unit="bpm", protocol=protocol, band=band)

    def test_the_lthr_mdc_is_about_12_bpm_at_177(self):
        from traen.analytics.threshold_state.measurement import minimum_detectable_change

        assert minimum_detectable_change(177.0, "ftp_20min", AnchorId.LTHR_CYCLING) == pytest.approx(12.3, abs=0.05)

    def test_a_same_protocol_lthr_pair_7_bpm_apart_agrees(self):
        cands = [self._lthr(177.0, date(2026, 10, 28)), self._lthr(170.0, date(2026, 4, 15), band=StalenessBand.AGING)]
        conf = _state(AnchorId.LTHR_CYCLING, cands).confidence.per_anchor[0]
        assert conf.confidence_level is ConfidenceLevel.HIGH
        assert conf.usable_for_zone_setting is True
        assert conf.measurement_notes == [
            "a second ftp_20min differs by 7 bpm, within the 11.8 bpm a change from the earlier 170 bpm "
            "must exceed to be real, at the typical error assumed for ftp_20min (not measured); whether "
            "that is test error or a change is not known"
        ]

    def test_a_placeholder_note_names_the_bar_not_the_assumed_error(self):
        """11 bpm is inside the 11.5 bpm detectable change at 2.5 % on the earlier 166 bpm, not
        inside the 2.5 % (about 4 bpm) the error itself is: the note named the wrong quantity. And
        each bar says which result it is on: the note's on the earlier 166 bpm, the anchor's own
        measurement line (12 bpm) on this 177 bpm, for a later result to clear."""
        cands = [self._lthr(177.0, date(2026, 10, 28)), self._lthr(166.0, date(2026, 4, 15), band=StalenessBand.AGING)]
        state = _state(AnchorId.LTHR_CYCLING, cands)
        (note,) = state.confidence.per_anchor[0].measurement_notes
        assert note.startswith(
            "a second ftp_20min differs by 11 bpm, within the 11.5 bpm a change from the earlier 166 bpm must "
            "exceed to be real"
        )
        assert "inside the repeat error" not in note
        (row,) = anchor_rows_for(AnchorSport.CYCLING, state)
        assert "a later result would have to differ from this one by more than 12 bpm" in row["measurement"]

    def test_a_same_protocol_lthr_pair_14_bpm_apart_stays_major(self):
        cands = [self._lthr(177.0, date(2026, 10, 28)), self._lthr(163.0, date(2026, 4, 15), band=StalenessBand.AGING)]
        conf = _state(AnchorId.LTHR_CYCLING, cands).confidence.per_anchor[0]
        assert conf.confidence_level is ConfidenceLevel.LOW
        assert "major disagreement between trustworthy sources" in conf.limiting_factors

    def test_an_older_test_without_a_protocol_is_superseded_by_a_confirmed_level(self):
        """The shape of the survey's lthr_bike: a fresh 177 bpm, an 180 bpm from an earlier
        ftp_20min, and an older 170 bpm that names no protocol (7 bpm off, bpm bands)."""
        cands = [
            self._lthr(177.0, date(2026, 10, 28)),
            self._lthr(180.0, date(2026, 8, 19)),
            self._lthr(170.0, date(2026, 4, 15), protocol=None, band=StalenessBand.AGING),
        ]
        state = _state(AnchorId.LTHR_CYCLING, cands)
        conf = state.confidence.per_anchor[0]
        assert conf.usable_for_zone_setting is True
        assert "earlier protocol_test 170 bpm (2026-04-15); a repeated result since confirms the change" in (
            conf.measurement_notes
        )
        (promote,) = [
            f for f in state.interpretation.action_flags if f.action_type is ActionType.PROMOTE_CANDIDATE
        ]
        assert promote.rationale.startswith("lthr_bike is now 177 bpm from a fresh protocol_test")

    def test_two_results_at_the_new_level_supersede_the_old_one(self):
        cands = [
            _cand(322.0, date(2026, 11, 20)),
            _cand(320.0, date(2026, 10, 26)),
            _cand(250.0, date(2026, 7, 28), band=StalenessBand.STALE),
        ]
        conf = _state(AnchorId.FTP, cands).confidence.per_anchor[0]
        assert conf.confidence_level is ConfidenceLevel.HIGH
        assert "earlier protocol_test 250 W (2026-07-28); a repeated result since confirms the change" in (
            conf.measurement_notes
        )

    def test_one_result_at_the_new_level_does_not(self):
        cands = [_cand(320.0, date(2026, 10, 26)), _cand(250.0, date(2026, 7, 28), band=StalenessBand.STALE)]
        conf = _state(AnchorId.FTP, cands).confidence.per_anchor[0]
        assert conf.confidence_level is ConfidenceLevel.LOW

    def test_the_selected_result_stored_twice_is_not_a_repeat(self):
        """The recorded test and its declaration on one day are one result, not a confirmation."""
        day = date(2026, 10, 28)
        cands = [_cand(340.0, day), _cand(340.0, day, quality=ProtocolQuality.UNKNOWN), _cand(250.0, date(2026, 8, 1))]
        conf = _state(AnchorId.FTP, cands).confidence.per_anchor[0]
        assert conf.confidence_level is ConfidenceLevel.LOW


class TestTheRouteToAMeasuredError:
    """Finding 5: a bike anchor's hints are the bike's and the latest test's."""

    def test_a_bike_anchor_is_never_asked_for_a_pool_length(self):
        unrecorded = _cand(290.0, date(2026, 8, 19), conditions=RetestConditions.unrecorded())
        got = retest_readiness(AnchorId.FTP, [unrecorded])
        text = " ".join(got.missing)
        assert "pool length" not in text
        assert "same course, same indoor/outdoor setting" in text

    def test_a_swim_anchor_is_asked_for_its_pool_length(self):
        got = retest_readiness(
            AnchorId.CSS,
            [_cand(1.18, date(2026, 7, 30), anchor=AnchorId.CSS, unit="m/s", protocol="css_400_200",
                   conditions=RetestConditions.unrecorded())],
        )
        text = " ".join(got.missing)
        assert "pool length not recorded on 2026-07-30" in text
        assert "same pool length" in text

    def test_the_latest_administration_is_the_one_cited(self):
        old = _cand(290.0, date(2026, 8, 19), conditions=RetestConditions.unrecorded())
        new = _cand(299.0, date(2026, 10, 28), conditions=RetestConditions.unrecorded())
        text = " ".join(retest_readiness(AnchorId.FTP, [old, new]).missing)
        assert "2026-10-28" in text
        assert "2026-08-19" not in text

    def test_one_test_stored_twice_is_one_administration(self):
        day = date(2026, 10, 28)
        got = retest_readiness(AnchorId.FTP, [_cand(299.0, day), _cand(299.0, day, quality=ProtocolQuality.UNKNOWN)])
        assert got.administrations == 1


class TestThePlainMeasurementLine:
    """Findings 4 and 6."""

    def _anchor(self, anchor_id, value, unit, protocol, source=CandidateSourceType.PROTOCOL_TEST):
        cands = [_cand(value, date(2026, 11, 1), anchor=anchor_id, unit=unit, protocol=protocol, source=source)]
        return select_authoritative(anchor_id, cands, AS_OF)

    def test_a_swim_anchor_reads_in_pace_per_100_m(self):
        line = _measurement_block(self._anchor(AnchorId.CSS, 1.176, "m/s", "css_400_200"), None)["measurement"]
        assert "m/s" not in line
        # 1:25 /100 m (85 s): a 4 % assumed error is 3.4 s, a 1 % worthwhile change 0.9 s.
        assert "an assumed 4.0% (3.4 s per 100 m)" in line
        assert "a change worth acting on is 0.9 s per 100 m (1%)" in line

    def test_a_test_label_with_no_protocol_says_so_in_its_own_word(self):
        a = self._anchor(AnchorId.THRESHOLD_PACE, 1000 / 255.0, "m/s", None)
        line = _measurement_block(a, None)["measurement"]
        assert line.startswith("no test protocol is recorded on this protocol_test value")
        assert "0 administration" not in line and "test(s) on record" not in line
        assert "s per km" in line

    def test_format_change_is_in_the_athletes_unit(self):
        assert format_change(AnchorId.FTP, 299.0, 0.01, "W") == "3 W"
        assert format_change(AnchorId.LT1_POWER, 192.0, 0.01, "W") == "1.9 W"
        assert format_change(AnchorId.THRESHOLD_PACE, 4.0, 0.01, "m/s") == "2.5 s per km"


def test_a_zone_system_with_no_bounds_says_why():
    """Finding 3's zones half: a null anchor beside a provisional value is explained."""
    lthr = AuthoritativeAnchor(
        anchor_id=AnchorId.LTHR_CYCLING,
        selection_status=SelectionStatus.AUTHORITATIVE,
        value=177.0,
        unit="bpm",
        display_value="177",
        display_unit="bpm",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 10, 28),
        staleness_band=StalenessBand.FRESH,
        selection_reason="protocol_test (fresh)",
    )
    standings = {
        AnchorId.LTHR_CYCLING: AnchorStanding(
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.LTHR_CYCLING,
            status=AnchorStatus.PROVISIONAL,
            anchor=lthr,
            confidence=AnchorConfidence(
                anchor_id=AnchorId.LTHR_CYCLING,
                confidence_level=ConfidenceLevel.LOW,
                usable_for_zone_setting=False,
                usable_for_session_targeting=False,
            ),
            targeting=lthr,
        )
    }
    rows = {row["of"]: row for row in served_zone_rows({}, ["bike"], standings)}
    assert rows["lthr_bike"]["anchor"] is None
    assert rows["lthr_bike"]["no_bounds"] == (
        "lthr_bike is provisional (177 bpm): reference only, the pipeline sets no zones from it"
    )
    assert rows["ftp"]["no_bounds"] == "no ftp on record"
