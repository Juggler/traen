"""#138: the measurement-error gate consumes THIS athlete's spread only once it is certified.

Gap 6's gate on promotion (`actions._held`) was dormant because
`conditions_confirmed` was hard-wired False, so `interpret_change` never received
a measured term and every placeholder verdict carried `decides=False`. These
tests walk one battery through `select_authoritative` twice — once with the
conditions recorded and matched, once with nothing recorded — and pin that only
the first lets a same-protocol repeat inside the MEASURED error be held rather than
promoted. The selected candidate is the same in both: certification changes the
flag, never which candidate wins (and zones are built from the selected value).
"""

from __future__ import annotations

import statistics
from datetime import date, datetime

import pytest

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.models import (
    ActionType,
    AnchorCandidate,
    AnchorConfidence,
    AnchorId,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConditionAbsence,
    ConfidenceLevel,
    RetestConditions,
    RetestSummary,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.db.models import OutlierStatus, ProtocolQuality
from traen.schemas.conditions import ConditionsState

AS_OF = datetime(2026, 4, 6)
NA = ConditionAbsence.NOT_APPLICABLE
INDOOR = RetestConditions(
    state=ConditionsState.NOT_OUTDOOR,
    setting="indoor",
    device="edge-1",
    absent={"pool_length_m": NA, "course": NA},
)
#: 250, 260, 255 W on days 1, 5 and 9: a 1.96 % within-athlete CV, so the measured
#: bar on the 260 W standing value is about 14 W, and the newest test lands 5 W
#: below it — a change worth acting on (above the 1 % smallest worthwhile change)
#: that ONE administration cannot tell from this athlete's own noise.
BATTERY = ((250.0, 1), (260.0, 5), (255.0, 9))


def _ftp(value: float, day: int, block: RetestConditions | None) -> AnchorCandidate:
    ref: dict = {"test_protocol_id": "ftp_20min"}
    if block is not None:
        ref["conditions"] = block.model_dump(mode="json")
    return AnchorCandidate(
        anchor_id=AnchorId.FTP,
        value=value,
        unit="W",
        display_value=f"{value:g} W",
        display_unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 3, day),
        # The rank key orders same-tier candidates by recency, so the newest
        # administration is the selected one and the one before it is superseded.
        recency_days=(AS_OF.date() - date(2026, 3, day)).days,
        staleness_band=StalenessBand.FRESH,
        protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE,
        evidence_ref=ref,
    )


def _select(block: RetestConditions | None):
    return select_authoritative(AnchorId.FTP, [_ftp(value, day, block) for value, day in BATTERY], AS_OF)


def _repeat_holds(sel) -> list[str]:
    """The gap 6 hold rationales (the generic high-evidence hold says nothing of a repeat)."""
    conf = score_confidence(AnchorId.FTP, sel, [_ftp(value, day, None) for value, day in BATTERY], AS_OF)
    return [
        f.rationale
        for f in build_action_flags([sel], [conf], [])
        if f.action_type is ActionType.HOLD_ANCHOR and "repeat" in f.rationale
    ]


def test_a_certified_spread_lets_the_measured_error_hold_the_anchor():
    sel = _select(INDOOR)
    assert sel.value == 255.0
    assert sel.superseded_value == 260.0
    assert sel.retest is not None
    assert sel.retest.conditions_confirmed is True
    cv = statistics.stdev([250.0, 260.0, 255.0]) / statistics.fmean([250.0, 260.0, 255.0])
    assert sel.retest.observed_spread_pct == pytest.approx(cv * 100)
    # The gate: the repeat is held, and the rationale says the bar was this
    # athlete's own measured error rather than a table placeholder.
    (held,) = _repeat_holds(sel)
    assert "MEASURED repeat error" in held
    held.encode("cp1252")


def test_an_uncertified_spread_decides_nothing_and_the_repeat_is_not_held():
    sel = _select(None)
    assert sel.value == 255.0
    assert sel.superseded_value == 260.0
    assert sel.retest is not None
    assert sel.retest.conditions_confirmed is False
    # The spread is still observed and reported — it just may not decide.
    assert sel.retest.observed_spread_pct is not None
    assert _repeat_holds(sel) == []
    blocking = [f for f in sel.retest.conditions if f.blocks]
    assert blocking
    assert all("not recorded on 2026-03-01, 2026-03-05, 2026-03-09" == f.detail for f in blocking)


def test_certification_never_changes_which_candidate_is_selected():
    certified, observed = _select(INDOOR), _select(None)
    assert certified.value == observed.value == 255.0
    assert certified.source_date == observed.source_date == date(2026, 3, 9)
    assert certified.selection_status == observed.selection_status


# ── the action flags read the same term the gate did ────────────────────────


def _flags(cands: list[AnchorCandidate]):
    sel = select_authoritative(AnchorId.FTP, cands, AS_OF)
    conf = score_confidence(AnchorId.FTP, sel, cands, AS_OF)
    return sel, build_action_flags([sel], [conf], [])


def test_a_certified_hold_is_rendered_as_hold_plus_retest_recommended():
    """The awkward quadrant, now reachable: worth acting on, inside THIS athlete's error."""
    _sel, flags = _flags([_ftp(value, day, INDOOR) for value, day in BATTERY])
    types = {f.action_type for f in flags}
    assert ActionType.PROMOTE_CANDIDATE not in types
    # One hold per anchor (survey C-7): the gap 6 hold, which says the two results cannot be
    # told apart, in place of the generic "supported by high evidence" one.
    (hold,) = [f.rationale for f in flags if f.action_type is ActionType.HOLD_ANCHOR]
    assert "cannot be told apart" in hold
    assert "MEASURED repeat error" in hold
    retests = [f.rationale for f in flags if f.action_type is ActionType.RETEST_RECOMMENDED]
    assert any("a further administration is what would settle it" in r for r in retests), retests


def test_a_move_beyond_the_measured_bar_promotes_on_this_athletes_error():
    """Three tight administrations inside the window, then a real jump outside it.

    The battery certifies a 0.2 % error, so the 1.6 W bar is this athlete's; a
    +30 W test clears it and is promoted — with the rationale naming the MEASURED
    bar, not the table's placeholder, because both surfaces read one term.
    """
    cands = [
        _ftp(250.0, 1, INDOOR),
        _ftp(251.0, 5, INDOOR),
        _ftp(250.0, 9, INDOOR),
        _ftp(280.0, 20, INDOOR),
    ]
    sel, flags = _flags(cands)
    assert sel.value == 280.0
    assert sel.superseded_value == 250.0
    assert sel.retest is not None
    assert sel.retest.qualifying_administrations == 3
    assert sel.retest.conditions_confirmed is True
    promote = next(f for f in flags if f.action_type is ActionType.PROMOTE_CANDIDATE)
    assert "the earlier ftp_20min gave 250 W, a change of +12.0%" in promote.rationale
    assert "beyond the 1.6 W this protocol's measured repeat error can distinguish" in promote.rationale
    assert "not measured" not in promote.rationale
    promote.rationale.encode("cp1252")


#: A move sitting EXACTLY on the measured bar: 200.3 -> 213.3 W with this certified CV makes
#: |difference| == from x CV x 1.96 x sqrt(2) in floating point. Not beyond the bar, so held.
#: The spread as stored (x 100) and divided back is one ulp smaller, which would put the same
#: move beyond the bar and promote it — why `_measured_error_pct` reads the raw fraction.
ON_THE_BAR_CV = 0.02341484751297828


def _on_the_bar(cv: float) -> AuthoritativeAnchor:
    return AuthoritativeAnchor(
        anchor_id=AnchorId.FTP,
        selection_status=SelectionStatus.AUTHORITATIVE,
        value=200.3 + 13.0,
        unit="W",
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=date(2026, 3, 30),
        staleness_band=StalenessBand.FRESH,
        selection_reason="fixture",
        selected_from_n_candidates=3,
        other_administrations=2,
        protocol_id="ftp_20min",
        superseded_value=200.3,
        superseded_protocol_id="ftp_20min",
        retest=RetestSummary(
            protocol_id="ftp_20min",
            qualifying_administrations=3,
            observed_spread_pct=cv * 100,
            observed_typical_error=cv,
            conditions_confirmed=True,
        ),
    )


def test_a_move_exactly_on_the_measured_bar_is_held_on_the_raw_fraction():
    assert (ON_THE_BAR_CV * 100) / 100 != ON_THE_BAR_CV, "the round trip this pins against"
    anchor = _on_the_bar(ON_THE_BAR_CV)
    confidence = AnchorConfidence(
        anchor_id=AnchorId.FTP,
        confidence_level=ConfidenceLevel.HIGH,
        usable_for_zone_setting=True,
        usable_for_session_targeting=True,
    )
    flags = build_action_flags([anchor], [confidence], [])
    types = {f.action_type for f in flags}
    assert ActionType.PROMOTE_CANDIDATE not in types
    assert any(
        f.action_type is ActionType.HOLD_ANCHOR and "cannot be told apart" in f.rationale for f in flags
    ), [f.rationale for f in flags]
