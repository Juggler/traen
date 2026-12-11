from __future__ import annotations

from datetime import date

from traen.analytics.threshold_state.config import (
    DECLARABLE_TEST_PROTOCOLS,
    LOOKBACK_NOTICE_DAYS,
    RETEST_PROTOCOLS,
    STALENESS_BANDS,
    SUBMAX_MODEL_PROTOCOLS,
    TALK_TEST_PROTOCOLS,
    TALK_TEST_RULE,
)
from traen.analytics.threshold_state.formatters import format_change, format_display
from traen.analytics.threshold_state.horizon import LOOKBACK_DAYS
from traen.analytics.threshold_state.measurement import (
    Detectability,
    Worthwhileness,
    change_size,
    interpret_change,
    no_established_repeat_error,
)
from traen.analytics.threshold_state.models import (
    ActionFlag,
    ActionPriority,
    ActionType,
    AnchorConfidence,
    AnchorId,
    AuthoritativeAnchor,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import TRUSTWORTHY_SOURCES
from traen.analytics.threshold_state.vocabulary import anchor_name

_UPPER_BOUNDARY = {
    AnchorId.FTP,
    AnchorId.CRITICAL_POWER,
    AnchorId.THRESHOLD_PACE,
    AnchorId.CRITICAL_SPEED,
    AnchorId.CSS,
}

#: The anchors a retest is due for once stale (medium) or very stale (high): the upper anchors, and
#: since WORKLOG D252 the LT1 anchors on the same bands (E-S245).
_RETEST_ONCE_STALE = _UPPER_BOUNDARY | {AnchorId.LT1_POWER, AnchorId.LT1_PACE, AnchorId.LT1_PACE_SWIM}
#: The anchors a retest is due for once aging (WORKLOG D252): an LTHR (aging past 182 days) never
#: reaches stale inside the 365-day lookback, so without this it was never retested at all (E-S248).
_RETEST_ONCE_AGING = {AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING}

_PRIORITY_RANK = {ActionPriority.LOW: 0, ActionPriority.MEDIUM: 1, ActionPriority.HIGH: 2}


def retest_protocol(a: AuthoritativeAnchor) -> str:
    """The test that measures ``a`` again: its own protocol when that resolves it and is a test, else
    the anchor's default (``config.RETEST_PROTOCOLS``: a carried-over row naming none, or a DFA-alpha1
    reading, D253)."""
    own = a.protocol_id
    if (
        own is not None
        and own not in SUBMAX_MODEL_PROTOCOLS
        and a.anchor_id in DECLARABLE_TEST_PROTOCOLS.get(own, (None, frozenset()))[1]
    ):
        return own
    return RETEST_PROTOCOLS[a.anchor_id]


def _due_retests(a: AuthoritativeAnchor, *, read_day: date | None, leaves_on: date | None) -> list[ActionFlag]:
    """The retests ``a`` is due (WORKLOG D252), one flag per reason, each naming its protocol
    (:func:`retest_protocol`) for :func:`merge_due_retests`:

    - staleness: an upper or LT1 anchor stale (medium) or very stale (high);
    - an LTHR aging (medium), past 182 days: from day 183;
    - the lookback notice (high): the selected result, with nothing newer on file, leaves the
      365-day candidate lookback on ``leaves_on`` (``service`` decides that it has nothing newer),
      said in the ``LOOKBACK_NOTICE_DAYS`` before it. After that day the anchor is not read at all:
      its zones, its load and its class go with it.
    """
    name = anchor_name(a.anchor_id)
    band = a.staleness_band
    protocol = retest_protocol(a)
    when = f" ({a.source_date.isoformat()})" if a.source_date is not None else ""
    out: list[ActionFlag] = []

    def due(priority: ActionPriority, rationale: str) -> None:
        out.append(ActionFlag(
            action_type=ActionType.RETEST_RECOMMENDED, priority=priority, about_anchor=a.anchor_id,
            rationale=rationale, protocol_id=protocol, resolves=[a.anchor_id],
        ))

    if (a.anchor_id in _RETEST_ONCE_STALE and band in (StalenessBand.STALE, StalenessBand.VERY_STALE)) or (
        a.anchor_id in _RETEST_ONCE_AGING
        and band in (StalenessBand.AGING, StalenessBand.STALE, StalenessBand.VERY_STALE)
    ):
        age = (
            f", {(read_day - a.source_date).days} days"
            if read_day is not None and a.source_date is not None else ""
        )
        priority = ActionPriority.HIGH if band is StalenessBand.VERY_STALE else ActionPriority.MEDIUM
        due(priority, f"{name}{when} is {band.value.replace('_', ' ')}{age}")
    if read_day is not None and leaves_on is not None and 0 < (leaves_on - read_day).days <= LOOKBACK_NOTICE_DAYS:
        due(
            ActionPriority.HIGH,
            f"{name}{when} leaves the {LOOKBACK_DAYS}-day lookback on {leaves_on.isoformat()} with nothing newer "
            "on file, and is not read after it",
        )
    return out


def _names(anchors: list[AnchorId]) -> str:
    words = [anchor_name(a) for a in anchors]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


_ANCHOR_ORDER = {a: i for i, a in enumerate(STALENESS_BANDS)}


def merge_due_retests(flags: list[ActionFlag]) -> list[ActionFlag]:
    """One sport's flags with its due retests (those naming a protocol, :func:`_due_retests`) folded
    into ONE flag per protocol, naming every anchor it resolves (WORKLOG D252): threshold pace stale
    and lthr_run aging are one ``threshold_pace_30min``, never two retests of one test. Every other
    flag passes unchanged, in order, ahead of the merged ones.

    Each due anchor goes to the protocol, of those its due retests name, that resolves the most due
    anchors (its own on a tie), so a threshold pace last tested at 20 minutes beside an aging lthr_run
    is one 30-minute test. The merged flag is about the first anchor it names, at the highest
    priority among its reasons, and its rationale is the reasons, then the protocol and what it
    resolves, anchors in ``STALENESS_BANDS`` order (threshold_pace before lthr_run) whichever read
    raised them. A talk test's retest carries ``TALK_TEST_RULE`` after it (WORKLOG D254), so Claude reads how
    to run and declare it before the test, not only in ``test_review``'s refusal after it."""
    due = sorted(
        (f for f in flags if f.protocol_id is not None),
        key=lambda f: _ANCHOR_ORDER.get(f.about_anchor, len(_ANCHOR_ORDER)),
    )
    if not due:
        return flags
    anchors = list(dict.fromkeys(a for f in due for a in f.resolves))
    offered = list(dict.fromkeys(f.protocol_id for f in due))

    def resolves(protocol: str) -> list[AnchorId]:
        return [a for a in anchors if a in DECLARABLE_TEST_PROTOCOLS[protocol][1]]

    chosen: dict[AnchorId, str] = {}
    for f in due:
        for anchor in f.resolves:
            if anchor not in chosen:
                chosen[anchor] = max(
                    (p for p in offered if anchor in DECLARABLE_TEST_PROTOCOLS[p][1]),
                    key=lambda p, own=f.protocol_id: (len(resolves(p)), p == own),
                )
    merged: list[ActionFlag] = []
    for protocol in dict.fromkeys(chosen[a] for a in anchors):
        group = [f for f in due if chosen[f.resolves[0]] == protocol]
        named = list(dict.fromkeys(a for f in group for a in f.resolves))
        reasons = list(dict.fromkeys(f.rationale for f in group))
        merged.append(ActionFlag(
            action_type=ActionType.RETEST_RECOMMENDED,
            priority=max((f.priority for f in group), key=_PRIORITY_RANK.__getitem__),
            about_anchor=named[0],
            rationale=f"{'; '.join(reasons)}: one {protocol} resolves {_names(named)}"
                      + (f". {TALK_TEST_RULE}" if protocol in TALK_TEST_PROTOCOLS else ""),
            protocol_id=protocol,
            resolves=named,
        ))
    return [f for f in flags if f.protocol_id is None] + merged


def _held(a: AuthoritativeAnchor) -> str | None:
    """Why a fresh same-protocol repeat does not call for adopting the new number (too small
    to act on, or not distinguishable from the earlier result), or None when it is a move to
    promote (gap 6).

    This decides ``hold_anchor`` against ``promote_candidate`` and nothing else: zones,
    targets and load are built from the selected ``value`` whatever it says (WP36 dropped
    the rule that kept them on the earlier number).

    **The live gate is the smallest worthwhile change, not the measurement error.** A move
    below it needs no reliability estimate: by definition nobody should act on it, and a
    gain big enough to matter is above it by construction. The measurement-error gate counts
    only when the error was measured (``verdict.decides``); on an engineering placeholder it
    once swallowed a 250 W -> 280 W gain. Its bar is ``_measured_error_pct``, the one the
    promotion rationale states. ``minimum_detectable_change`` is formatted only where
    ``decides`` holds, so a protocol with no entry in ``PROTOCOL_TYPICAL_ERROR``
    (``lt1_power_talk``) cannot raise here.
    """
    if a.value is None or a.superseded_value is None:
        return None
    # Only a repeat of the SAME protocol. A different method landing nearby is a
    # different fact, and the better-evidenced method should still take over.
    if a.protocol_id is None or a.superseded_protocol_id != a.protocol_id:
        return None
    verdict = interpret_change(
        from_value=a.superseded_value,
        to_value=a.value,
        anchor_id=a.anchor_id,
        protocol_id=a.protocol_id,
        measured_error_pct=_measured_error_pct(a),
    )
    if verdict.worthwhileness is Worthwhileness.TRIVIAL:
        return (
            f"a repeat {a.protocol_id} moved {anchor_name(a.anchor_id)} {_size(a)}, "
            f"which is below the {_bar(a, verdict.smallest_worthwhile_change)} worth acting on - too small "
            "to act on, so it does not call for adopting the new number"
        )
    if verdict.decides and verdict.detectability is Detectability.WITHIN_MEASUREMENT_ERROR:
        return (
            f"a repeat {a.protocol_id} moved {anchor_name(a.anchor_id)} {_size(a)}, "
            f"inside the {_bar(a, verdict.minimum_detectable_change)} this protocol's MEASURED repeat "
            "error can distinguish - the two results cannot be told apart"
        )
    return None


def _size(a: AuthoritativeAnchor) -> str:
    """The change from the earlier result in words, in the unit its bar is said in
    (``measurement.change_size``, E-S174)."""
    return change_size(a.anchor_id, a.superseded_value, a.value)


def _bar(a: AuthoritativeAnchor, amount: float) -> str:
    """A bar (a smallest worthwhile or a minimum detectable change, in the anchor's canonical unit)
    in the unit the athlete reads the anchor in: W, bpm, or seconds of pace (``format_change``),
    taken on the earlier result, the one ``interpret_change`` takes it on."""
    base = a.superseded_value
    return format_change(a.anchor_id, base, abs(amount) / max(abs(base), 1e-9), a.unit or "")


def _measured_error_pct(a: AuthoritativeAnchor) -> float | None:
    """This athlete's certified repeat error for the anchor's protocol, or None.

    A spread that is earned, certified matched-condition, and of the protocol being
    repeated (#138). Passing it keeps the hold decision (``_held``) and these
    rationales on ONE bar — a promotion rationale calling the bar an "engineering
    assumption" beside a hold computed from this athlete's measured error would be the
    2026-08-02 review's contradiction, one field over.
    """
    retest = a.retest
    if (
        retest is None
        or not retest.conditions_confirmed
        or retest.observed_typical_error is None
        or retest.protocol_id != a.protocol_id
    ):
        return None
    # The raw fraction, not `observed_spread_pct / 100`: the round trip can land one ulp
    # off, and a change sitting exactly on the measured bar would then be decided differently.
    return retest.observed_typical_error


def _shown(a: AuthoritativeAnchor, value: float) -> str:
    shown, unit = format_display(a.anchor_id, value, a.unit or "")
    return f"{shown} {unit}".strip()


def _promotion_rationale(a: AuthoritativeAnchor) -> str:
    """Say that the new value is already the anchor, and how big the move is when the numbers
    support saying it.

    The flag reports a change that has happened: selection already put the fresh test in
    place, so zones and targets use it. Read as "promote this candidate", it contradicted the
    row beside it, which shows the anchor current at that value (survey of 2026-11-23, M1).
    """
    name = anchor_name(a.anchor_id)
    base = (
        f"{name} is now {_shown(a, a.value)} from a fresh {a.source_type.value}, "
        "and zones and targets already use it"
    )
    if (
        a.protocol_id is None
        or a.superseded_protocol_id != a.protocol_id
        or a.value is None
        or a.superseded_value is None
    ):
        return base
    verdict = interpret_change(
        from_value=a.superseded_value,
        to_value=a.value,
        anchor_id=a.anchor_id,
        protocol_id=a.protocol_id,
        measured_error_pct=_measured_error_pct(a),
    )
    detail = (
        f"{base}; the earlier {a.protocol_id} gave {_shown(a, a.superseded_value)}, "
        f"a change of {_size(a)}"
    )
    if verdict.minimum_detectable_change is None:
        # A valid protocol this table does not cover. Say so rather than implying
        # the move cleared a bar that was never computed. The sentence itself is
        # `no_established_repeat_error`, the one wording of the claim `thresholds`
        # says as `repeat_error: unmeasured` (#247, WORKLOG D247).
        return f"{detail} ({no_established_repeat_error(a.protocol_id)})"
    if verdict.decides:
        return (
            f"{detail}, beyond the {_bar(a, verdict.minimum_detectable_change)} this protocol's "
            "measured repeat error can distinguish"
        )
    return (
        f"{detail}; {a.protocol_id}'s repeat error is not measured, so whether one retest "
        "can confirm a change this size is not known"
    )


def _worthwhile_but_undetectable(a: AuthoritativeAnchor) -> str | None:
    """The rationale when a move would matter but one retest cannot establish it."""
    if (
        a.protocol_id is None
        or a.superseded_protocol_id != a.protocol_id
        or a.value is None
        or a.superseded_value is None
    ):
        return None
    verdict = interpret_change(
        from_value=a.superseded_value,
        to_value=a.value,
        anchor_id=a.anchor_id,
        protocol_id=a.protocol_id,
        measured_error_pct=_measured_error_pct(a),
    )
    if not verdict.decides:
        return None
    if verdict.detectability is not Detectability.WITHIN_MEASUREMENT_ERROR:
        return None
    if verdict.worthwhileness is not Worthwhileness.WORTHWHILE:
        return None
    return (
        f"{anchor_name(a.anchor_id)} moved {_size(a)}, which is worth acting on and "
        f"too small to separate from {a.protocol_id}'s own repeat error - a further "
        "administration is what would settle it. This is not a staleness prompt"
    )


def build_action_flags(
    anchors: list[AuthoritativeAnchor],
    confidence: list[AnchorConfidence],
    *,
    data_gap_sport: str | None = None,
    execution_overshoot_anchors: set[AnchorId] | None = None,
    read_day: date | None = None,
    lookback_leaves: dict[AnchorId, date] | None = None,
) -> list[ActionFlag]:
    """One sport's action flags, per anchor in ``anchors``' order, then the sport's data gap.

    ``data_gap_sport`` is the sport's word when no stored candidate of the sport, of any anchor,
    is dated in the last 120 days (``service.py`` counts them), and None otherwise: a high
    ``data_gap`` flag, about no anchor, then closes the list.

    The due retests (:func:`_due_retests`) are one flag per anchor and reason here, each naming its
    protocol; the published read folds them per protocol (:func:`merge_due_retests`, through
    ``view.action_flag_rows``, after it has chosen which read each anchor's comes from).
    ``read_day`` is the athlete-local day of the read and ``lookback_leaves`` the day each selected
    anchor with nothing newer leaves the lookback (``service``), for the notice.
    """
    out: list[ActionFlag] = []
    conf_by_id = {c.anchor_id: c for c in confidence}

    for a in anchors:
        c = conf_by_id.get(a.anchor_id)
        if c is None or a.value is None:
            continue
        # One hold_anchor (low) per anchor, for moderate+ confidence with no major issue; a
        # same-protocol repeat too small to act on (`_held`, below) says so in its place. No
        # surface publishes a hold (`view.action_flag_rows`): it says there is nothing to do.
        hold = (
            f"current {anchor_name(a.anchor_id)} is supported by {c.confidence_level.value} evidence"
            if a.selection_status == SelectionStatus.AUTHORITATIVE
            and c.confidence_level in (ConfidenceLevel.HIGH, ConfidenceLevel.MODERATE)
            else None
        )
        # retest_recommended when due: staleness, an aging LTHR, the lookback notice (D252)
        out.extend(_due_retests(a, read_day=read_day, leaves_on=(lookback_leaves or {}).get(a.anchor_id)))
        # retest_recommended when executions chronically exceed the anchor's
        # zones (execution_exceeds_zones, signals spec Phase 4) — age-independent:
        # a fresh-but-low anchor still undertrains every session built on it.
        if execution_overshoot_anchors and a.anchor_id in execution_overshoot_anchors:
            out.append(
                ActionFlag(
                    action_type=ActionType.RETEST_RECOMMENDED,
                    priority=ActionPriority.HIGH,
                    about_anchor=a.anchor_id,
                    rationale=(
                        f"execution_exceeds_zones: recent executions chronically beat targets "
                        f"anchored to {anchor_name(a.anchor_id)} — retest before planning another block on it"
                    ),
                )
            )
        # coarse_use_only for provisional + stale/very_stale
        if a.selection_status == SelectionStatus.PROVISIONAL and a.staleness_band in (
            StalenessBand.STALE,
            StalenessBand.VERY_STALE,
        ):
            out.append(
                ActionFlag(
                    action_type=ActionType.COARSE_USE_ONLY,
                    priority=ActionPriority.HIGH,
                    about_anchor=a.anchor_id,
                    rationale=f"{anchor_name(a.anchor_id)} is provisional and {a.staleness_band.value}",
                )
            )
        # promote_candidate: a fresh gold-standard test result is now authoritative AND
        # supersedes prior data. Surface this to the coach so the new value is explicitly
        # adopted into the working plan rather than silently swapped. Prior data is another
        # administration selection chose among (`other_administrations`): counting rows, an
        # athlete's first test, recorded and then declared, read as replacing something, and
        # so did a test beside only a suspected sensor artifact (review of item 16).
        #
        # GAP 6 gates this on the difference being worth acting on and resolvable
        # (`_held`). Every zone boundary and percent-mode session target is built from
        # this value already, whatever the flag says; the flag only tells the coach
        # whether the move deserves adopting into the plan's thinking, and urging that on
        # noise would be advice to chase it. A repeat below the worthwhile change, or
        # inside a measured error, does not call for adopting the new number: hold_anchor.
        #
        # Note what is NOT gated: `usable_for_zone_setting`. An anchor whose retest
        # lands close is CONFIRMED, not bad, and stripping its zones would punish
        # the athlete for producing better evidence. Churn lives in this flag alone.
        #
        # The converse IS gated: the flag reports a new value the pipeline stands behind
        # (`usable_for_zone_setting`, the bar the anchor's `current` status reads). On an
        # anchor the pipeline holds provisional it urged adopting a number the same read
        # said sets nothing (survey of 2026-11-23, M1: a fresh lthr_bike in low confidence).
        if (
            a.selection_status == SelectionStatus.AUTHORITATIVE
            and c.usable_for_zone_setting
            and a.source_type in TRUSTWORTHY_SOURCES
            and a.staleness_band == StalenessBand.FRESH
            and a.other_administrations >= 1
        ):
            confirmation = _held(a)
            if confirmation is not None:
                hold = confirmation
                # The awkward quadrant: the move is big enough to matter and too
                # small for one pair of tests to establish. Neither "adopt" nor
                # "ignore" is the right action — administering the protocol again
                # is, which is what retest_recommended already means. It carries a
                # distinct rationale so it is not mistaken for the staleness case.
                undetectable = _worthwhile_but_undetectable(a)
                if undetectable is not None:
                    out.append(
                        ActionFlag(
                            action_type=ActionType.RETEST_RECOMMENDED,
                            priority=ActionPriority.MEDIUM,
                            about_anchor=a.anchor_id,
                            rationale=undetectable,
                        )
                    )
            else:
                out.append(
                    ActionFlag(
                        action_type=ActionType.PROMOTE_CANDIDATE,
                        priority=ActionPriority.MEDIUM,
                        about_anchor=a.anchor_id,
                        rationale=_promotion_rationale(a),
                    )
                )
        # retest_recommended when a fresh gold-standard result is held LOW only by a major
        # disagreement with another trustworthy result (science review of M1, 2026-11-25):
        # the anchor sets nothing until a repeat says which of the two holds. A fresh
        # gold-standard source rules out the other two LOW branches (low-trust source, very
        # stale), and `disagreeing_results` is set only on that one.
        if (
            a.selection_status == SelectionStatus.AUTHORITATIVE
            and a.source_type in TRUSTWORTHY_SOURCES
            and a.staleness_band == StalenessBand.FRESH
            and c.confidence_level == ConfidenceLevel.LOW
            and c.disagreeing_results
        ):
            out.append(
                ActionFlag(
                    action_type=ActionType.RETEST_RECOMMENDED,
                    priority=ActionPriority.MEDIUM,
                    about_anchor=a.anchor_id,
                    rationale=f"{c.disagreeing_results}; a repeat settles which holds",
                )
            )
        # reject_candidate when selection demoted the chosen candidate as a possible high outlier
        if a.demoted_as_outlier:
            out.append(
                ActionFlag(
                    action_type=ActionType.REJECT_CANDIDATE,
                    priority=ActionPriority.MEDIUM,
                    about_anchor=a.anchor_id,
                    rationale=a.selection_reason,
                )
            )
        if hold is not None:
            out.append(
                ActionFlag(
                    action_type=ActionType.HOLD_ANCHOR,
                    priority=ActionPriority.LOW,
                    about_anchor=a.anchor_id,
                    rationale=hold,
                )
            )

    if data_gap_sport is not None:
        out.append(
            ActionFlag(
                action_type=ActionType.DATA_GAP,
                priority=ActionPriority.HIGH,
                about_anchor=None,
                rationale=f"no candidates in last 120 days for {data_gap_sport}",
            )
        )
    return out
