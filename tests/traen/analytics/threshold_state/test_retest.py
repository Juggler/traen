"""Gap 6: what it would take to measure THIS athlete's test error — and, since #138,
whether the conditions were matched when it was.

Today the answer is "more tests than exist" for every anchor in the live store.
These tests pin both ends: the honest refusal now, and the computing path that a
real repeat battery would light up — because a code path no dataset can reach is
gap 4's race source type (no producer until gap 19) in a new place, and the fixture below is what
stops this one being that. The matched-condition rule is pinned per axis: what
confirms, what blocks, and that a blocking finding names the axis and the
administration.
"""

from __future__ import annotations

import statistics
from datetime import date

import pytest
from pydantic import ValidationError

from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorId,
    CandidateSourceType,
    ConditionAbsence,
    ConditionFindingStatus,
    RetestConditions,
    StalenessBand,
)
from traen.analytics.threshold_state.retest import (
    MAX_SEPARATION_DAYS,
    MIN_ADMINISTRATIONS_FOR_TERM,
    MIN_SEPARATION_DAYS,
    conditions_of,
    retest_readiness,
)
from traen.db.models import OutlierStatus, ProtocolQuality
from traen.schemas.conditions import ConditionsState

NA = ConditionAbsence.NOT_APPLICABLE


def _cand(
    value: float,
    day: int,
    protocol: str | None = "ftp_20min",
    conditions: RetestConditions | dict | None = None,
    anchor: AnchorId = AnchorId.FTP,
):
    ref: dict | None = {"test_protocol_id": protocol} if protocol else None
    if conditions is not None:
        block = conditions.model_dump(mode="json") if isinstance(conditions, RetestConditions) else conditions
        ref = {**(ref or {}), "conditions": block}
    return AnchorCandidate(
        anchor_id=anchor,
        value=value,
        unit="W",
        display_value=f"{value:g} W",
        display_unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 3, day),
        recency_days=10,
        staleness_band=StalenessBand.FRESH,
        protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE,
        evidence_ref=ref,
    )


def _indoor(device: str | None = "edge-1") -> RetestConditions:
    """A trainer session: no route, no pool, the head unit known unless said otherwise."""
    absent = {"pool_length_m": NA, "course": NA}
    if device is None:
        absent["device"] = ConditionAbsence.NOT_RECORDED
    return RetestConditions(state=ConditionsState.NOT_OUTDOOR, setting="indoor", device=device, absent=absent)


def _pool(length_m: float = 25.0) -> RetestConditions:
    return RetestConditions(
        state=ConditionsState.NOT_OUTDOOR,
        setting="indoor",
        pool_length_m=length_m,
        device="watch-1",
        absent={"course": NA},
    )


def _outdoor(temp_c: float | None = 12.0, course: str | None = None) -> RetestConditions:
    absent = {"pool_length_m": NA}
    if course is None:
        absent["course"] = ConditionAbsence.NOT_DECLARED
    return RetestConditions(
        state=ConditionsState.OBSERVED if temp_c is not None else ConditionsState.NOT_RETURNED,
        setting="outdoor",
        temp_c=temp_c,
        device="watch-1",
        course=course,
        absent=absent,
    )


def _by_axis(readiness) -> dict:
    return {f.axis: f for f in readiness.condition_findings}


class TestTheHonestRefusal:
    def test_no_protocol_anywhere_says_so(self):
        got = retest_readiness(AnchorId.FTP, [_cand(250, 1, protocol=None)])
        assert got.protocol_id is None
        assert got.observed_typical_error_pct is None
        assert any("nothing to repeat" in m for m in got.missing)
        assert got.condition_findings == ()

    def test_a_single_administration_names_how_many_more_are_needed(self):
        got = retest_readiness(AnchorId.FTP, [_cand(250, 1)])
        assert got.administrations == 1
        assert got.qualifying_administrations == 1
        assert got.observed_typical_error_pct is None
        assert any("2 more administration(s) of ftp_20min" in m for m in got.missing)
        assert any("not this athlete's" in m for m in got.missing)
        assert got.conditions_confirmed is False

    def test_two_administrations_are_still_not_enough(self):
        """Two give ONE difference, and one number has no dispersion."""
        got = retest_readiness(AnchorId.FTP, [_cand(250, 1), _cand(258, 6)])
        assert got.qualifying_administrations == 2
        assert got.observed_typical_error_pct is None
        assert any("1 more administration(s)" in m for m in got.missing)

    def test_the_empty_store_is_the_live_answer(self):
        got = retest_readiness(AnchorId.FTP, [])
        assert got.administrations == 0
        assert got.observed_typical_error_pct is None


class TestTheConditions:
    def test_administrations_closer_than_the_minimum_do_not_both_count(self):
        """Inside 48 h the second is carrying the first's fatigue."""
        got = retest_readiness(
            AnchorId.FTP, [_cand(250, 1), _cand(252, 2), _cand(254, 3)]
        )
        assert got.administrations == 3
        assert got.qualifying_administrations < 3
        assert got.observed_typical_error_pct is None

    def test_administrations_spread_beyond_the_window_do_not_all_count(self):
        """Past the window the quantity itself may have moved, so the spread is not error."""
        got = retest_readiness(
            AnchorId.FTP, [_cand(250, 1), _cand(258, 6), _cand(266, 30)]
        )
        assert got.administrations == 3
        assert got.qualifying_administrations == 2
        assert got.observed_typical_error_pct is None

    def test_the_bounds_come_from_the_served_doctrine(self):
        assert MIN_SEPARATION_DAYS == 2  # the skill's 48 h between trial efforts
        assert MAX_SEPARATION_DAYS == 10  # the skill's 7-10 day battery window
        assert MIN_ADMINISTRATIONS_FOR_TERM == 3


class TestTheComputingPathIsNotDeadCode:
    """The state only a real repeat battery reaches — exercised, so it cannot rot."""

    def test_three_qualifying_administrations_earn_an_athlete_specific_error(self):
        got = retest_readiness(
            AnchorId.FTP, [_cand(250, 1), _cand(258, 5), _cand(254, 9)]
        )
        assert got.qualifying_administrations == 3
        assert got.observed_typical_error_pct is not None
        # An observed spread, NOT a certified matched-condition repeatability
        # figure: these candidates carry no conditions block, and a row that
        # recorded nothing can certify nothing — and says so, per axis and date.
        assert got.conditions_confirmed is False
        assert got.observed_typical_error_pct is not None
        assert 0.0 < got.observed_typical_error_pct < 0.10
        assert len(got.missing) == 1
        assert got.missing[0].startswith(
            "the spread is observed but not certified matched-condition, so it decides nothing: "
        )
        assert "setting not recorded on 2026-03-01, 2026-03-05, 2026-03-09" in got.missing[0]
        assert got.observed_values == (250, 258, 254)

    def test_the_computed_error_is_a_coefficient_of_variation(self):
        """Same unit as the literature table, so a measured value can replace it."""
        values = [250.0, 258.0, 254.0]
        got = retest_readiness(
            AnchorId.FTP, [_cand(250, 1), _cand(258, 5), _cand(254, 9)]
        )
        expected = statistics.stdev(values) / statistics.fmean(values)
        assert got.observed_typical_error_pct == pytest.approx(expected)

    def test_identical_repeats_give_a_zero_error_not_a_none(self):
        """A recorded zero is an answer."""
        got = retest_readiness(
            AnchorId.FTP, [_cand(250, 1), _cand(250, 5), _cand(250, 9)]
        )
        assert got.observed_typical_error_pct is not None
        assert got.observed_typical_error_pct == pytest.approx(0.0)

    def test_a_run_is_picked_out_of_a_longer_history(self):
        """An old test plus a recent valid battery earns the term on the battery."""
        got = retest_readiness(
            AnchorId.FTP,
            [_cand(200, 1), _cand(250, 20), _cand(258, 24), _cand(254, 28)],
        )
        assert got.administrations == 4
        assert got.qualifying_administrations == 3
        assert got.observed_typical_error_pct is not None

    def test_the_dominant_protocol_is_chosen_deterministically(self):
        got = retest_readiness(
            AnchorId.FTP,
            [
                _cand(250, 1, protocol="ftp_ramp"),
                _cand(250, 5, protocol="ftp_20min"),
                _cand(258, 9, protocol="ftp_20min"),
            ],
        )
        assert got.protocol_id == "ftp_20min"
        assert got.administrations == 2


class TestTheMatchedConditionRule:
    """#138: the certification is computed from what each administration recorded.

    Three administrations on days 1, 5 and 9 — a valid schedule — so every case
    below is about the CONDITIONS, never the dates.
    """

    def _battery(self, blocks, anchor: AnchorId = AnchorId.FTP, protocol: str = "ftp_20min"):
        return [
            _cand(value, day, protocol=protocol, conditions=block, anchor=anchor)
            for value, day, block in zip((250.0, 258.0, 254.0), (1, 5, 9), blocks)
        ]

    def test_three_matching_indoor_administrations_are_certified(self):
        got = retest_readiness(AnchorId.FTP, self._battery([_indoor(), _indoor(), _indoor()]))
        assert got.observed_typical_error_pct is not None
        assert got.conditions_confirmed is True
        assert got.missing == ()
        by = _by_axis(got)
        assert by["setting"].status is ConditionFindingStatus.MATCHED
        assert by["setting"].detail == "indoor on all 3"
        assert by["recording device"].status is ConditionFindingStatus.MATCHED
        assert by["recording device"].detail == "edge-1 on all 3"
        # Known non-facts, not unknowns: a trainer has no route; and a bike anchor is
        # never judged on a pool length at all (M1).
        assert "pool length" not in by
        assert by["course"].status is ConditionFindingStatus.NOT_APPLICABLE
        assert by["temperature"].status is ConditionFindingStatus.REPORTED
        assert by["temperature"].detail == "no temperature on record (not_outdoor 3); reported, never matched"

    def test_one_differing_pool_length_blocks_and_names_the_axis(self):
        """25 m and 50 m CSS are different quantities, not error
        (``b5ff3d60:.claude/skills/zones-and-testing/references/testing/protocols/css.md``)."""
        got = retest_readiness(
            AnchorId.CSS,
            self._battery([_pool(25), _pool(25), _pool(50)], anchor=AnchorId.CSS, protocol="css_400_200"),
        )
        assert got.observed_typical_error_pct is not None
        assert got.conditions_confirmed is False
        pool = _by_axis(got)["pool length"]
        assert pool.status is ConditionFindingStatus.DIFFERS
        assert pool.detail == "25 m on 2026-03-01, 2026-03-05; 50 m on 2026-03-09"
        assert _by_axis(got)["setting"].status is ConditionFindingStatus.MATCHED
        assert got.missing == (
            "the spread is observed but not certified matched-condition, so it decides nothing: "
            "pool length 25 m on 2026-03-01, 2026-03-05; 50 m on 2026-03-09",
        )

    def test_one_unknown_device_blocks_and_names_the_administration(self):
        got = retest_readiness(AnchorId.FTP, self._battery([_indoor(), _indoor(device=None), _indoor()]))
        assert got.observed_typical_error_pct is not None
        assert got.conditions_confirmed is False
        device = _by_axis(got)["recording device"]
        assert device.status is ConditionFindingStatus.UNKNOWN
        assert device.detail == "not recorded on 2026-03-05"
        # The two administrations that DID record it are not blamed.
        assert "2026-03-01" not in device.detail
        assert "2026-03-09" not in device.detail

    def test_course_is_never_derived_so_an_outdoor_battery_stays_uncertified(self):
        """Same setting, same device — and still not shown to be the same course."""
        got = retest_readiness(
            AnchorId.THRESHOLD_PACE,
            self._battery(
                [_outdoor(12.0), _outdoor(13.0), _outdoor(14.0)],
                anchor=AnchorId.THRESHOLD_PACE,
                protocol="threshold_pace_30min",
            ),
        )
        by = _by_axis(got)
        assert by["setting"].detail == "outdoor on all 3"
        assert by["recording device"].status is ConditionFindingStatus.MATCHED
        assert by["course"].status is ConditionFindingStatus.UNKNOWN
        assert by["course"].detail == "not declared on 2026-03-01, 2026-03-05, 2026-03-09"
        assert got.conditions_confirmed is False
        assert "course not declared on 2026-03-01, 2026-03-05, 2026-03-09" in got.missing[0]

    def test_temperature_is_reported_as_a_span_and_never_matched(self):
        """Gap 13 ships no cutoff for "similar weather": a 20 C span is stated, not judged."""
        got = retest_readiness(
            AnchorId.THRESHOLD_PACE,
            self._battery(
                [_outdoor(5.0, course="track A"), _outdoor(25.0, course="track A"), _outdoor(15.0, course="track A")],
                anchor=AnchorId.THRESHOLD_PACE,
                protocol="threshold_pace_30min",
            ),
        )
        temp = _by_axis(got)["temperature"]
        assert temp.status is ConditionFindingStatus.REPORTED
        assert temp.detail == "5 to 25 C over 3 of 3 administrations (span 20 C); reported, never matched"
        # A declared course is what certifies an outdoor battery — the seam a
        # declaration route will fill; nothing derives it.
        assert _by_axis(got)["course"].detail == "track A on all 3"
        assert got.conditions_confirmed is True

    def test_a_candidate_without_an_activity_is_unknown_on_every_axis(self):
        """A typed-in result carries `undeclared()`: nothing was read, so nothing matches."""
        got = retest_readiness(AnchorId.FTP, self._battery([_indoor(), RetestConditions.undeclared(), _indoor()]))
        by = _by_axis(got)
        for axis in ("setting", "recording device", "course"):
            assert by[axis].status is ConditionFindingStatus.UNKNOWN, axis
            assert by[axis].detail == "not declared on 2026-03-05", axis
        assert got.conditions_confirmed is False

    def test_a_candidate_stored_before_the_block_reads_as_unrecorded(self):
        assert conditions_of(_cand(250, 1)) == RetestConditions.unrecorded()
        got = retest_readiness(AnchorId.FTP, self._battery([_indoor(), None, _indoor()]))
        assert _by_axis(got)["setting"].detail == "not recorded on 2026-03-05"
        assert got.conditions_confirmed is False

    def test_an_unparseable_block_reads_as_unrecorded_rather_than_raising(self):
        assert conditions_of(_cand(250, 1, conditions={"setting": "indoor"})) == RetestConditions.unrecorded()

    def test_the_administrations_so_far_are_checked_before_the_third(self):
        """A battery that cannot certify is cheaper to fix before it is complete."""
        got = retest_readiness(
            AnchorId.THRESHOLD_PACE,
            [
                _cand(250, 1, protocol="threshold_pace_30min", conditions=_outdoor(), anchor=AnchorId.THRESHOLD_PACE),
                _cand(252, 6, protocol="threshold_pace_30min", conditions=_outdoor(), anchor=AnchorId.THRESHOLD_PACE),
            ],
        )
        assert got.observed_typical_error_pct is None
        assert got.missing[-1] == (
            "and the administration(s) so far would not certify as matched-condition: "
            "course not declared on 2026-03-01, 2026-03-06"
        )


class TestTheBlockItself:
    """`RetestConditions` refuses a bare null: every missing axis names its reason."""

    def test_a_missing_axis_without_a_reason_is_refused(self):
        with pytest.raises(ValidationError):
            RetestConditions(setting="indoor", absent={"pool_length_m": NA, "course": NA})  # device?

    def test_a_reason_on_a_known_axis_is_refused(self):
        with pytest.raises(ValidationError):
            RetestConditions(
                setting="indoor", device="edge-1", absent={"pool_length_m": NA, "course": NA, "setting": NA}
            )

    def test_the_two_blank_readings_round_trip_through_json(self):
        for block in (RetestConditions.unrecorded(), RetestConditions.undeclared()):
            assert RetestConditions.model_validate(block.model_dump(mode="json")) == block
            assert set(block.absent) == {"setting", "pool_length_m", "device", "course"}
        assert set(RetestConditions.unrecorded().absent.values()) == {ConditionAbsence.NOT_RECORDED}
        assert set(RetestConditions.undeclared().absent.values()) == {ConditionAbsence.NOT_DECLARED}


def test_the_protocol_nearest_a_term_counts_eligible_administrations_by_day():
    """Survey C-12: rows were counted, so a protocol of two test days whose recordings and
    declarations make four rows outranked one of three separate days. Days count, over the
    candidates a repeat-error estimate may use."""
    twice = [_cand(v, d, "ftp_ramp") for v, d in ((260, 1), (261, 1), (262, 5), (263, 5))]
    three = [_cand(v, d) for v, d in ((250, 10), (251, 13), (252, 16))]
    readiness = retest_readiness(AnchorId.FTP, twice + three)
    assert (readiness.protocol_id, readiness.administrations) == ("ftp_20min", 3)
    # An administration the estimate may not use does not count towards it either.
    poor = [c.model_copy(update={"protocol_quality": ProtocolQuality.POOR}) for c in three]
    assert retest_readiness(AnchorId.FTP, twice + poor).protocol_id == "ftp_ramp"
