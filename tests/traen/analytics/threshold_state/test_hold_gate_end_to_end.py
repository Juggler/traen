"""Gap 6: a fresh same-protocol repeat is held or promoted, and the zones follow the selection.

A repeat that moves an anchor by less than the smallest worthwhile change raises
``hold_anchor`` (too small to act on) instead of ``promote_candidate``.
That decides the flag only: since WP36 (owner D77) the served zones, plan targets and load are
built from the selected value in every case, so a 250 W -> 251 W retest holds beside zones on
251 W, and the ``thresholds`` row says nothing the zones beside it contradict.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.models import (
    ActionType,
    AnchorCandidate,
    AnchorId,
    CandidateSourceType,
    ProtocolQuality,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.analytics.threshold_state.view import served_zone_rows
from traen.analytics.zones_view import _zones_from_anchor
from traen.db.models import OutlierStatus, ZoneMetricType, ZoneSport

AS_OF = datetime(2026, 4, 6)


def _cand(value: float, day: int, protocol: str | None = "ftp_20min"):
    return AnchorCandidate(
        anchor_id=AnchorId.FTP,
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
        evidence_ref={"test_protocol_id": protocol} if protocol else None,
    )


def _served_ftp(cands):
    """Selection -> the served FTP zone row, the path `thresholds` and every target read take."""
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    served = {(ZoneSport.BIKE, ZoneMetricType.POWER): _zones_from_anchor("ftp", sel)}
    (row,) = [r for r in served_zone_rows(served, ["bike"]) if r["of"] == "ftp"]
    return sel, row


def _flags(cands):
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    return build_action_flags([sel], [score_confidence(AnchorId.FTP, sel, cands, AS_OF)], [])


class TestATrivialRepeatIsHeldAndTheZonesFollowTheSelection:
    """The reviewer's reproduction: 250 W -> 251 W on `ftp_20min`."""

    def test_the_served_zones_are_built_from_the_selected_value(self):
        sel, row = _served_ftp([_cand(251, 30), _cand(250, 2)])

        assert sel.value == 251
        assert row["anchor"] == "251 W"
        assert "Z4\t90-105%\t226-264 W" in row["bands"]

    def test_it_is_held_not_promoted_and_the_reason_is_stated(self):
        flags = _flags([_cand(251, 30), _cand(250, 2)])

        assert ActionType.PROMOTE_CANDIDATE not in {f.action_type for f in flags}
        (held,) = [f for f in flags if f.action_type is ActionType.HOLD_ANCHOR and "repeat" in f.rationale]
        assert "below the 2.5 W worth acting on" in held.rationale
        assert "zones" not in held.rationale, "the flag says nothing about zones, which follow the value"
        held.rationale.encode("cp1252")


class TestAChangeWorthActingOnIsPromoted:
    """The gate must not swallow a real improvement — the other half of the review."""

    def test_a_twelve_percent_gain_is_promoted_and_moves_the_zones(self):
        """250 -> 280 W. The first cut suppressed this with a guessed 5 % error."""
        sel, row = _served_ftp([_cand(280, 30), _cand(250, 2)])

        assert row["anchor"] == "280 W"
        assert ActionType.PROMOTE_CANDIDATE in {f.action_type for f in _flags([_cand(280, 30), _cand(250, 2)])}

    def test_it_is_promoted_and_the_rationale_does_not_claim_a_measured_bar(self):
        cands = [_cand(280, 30), _cand(250, 2)]
        sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
        conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
        flags = build_action_flags([sel], [conf], [])

        promotes = [f for f in flags if f.action_type is ActionType.PROMOTE_CANDIDATE]
        assert promotes
        assert "ftp is now 280 W from a fresh protocol_test, and zones and targets already use it" in (
            promotes[0].rationale
        )
        assert "the earlier ftp_20min gave 250 W, a change of +12.0%" in promotes[0].rationale
        assert "ftp_20min's repeat error is not measured" in promotes[0].rationale
        assert "measured repeat error can distinguish" not in promotes[0].rationale

    def test_a_different_method_is_never_held(self):
        cands = [_cand(251, 30, "ftp_ramp"), _cand(250, 2, "ftp_20min")]
        sel, row = _served_ftp(cands)
        assert row["anchor"] == "251 W"
        assert ActionType.PROMOTE_CANDIDATE in {f.action_type for f in _flags(cands)}


class TestNoCrashOnAProtocolWithoutAnErrorTerm:
    """`lt1_power_talk` is declarable and has no entry in PROTOCOL_TYPICAL_ERROR.

    The old code formatted `minimum_detectable_change` unconditionally and raised
    `TypeError: unsupported format string passed to NoneType.__format__` on an
    ordinary read.
    """

    def _lt1(self, value: float, day: int):
        return AnchorCandidate(
            anchor_id=AnchorId.LT1_POWER,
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
            evidence_ref={"test_protocol_id": "lt1_power_talk"},
        )

    @pytest.mark.parametrize("new_value", [186.0, 240.0])
    def test_a_same_protocol_repeat_does_not_raise(self, new_value):
        cands = [self._lt1(new_value, 30), self._lt1(185, 2)]
        sel = select_authoritative(AnchorId.LT1_POWER, cands, AS_OF)
        conf = score_confidence(AnchorId.LT1_POWER, sel, cands, AS_OF)
        flags = build_action_flags([sel], [conf], [])
        assert sel.selection_status is SelectionStatus.AUTHORITATIVE
        for flag in flags:
            flag.rationale.encode("cp1252")

    def test_the_rationale_says_there_is_no_established_error(self):
        # +2.7 %: worth acting on, and inside the disagreement band, so the anchor is one
        # the pipeline stands behind (a move beyond it reads provisional and promotes nothing).
        cands = [self._lt1(190, 30), self._lt1(185, 2)]
        sel = select_authoritative(AnchorId.LT1_POWER, cands, AS_OF)
        conf = score_confidence(AnchorId.LT1_POWER, sel, cands, AS_OF)
        promotes = [
            f
            for f in build_action_flags([sel], [conf], [])
            if f.action_type is ActionType.PROMOTE_CANDIDATE
        ]
        assert promotes
        assert "no repeat-test error is established for lt1_power_talk" in promotes[0].rationale
