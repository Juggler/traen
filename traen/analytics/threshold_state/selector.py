from __future__ import annotations

from datetime import datetime

from traen.analytics.threshold_state.config import (
    DISAGREEMENT_BANDS_BPM,
    DISAGREEMENT_BANDS_PERCENT,
    SOURCE_TIER,
)
from traen.analytics.threshold_state.measurement import minimum_detectable_change, typical_error_for
from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorConfidence,
    AnchorId,
    AuthoritativeAnchor,
    CandidateSourceType,
    ConfidenceLevel,
    RetestSummary,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.retest import (
    MIN_SEPARATION_DAYS,
    effective_source_type,
    protocol_of,
    retest_readiness,
    same_administration,
    source_label,
)
from traen.analytics.threshold_state.status import HR_MAX_ANCHORS, SELECTED_STATUSES
from traen.db.models import OutlierStatus, ProtocolQuality

_LOW_TRUST_SOURCES = {
    CandidateSourceType.VENDOR_ESTIMATE,
    CandidateSourceType.MANUAL_ENTRY,
    CandidateSourceType.SUBMAX_MODEL,
    CandidateSourceType.WORKOUT_DERIVED,
}
_TRUSTWORTHY_SOURCES = {
    CandidateSourceType.LAB_TEST,
    CandidateSourceType.PROTOCOL_TEST,
    CandidateSourceType.RACE_DERIVED,
}
_HR_ANCHORS = {
    AnchorId.LTHR_CYCLING,
    AnchorId.LTHR_RUNNING,
    AnchorId.HR_MAX_CYCLING,
    AnchorId.HR_MAX_RUNNING,
}

_STALENESS_RANK = {
    StalenessBand.FRESH: 0,
    StalenessBand.AGING: 1,
    StalenessBand.STALE: 2,
    StalenessBand.VERY_STALE: 3,
}


def _filter_candidates(cands: list[AnchorCandidate]) -> list[AnchorCandidate]:
    return [c for c in cands if c.sport_specificity_ok and c.outlier_status != OutlierStatus.SENSOR_ARTIFACT_SUSPECTED]


def _rank_key(c: AnchorCandidate) -> tuple:
    # The source it is trusted as (E-S170): a protocol_test naming no protocol ranks as a manual
    # entry. Every source decision below reads `effective_source_type` the same way.
    return (
        SOURCE_TIER[effective_source_type(c)],
        _STALENESS_RANK[c.staleness_band],
        -(c.supporting_efforts_count or 0),
        c.recency_days,
    )


#: Protocol quality, best first: the order one administration's rows are ranked in (E-S173).
_QUALITY_ORDER = {
    ProtocolQuality.HIGH: 0,
    ProtocolQuality.ACCEPTABLE: 1,
    ProtocolQuality.UNKNOWN: 2,
    ProtocolQuality.POOR: 3,
}

#: How close, as a fraction of its device-verified row, every row of one administration must sit for
#: the administration to be ranked by protocol quality first (E-S173).
SAME_ADMINISTRATION_AGREEMENT = 0.01


def _device_verified(c: AnchorCandidate) -> bool:
    """A row read off the recording itself: the automatic extraction, or a reviewed declaration
    (recomputed from the samples). A self-report names no recording, or says it is self-reported."""
    ref = c.evidence_ref if isinstance(c.evidence_ref, dict) else {}
    recorded = ref.get("activity_id") or ref.get("activity_keys") or ref.get("activity_ids")
    return bool(recorded) and not ref.get("self_reported")


def _administration(top: AnchorCandidate, ranked: list[AnchorCandidate]) -> list[AnchorCandidate]:
    """``top`` and every other row of its administration (``retest.same_administration``), ranked."""
    return [c for c in ranked if c is top or same_administration(top, c)]


def _verified_reference(group: list[AnchorCandidate]) -> AnchorCandidate | None:
    """The row an administration's other rows are held against: its automatic extraction, else a
    reviewed declaration; None when no row of it was read off the recording."""
    verified = [c for c in group if _device_verified(c)]
    extraction = [c for c in verified if not (c.evidence_ref or {}).get("declared_via")]
    return (extraction or verified or [None])[0]


def _off_reference(group: list[AnchorCandidate], ref: AnchorCandidate) -> list[AnchorCandidate]:
    """The rows further than ``SAME_ADMINISTRATION_AGREEMENT`` from ``ref``, furthest first."""
    bound = SAME_ADMINISTRATION_AGREEMENT * max(abs(ref.value), 1e-9)
    off = [c for c in group if abs(c.value - ref.value) > bound]
    return sorted(off, key=lambda c: abs(c.value - ref.value), reverse=True)


def _ranked_by_quality(top: AnchorCandidate, ranked: list[AnchorCandidate]) -> AnchorCandidate:
    """The row of ``top``'s administration selection takes (E-S173). One test can reach the store
    as its extraction and as the athlete's declaration of it; the rank key ties them on source and
    date and decides by effort count, then list order, so the extraction outranked a declaration
    of better quality. When every row sits within 1 % of the device-verified row, the rows are
    ranked by protocol quality first (HIGH > ACCEPTABLE > UNKNOWN > POOR), then as before. When
    any row is further off, or none was read off the recording, nothing is lifted:
    :func:`_administration_note` names the two values instead."""
    group = _administration(top, ranked)
    if len(group) < 2:
        return top
    ref = _verified_reference(group)
    if ref is None or _off_reference(group, ref):
        return top
    return min(group, key=lambda c: (_QUALITY_ORDER[c.protocol_quality], ranked.index(c)))


def _administration_note(selected: AnchorCandidate, others: list[AnchorCandidate]) -> str | None:
    """The note for an administration whose rows sit more than 1 % from its device-verified row,
    naming both values (E-S173), or None."""
    group = [selected, *(c for c in others if same_administration(selected, c))]
    if len(group) < 2:
        return None
    ref = _verified_reference(group)
    if ref is None:
        return None
    off = _off_reference(group, ref)
    if not off:
        return None
    other = off[0]
    return (
        f"two rows of one {protocol_of(ref)} administration ({ref.source_date.isoformat()}) differ by more "
        f"than {SAME_ADMINISTRATION_AGREEMENT:.0%}: {ref.display_value} {ref.display_unit} read off the recording "
        f"and {other.display_value} {other.display_unit} ({source_label(other)}); ranked as before, by "
        "source and effort count"
    )


def select_authoritative(
    anchor_id: AnchorId,
    candidates: list[AnchorCandidate],
    as_of: datetime,
) -> AuthoritativeAnchor:
    if not candidates:
        return AuthoritativeAnchor(
            anchor_id=anchor_id,
            selection_status=SelectionStatus.UNSUPPORTED,
            selection_reason="no candidates",
        )

    filtered = _filter_candidates(candidates)
    if not filtered:
        return AuthoritativeAnchor(
            anchor_id=anchor_id,
            selection_status=SelectionStatus.WITHHELD,
            selection_reason="all candidates flagged as outliers / sensor artifact",
            selected_from_n_candidates=len(candidates),
        )

    ranked = sorted(filtered, key=_rank_key)
    top = _ranked_by_quality(ranked[0], ranked)

    # Hierarchy inversion: a qualified fresh race can supersede stale formal evidence.
    formal = effective_source_type(top) in (CandidateSourceType.PROTOCOL_TEST, CandidateSourceType.LAB_TEST)
    if formal and top.staleness_band in (StalenessBand.STALE, StalenessBand.VERY_STALE):
        for cand in ranked[1:]:
            if (
                cand.staleness_band == StalenessBand.FRESH
                and effective_source_type(cand) == CandidateSourceType.RACE_DERIVED
                and cand.protocol_quality in (ProtocolQuality.HIGH, ProtocolQuality.ACCEPTABLE)
            ):
                top = cand
                break

    # selection_status
    if effective_source_type(top) in _LOW_TRUST_SOURCES:
        status = SelectionStatus.PROVISIONAL
        reason = f"best available source is {source_label(top)}"
        # A provisional LTHR read out of ordinary sessions (audit §2.5) is the
        # one low-trust source a coach cannot judge from its type alone — the
        # candidate's own sentence (what it is, what it must never be used for,
        # how to replace it) travels on the anchor so every surface shows it.
        if top.source_type == CandidateSourceType.SUBMAX_MODEL and top.evidence_summary:
            reason = f"{reason}: {top.evidence_summary}"
    else:
        status = SelectionStatus.AUTHORITATIVE
        reason = f"{top.source_type.value} ({top.staleness_band.value})"

    demoted = top.outlier_status == OutlierStatus.POSSIBLE_HIGH_OUTLIER
    if demoted:
        status = SelectionStatus.PROVISIONAL
        reason = f"{reason}; demoted (possible high outlier)"

    # What this selection replaces (gap 6). The best OTHER candidate from a
    # trustworthy source: a vendor estimate is not what the athlete was
    # prescribing against, and the disagreement scorer already ignores those.
    # Never the selected result's own other row (a recorded test and its declaration,
    # `retest.same_administration`): what a test supersedes is an earlier administration.
    # That administration's row is the one its own ranking takes (E-S173, `_ranked_by_quality`).
    earlier = [c for c in ranked if c is not top and not same_administration(top, c)]
    superseded = next((c for c in earlier if effective_source_type(c) in _TRUSTWORTHY_SOURCES), None)
    if superseded is not None:
        superseded = _ranked_by_quality(superseded, earlier)

    readiness = retest_readiness(anchor_id, candidates)

    return AuthoritativeAnchor(
        anchor_id=anchor_id,
        selection_status=status,
        value=top.value,
        unit=top.unit,
        display_value=top.display_value,
        display_unit=top.display_unit,
        source_type=top.source_type,
        source_date=top.source_date,
        staleness_band=top.staleness_band,
        selection_reason=reason,
        selected_from_n_candidates=len(candidates),
        candidate=top,
        demoted_as_outlier=demoted,
        other_administrations=sum(1 for c in filtered if c is not top and not same_administration(top, c)),
        protocol_id=protocol_of(top),
        superseded_value=superseded.value if superseded else None,
        superseded_source_date=superseded.source_date if superseded else None,
        superseded_protocol_id=protocol_of(superseded) if superseded else None,
        retest=RetestSummary(
            protocol_id=readiness.protocol_id,
            administrations=readiness.administrations,
            qualifying_administrations=readiness.qualifying_administrations,
            # Unrounded: `view.py` prints the measured bar from this field, and a
            # rounded copy would print a different third digit beside the decision
            # `actions._held` makes on the raw fraction below (#138).
            observed_spread_pct=(
                readiness.observed_typical_error_pct * 100
                if readiness.observed_typical_error_pct is not None
                else None
            ),
            observed_typical_error=readiness.observed_typical_error_pct,
            conditions_confirmed=readiness.conditions_confirmed,
            conditions=list(readiness.condition_findings),
            missing=list(readiness.missing),
        ),
    )


def _reference(selected: AnchorCandidate, other: AnchorCandidate) -> AnchorCandidate:
    """The result a pair's difference is a fraction of, and its detectable-change bar is taken
    on: the earlier of the two (``other`` on a same-day tie), a convention (E-S152).
    ``measurement.interpret_change`` takes the standing result the same way, so the note and the
    promotion beside it print one percentage for one pair, and the bar a note prints is the bar
    that decided (review of item 16: the note said 10.7 % of the new 280 W where the promotion
    said +12.0 % of the old 250 W)."""
    return selected if selected.source_date < other.source_date else other


def _fraction(selected: AnchorCandidate, other: AnchorCandidate) -> float:
    """How far apart two results are, as a fraction of the earlier (:func:`_reference`)."""
    return abs(other.value - selected.value) / max(abs(_reference(selected, other).value), 1e-9)


def _mdc(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> float | None:
    """The selected protocol's minimum detectable change for this pair, on the earlier result."""
    return minimum_detectable_change(_reference(selected, other).value, protocol_of(selected), anchor_id)


def _within_reach(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> bool:
    """Whether ``other`` lands within what ``selected`` can be told apart from: the selected
    protocol's minimum detectable change where its error is decision-grade (measured, or from
    the literature), else the major band (5 bpm on a heart-rate anchor, 5 % on any other), each
    on the earlier of the two (:func:`_reference`).

    A placeholder error decides no confirmation (the science review of 2026-11-28, E-S139):
    ``ftp_20min``'s assumed bar is 13.9 %, wider than every published repeat error, and it let an
    older 247 W test "confirm" a 280 W one."""
    gap = abs(other.value - selected.value)
    error = typical_error_for(protocol_of(selected), anchor_id)
    if error is not None and error.decision_grade:
        return gap <= _mdc(selected, other, anchor_id)
    if anchor_id in _HR_ANCHORS:
        return gap <= DISAGREEMENT_BANDS_BPM["moderate"]
    return _fraction(selected, other) <= DISAGREEMENT_BANDS_PERCENT["moderate"]


def _confirmed_since(
    selected: AnchorCandidate, older: AnchorCandidate, others: list[AnchorCandidate], anchor_id: AnchorId
) -> bool:
    """Whether a second trustworthy result confirms the selected level over an older one it
    disagrees with (WORKLOG D174): dated after ``older``, not the selected result itself (at
    least ``MIN_SEPARATION_DAYS`` from it, so the recorded test and its declaration are not
    two results), within the selected result's reach (:func:`_within_reach`), and nearer the
    selected value than the older one (280 W, then 267 W, beside an older 260 W confirms
    nothing)."""
    return any(
        r is not older
        and effective_source_type(r) in _TRUSTWORTHY_SOURCES
        and r.source_date > older.source_date
        and abs((r.source_date - selected.source_date).days) >= MIN_SEPARATION_DAYS
        and _within_reach(selected, r, anchor_id)
        and abs(r.value - selected.value) < abs(r.value - older.value)
        for r in others
    )


_SEVERITY_RANK = {"none": 0, "mild": 1, "moderate": 2, "major": 3}


def _band_level(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> str:
    """How far apart two results are on the method-agnostic bands (``config``): bpm on a
    heart-rate anchor, a fraction of the earlier result on any other (:func:`_reference`)."""
    if anchor_id in _HR_ANCHORS:
        gap, bands = abs(other.value - selected.value), DISAGREEMENT_BANDS_BPM
    else:
        gap, bands = _fraction(selected, other), DISAGREEMENT_BANDS_PERCENT
    return "major" if gap > bands["moderate"] else "moderate" if gap > bands["mild"] else "mild" if gap > 0 else "none"


def _gap(selected: AnchorCandidate, other: AnchorCandidate) -> str:
    """How far ``other`` is from the selected result, in words: bpm on a heart-rate anchor, a
    percentage of the earlier of the two on any other (:func:`_reference`)."""
    if selected.unit == "bpm":
        return f"{abs(other.value - selected.value):.0f} bpm"
    return f"{_fraction(selected, other) * 100:.1f}%"


def _signed(selected: AnchorCandidate, other: AnchorCandidate) -> str:
    """The change from the earlier result to the later one, signed: bpm on a heart-rate anchor,
    a percentage of the earlier result on any other (:func:`_reference`)."""
    earlier = _reference(selected, other)
    later = other if earlier is selected else selected
    if selected.unit == "bpm":
        return f"{later.value - earlier.value:+.0f} bpm"
    return f"{(later.value - earlier.value) / max(abs(earlier.value), 1e-9) * 100:+.1f}%"


def _change(selected: AnchorCandidate, other: AnchorCandidate, *, name_selected: bool = False) -> str:
    """A pair as a change, the earlier result its subject: "<earlier> to <later> is a change of
    +36.0%". A percentage is of the earlier result, so the earlier result is what it is said
    from ("250 W is 36.0 % from the selected 340 W" was false: 250 W is 26.5 % below 340 W;
    review of item 16). ``name_selected`` marks the selected result as such."""
    earlier = _reference(selected, other)
    later = other if earlier is selected else selected

    def named(c: AnchorCandidate) -> str:
        if name_selected and c is selected:
            return f"the selected {c.display_value} {c.display_unit} ({c.source_date.isoformat()})"
        return _result(c)

    return f"{named(earlier)} to {named(later)} is a change of {_signed(selected, other)}"


def _earlier(selected: AnchorCandidate, other: AnchorCandidate) -> str:
    """The result a pair's bar is on, as a reader sees it ("the earlier 250 W")."""
    earlier = _reference(selected, other)
    return f"the earlier {earlier.display_value} {earlier.display_unit}"


def _bar(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> str:
    """The pair's detectable-change bar in the anchor's unit: bpm to one decimal on a heart-rate
    anchor, a percentage of the earlier result on any other (:func:`_reference`)."""
    mdc = _mdc(selected, other, anchor_id)
    if anchor_id in _HR_ANCHORS:
        return f"{mdc:.1f} bpm"
    return f"{mdc / max(abs(_reference(selected, other).value), 1e-9) * 100:.1f}%"


def _same_protocol_note(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> str | None:
    """The note for a same-protocol pair inside the protocol's minimum detectable change, or None
    when the pair is outside it (or the pair has no error term) and the bands judge it.

    The pair scores ``none`` either way (gap 6, D174). What the note may claim depends on the
    error: a measured or literature error says the two agree within the protocol's measurement
    error; a placeholder measured nothing, so the note names the bar the difference is inside
    (the detectable change at the typical error ASSUMED, not the error itself: 12.0 % is inside
    ftp_20min's 13.9 % bar, not inside its assumed 5 %) and says that whether it is test error or
    a change is not known (the science review of 2026-11-28 and the review of its diff: the
    promotion rationale beside it says the same)."""
    protocol = protocol_of(selected)
    mdc = _mdc(selected, other, anchor_id)
    if mdc is None or abs(other.value - selected.value) > mdc:
        return None
    if typical_error_for(protocol, anchor_id).decision_grade:
        return f"a second {protocol} agrees to within the protocol's measurement error"
    return (
        f"a second {protocol} differs by {_gap(selected, other)}, within the {_bar(selected, other, anchor_id)} "
        f"a change from {_earlier(selected, other)} must exceed to be real, at the typical error assumed for "
        f"{protocol} (not measured); whether that is test error or a change is not known"
    )


def _yardstick(selected: AnchorCandidate, other: AnchorCandidate, anchor_id: AnchorId) -> str:
    """What made a major disagreement major, in words. The major band always decides (a
    same-protocol pair inside its detectable-change bar scores none before any band is read), so
    it is named first; a same-protocol pair adds the bar it also cleared, saying what that bar's
    error is: this athlete's measured one, a published one, or one assumed and not measured
    (review of item 16)."""
    band = (
        f"{DISAGREEMENT_BANDS_BPM['moderate']} bpm"
        if anchor_id in _HR_ANCHORS
        else f"{DISAGREEMENT_BANDS_PERCENT['moderate']:.0%}"
    )
    beyond = f"beyond the {band} disagreement band"
    protocol = protocol_of(selected)
    error = typical_error_for(protocol, anchor_id)
    if protocol is None or protocol != protocol_of(other) or error is None:
        return beyond
    bar = f"the {_bar(selected, other, anchor_id)} a change from {_earlier(selected, other)} would need"
    if not error.decision_grade:
        return f"{beyond} (and {bar} at the typical error assumed for {protocol}, not measured)"
    source = "measured" if error.basis == "measured_test_retest" else "published"
    return f"{beyond} (and {bar} at {protocol}'s {source} typical error)"


def _disagreement_against(
    selected: AnchorCandidate, others: list[AnchorCandidate], anchor_id: AnchorId
) -> tuple[str, list[str], AnchorCandidate | None]:
    """Return the worst severity ('major'|'moderate'|'mild'|'none') among trustworthy candidates,
    the notes, and the major result furthest from the selected one (None when none is major).

    **Who is compared.** ``others`` are the candidates selection could have chosen
    (``_filter_candidates``). Of them, only a trustworthy source with no outlier flag counts: a
    possible high outlier the selector did not choose is no more a disagreeing result than it is
    an administration of the repeat-error estimate (``retest._eligible``). And never the selected
    result's own other row (``retest.same_administration``: a recorded test and its declaration),
    and of any other administration held twice, one row (the best ranked).

    **The worst counts, whatever the order** (the science review of 2026-11-28): a mild result
    listed first once masked a moderate one, and the result named beside a major disagreement is
    the furthest of the major ones, so the published words do not depend on candidate order.

    **Gap 6: two administrations of the SAME protocol are a reliability question,
    not a disagreement.** Before this, one flat pair of bands (2 % / 5 %) judged
    both "two runs of `ftp_20min`" and "an `ftp_20min` against an `ftp_ramp`", so a
    spread well inside a 20-minute test's repeat error was reported as *"major
    disagreement between trustworthy sources"* and dropped confidence to LOW —
    which propagates to ``usable_for_zone_setting`` and can strip an athlete's
    zones for a spread the protocol cannot resolve in the first place.

    Two candidates from the same protocol whose difference is inside that
    protocol's minimum detectable change score ``none`` and say so
    (:func:`_same_protocol_note`). Everything else keeps the bands: a genuine method
    difference within one anchor is still disagreement worth surfacing, and is named
    as a method difference rather than left anonymous.

    **WORKLOG D174 (2026-11-25), after the M1 survey and its science review.** A heart-rate
    anchor's same-protocol pair is judged by the protocol's measurement error too (an
    LTHR entry in ``PROTOCOL_TYPICAL_ERROR``); cross-protocol and no-protocol HR pairs keep
    the 3/5 bpm bands. And an OLDER trustworthy result that disagrees majorly stops
    counting once a second result has confirmed the selected level since
    (:func:`_confirmed_since`): the level changed, and two results say so. It is named
    in a note instead. Without such a repeat the disagreement stays major.
    """
    worst = "none"
    notes: list[str] = []
    furthest: AnchorCandidate | None = None
    selected_protocol = protocol_of(selected)
    eligible = [
        o
        for o in others
        if effective_source_type(o) in _TRUSTWORTHY_SOURCES
        and o.outlier_status == OutlierStatus.NONE
        and not same_administration(selected, o)
    ]
    # One row per administration, the one its ranking takes (best ranked, by protocol quality first
    # when its rows agree, E-S173): an earlier test recorded and then declared is one earlier result,
    # never two notes or two disagreements (review of item 16).
    compared: list[AnchorCandidate] = []
    ranked_eligible = sorted(eligible, key=_rank_key)
    for o in ranked_eligible:
        if not any(same_administration(o, kept) for kept in compared):
            compared.append(_ranked_by_quality(o, ranked_eligible))
    for o in compared:
        other_protocol = protocol_of(o)
        if selected_protocol is not None and other_protocol == selected_protocol:
            note = _same_protocol_note(selected, o, anchor_id)
            if note is not None:
                notes.append(note)
                continue
        level = _band_level(selected, o, anchor_id)
        if level == "major" and o.source_date < selected.source_date and _confirmed_since(
            selected, o, compared, anchor_id
        ):
            notes.append(
                f"earlier {source_label(o)} {o.display_value} {o.display_unit} "
                f"({o.source_date.isoformat()}); a repeated result since confirms the change"
            )
            continue
        if selected_protocol is not None and other_protocol is not None and other_protocol != selected_protocol:
            notes.append(
                f"compared across methods ({selected_protocol} vs {other_protocol}), "
                "so part of the spread is method difference rather than test error"
            )
        if _SEVERITY_RANK[level] > _SEVERITY_RANK[worst]:
            worst = level
        if level == "major" and (
            furthest is None or abs(o.value - selected.value) > abs(furthest.value - selected.value)
        ):
            furthest = o
    return worst, notes, furthest


def _result(c: AnchorCandidate) -> str:
    return f"{source_label(c)} {c.display_value} {c.display_unit} ({c.source_date.isoformat()})"


def _disagreeing(selected: AnchorCandidate, other: AnchorCandidate) -> str:
    """The candidate that made a disagreement major, and by how much, in words: the bare
    "major disagreement" named no result, so a fresh test the review passed read as
    contradicted by nothing a reader could find (M1, 2026-11-23)."""
    return _change(selected, other, name_selected=True)


def score_confidence(
    anchor_id: AnchorId,
    selected: AuthoritativeAnchor,
    candidates: list[AnchorCandidate],
    as_of: datetime,
) -> AnchorConfidence:
    limiting: list[str] = []
    disagreeing_results: str | None = None

    if not candidates or selected.selection_status == SelectionStatus.UNSUPPORTED:
        return AnchorConfidence(
            anchor_id=anchor_id,
            confidence_level=ConfidenceLevel.INSUFFICIENT,
            limiting_factors=["no evidence"],
            usable_for_zone_setting=False,
            usable_for_session_targeting=False,
        )
    if selected.selection_status == SelectionStatus.WITHHELD:
        return AnchorConfidence(
            anchor_id=anchor_id,
            confidence_level=ConfidenceLevel.INSUFFICIENT,
            limiting_factors=["all candidates outlier-flagged"],
            usable_for_zone_setting=False,
            usable_for_session_targeting=False,
        )

    # The candidate selection chose, never one re-found by matching its fields (survey C-8), and
    # beside it only what selection could have chosen: a candidate it excludes (another sport's,
    # or a suspected sensor artifact) flags no vendor disagreement, counts as no second source and
    # disagrees with nothing (the science review of 2026-11-28).
    sel_cand = selected.candidate
    others = [c for c in _filter_candidates(candidates) if c is not sel_cand]

    # vendor-disagreement signal (does NOT drop confidence; only annotates)
    if sel_cand is not None and any(
        effective_source_type(o) == CandidateSourceType.VENDOR_ESTIMATE
        and abs(o.value - sel_cand.value) / max(sel_cand.value, 1e-9) > DISAGREEMENT_BANDS_PERCENT["mild"]
        for o in others
    ):
        limiting.append("recent vendor disagreement")

    # disagreement among trustworthy candidates
    if sel_cand is not None:
        trust_disagreement, raw_notes, disagreeing = _disagreement_against(sel_cand, others, anchor_id)
    else:
        trust_disagreement, raw_notes, disagreeing = "none", [], None
    # Their OWN field, not limiting_factors. "A second ftp_20min agrees to within
    # the protocol's measurement error" is news about the evidence, not a limit on
    # it, and filing it under a list of limitations would be the same conflation this
    # gap exists to remove. Deduplicated, order preserved: several candidates can
    # produce one note.
    if sel_cand is not None and (spread := _administration_note(sel_cand, others)) is not None:
        raw_notes.append(spread)
    measurement_notes = list(dict.fromkeys(raw_notes))

    # bands, on the source the selected candidate is trusted as (E-S170)
    selected_source = effective_source_type(sel_cand) if sel_cand is not None else selected.source_type
    if selected_source in _LOW_TRUST_SOURCES:
        level = ConfidenceLevel.LOW
        limiting.append(f"best source is {source_label(sel_cand) if sel_cand is not None else selected_source.value}")
    elif selected.staleness_band == StalenessBand.VERY_STALE:
        level = ConfidenceLevel.LOW
        limiting.append("evidence is very stale")
    elif trust_disagreement == "major":
        level = ConfidenceLevel.LOW
        limiting.append("major disagreement between trustworthy sources")
        if disagreeing is not None:
            limiting.append(_disagreeing(sel_cand, disagreeing))
            disagreeing_results = (
                f"{_change(sel_cand, disagreeing)}, {_yardstick(sel_cand, disagreeing, anchor_id)}"
            )
    elif (
        selected_source
        in (
            CandidateSourceType.LAB_TEST,
            CandidateSourceType.PROTOCOL_TEST,
            CandidateSourceType.RACE_DERIVED,
        )
        and selected.staleness_band == StalenessBand.FRESH
        and trust_disagreement in ("none", "mild")
        and sel_cand is not None
        and sel_cand.protocol_quality in (ProtocolQuality.HIGH, ProtocolQuality.ACCEPTABLE)
    ):
        # Gold-standard sports-science rule: a single fresh, well-conducted lab test,
        # protocol test, or race-derived measurement is sufficient for HIGH confidence —
        # that is the textbook definition of a high-confidence anchor. Multiple
        # corroborating sources are still rewarded (they prevent disagreement-driven
        # downgrades) but are not required.
        level = ConfidenceLevel.HIGH
    else:
        level = ConfidenceLevel.MODERATE
        if selected.staleness_band == StalenessBand.AGING:
            limiting.append("evidence is aging")
        # A second source is another administration the comparison would count: the selected
        # test's own declaration (`retest.same_administration`) is the same result again, and an
        # unchosen possible high outlier disagrees with nothing, so it corroborates nothing.
        if sel_cand is None or not any(
            effective_source_type(c) in _TRUSTWORTHY_SOURCES
            and c.outlier_status == OutlierStatus.NONE
            and not same_administration(sel_cand, c)
            for c in others
        ):
            limiting.append("single-source evidence")
        if sel_cand is not None:
            if sel_cand.protocol_quality == ProtocolQuality.UNKNOWN:
                limiting.append("evidence quality unknown")
            elif sel_cand.protocol_quality == ProtocolQuality.POOR:
                limiting.append("evidence quality is poor")

    usable = (
        level in (ConfidenceLevel.MODERATE, ConfidenceLevel.HIGH)
        and selected.selection_status in SELECTED_STATUSES
        and anchor_id not in HR_MAX_ANCHORS
    )
    return AnchorConfidence(
        anchor_id=anchor_id,
        confidence_level=level,
        limiting_factors=limiting,
        usable_for_zone_setting=usable,
        usable_for_session_targeting=usable,
        measurement_notes=measurement_notes,
        disagreeing_results=disagreeing_results,
    )
