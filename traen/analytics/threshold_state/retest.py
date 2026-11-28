"""What it would take to measure THIS athlete's test error (gap 6), and whether the
conditions were matched when it was (#138).

Every number in ``measurement.py`` is literature-derived or an engineering
placeholder, because **nothing in this archive has been tested twice**. This module
is the route out of that: it reports how close an anchor is to supporting a
within-athlete typical error, computes one the moment the schedule is met, and
certifies it against the conditions each administration RECORDED on its
candidate's ``evidence_ref`` — the certification used to be hard-wired False
because nothing recorded a condition to check.

It is pure — it reads the candidate list the service already loaded and opens no
session — and it invents no scheduling vocabulary. The conditions below are the
served ``zones-and-testing`` doctrine's own numbers, reused rather than forked;
gap 4 invented ``cp_3min``/``cp_5min`` while the skill already named
``cp_multi_trial`` and had to unpick it.

**The matched-condition rule.** Over the qualifying run, every axis of
``RetestConditions`` must be known on every administration and equal across them
(``not_applicable`` is a known non-fact and satisfies it). An axis unknown on any
administration, or differing between two, leaves the spread an OBSERVATION that
decides nothing, and the finding names the axis and the administration by date.
Temperature is reported as a span and never matched: gap 13 ships no cutoff for
"similar weather", and a constant that decides only whether a sentence prints
still decides. Course is never derived, so an outdoor battery stays uncertified
until the athlete declares one — "same setting" is not "same course".

**What the count is today: zero.** No protocol in the live store has been
administered more than once for one anchor, so ``observed_typical_error_pct`` is
None everywhere. The computing path is not dead code — a fixture exercises it —
but a reader must not mistake its existence for evidence that it has ever run.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date

from pydantic import ValidationError

from traen.analytics.environment import summarise_series_conditions
from traen.analytics.threshold_state.models import (
    CONDITION_AXES,
    AnchorCandidate,
    AnchorId,
    ConditionAbsence,
    ConditionFinding,
    ConditionFindingStatus,
    RetestConditions,
)
from traen.db.models import CandidateSourceType, OutlierStatus, ProtocolQuality

#: The anchors whose tests are swum, the only ones a pool length applies to.
_SWIM_ANCHORS = frozenset({AnchorId.CSS, AnchorId.LT1_PACE_SWIM})

__all__ = [
    "MIN_ADMINISTRATIONS_FOR_TERM",
    "MIN_SEPARATION_DAYS",
    "MAX_SEPARATION_DAYS",
    "RetestReadiness",
    "condition_findings",
    "conditions_of",
    "effective_source_type",
    "protocol_of",
    "retest_readiness",
    "same_administration",
    "source_label",
]

#: MATHEMATICAL, not a preference. Two administrations give exactly ONE difference, and one
#: number has no dispersion: any "spread" computed from it is that difference
#: wearing a statistic's clothes. Three is the smallest set from which a
#: within-athlete variability estimate can be computed at all.
MIN_ADMINISTRATIONS_FOR_TERM = 3

#: DOCTRINE-DERIVED. ``zones-and-testing`` requires at least 48 h between trial
#: efforts, so an administration inside that window is carrying the previous one's
#: fatigue and is not an independent measurement.
MIN_SEPARATION_DAYS = 2

#: DOCTRINE-DERIVED, REUSED FOR A DIFFERENT PURPOSE — and that is worth stating.
#: The skill spreads a multi-trial battery over a 7-10 day window so fitness does
#: not drift between trials of ONE determination. A test-retest error estimate
#: needs the same property for a different reason: it assumes the underlying
#: quantity did not move between administrations. In a training athlete that is
#: only ever approximately true, which is a limitation of the estimate rather than
#: something this bound fixes.
MAX_SEPARATION_DAYS = 10


@dataclass(frozen=True)
class RetestReadiness:
    """How close one anchor is to supporting a measured, athlete-specific error."""

    anchor_id: AnchorId
    protocol_id: str | None
    administrations: int
    qualifying_administrations: int
    #: Whether the matched-condition requirement was VERIFIED over the qualifying
    #: run (every axis known and equal on every administration), as opposed to
    #: merely required in the instructions. The 2026-08-02 review caught the
    #: first cut awarding a "matched-condition" term while checking only dates;
    #: this is now computed from the conditions each candidate recorded (#138),
    #: and ``condition_findings`` says per axis why it is or is not True. Until
    #: it is True the spread below is an observation, not a certified
    #: repeatability figure, and it decides nothing.
    conditions_confirmed: bool
    observed_typical_error_pct: float | None
    observed_values: tuple[float, ...]
    missing: tuple[str, ...]
    condition_findings: tuple[ConditionFinding, ...] = ()
    what_this_is_about: str = (
        "The spread across repeat administrations of ONE protocol by THIS athlete, under the "
        "matched test conditions retest readiness already checks. It is the only quantity here "
        "that would be this athlete's own measurement error rather than a literature value from "
        "another group. It is not a trend: a change in fitness between administrations inflates "
        "it, which is why the administrations must sit inside one short window."
    )


def protocol_of(candidate: AnchorCandidate) -> str | None:
    """The test protocol behind a candidate, if it names one.

    Both write paths record it in the same place: the automatic FIT extraction in
    ``candidates.py`` and the declared path in ``declare.py`` each put
    ``test_protocol_id`` into ``evidence_ref``. A ``workout_derived`` or
    ``vendor_estimate`` row has none, and that is a real answer (gap 6).
    """
    ref = candidate.evidence_ref
    if not isinstance(ref, dict):
        return None
    protocol_id = ref.get("test_protocol_id")
    return protocol_id if isinstance(protocol_id, str) else None


def _protocol_not_recorded(candidate) -> bool:
    return candidate.source_type == CandidateSourceType.PROTOCOL_TEST and protocol_of(candidate) is None


def effective_source_type(candidate) -> CandidateSourceType:
    """The source a candidate is trusted as: its own, except a ``protocol_test`` that names no
    protocol (:func:`protocol_of` is None), which reads as a ``manual_entry`` (E-S170).

    Such a row is a number carried over or declared without the test behind it (a re-dated
    backfill, say), so it is evidence of a bare statement and no more. It is the source every
    decision reads: the selector's rank, status, trust, disagreement and corroboration, the
    outlier cap, whether it holds the provisional LTHR off, and the action flags. The stored row
    keeps its ``protocol_test``, and a reader shows it as such, labelled (:func:`source_label`).
    Takes any row with ``source_type`` and ``evidence_ref`` (a candidate or a stored row)."""
    if _protocol_not_recorded(candidate):
        return CandidateSourceType.MANUAL_ENTRY
    return candidate.source_type


def source_label(candidate) -> str:
    """A candidate's source as a reader sees it: the stored source, with "(protocol not
    recorded)" after a ``protocol_test`` that names no protocol (:func:`effective_source_type`)."""
    if _protocol_not_recorded(candidate):
        return f"{candidate.source_type.value} (protocol not recorded)"
    return candidate.source_type.value


def same_administration(a: AnchorCandidate, b: AnchorCandidate) -> bool:
    """Whether two candidates are one administration of one test: the same protocol, fewer than
    ``MIN_SEPARATION_DAYS`` apart. The store holds a prescribed test twice, the automatic
    extraction from the recording and the athlete's reviewed declaration of it, and the two are
    one result: never what one supersedes, nor a second result that agrees or disagrees with
    it, nor a second source (``selector``; survey C-2, the science review of 2026-11-28).

    Two different protocols are never one administration however close they are (a Saturday
    ramp beside a Sunday 20-minute test is the most informative comparison there is), and a
    candidate naming no protocol is one only with itself.
    """
    protocol = protocol_of(a)
    return (
        protocol is not None
        and protocol == protocol_of(b)
        and abs((a.source_date - b.source_date).days) < MIN_SEPARATION_DAYS
    )


def conditions_of(candidate: AnchorCandidate) -> RetestConditions:
    """The block a candidate carries, or every axis unknown when it carries none.

    A candidate stored before #138 has no block; one whose block does not parse is
    read the same way rather than taking the threshold read down — the finding then
    says "not recorded", which is what a reader can act on.
    """
    ref = candidate.evidence_ref
    block = ref.get("conditions") if isinstance(ref, dict) else None
    if not isinstance(block, dict):
        return RetestConditions.unrecorded()
    try:
        return RetestConditions.model_validate(block)
    except ValidationError:
        return RetestConditions.unrecorded()


def _eligible(c: AnchorCandidate) -> bool:
    """Whether a candidate may enter a repeatability estimate. The review found the first cut
    counting anything with a matching protocol id: an outlier-flagged row, a wrong-sport row or a
    poor-quality row would all have widened the spread and made the athlete look less repeatable
    than they are. The environmental conditions are checked separately, per axis, over the run
    that qualifies on dates (:func:`condition_findings`)."""
    return (
        c.sport_specificity_ok
        and c.outlier_status == OutlierStatus.NONE
        and c.protocol_quality != ProtocolQuality.POOR
    )


def _dominant_protocol(candidates: list[AnchorCandidate]) -> str | None:
    """Of the protocols the candidates name, the one with the most eligible administrations (the
    closest to earning a term), counted by day: a recorded test and its declaration are two rows
    of one administration (survey C-12). Ties broken by name, so the answer is deterministic."""
    named = {protocol for c in candidates if (protocol := protocol_of(c))}
    if not named:
        return None
    days: dict[str, set[date]] = {protocol: set() for protocol in named}
    for c in candidates:
        if (protocol := protocol_of(c)) and _eligible(c):
            days[protocol].add(c.source_date)
    return min(named, key=lambda protocol: (-len(days[protocol]), protocol))


def _qualifying_run(candidates: list[AnchorCandidate]) -> list[AnchorCandidate]:
    """The longest run of administrations that all sit inside one valid window.

    Both conditions apply: consecutive administrations at least
    ``MIN_SEPARATION_DAYS`` apart (independence), and the whole run inside
    ``MAX_SEPARATION_DAYS`` (the quantity has not moved).

    Of equally long runs the most recent one: it is the one the current anchor
    belongs to, and the conditions it reports name the latest administrations, not
    a superseded test months earlier (survey of 2026-11-23, M1).
    """
    ordered = sorted(candidates, key=lambda c: c.source_date)
    best: list[AnchorCandidate] = []
    for start in range(len(ordered)):
        run = [ordered[start]]
        for nxt in ordered[start + 1 :]:
            if (nxt.source_date - run[-1].source_date).days < MIN_SEPARATION_DAYS:
                continue  # too close to the previous kept administration
            if (nxt.source_date - run[0].source_date).days > MAX_SEPARATION_DAYS:
                break
            run.append(nxt)
        if len(run) >= len(best):
            best = run
    return best


_AXIS_LABEL = {
    "setting": "setting",
    "pool_length_m": "pool length",
    "device": "recording device",
    "course": "course",
}
_ABSENCE_LABEL = {
    ConditionAbsence.NOT_RECORDED: "not recorded",
    ConditionAbsence.NOT_DECLARED: "not declared",
    ConditionAbsence.NOT_APPLICABLE: "not applicable",
}


def _dates(days: list[date]) -> str:
    return ", ".join(d.isoformat() for d in days)


def _shown(axis: str, value: object) -> str:
    return f"{value:g} m" if axis == "pool_length_m" else str(value)


def condition_findings(run: list[AnchorCandidate], *, swim: bool = True) -> tuple[ConditionFinding, ...]:
    """One finding per axis over a run of administrations, plus temperature as a span.

    An axis is MATCHED when every administration carries the same value,
    NOT_APPLICABLE when none of them could have one, UNKNOWN when any
    administration lacks it for a reason other than not-applicable (named, with
    its date), and DIFFERS when two administrations carry different values (both
    named). Only the last two block a certification.

    ``swim`` False (a bike or run anchor) leaves the pool length out: it applies to
    no administration of such an anchor, and a candidate stored with every axis
    unrecorded had it asking a cyclist for a pool length (M1, 2026-11-23).
    """
    if not run:
        return ()
    blocks = [(c.source_date, conditions_of(c)) for c in sorted(run, key=lambda c: c.source_date)]
    findings: list[ConditionFinding] = []
    for axis in CONDITION_AXES:
        if axis == "pool_length_m" and not swim:
            continue
        unknown: dict[ConditionAbsence, list[date]] = {}
        seen: dict[str, list[date]] = {}
        for day, block in blocks:
            value = getattr(block, axis)
            reason = block.absent.get(axis)
            if value is not None:
                seen.setdefault(_shown(axis, value), []).append(day)
            elif reason is ConditionAbsence.NOT_APPLICABLE:
                seen.setdefault("not applicable", []).append(day)
            else:
                unknown.setdefault(reason or ConditionAbsence.NOT_RECORDED, []).append(day)
        if unknown:
            status = ConditionFindingStatus.UNKNOWN
            detail = "; ".join(f"{_ABSENCE_LABEL[r]} on {_dates(d)}" for r, d in unknown.items())
        elif len(seen) == 1:
            ((shown, days),) = seen.items()
            if shown == "not applicable":
                status, detail = ConditionFindingStatus.NOT_APPLICABLE, "not applicable to these efforts"
            else:
                status, detail = ConditionFindingStatus.MATCHED, f"{shown} on all {len(days)}"
        else:
            status = ConditionFindingStatus.DIFFERS
            detail = "; ".join(f"{shown} on {_dates(d)}" for shown, d in seen.items())
        findings.append(ConditionFinding(axis=_AXIS_LABEL[axis], status=status, detail=detail))
    findings.append(_temperature_finding([block for _day, block in blocks]))
    return tuple(findings)


def _temperature_finding(blocks: list[RetestConditions]) -> ConditionFinding:
    """Gap 13's series summary over the run: a span, reported and never acted on."""
    series = summarise_series_conditions([block.model_dump(mode="json") for block in blocks])
    if series.n_with_temperature == 0:
        states = ", ".join(f"{state} {n}" for state, n in sorted(series.states.items()))
        detail = f"no temperature on record ({states}); reported, never matched"
    else:
        detail = (
            f"{series.temp_c_min:g} to {series.temp_c_max:g} C over {series.n_with_temperature} of "
            f"{series.n_observations} administrations"
        )
        if series.temp_c_span is not None:
            detail += f" (span {series.temp_c_span:g} C)"
        detail += "; reported, never matched"
    return ConditionFinding(axis="temperature", status=ConditionFindingStatus.REPORTED, detail=detail)


def retest_readiness(
    anchor_id: AnchorId, candidates: list[AnchorCandidate]
) -> RetestReadiness:
    """Report — and, when earned, compute and certify — this athlete's own test error."""
    protocol_id = _dominant_protocol(candidates)
    if protocol_id is None:
        return RetestReadiness(
            anchor_id=anchor_id,
            protocol_id=None,
            administrations=0,
            qualifying_administrations=0,
            conditions_confirmed=False,
            observed_typical_error_pct=None,
            observed_values=(),
            missing=(
                "no candidate for this anchor names a test protocol, so there is nothing to "
                "repeat — prescribe a protocol test, or declare one you have already run",
            ),
        )

    same = [c for c in candidates if protocol_of(c) == protocol_id and _eligible(c)]
    run = _qualifying_run(same)
    values = tuple(c.value for c in run)
    swim = anchor_id in _SWIM_ANCHORS
    findings = condition_findings(run, swim=swim)
    # One administration per day: the recorded session and the athlete's reviewed
    # declaration of it are two rows of ONE test, and a second test the same day would
    # not be independent of the first (MIN_SEPARATION_DAYS) anyway.
    administrations = len({c.source_date for c in same})
    blocking = [f"{f.axis} {f.detail}" for f in findings if f.blocks]

    if len(run) < MIN_ADMINISTRATIONS_FOR_TERM:
        need = MIN_ADMINISTRATIONS_FOR_TERM - len(run)
        missing = [
            f"{need} more administration(s) of {protocol_id}, each at least "
            f"{MIN_SEPARATION_DAYS} days after the last and all within "
            f"{MAX_SEPARATION_DAYS} days, under matched conditions "
            f"({'same pool length' if swim else 'same course'}, same indoor/outdoor setting)",
            f"until then this anchor's measurement error is an assumed value for "
            f"{protocol_id}, not this athlete's",
        ]
        if blocking:
            # Said now rather than after the third test: a battery that cannot
            # certify is cheaper to fix before it is complete.
            missing.append(
                "and the administration(s) so far would not certify as matched-condition: "
                + "; ".join(blocking)
            )
        return RetestReadiness(
            anchor_id=anchor_id,
            protocol_id=protocol_id,
            administrations=administrations,
            qualifying_administrations=len(run),
            conditions_confirmed=False,
            observed_typical_error_pct=None,
            observed_values=values,
            missing=tuple(missing),
            condition_findings=findings,
        )

    mean = statistics.fmean(values)
    if mean <= 0:
        return RetestReadiness(
            anchor_id=anchor_id,
            protocol_id=protocol_id,
            administrations=administrations,
            qualifying_administrations=len(run),
            conditions_confirmed=False,
            observed_typical_error_pct=None,
            observed_values=values,
            missing=("the recorded values are not positive, so a relative error is undefined",),
            condition_findings=findings,
        )

    # The within-athlete coefficient of variation across the administrations —
    # which is exactly what `typical_error_pct` means in `measurement.py`, so the
    # measured value can replace the literature one without a unit change. It
    # is certified — and so allowed to decide — only when no axis blocks.
    confirmed = not blocking
    return RetestReadiness(
        anchor_id=anchor_id,
        protocol_id=protocol_id,
        administrations=administrations,
        qualifying_administrations=len(run),
        conditions_confirmed=confirmed,
        observed_typical_error_pct=statistics.stdev(values) / mean,
        observed_values=values,
        missing=()
        if confirmed
        else (
            "the spread is observed but not certified matched-condition, so it decides nothing: "
            + "; ".join(blocking),
        ),
        condition_findings=findings,
    )
