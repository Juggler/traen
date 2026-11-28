"""Measurement error and meaningful change (gap 6, ``b5ff3d60:wiki/history/improvement-pipeline/``).

Pure vocabulary and arithmetic — no ``Session``, no ORM, following ``bands.py``'s
precedent. Three tables and three functions, and the whole point of them is to let
the pipeline tell apart two questions it currently asks with one flat pair of bands:

- **two administrations of the SAME protocol disagreeing** — that is *reliability*,
  and the yardstick is that protocol's typical error;
- **two DIFFERENT protocols (or anchors) disagreeing** — that is *construct
  difference*, and no reliability term is the right yardstick, because the two
  numbers are not estimates of one quantity.

Provenance, stated the way ``efficiency.py`` states its. Every entry below
carries a ``basis``:

- ``literature`` — the number comes from a cited study, named in ``citation``.
  **It is that study's group, not this athlete.**
- ``engineering_placeholder`` — no source was found; the number exists so the
  comparison can be made at all, and it is a candidate for replacement.

**Nothing here is this athlete's measured error.** Nothing in the archive has been
tested twice. ``retest.py`` reports what a measured term would require and how far
off it is; until that is satisfied these constants are the best available and are
labelled as what they are.

**No coverage level is asserted anywhere.** The textbook ``MDC95 = SEM x 1.96 x
sqrt(2)`` earns its 95 % from a *measured* SEM in the population being described.
Ours is a literature typical error from a different group, so the conventional
interpretation does not transfer: the function is ``minimum_detectable_change``
with no numeric suffix, and the payload says so in words. Same rule that keeps
gap 1's plausible range unlabelled.

Reserved word, in the series gap 1 ("readiness"), gap 2 ("prediction") and gap 3
("response") established: **"significant"**. Nothing here runs a hypothesis test.
A difference exceeding the minimum detectable change has not been shown to be
statistically significant; it has been shown to be larger than the measurement
error the literature reports for that protocol in some other group of athletes.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass
from typing import Literal

from traen.db.models import AnchorId

__all__ = [
    "ErrorBasis",
    "ProtocolError",
    "WorthwhileChange",
    "ConstructRelation",
    "Detectability",
    "Worthwhileness",
    "PROTOCOL_TYPICAL_ERROR",
    "SMALLEST_WORTHWHILE_CHANGE",
    "CONSTRUCT_PAIRS",
    "MDC_DIFFERENCE_FACTOR",
    "typical_error_for",
    "no_established_repeat_error",
    "minimum_detectable_change",
    "smallest_worthwhile_change",
    "change_size",
    "construct_relation",
    "interpret_change",
]

#: Three bases, and the distinction between the first two and the third is the
#: only thing standing between an annotation and a decision.
#:
#: - ``measured_test_retest`` — repeat administrations by THIS athlete, computed
#:   by ``retest.py``. The only basis that is actually this athlete's.
#: - ``literature_test_retest`` — repeat administrations of this protocol by a
#:   published group. Not this athlete, but a real repeatability measurement.
#: - ``engineering_placeholder`` — a guess. **There are no others in this table
#:   today**, and that is why nothing in it decides anything.
ErrorBasis = Literal["measured_test_retest", "literature_test_retest", "engineering_placeholder"]

#: Bases that may SUPPRESS a promotion. A placeholder may annotate a readout and
#: may not veto a real move.
#:
#: **Review finding (2026-08-02), and it was right.** The first cut treated a
#: labelled guess exactly like a measurement: a 5 % placeholder on ``ftp_20min``
#: produced a detectable-change bar of 13.9 %, so a 250 W -> 280 W retest — a
#: +30 W gain any coach would act on — was reported as *confirming* the standing
#: anchor and its promotion was suppressed. Suppressing a real improvement on the
#: strength of an unsourced constant is worse than the churn the gate exists to
#: prevent, and a provenance label does not make a guessed CV safe as a
#: physiological gate.
DECISION_GRADE_BASES: frozenset[str] = frozenset({"measured_test_retest", "literature_test_retest"})


@dataclass(frozen=True)
class ProtocolError:
    """One protocol's typical error, and what that error is an error IN.

    ``what_it_is_about`` is not decoration. Gap 3 offered a spread of observed
    changes as a noise floor and had to withdraw the claim because the statistic
    measured something else; gap 4 named each of its uncertainty statements for
    the quantity it describes. A number called "the error" with no statement of
    which error is the same trap — and this table fell into it once already, by
    using a critical-power regression's standard error as if it were a repeat
    administration spread.
    """

    typical_error_pct: float
    basis: ErrorBasis
    citation: str | None
    what_it_is_about: str

    @property
    def decision_grade(self) -> bool:
        """May this term suppress a promotion, or only annotate one?"""
        return self.basis in DECISION_GRADE_BASES


@dataclass(frozen=True)
class WorthwhileChange:
    """The smallest change in this anchor anyone should act on."""

    fraction: float
    basis: ErrorBasis
    citation: str | None
    what_it_is_about: str


@dataclass(frozen=True)
class ConstructRelation:
    """Two anchors that are correlated and are NOT interchangeable.

    ``bias_note`` and ``loa_note`` carry the published numbers so a reader sees
    the evidence rather than being told the question is open. Gap 4 deferred the
    CP/FTP question to gap 6; the answer is that they are not equivalent, so a
    fitted CP still writes no threshold candidate — now for a cited reason.
    """

    summary: str
    bias_note: str
    loa_note: str
    citation: str


class Detectability(str, enum.Enum):
    """Can a single pair of administrations tell this change from noise?

    Four states, and three of them are ways of saying "cannot tell" for different
    reasons. Collapsing them would put a guess and a measurement in one bucket.
    """

    EXCEEDS_MEASUREMENT_ERROR = "exceeds_measurement_error"
    WITHIN_MEASUREMENT_ERROR = "within_measurement_error"
    #: No protocol, so no typical error could apply. A ``workout_derived`` or
    #: ``vendor_estimate`` candidate lands here. This is a real state and NOT a
    #: synonym for "undetectable" — "we have no yardstick" and "the change is
    #: inside the yardstick" are different claims.
    UNKNOWN_PROTOCOL = "unknown_protocol"
    #: The protocol is known and its only repeatability figure is an engineering
    #: placeholder, so detectability is **not decidable**. An indicative bar is
    #: still reported, labelled as an assumption; it decides nothing.
    NO_REPEATABILITY_EVIDENCE = "no_repeatability_evidence"


class Worthwhileness(str, enum.Enum):
    """Would a change this size matter, if it were real?"""

    WORTHWHILE = "worthwhile"
    TRIVIAL = "trivial"
    #: No smallest worthwhile change is established for this anchor — the W'/D'
    #: and HR anchors. Named rather than left as a None for the same reason
    #: UNKNOWN_PROTOCOL is named: "no yardstick" and "inside the yardstick" are
    #: different claims and a reader must not have to guess which one a null means.
    UNESTABLISHED = "unestablished"


#: A CHANGE is the difference of two measurements, each carrying the error, so the
#: error on the difference is sqrt(2) larger than the error on either. Dropping
#: this — the obvious simplification — understates the detectability bar by ~41 %,
#: in exactly the direction that lets zone churn through.
#:
#: LITERATURE-DERIVED method: ``MDC = SEM x 1.96 x sqrt(2)`` — Yogev et al., Front
#: Sports Act Living 2023;5:1143393, citing Hopkins (2000) and Weir (2005).
MDC_DIFFERENCE_FACTOR = 1.96 * math.sqrt(2.0)


# ── typical error, per (protocol, anchor) ───────────────────────────────────
#
# KEYED BY BOTH, and the review that forced it was right. A protocol resolves more
# than one anchor: `cp_multi_trial` yields CP *and* W', `cs_multi_trial` yields CS
# and D', and `ftp_20min` can resolve LTHR. A protocol-only lookup handed W' the
# CP term while the comment three lines below said W' deliberately has no entry —
# a rule stated in a docstring and broken in the table under it, which is exactly
# the failure gap 9 recorded. An output with no entry stays unknown.
#
# EVERY ENTRY BELOW IS AN ENGINEERING PLACEHOLDER, so none of them decides
# anything (see DECISION_GRADE_BASES). The literature sweep for this gap found
# strong BETWEEN-CONSTRUCT numbers (CONSTRUCT_PAIRS) and no clean test-retest
# figure for any of these field protocols. The values are seeded near the 5 % that
# Karsten et al. characterise as "the commonly accepted upper limit in sport
# science research (Hopkins, 2000)" so the indicative bar is the right order of
# magnitude, and they are labelled so nothing mistakes them for measurement.
PROTOCOL_TYPICAL_ERROR: dict[tuple[str, AnchorId], ProtocolError] = {
    ("ftp_20min", AnchorId.FTP): ProtocolError(
        typical_error_pct=0.05,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a 20-minute maximal time trial by one athlete: pacing "
            "execution, day-to-day biological variation and power-meter error combined"
        ),
    ),
    ("ftp_ramp", AnchorId.FTP): ProtocolError(
        typical_error_pct=0.05,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a ramp to failure: the last completed stage is a coarse "
            "unit, so the error is at least one stage regardless of biology"
        ),
    ),
    ("threshold_pace_30min", AnchorId.THRESHOLD_PACE): ProtocolError(
        typical_error_pct=0.04,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a 30-minute maximal run: pacing execution, surface and "
            "conditions, and GPS or track timing error combined"
        ),
    ),
    ("threshold_pace_20min", AnchorId.THRESHOLD_PACE): ProtocolError(
        typical_error_pct=0.04,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about="repeat administrations of a 20-minute maximal run",
    ),
    ("css_400_200", AnchorId.CSS): ProtocolError(
        typical_error_pct=0.04,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of the 400 m + 200 m pair. CSS is a DIFFERENCE of two "
            "timed swims, so both trials' errors enter it, and pool length changes the result "
            "outright — which is a different quantity again, not error"
        ),
    ),
    # The multi-trial batteries resolve CP (or CS) only. W' and D' are deliberately
    # ABSENT rather than sharing the asymptote's entry: Karsten et al. measured the
    # reserve's own precision at 13.8 +/- 16.5 % against CP's 2.9 %, an order of
    # magnitude worse, so lending it the CP figure would be the most misleading
    # single number in this module.
    ("cp_multi_trial", AnchorId.CRITICAL_POWER): ProtocolError(
        typical_error_pct=0.05,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a WHOLE multi-trial battery. Explicitly NOT the 2.9 % "
            "standard error Karsten et al. report for the CP estimate: that is the regression's "
            "precision inside ONE battery and says nothing about the spread between two "
            "batteries performed weeks apart, which is what a retest is"
        ),
    ),
    ("cp_3min_allout", AnchorId.CRITICAL_POWER): ProtocolError(
        typical_error_pct=0.05,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of the 3-minute all-out test. Coaching doctrine (no source "
            "found) notes it may overestimate CP by ~5-8 % in some elite cyclists, which is a BIAS "
            "and not part of this error term"
        ),
    ),
    # LTHR from the two protocols that yield one (`config.LTHR_WINDOW_RULES`), so a
    # same-protocol HR pair is judged by measurement error like power and pace (WORKLOG
    # D174). 2.5 % is a placeholder bracketed by Sempere-Ruiz 2024 (HR typical error at
    # OBLA/VT2 3.3-3.5 %, E-S135) and Maunder 2021 (HR at thresholds CV 1.4-2.9 % across
    # 18-35 C, E-S134); neither measured these field protocols.
    ("ftp_20min", AnchorId.LTHR_CYCLING): ProtocolError(
        typical_error_pct=0.025,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a 20-minute maximal ride, read as the mean heart rate over "
            "the test window: day-to-day HR variation, heat and hydration, and strap error combined"
        ),
    ),
    ("threshold_pace_30min", AnchorId.LTHR_RUNNING): ProtocolError(
        typical_error_pct=0.025,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about=(
            "repeat administrations of a 30-minute maximal run, read as the mean heart rate over "
            "its last 20 minutes: day-to-day HR variation, heat and hydration, and strap error combined"
        ),
    ),
    ("cs_multi_trial", AnchorId.CRITICAL_SPEED): ProtocolError(
        typical_error_pct=0.05,
        basis="engineering_placeholder",
        citation=None,
        what_it_is_about="repeat administrations of a whole critical-speed battery",
    ),
}


# ── smallest worthwhile change, per anchor ──────────────────────────────────
#
# The convention taught in the reliability literature is 0.2 x between-athlete SD.
# It is deliberately NOT used here: a two-athlete closed circle has no population
# SD, and synthesising one would be a number no dataset supports - gap 4's race
# source type, which no code path produced until gap 19, again in a new place.
#
# What IS used is the performance SWC of ~1 % for a sustained time trial at
# approximately threshold intensity, which is what both keystone papers actually
# applied and which is defined on the same scale as the anchor.
#
# THE INHERITANCE IS AN ASSUMPTION AND IS NAMED AS ONE: a SWC established for
# TT *performance* is applied here to a threshold *anchor*. It transfers cleanly
# for FTP (which is literally 0.95 x a 20-minute power) and less cleanly for the
# fitted and HR anchors.
_SWC_POWER_SPEED = "Paton & Hopkins (2001, 2006), as applied by Karsten et al. 2021 and Valenzuela et al. 2021"
_SWC_TRANSFERRED = (
    "the CYCLING-POWER worthwhile change, transferred to a running or swimming anchor. The "
    "cited work applies 1 % to cycling time-trial power; nothing found in the sweep establishes "
    "it for threshold pace, critical speed or CSS, so this is an engineering assumption and is "
    "labelled as one rather than borrowing a citation that does not cover it"
)
_SWC_ABOUT = (
    "the smallest change in sustained time-trial output that is worth acting on. It is a "
    "PERFORMANCE threshold applied to an ANCHOR, which is an assumption; and it says nothing "
    "about whether a change that size can be detected"
)

SMALLEST_WORTHWHILE_CHANGE: dict[AnchorId, WorthwhileChange] = {
    AnchorId.FTP: WorthwhileChange(0.01, "literature_test_retest", _SWC_POWER_SPEED, _SWC_ABOUT),
    AnchorId.CRITICAL_POWER: WorthwhileChange(0.01, "literature_test_retest", _SWC_POWER_SPEED, _SWC_ABOUT),
    AnchorId.THRESHOLD_PACE: WorthwhileChange(0.01, "engineering_placeholder", None, _SWC_TRANSFERRED),
    AnchorId.CRITICAL_SPEED: WorthwhileChange(0.01, "engineering_placeholder", None, _SWC_TRANSFERRED),
    AnchorId.CSS: WorthwhileChange(0.01, "engineering_placeholder", None, _SWC_TRANSFERRED),
    AnchorId.LT1_POWER: WorthwhileChange(
        0.01, "engineering_placeholder", None,
        "the upper-anchor SWC reused for a lower boundary; no source establishes it there",
    ),
    AnchorId.LT1_PACE: WorthwhileChange(
        0.01, "engineering_placeholder", None,
        "the upper-anchor SWC reused for a lower boundary; no source establishes it there",
    ),
    AnchorId.LT1_PACE_SWIM: WorthwhileChange(
        0.01, "engineering_placeholder", None,
        "the upper-anchor SWC reused for a lower boundary; no source establishes it there",
    ),
    # W'/D' are excluded deliberately, not overlooked: Karsten et al. measured the
    # reserve's own SEE at 13.8 +/- 16.5 % against CP's 2.9 %, so a 1 % worthwhile
    # change would sit an order of magnitude inside the estimate's own precision.
    # HR anchors are excluded because a fractional SWC on bpm has no source and the
    # pipeline already reasons about HR in absolute bpm bands.
}


# ── construct relationships ─────────────────────────────────────────────────
#
# The answer to gap 4's deferred question, and the reason the disagreement scorer
# must not treat these pairs as error. Both papers conclude the same thing in the
# same words: NOT interchangeable, despite strong correlation.
#
# Both papers' numbers appear in this package's README section 9, which cites
# them as E-S11 (Karsten et al., CP vs FTP) and E-S10 (Valenzuela et al.).
CONSTRUCT_PAIRS: dict[frozenset[AnchorId], ConstructRelation] = {
    frozenset({AnchorId.CRITICAL_POWER, AnchorId.FTP}): ConstructRelation(
        summary=(
            "critical power and FTP are different constructs and are not interchangeable, "
            "despite correlating strongly (r = 0.969)"
        ),
        bias_note="CP sits about 7 W above FTP on average (bias 7 +/- 13 W)",
        loa_note=(
            "95 % limits of agreement -19 to +33 W; typical error of the estimate 13 W (5.6 %); "
            "against a 1 % smallest worthwhile change the chance of a meaningful difference "
            "exceeded 90 %"
        ),
        citation="Karsten et al., Front Physiol 2021;11:613151 (n=17 trained cyclists/triathletes)",
    ),
    # Valenzuela et al. (E-S10) is DELIBERATELY NOT MAPPED to lt1_power. The review caught
    # the category error: that paper compared CP against four LT2 markers at the
    # heavy/severe boundary (OBLA, Dmax-exp, Dmax-pol, LT-delta-1), not against the
    # FIRST lactate threshold this repo's `lt1_power` anchor represents. Its
    # correlations and limits of agreement therefore say nothing about CP vs LT1,
    # and asserting them here would have been a citation supporting a claim it does
    # not make. If an LT2-family anchor is ever modelled, it belongs there.
    # The bias_note names each number's construct and population (E-S39 lab MLSS, E-S06 marathon
    # race pace) because neither is threshold pace; the unsourced 3-5 % it replaced is E-S17's.
    frozenset({AnchorId.CRITICAL_SPEED, AnchorId.THRESHOLD_PACE}): ConstructRelation(
        summary=(
            "critical speed and operational threshold pace do different jobs and are not "
            "interchangeable: CS is the severe-domain asymptote, threshold pace is a "
            "prescription coordinate"
        ),
        bias_note=(
            "no source sets the gap between CS and threshold pace; in 10 well-trained male runners "
            "lab MLSS speed sat about 7 % below CS (Nixon 2021), and recreational marathoners raced "
            "at about 85 % of CS (Smyth 2020)"
        ),
        loa_note=(
            "no study gives limits of agreement between CS and threshold pace in runners; "
            "the cycling CP/FTP pair is the quantified case"
        ),
        citation="Nixon et al. 2021 (MLSS), Smyth & Muniz-Pumares 2020 (marathon); neither measures threshold pace",
    ),
}


def typical_error_for(protocol_id: str | None, anchor_id: AnchorId | None = None) -> ProtocolError | None:
    """This (protocol, anchor) pair's typical error, or None when there is none.

    ``anchor_id`` is required in practice and optional only so a caller that
    genuinely means "any anchor of this protocol" can say so. A protocol resolves
    several anchors and their repeatability differs by an order of magnitude
    (CP 2.9 % vs W' 13.8 % in Karsten et al.), so the protocol alone is not a key.

    None is a real answer: a candidate with no protocol, or an output this table
    does not cover, has no reliability term — which is different from having a
    small one.
    """
    if not protocol_id or anchor_id is None:
        return None
    return PROTOCOL_TYPICAL_ERROR.get((protocol_id, anchor_id))


def no_established_repeat_error(protocol_id: str) -> str:
    """The one sentence for a KNOWN protocol this table does not cover.

    ``typical_error_for`` returns None for two different reasons and only one of
    them is this one. **No protocol at all** — a vendor estimate, a workout-derived
    number — has no provenance to name and no reliability term that could apply.
    **A protocol that IS on record** (either write path puts its id on the
    candidate: the declared route through ``DECLARABLE_TEST_PROTOCOLS`` and the
    automatic FIT extraction) whose ``(protocol, anchor)`` pair simply has no entry
    above has full provenance and no calibration. Missing uncertainty calibration
    is not missing provenance, and issue #247 is what happens when a surface says
    it is: an authoritative ``lt1_power_talk`` result was reported as having "no
    test protocol behind this value", contradicting the ``protocol_test`` source
    printed in the same row.

    **Defined once because two surfaces say it.** ``actions.py`` phrases the
    promotion rationale from here and ``view.py`` the measurement line; a second
    phrasing of one claim is how the two drift apart.

    It states NO number, on purpose. Borrowing a neighbouring protocol's typical
    error would be exactly the invented figure this module refuses to ship, and
    saying nothing at all reads as zero error — so the sentence names the protocol,
    says the term is not established, and says that the error is therefore
    unquantified rather than absent.
    """
    return (
        f"no repeat-test error is established for {protocol_id}, so its measurement "
        "error is unquantified rather than zero"
    )


def minimum_detectable_change(
    value: float, protocol_id: str | None, anchor_id: AnchorId | None = None
) -> float | None:
    """The smallest DIFFERENCE this protocol can distinguish from its own noise.

    ``typical_error x value x 1.96 x sqrt(2)``. Returns None when the pair has no
    typical error at all. **It is returned for a placeholder basis too** — the
    number is a useful indication of scale — so callers that intend to DECIDE
    something must check ``decision_grade`` rather than mere presence. Carries no
    coverage level: the conventional 95 % reading of this formula belongs to a
    measured SEM in the population described (see the module docstring).
    """
    err = typical_error_for(protocol_id, anchor_id)
    if err is None:
        return None
    return abs(value) * err.typical_error_pct * MDC_DIFFERENCE_FACTOR


def smallest_worthwhile_change(value: float, anchor_id: AnchorId) -> float | None:
    """The smallest change in this anchor worth acting on, or None if unestablished.

    Independent of :func:`minimum_detectable_change` and routinely SMALLER than it.
    That is not a defect in either number — they answer different questions, and
    the literature is explicit that the detectable change "is not the minimum
    practically important difference or smallest worthwhile change and should not
    be used as such" (de Vet & Terwee, J Clin Epidemiol 2010;63:804-5).
    """
    swc = SMALLEST_WORTHWHILE_CHANGE.get(anchor_id)
    if swc is None:
        return None
    return abs(value) * swc.fraction


def construct_relation(a: AnchorId, b: AnchorId) -> ConstructRelation | None:
    """The published relationship between two anchors, if they are a known pair.

    Order-independent — the key is a frozenset, because "CP vs FTP" and "FTP vs
    CP" are one fact.
    """
    if a is b:
        return None
    return CONSTRUCT_PAIRS.get(frozenset({a, b}))


def interpret_change(
    *,
    from_value: float,
    to_value: float,
    anchor_id: AnchorId,
    protocol_id: str | None,
    measured_error_pct: float | None = None,
):
    """Judge a difference on two independent axes and never merge them.

    ``from_value`` is the reference (the standing anchor); ``to_value`` is the new
    number. The percentage is expressed against the reference.

    ``measured_error_pct`` is THIS athlete's own repeat spread when
    ``retest.py`` has earned one. It supersedes the table, and it is the only
    input that can make ``detectability`` decidable today, because every table
    entry is currently a placeholder. Passing it is how the route to a measured
    term actually changes a decision rather than only a sentence.

    Returns a ``ChangeInterpretation``. Imported lazily so this module stays free
    of Pydantic at import time for the pure-table consumers.
    """
    from traen.analytics.threshold_state.measurement_models import ChangeInterpretation

    difference = to_value - from_value
    base = abs(from_value) if from_value else 1e-9
    difference_pct = difference / base * 100.0
    magnitude = abs(difference)

    table_err = typical_error_for(protocol_id, anchor_id)
    if measured_error_pct is not None:
        err = ProtocolError(
            typical_error_pct=measured_error_pct,
            basis="measured_test_retest",
            citation=None,
            what_it_is_about=(
                "repeat administrations of this protocol by THIS athlete, under matched test "
                "conditions (setting, pool length, device, course)"
            ),
        )
    else:
        err = table_err

    mdc = (
        abs(from_value) * err.typical_error_pct * MDC_DIFFERENCE_FACTOR
        if err is not None
        else None
    )
    swc = smallest_worthwhile_change(from_value, anchor_id)

    if err is None:
        detectability = Detectability.UNKNOWN_PROTOCOL
    elif not err.decision_grade:
        # The bar is reported for scale; it decides nothing. See
        # DECISION_GRADE_BASES for why a labelled guess must not veto a real move.
        detectability = Detectability.NO_REPEATABILITY_EVIDENCE
    elif magnitude > mdc:
        detectability = Detectability.EXCEEDS_MEASUREMENT_ERROR
    else:
        detectability = Detectability.WITHIN_MEASUREMENT_ERROR

    if swc is None:
        worthwhileness = Worthwhileness.UNESTABLISHED
    elif magnitude >= swc:
        worthwhileness = Worthwhileness.WORTHWHILE
    else:
        worthwhileness = Worthwhileness.TRIVIAL

    return ChangeInterpretation(
        detectability=detectability,
        worthwhileness=worthwhileness,
        difference=difference,
        difference_pct=difference_pct,
        minimum_detectable_change=mdc,
        smallest_worthwhile_change=swc,
        protocol_id=protocol_id,
        error_basis=err.basis if err else None,
        decides=bool(err and err.decision_grade),
        readout=_readout(detectability, worthwhileness, change_size(anchor_id, from_value, to_value)),
    )


#: The anchors read in bpm, whose change a reader takes in beats (E-S174).
_BPM_ANCHORS = frozenset(
    {AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING, AnchorId.HR_MAX_CYCLING, AnchorId.HR_MAX_RUNNING}
)


def change_size(anchor_id: AnchorId, from_value: float, to_value: float) -> str:
    """A change as a reader takes it, in the unit its bar is said in (E-S174). On a heart-rate
    anchor, whole bpm between the two values as they are shown (rounded), with the percentage of
    those on the earlier one in brackets ("+7 bpm (+4.1 %)", the unit its error is published in); on a
    speed anchor, seconds of pace with the pace's percentage
    (:func:`~traen.analytics.threshold_state.formatters.format_pace_change`); on any other, the
    percentage ("+3.3%")."""
    from traen.analytics.threshold_state.formatters import format_pace_change

    if anchor_id in _BPM_ANCHORS:
        before, beats = round(from_value), round(to_value) - round(from_value)
        return f"{beats:+d} bpm ({beats / (abs(before) or 1e-9) * 100.0:+.1f} %)"
    pct = (to_value - from_value) / (abs(from_value) if from_value else 1e-9) * 100.0
    return format_pace_change(anchor_id, from_value, to_value) or f"{pct:+.1f}%"


def _readout(detectability: Detectability, worthwhileness: Worthwhileness, size: str) -> str:
    """One sentence per quadrant. ASCII-safe: CLI output must stay inside cp1252.

    These strings are asserted by tests, not merely their enum values — gap 2's
    coverage model was correct while its CLI printed "measured", and gap 9 shipped
    a model that said the right thing behind a UI that erased data. ``size`` is the change in
    words (:func:`change_size`).
    """

    if detectability is Detectability.NO_REPEATABILITY_EVIDENCE:
        if worthwhileness is Worthwhileness.WORTHWHILE:
            return (
                f"{size}: large enough to matter. This protocol has no measured repeat-test "
                "error, so whether one retest can establish it is not decidable - the bar "
                "shown beside it is an engineering assumption, not a measurement"
            )
        if worthwhileness is Worthwhileness.TRIVIAL:
            return (
                f"{size}: smaller than the smallest change worth acting on. This protocol has "
                "no measured repeat-test error, so detectability is not decidable"
            )
        return (
            f"{size}: this protocol has no measured repeat-test error and no smallest "
            "worthwhile change is established for this anchor, so neither question is decidable"
        )

    if detectability is Detectability.UNKNOWN_PROTOCOL:
        if worthwhileness is Worthwhileness.WORTHWHILE:
            return (
                f"{size}: large enough to matter, but no test protocol is recorded for this "
                "evidence, so there is no measurement error to judge it against"
            )
        if worthwhileness is Worthwhileness.TRIVIAL:
            return (
                f"{size}: smaller than the smallest change worth acting on, and no test "
                "protocol is recorded, so detectability cannot be judged"
            )
        return (
            f"{size}: no test protocol is recorded and no smallest worthwhile change is "
            "established for this anchor, so neither question can be answered"
        )

    if detectability is Detectability.EXCEEDS_MEASUREMENT_ERROR:
        if worthwhileness is Worthwhileness.WORTHWHILE:
            return (
                f"{size}: larger than this protocol's measurement error and large enough to "
                "matter — act on it"
            )
        if worthwhileness is Worthwhileness.TRIVIAL:
            return (
                f"{size}: larger than this protocol's measurement error, but smaller than the "
                "smallest change worth acting on — real, and not worth a change of plan"
            )
        return (
            f"{size}: larger than this protocol's measurement error; no smallest worthwhile "
            "change is established for this anchor, so whether it matters is a coaching judgment"
        )

    # WITHIN_MEASUREMENT_ERROR — the awkward half, and the common one.
    if worthwhileness is Worthwhileness.WORTHWHILE:
        return (
            f"{size}: large enough to matter, and too small to tell apart from this protocol's "
            "measurement error — repeat the protocol before moving zones or targets"
        )
    if worthwhileness is Worthwhileness.TRIVIAL:
        return (
            f"{size}: inside this protocol's measurement error and inside the smallest change "
            "worth acting on — this confirms the standing anchor rather than replacing it"
        )
    return (
        f"{size}: inside this protocol's measurement error; no smallest worthwhile change is "
        "established for this anchor"
    )
