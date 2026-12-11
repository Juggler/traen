"""Agent-view serialization over the threshold-state pipeline result.

Presentation only: this flattens the sanctioned ``get_threshold_state()`` output
into the token-efficient ``--json`` / MCP envelope. It performs NO value selection
— that stays in the selector pipeline — so it is a safe, reusable boundary the CLI
and the MCP tool share. Every anchor and sport it publishes is named the plan's way
(``threshold_state.vocabulary``: ``lthr_bike``, ``bike``), never the pipeline's.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict

from traen.analytics.estimate_labels import ANCHOR_LABEL_KEYS, labels_for
from traen.analytics.threshold_state.actions import merge_due_retests
from traen.analytics.threshold_state.config import SOURCE_TIER, TALK_TEST_RULE
from traen.analytics.threshold_state.formatters import format_change
from traen.analytics.threshold_state.measurement import (
    MDC_DIFFERENCE_FACTOR,
    SMALLEST_WORTHWHILE_CHANGE,
    typical_error_for,
)
from traen.analytics.threshold_state.models import (
    ActionPriority,
    ActionType,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ConditionFindingStatus,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.status import AnchorStanding, AnchorStatus, sport_standings
from traen.analytics.threshold_state.status import standings as status_standings
from traen.analytics.threshold_state.vocabulary import anchor_for, anchor_name, sport_word
from traen.clock_text import clock_text
from traen.db.models import OutlierStatus, ProtocolQuality
from traen.output import tsv_table


def _alias(sport: AnchorSport) -> str:
    return sport_word(sport)


_QUALITY_RANK = {
    ProtocolQuality.HIGH: 0,
    ProtocolQuality.ACCEPTABLE: 1,
    ProtocolQuality.UNKNOWN: 2,
    ProtocolQuality.POOR: 3,
}


def distinct_evidence(candidates: Iterable) -> list:
    """The candidates with same-day repeats of one value collapsed to one, in input order.

    One test can reach the store twice: the automatic extraction from the recorded session and
    the athlete's reviewed declaration of the same session, or a bare number re-entered beside
    the test it came from. Two rows with the same date and the same displayed value are one
    fact; listing both read as two results (survey of 2026-11-23, M1). The row kept is the
    best-evidenced of them (source tier, then protocol quality, then not outlier-flagged).
    Presentation only: selection still sees every row.
    """
    best: dict[tuple, object] = {}
    order: list[tuple] = []
    for c in candidates:
        key = (c.source_date, c.display_value, c.display_unit)
        kept = best.get(key)
        if kept is None:
            order.append(key)
            best[key] = c
        elif _evidence_rank(c) < _evidence_rank(kept):
            best[key] = c
    return [best[key] for key in order]


def _evidence_rank(c) -> tuple:
    return (
        SOURCE_TIER[c.source_type],
        _QUALITY_RANK.get(c.protocol_quality, 2),
        c.outlier_status is not OutlierStatus.NONE,
    )


def _newer_candidate_notes(a, state) -> list[str]:
    """Non-selected candidates dated on/after the selected evidence, one compact
    line each — so a value the athlete just declared (or a fresh vendor number)
    never vanishes silently behind the selection policy. A same-day row carrying the
    selected value is the selected result again (:func:`distinct_evidence`), not a
    newer one, so it is not named."""
    if a.value is None or a.source_date is None:
        return []
    notes: list[str] = []
    for c in distinct_evidence(state.raw_evidence.candidate_sets.get(a.anchor_id, [])):
        if c.source_date < a.source_date:
            continue
        if (c.source_date, c.display_value, c.display_unit) == (a.source_date, a.display_value, a.display_unit):
            continue  # the selected result, however many rows carry it
        notes.append(
            f"{c.source_type.value} {c.display_value} {c.display_unit} ({c.source_date.isoformat()}) not selected"
        )
    return notes[:3]


def _measurement_block(a, state) -> dict | None:
    """What this anchor's number can and cannot resolve (gap 6), or that its repeat error is unmeasured.

    Reads readiness off the ANCHOR, not off `RawEvidence`: `get_threshold_state` always builds the full internal
    candidate sets to select from, and `select_authoritative` computes the administration count where the
    candidates are (the 2026-08-02 review).

    **Only a measured error earns words** (WORKLOG D247). A protocol's repeat error is measured when it is this
    athlete's own, certified over repeated administrations of the same protocol under matched conditions
    (#138), or a published test-retest term (``decision_grade``). Then the line says, in the unit the athlete
    reads the anchor in (``format_change``): the typical error of one result, the gap a later result must open
    to show a real change (MDC = error x 1.96 x sqrt 2), the change worth acting on and whether one retest can
    confirm it; with what was matched, or the athlete's own spread and what keeps it from deciding, and
    ``to_measure_it``. Every other anchor carries one short field, ``repeat_error``, and no prose:

    - ``unmeasured``: a protocol is on record and its error is a placeholder (every engineering term in
      ``PROTOCOL_TYPICAL_ERROR`` today) or not established (``no_established_repeat_error``: every LT1-family
      protocol). The placeholder's assumed figure, shown "for scale", and the gap it would ask a later result to
      open decided nothing and filled about 0.7 KB per tested anchor (VERIFICATION 9).
    - ``no protocol``: a vendor estimate, a workout-derived number, or a ``protocol_test`` row that names no
      protocol (a carried-over value). Missing uncertainty calibration is not missing provenance (#247), so the
      two stay apart.

    A value with nothing on record answers None.
    """
    if a.value is None:
        return None

    err = typical_error_for(a.protocol_id, a.anchor_id)
    retest = a.retest
    # A certified repeat spread of THIS protocol is this athlete's measured
    # error (#138), and it is what `actions._held` judges by — so the bar
    # printed here is the same one.
    certified = (
        retest.observed_spread_pct / 100.0
        if retest is not None
        and retest.conditions_confirmed
        and retest.observed_spread_pct is not None
        and retest.protocol_id == a.protocol_id
        else None
    )
    if certified is None and not (err is not None and err.decision_grade):
        return {"repeat_error": "unmeasured" if a.protocol_id else "no protocol"}
    error_fraction = certified if certified is not None else err.typical_error_pct
    worthwhile = SMALLEST_WORTHWHILE_CHANGE.get(a.anchor_id)

    def amount(fraction: float) -> str:
        return format_change(a.anchor_id, a.value, fraction, a.unit or "")

    te, mdc = amount(error_fraction), amount(error_fraction * MDC_DIFFERENCE_FACTOR)
    pct = f"{error_fraction * 100:.1f}%"
    whose = (f", this athlete's own over repeated {a.protocol_id} tests" if certified is not None
             else f" for {a.protocol_id}, from published repeat tests")
    parts = [f"typical error {te} ({pct}){whose}; "
             f"a later result would have to differ from this one by more than {mdc} to show a real change"]
    if worthwhile is not None:
        # Sourced for cycling power only (E-S29); on every other anchor the 1 % is an
        # assumption, and the line says so.
        assumed = " (an assumed figure)" if worthwhile.basis == "engineering_placeholder" else ""
        parts.append(
            f"a change worth acting on is {amount(worthwhile.fraction)} ({worthwhile.fraction * 100:g}%)" + assumed
        )
        if worthwhile.fraction < error_fraction * MDC_DIFFERENCE_FACTOR:
            parts.append("one retest cannot confirm a change this small")
    if retest is None or retest.protocol_id is None:
        pass  # no protocol to repeat: `to_measure_it` says what would give one
    elif certified is not None:
        matched = [
            f"{f.axis} {f.detail}" for f in retest.conditions if f.status is ConditionFindingStatus.MATCHED
        ]
        parts.append("matched conditions verified" + (f": {', '.join(matched)}" if matched else ""))
    elif retest.observed_spread_pct is not None:
        # The per-axis findings say WHICH axis, on WHICH administration, keeps
        # an observed spread from deciding.
        blocking = [f"{f.axis} {f.detail}" for f in retest.conditions if f.blocks]
        parts.append(
            f"this athlete's repeat spread {retest.observed_spread_pct:.1f}% over "
            f"{retest.qualifying_administrations} administrations of {retest.protocol_id}"
            " (conditions not verified"
            + (f": {'; '.join(blocking)}" if blocking else "")
            + ", so it decides nothing)"
        )
    else:
        parts.append(
            f"this athlete's own error is not measured yet "
            f"({retest.administrations} {retest.protocol_id} test(s) on record)"
        )
    return {
        "measurement": "; ".join(parts),
        "to_measure_it": list(retest.missing) if retest else [],
    }


def anchor_rows_for(
    sport_enum: AnchorSport,
    state,
    *,
    standings: Mapping[AnchorId, AnchorStanding] | None = None,
    include_unsupported: bool = True,
) -> list[dict]:
    """Flatten ONE SportThresholdState into render()-friendly rows, one per anchor.

    ``status`` is the anchor's one status (``threshold_state.status``: current,
    provisional, stale or unsupported), the same word every tool states it in; a
    ``stale`` anchor's row names the stale evidence on record (its value, source, date
    and band), and nothing prescribes from it. ``standings`` are the statuses from the
    targeting and stale-inclusive passes (``status.standings``); without them they are
    derived from ``state`` alone, which has no stale pass, so an aged-out anchor reads
    unsupported. The other fields: anchor_id, value, unit, display, source_type,
    source_date, staleness, confidence, usable_zones/targeting, selection_reason — plus
    ``newer_candidates`` (present only when a non-selected candidate is at least as fresh
    as the one the row names).
    """
    standings = standings if standings is not None else sport_standings(sport_enum, state, None)
    conf_by_id = {c.anchor_id: c for c in state.confidence.per_anchor}
    rows: list[dict] = []
    for targeting in state.interpretation.authoritative_anchors:
        standing = standings.get(targeting.anchor_id)
        status = standing.status if standing is not None else AnchorStatus.UNSUPPORTED
        if not include_unsupported and status is AnchorStatus.UNSUPPORTED:
            continue
        stale = status is AnchorStatus.STALE
        a = standing.anchor if stale else targeting
        c = standing.confidence if stale else conf_by_id.get(targeting.anchor_id)
        # Nothing prescribes from a stale anchor, whatever its evidence once earned.
        usable_zones = bool(c and c.usable_for_zone_setting and not stale)
        usable_targeting = bool(c and c.usable_for_session_targeting and not stale)
        row = {
            "sport": _alias(sport_enum),
            "anchor_id": anchor_name(a.anchor_id),
            "status": status.value,
            # Full precision: 3.846 m/s is 4:20/km; rounding to 3.8 moves the
            # pace ~9 s/km. Display strings carry the rounded human form.
            "value": round(a.value, 3) if a.value is not None else "",
            "unit": a.unit or "",
            "display": a.display_value or "",
            "source_type": a.source_type.value if a.source_type else "",
            "source_date": a.source_date.isoformat() if a.source_date else "",
            "staleness": a.staleness_band.value if a.staleness_band else "",
            "confidence": c.confidence_level.value if c else "",
            "limiting_factors": c.limiting_factors if c else [],
            # Kept out of limiting_factors on purpose (gap 6): "a second ftp_20min
            # differs by 4.0%, within the 13.9% a change from the earlier 250 W must exceed to be
            # real" limits nothing.
            "measurement_notes": c.measurement_notes if c else [],
            "usable_zones": str(usable_zones).lower() if c else "",
            "usable_targeting": str(usable_targeting).lower() if c else "",
            "selection_reason": a.selection_reason,
        }
        # A stale anchor's fresher, non-selected number (a bare declaration since the test)
        # is named beside it: from the candidates when the read carried them, else from the
        # targeting pass's own selection.
        newer = _newer_candidate_notes(a, state) or ([standing.unselected] if stale and standing.unselected else [])
        if newer:
            row["newer_candidates"] = newer
        measurement = _measurement_block(a, state)
        if measurement and "repeat_error" in measurement:
            row["repeat_error"] = measurement["repeat_error"]
        elif measurement:
            # A compact line, not a nested object: `render`'s human path stringifies
            # whatever a cell holds, so a dict here would print as a Python repr and
            # make a rendered table unreadable. The structured numbers stay
            # reachable through the pure functions for anyone who wants them.
            row["measurement"] = measurement["measurement"]
            if measurement["to_measure_it"]:
                row["to_measure_it"] = measurement["to_measure_it"]
        rows.append(row)
    return rows


def overall_confidence(result) -> list[str]:
    """Per-sport `sport: level` overall-confidence lines."""
    return [
        f"{_alias(sport_enum)}: {state.confidence.overall_confidence.value}"
        for sport_enum, state in result.sport_states.items()
    ]


def use_case_recommendations(result) -> list[dict]:
    """Recommended anchor per use-case, across sports."""
    recs: list[dict] = []
    for sport_enum, state in result.sport_states.items():
        for uc in state.interpretation.recommended_anchor_by_use_case:
            recs.append(
                {
                    "sport": _alias(sport_enum),
                    "use_case": uc.use_case,
                    "recommended_anchor": anchor_name(uc.recommended_anchor) if uc.recommended_anchor else None,
                    "rationale": uc.rationale,
                }
            )
    return recs


def agent_view(result, standings: Mapping[AnchorId, AnchorStanding] | None = None) -> dict:
    """The token-efficient `--json` / MCP envelope over the threshold state.

    Every anchor's row carries its one status (:func:`anchor_rows_for`); the anchors
    whose status is ``unsupported`` — nothing on record the pipeline can select — are
    collapsed into a per-sport ``unsupported`` name list instead of full empty rows:
    same information, a fraction of the tokens. ``standings`` as in
    :func:`anchor_rows_for`.
    """
    standings = standings if standings is not None else status_standings(result, None)
    anchors: list[dict] = []
    unsupported: dict[str, list[str]] = {}
    for sport_enum, state in result.sport_states.items():
        anchors.extend(anchor_rows_for(sport_enum, state, standings=standings, include_unsupported=False))
        missing = [
            anchor_name(a.anchor_id)
            for a in state.interpretation.authoritative_anchors
            if (standing := standings.get(a.anchor_id)) is None or standing.status is AnchorStatus.UNSUPPORTED
        ]
        if missing:
            unsupported[_alias(sport_enum)] = missing
    view = {
        "anchors": anchors,
        "overall_confidence": overall_confidence(result),
        "use_case_recommendations": use_case_recommendations(result),
    }
    if unsupported:
        view["unsupported"] = unsupported
    labels = anchor_labels(anchors)
    if labels:
        view["labels"] = labels
    return view


def anchor_labels(rows: list[dict]) -> dict[str, str]:
    """What FTP and CSS ARE, for the ones these rows carry a value for (G5, card 14):
    once per read, keyed by ``anchor_id``, from ``traen.analytics.estimate_labels``."""
    present = {row["anchor_id"] for row in rows if row.get("value") != ""}
    return labels_for(key for key in ANCHOR_LABEL_KEYS if key in present)


_PRIORITY_ORDER = {ActionPriority.HIGH: 0, ActionPriority.MEDIUM: 1, ActionPriority.LOW: 2}


def _flag_row(sport_enum: AnchorSport, flag) -> dict:
    return {
        "sport": _alias(sport_enum),
        "type": flag.action_type.value,
        "anchor": anchor_name(flag.about_anchor) if flag.about_anchor is not None else None,
        "priority": flag.priority.value,
        "rationale": flag.rationale,
    }


def action_flag_rows(result, stale_result=None) -> list[dict]:
    """The pipeline's action flags, most urgent first — every type but ``hold_anchor``.

    ``build_action_flags`` computes them on every read (``service.py``) and the agent
    view never published them, so a retest the execution overshoot called for reached
    nobody (MCP pivot WP4). ``hold_anchor`` says there is nothing to do, which is what
    an absent flag already says.

    ``stale_result`` is the same read with stale candidates admitted. The targeting
    read drops a stale candidate before selection, so an anchor whose only evidence has
    aged out reads as unsupported and its staleness retest is never computed there.
    From the stale read, then, the ``retest_recommended`` of exactly the anchors the
    targeting read has no AUTHORITATIVE value for — with what is on file, so "retest"
    names the result it would replace. Nothing else is taken from it: its selection is
    not the one zones and targets use.

    Authoritative, not merely valued: a fresh bare number ("my FTP is 262") selects as a
    provisional ``manual_entry`` that sets nothing, and counting it as present hid the
    retest of the aged-out test it cannot replace (WP4 review, F4). A provisional
    selection raises no flag of its own here — no hold, and no staleness retest while it
    is fresh — so admitting the stale pass's retest beside it duplicates nothing.

    The due retests of a sport, from either read, are then one row per protocol naming every
    anchor it resolves (``actions.merge_due_retests``, WORKLOG D252), each with what is on file
    for the anchors the stale read gave it.
    """
    flags: dict[AnchorSport, list] = {}
    on_file: dict[tuple[AnchorSport, AnchorId], str] = {}
    for sport_enum, state in result.sport_states.items():
        flags.setdefault(sport_enum, []).extend(
            flag for flag in state.interpretation.action_flags if flag.action_type is not ActionType.HOLD_ANCHOR
        )
    if stale_result is not None:
        current = {
            (sport_enum, anchor.anchor_id)
            for sport_enum, state in result.sport_states.items()
            for anchor in state.interpretation.authoritative_anchors
            if anchor.value is not None and anchor.selection_status is SelectionStatus.AUTHORITATIVE
        }
        for sport_enum, state in stale_result.sport_states.items():
            selected = {anchor.anchor_id: anchor for anchor in state.interpretation.authoritative_anchors}
            for flag in state.interpretation.action_flags:
                anchor = selected.get(flag.about_anchor)
                if (
                    flag.action_type is not ActionType.RETEST_RECOMMENDED
                    or anchor is None
                    or anchor.value is None
                    or (sport_enum, anchor.anchor_id) in current
                    or anchor.staleness_band not in (StalenessBand.STALE, StalenessBand.VERY_STALE)
                ):
                    continue
                flags.setdefault(sport_enum, []).append(flag)
                on_file[(sport_enum, anchor.anchor_id)] = (
                    f"{anchor.display_value} {anchor.display_unit or ''}".rstrip()
                    + f" ({anchor.source_type.value if anchor.source_type else 'unknown'}, "
                    f"{anchor.source_date.isoformat() if anchor.source_date else 'undated'})"
                )
    rows = []
    for sport_enum, sport_flags in flags.items():
        for flag in merge_due_retests(sport_flags):
            row = _flag_row(sport_enum, flag)
            filed = [(a, on_file[(sport_enum, a)]) for a in flag.resolves if (sport_enum, a) in on_file]
            if filed:
                row["on_file"] = (
                    filed[0][1] if len(filed) == 1 else "; ".join(f"{anchor_name(a)} {text}" for a, text in filed)
                )
            rows.append(row)
    rows.sort(key=lambda row: _PRIORITY_ORDER[ActionPriority(row["priority"])])
    return _talk_rule_once(rows)


#: What a later talk retest of the same read says in place of the rule (both LT1s can be due at once).
TALK_RULE_AGAIN = "; the talk-test rule as above"


def _talk_rule_once(rows: list[dict]) -> list[dict]:
    """``TALK_TEST_RULE`` once per read, on the first talk retest (``actions.merge_due_retests``
    appends it per sport, so a due bike and run LT1 would print it twice)."""
    tail, told = f". {TALK_TEST_RULE}", False
    for row in rows:
        if row["rationale"].endswith(tail):
            if told:
                row["rationale"] = row["rationale"][: -len(tail)] + TALK_RULE_AGAIN
            told = True
    return rows


#: The anchors a session's intensity target may name (``targets.intensity.of``, the
#: prescription models' vocabulary), in display order. Each owns one served zone system;
#: ``traen.intensity_resolver.anchor_zone_key`` says which. A test holds this to
#: the prescription models' own Literal.
TARGET_ANCHORS: tuple[str, ...] = ("ftp", "lthr_bike", "threshold_pace", "lthr_run", "css")


class ServedBand(BaseModel):
    """One zone of a served system: its name and its bounds as fractions of the anchor."""

    model_config = ConfigDict(frozen=True)

    name: str
    #: 0 for the bottom zone.
    lower: float
    #: None for the open top zone.
    upper: float | None


class ServedZoneSystem(BaseModel):
    """One served zone system a session target names (``targets.intensity.of``)."""

    model_config = ConfigDict(frozen=True)

    #: The target anchor (:data:`TARGET_ANCHORS`).
    of: str
    sport: str
    metric: str
    #: The anchor value that sets the system's zones today, in its canonical unit (W, bpm,
    #: m/s); None when the pipeline stands behind no anchor for zones.
    threshold: float | None
    #: Low to high. Half-open, ``[lower, upper)``, as the resolver reads them; a pace
    #: system's fractions are of threshold SPEED.
    bands: tuple[ServedBand, ...]


def served_zone_systems(training_zones: Mapping, sports: Iterable[str]) -> list[ServedZoneSystem]:
    """The served zone systems a session target names, one per target anchor of ``sports``,
    in :data:`TARGET_ANCHORS` order — the ONE place they are read for a reader: ``thresholds``
    publishes them (:func:`served_zone_rows`) and the overview prints them (its section 2).

    These are the zones plan validation accepts (``TARGET_ZONE_UNKNOWN`` checks a
    target's zone against them) and the bounds a written session's minutes and load are
    derived against: traen has no other zones. ``training_zones`` is
    ``zones_view.get_current_training_zones``: a system whose anchor is usable carries it
    as ``threshold``; one without keeps its names and fractions, which
    a zone target may still name, but there is no number behind them.
    """
    from traen.intensity_domains import served_zones
    from traen.intensity_resolver import anchor_zone_key

    anchored = {
        (str(getattr(sport, "value", sport)), str(getattr(metric, "value", metric))): zones
        for (sport, metric), zones in training_zones.items()
    }
    wanted = set(sports)
    systems: list[ServedZoneSystem] = []
    for of in TARGET_ANCHORS:
        key = anchor_zone_key(of)
        sport, metric = key
        if sport not in wanted:
            continue
        zones = anchored.get(key)
        systems.append(ServedZoneSystem(
            of=of,
            sport=sport,
            metric=metric,
            threshold=float(zones.threshold_value) if zones is not None else None,
            bands=tuple(
                ServedBand(
                    name=str(band["name"]),
                    lower=float(band["lower"] or 0.0),
                    upper=None if band["upper"] is None else float(band["upper"]),
                )
                for band in served_zones(key, {key: zones.zones} if zones is not None else None)
            ),
        ))
    return systems


#: The LT1 a served system names beside its zones (D247): the bike power zones' and the run pace zones'.
LT1_OF: dict[str, tuple[AnchorId, AnchorId]] = {
    "ftp": (AnchorId.LT1_POWER, AnchorId.LTHR_CYCLING),
    "threshold_pace": (AnchorId.LT1_PACE, AnchorId.LTHR_RUNNING),
}


def lt1_source(standing: AnchorStanding) -> str:
    """The word for where an LT1 came from: its protocol's test (``talk``, ``dfa``), a lab test, else its source
    type (``lt1_power_talk`` -> ``talk``)."""
    a = standing.anchor
    protocol = (a.protocol_id or "") if a is not None else ""
    if protocol.startswith(("lt1_power_", "lt1_pace_")):
        return protocol.rsplit("_", 1)[-1]
    source = a.source_type if a is not None else None
    return "lab" if source is CandidateSourceType.LAB_TEST else (source.value if source is not None else "unknown")


def _lt1_text(system: ServedZoneSystem, standing: AnchorStanding, lthr: AnchorStanding | None,
              stage_hr: int | None) -> str:
    """``lt1_power 186 W (talk test 2026-09-14; stage mean HR 131 bpm, 0.74 of lthr_bike) sits in Z2 160-215 W``:
    a current LT1 with its source, the mean heart rate of the stage it was declared from where its recording holds one
    (``analytics.lt1_stage``) and its share of the sport's current LTHR, and the served zone its value sits in.
    Shown beside the zones, never a bound of them (the low/mid edge stays the zone table's, E-S205)."""
    a = standing.anchor
    source = {"talk": "talk test", "dfa": "DFA-alpha1 test"}.get(word := lt1_source(standing), f"{word} value")
    day = a.source_date.isoformat() if a.source_date is not None else "undated"
    if stage_hr is None:
        hr = "stage mean HR not recorded"
    else:
        hr = f"stage mean HR {stage_hr} bpm"
        if lthr is not None and lthr.status is AnchorStatus.CURRENT and lthr.anchor is not None and lthr.anchor.value:
            hr += f", {stage_hr / lthr.anchor.value:.2f} of {lthr.name}"
    text = f"{standing.name} {standing.display} ({source} {day}; {hr})"
    if system.threshold and a.value:
        fraction = a.value / system.threshold
        band = next((b for b in system.bands
                     if fraction >= b.lower and (b.upper is None or fraction < b.upper)), None)
        if band is not None:
            bounds = _bounds_text(system.sport, system.metric, band.lower, band.upper, system.threshold)
            text += f" sits in {band.name} {bounds}"
    return text


def served_zone_rows(
    training_zones: Mapping,
    sports: Iterable[str],
    standings: Mapping[AnchorId, AnchorStanding] | None = None,
    stage_hr: Mapping[AnchorId, int | None] | None = None,
) -> list[dict]:
    """:func:`served_zone_systems` as ``thresholds`` publishes them: per system its anchor
    and a TSV of each zone's name, percent of the anchor and, where an anchor sets the
    zones, absolute bounds (a pace zone's lower bound is the slower pace).

    A system with no anchor carries ``no_bounds``: its anchor's one status (``standings``,
    as :func:`anchor_rows_for` takes them), so a null anchor beside a provisional or stale
    value on the anchor list reads as the same fact the overview prints, "reference only"
    (M1, 2026-11-23).

    The bike power and run pace systems name a current LT1 beside their zones (``lt1``,
    :func:`_lt1_text`, D247; ``stage_hr``: each LT1's stage heart rate, ``analytics.lt1_stage``)."""
    rows: list[dict] = []
    for system in served_zone_systems(training_zones, sports):
        sport, metric, threshold = system.sport, system.metric, system.threshold
        row = {
            "of": system.of,
            "sport": sport,
            "metric": metric,
            "anchor": _anchor_text(sport, metric, threshold) if threshold is not None else None,
            "bands": tsv_table(
                [
                    {
                        "zone": band.name,
                        "pct": _pct_text(band.lower, band.upper),
                        "bounds": (
                            _bounds_text(sport, metric, band.lower, band.upper, threshold)
                            if threshold is not None
                            else None
                        ),
                    }
                    for band in system.bands
                ],
                columns=["zone", "pct", "bounds"] if threshold is not None else ["zone", "pct"],
            ),
        }
        if threshold is None and standings is not None:
            row["no_bounds"] = _no_bounds_reason(system.of, standings.get(anchor_for(system.of)))
        lt1_id, lthr_id = LT1_OF.get(system.of, (None, None))
        lt1 = (standings or {}).get(lt1_id) if lt1_id is not None else None
        if lt1 is not None and lt1.status is AnchorStatus.CURRENT and lt1.anchor is not None and lt1.display:
            row["lt1"] = _lt1_text(system, lt1, (standings or {}).get(lthr_id), (stage_hr or {}).get(lt1_id))
        rows.append(row)
    return rows


def _no_bounds_reason(of: str, standing: AnchorStanding | None) -> str:
    """Why a served system has no bounds, in its anchor's one status."""
    if standing is None or standing.status is AnchorStatus.UNSUPPORTED or standing.display is None:
        return f"no {of} on record"
    return f"{of} is {standing.status.value} ({standing.display}): reference only, the pipeline sets no zones from it"


def _pace_text(sport: str, speed: float) -> str:
    """A speed in m/s as the pace an athlete reads: per km on the run, per 100 m in the pool."""
    return f"{clock_text(1000.0 / speed)}/km" if sport == "run" else f"{clock_text(100.0 / speed)}/100m"


def _anchor_text(sport: str, metric: str, value: float) -> str:
    if metric == "pace":
        return _pace_text(sport, value)
    return f"{round(value)} {'W' if metric == 'power' else 'bpm'}"


def _pct_text(lower: float, upper: float | None) -> str:
    if not lower:
        return f"<{upper * 100:g}%" if upper is not None else "any"
    if upper is None:
        return f">={lower * 100:g}%"
    return f"{lower * 100:g}-{upper * 100:g}%"


def _bounds_text(sport: str, metric: str, lower: float, upper: float | None, threshold: float) -> str:
    """One band's absolute bounds: watts or beats, or the paces at its two speeds."""
    if metric == "pace":
        if not lower:
            return f"slower than {_pace_text(sport, upper * threshold)}" if upper is not None else "any"
        if upper is None:
            return f"faster than {_pace_text(sport, lower * threshold)}"
        slow, fast = _pace_text(sport, lower * threshold), _pace_text(sport, upper * threshold)
        return f"{slow.split('/')[0]}-{fast}"
    unit = "W" if metric == "power" else "bpm"
    if not lower:
        return f"<{round(upper * threshold)} {unit}" if upper is not None else "any"
    if upper is None:
        return f">={round(lower * threshold)} {unit}"
    return f"{round(lower * threshold)}-{round(upper * threshold)} {unit}"
