"""record_declared_candidate — write an athlete-declared ThresholdAnchorCandidate.

Single sanctioned write path for athlete-reported thresholds. It has two tiers,
and the difference between them is whether the athlete can name the *protocol*:

- **Bare declaration** (no protocol) — "my FTP is 250", a coach-given number.
  MANUAL_ENTRY / ProtocolQuality.UNKNOWN. Low-trust tier: the selector demotes it
  to PROVISIONAL and confidence caps at LOW, so it never sets zones. Correct — we
  know only the number, not what was measured or how.
- **Declared protocol result** — "I ran the css_400_200 and got 1:35/100m".
  PROTOCOL_TEST / ProtocolQuality.ACCEPTABLE, which is what makes the value
  usable for zones and session targets. Leaving the low-trust tier is what
  restores usability (``usable`` needs only MODERATE or HIGH); the ACCEPTABLE
  quality then carries it to HIGH through the selector's gold-standard branch.

Why ACCEPTABLE and not HIGH: we verified the *protocol*, never the *conduct*. No
stream, no pacing check, no duration gate — the athlete's word that the test was
run properly is the whole evidence. HIGH would assert a quality nobody observed,
and if the pipeline ever separates HIGH from ACCEPTABLE (e.g. demanding HIGH for
a race-day call) self-reports demote themselves with no data migration. Note the
asymmetry with the automatic FIT extraction in ``candidates.py``, which records
UNKNOWN despite verifying pacing/coverage/RPE: it verifies execution but never
learns the athlete's *intent* — that the effort was meant as a test and that the
athlete accepts the result. A declaration is the mirror image, and attested
intent is how field tests have always been validated.

What a declared protocol result deliberately does NOT do: outrank a lab test.
SOURCE_TIER keeps LAB_TEST above PROTOCOL_TEST at every staleness, and the
hierarchy-inversion branch in ``selector.py`` stays limited to RACE_DERIVED. A
number typed in by the person who did the test does not displace a direct
measurement — self-report earns usability, not supremacy.

Which anchors a protocol may declare is bounded by ``DECLARABLE_TEST_PROTOCOLS``
(each protocol id to its sport and the anchors it resolves), not by what the effort
happens to record.

The **third**, stricter tier is the reviewed one. Passing ``activity_id``
alongside the protocol recomputes the anchor from the stored samples and refuses
a declared value that disagrees, so that tier is earned, not asserted:
PROTOCOL_TEST / HIGH, and *not* self-reported. Two reviews exist, one per
channel the two sustained time trials record: ``lthr_review.py`` recomputes the
protocol's HR window for the LTHR anchors, and ``output_review.py`` recomputes
the protocol's output window — mean power or speed times the protocol's
multiplier — for FTP and threshold pace, through the automatic extractor's own
gates. LTHR is also listed in ``REVIEW_ONLY_ANCHORS``, so it can be declared
**only** that way — a typed-in "my LTHR is 170" is refused outright rather than
stored at ACCEPTABLE, because HR from an unverified sensor is not evidence. FTP
and pace keep their self-reported tier: when the review refuses (no effort
report, an unclassifiable lap) the coach may still declare on judgement, at
ACCEPTABLE, with the missing evidence named in the note.

Since #148 the same tier also covers ``css_400_200`` (``review_css``) and the
two complete multi-trial batteries — ``cp_multi_trial`` / ``cs_multi_trial``,
declared with ``activity_ids`` (one trial activity per trial) and verified by
``verify_battery`` — while ``review_output`` refuses ``ftp_ramp`` and the talk
tests by name, with the rule the protocol reference lacks or, for a talk test, how
to declare one (D254). A refused protocol keeps its self-reported
tier exactly as FTP does.

``normalize_declared_value`` is the shared input boundary: it accepts the
human forms a coach actually reports ("4:15/km", "1:35/100m", 255 s/100m)
alongside canonical numerics, written as a number or as text ("299", "299 W"),
converts to the anchor's canonical unit, and rejects values outside the anchor's
physiological band — the unit ambiguity of a bare float is what once stored
"4:15/km" as 4.25 m/s (≈3:55/km).
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.bands import PLAUSIBLE_BAND, css_band_paces
from traen.analytics.threshold_state.conditions import raw_condition_facts, retest_conditions_for
from traen.analytics.threshold_state.config import (
    DECLARABLE_TEST_PROTOCOLS,
    RETEST_PROTOCOLS,
    REVIEW_ONLY_ANCHORS,
    SUBMAX_MODEL_PROTOCOLS,
)
from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.models import RetestConditions
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES, anchor_name, anchor_names, sport_word
from traen.clock_text import clock_text
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
    RawActivity,
    ThresholdAnchorCandidate,
)
from traen.timezone import athlete_today, utc_bounds_for_local_days

# Canonical unit per anchor_id — mirrors the same assumptions as candidates.py
# and the app's THRESHOLD_TO_ANCHOR mapping.
_CANONICAL_UNIT: dict[AnchorId, str] = {
    AnchorId.FTP: "W",
    AnchorId.CRITICAL_POWER: "W",
    AnchorId.W_PRIME: "kJ",
    AnchorId.LT1_POWER: "W",
    AnchorId.LTHR_CYCLING: "bpm",
    AnchorId.HR_MAX_CYCLING: "bpm",
    AnchorId.THRESHOLD_PACE: "m/s",
    AnchorId.CRITICAL_SPEED: "m/s",
    AnchorId.D_PRIME: "m",
    AnchorId.LT1_PACE: "m/s",
    AnchorId.LTHR_RUNNING: "bpm",
    AnchorId.HR_MAX_RUNNING: "bpm",
    AnchorId.CSS: "m/s",
    AnchorId.LT1_PACE_SWIM: "m/s",
}


_RUN_PACE_ANCHORS = {AnchorId.THRESHOLD_PACE, AnchorId.CRITICAL_SPEED, AnchorId.LT1_PACE}
_SWIM_PACE_ANCHORS = {AnchorId.CSS, AnchorId.LT1_PACE_SWIM}

#: The slowest pace a refused CSS still shows (an hour per 100 m), in seconds.
_PACE_SHOWN_MAX_S = 3600

_PACE_STR = re.compile(r"^\s*(\d{1,2}):([0-5]\d)\s*/\s*(km|100m)\s*$")
# A number written as text, with at most a unit after it. The value's schema is number | string,
# so a number can arrive this way, and only a pace is meant to be text.
_NUMBER_STR = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([A-Za-z/]+)?\s*$")


def _parse_number_string(anchor_id: AnchorId, text: str) -> float | None:
    """'299' or '299 W' -> 299.0, in the anchor's own unit only; None when the text is no number."""
    m = _NUMBER_STR.match(text)
    if not m:
        return None
    unit = _CANONICAL_UNIT.get(anchor_id, "")
    if m.group(2) and m.group(2).lower() != unit.lower():
        raise ValueError(f"{anchor_name(anchor_id)} is in {unit}, not {m.group(2)}: got {text!r}")
    return float(m.group(1))


def _parse_pace_string(anchor_id: AnchorId, text: str) -> float:
    """'4:15/km' or '1:35/100m' -> canonical m/s for the matching anchor family."""
    m = _PACE_STR.match(text)
    if not m:
        if anchor_id in _RUN_PACE_ANCHORS or anchor_id in _SWIM_PACE_ANCHORS:
            raise ValueError(
                f"could not parse {text!r} — pace strings are 'M:SS/km' (run) or 'M:SS/100m' (swim)"
            )
        unit = _CANONICAL_UNIT.get(anchor_id, "")
        raise ValueError(
            f"could not parse {text!r} — {anchor_name(anchor_id)} takes a number in {unit}, like 300 or '300 {unit}'"
        )
    seconds = int(m.group(1)) * 60 + int(m.group(2))
    if seconds <= 0:
        raise ValueError(f"pace {text!r} is not a positive duration")
    per = m.group(3)
    if per == "km":
        if anchor_id not in _RUN_PACE_ANCHORS:
            raise ValueError(
                f"'/km' pace given for anchor '{anchor_name(anchor_id)}' — expected a /100m or numeric value"
            )
        return 1000.0 / seconds
    if anchor_id not in _SWIM_PACE_ANCHORS:
        raise ValueError(f"'/100m' pace given for anchor '{anchor_name(anchor_id)}' — expected a /km or numeric value")
    return 100.0 / seconds


def normalize_declared_value(anchor_id: AnchorId, value: float | str) -> tuple[float, str | None]:
    """Normalize a declared value to the anchor's canonical unit.

    Returns ``(canonical_value, conversion_note)`` — the note says what was
    converted (for echoing back to the caller), None when taken as-is.
    Raises ValueError for ambiguous or implausible input.
    """
    note: str | None = None
    number = _parse_number_string(anchor_id, value) if isinstance(value, str) else value
    if number is None:
        canonical = _parse_pace_string(anchor_id, value)
        note = f"parsed {value.strip()!r} -> {canonical:.3f} m/s"
    else:
        canonical = float(number)
        if not math.isfinite(canonical):
            raise ValueError(f"{anchor_name(anchor_id)} = {canonical:g} is not a number traen can declare")
        # A bare number for a swim-pace anchor may be s/100m (coaches speak in
        # both). >= 30 is unambiguously s/100m; the 3-30 gap is unphysical in
        # either unit and rejected below by the band check.
        if anchor_id in _SWIM_PACE_ANCHORS and canonical >= 30.0:
            converted = 100.0 / canonical
            note = f"converted {canonical:g} s/100m -> {converted:.3f} m/s"
            canonical = converted
    lo, hi = PLAUSIBLE_BAND[anchor_id]
    if not lo <= canonical <= hi:
        unit = _CANONICAL_UNIT.get(anchor_id, "")
        hint = ""
        if anchor_id in _RUN_PACE_ANCHORS:
            hint = " — pace anchors are m/s; pass a string like '4:15/km' to declare a pace"
        elif anchor_id in _SWIM_PACE_ANCHORS:
            hint = " — CSS is m/s; pass '1:35/100m' or a s/100m number (>= 30) to declare a pace"
        if anchor_id is AnchorId.CSS:
            # The band as paces (D70): its floor is 2:02 per 100 m exactly, which `{lo:g}` prints as 0.819672.
            # A speed of zero or less has no pace to show, and one slower than an hour per 100 m none worth
            # printing (a subnormal speed's pace is infinite, a tiny one's runs to hundreds of digits).
            pace_s = 100 / canonical if canonical > 0 else math.inf
            pace = f" ({clock_text(pace_s)} per 100 m)" if pace_s < _PACE_SHOWN_MAX_S else ""
            raise ValueError(
                f"{anchor_name(anchor_id)} = {canonical:g} {unit}{pace} is "
                f"outside the band traen accepts for CSS ({css_band_paces()}){hint}"
            )
        raise ValueError(
            f"{anchor_name(anchor_id)} = {canonical:g} {unit} is outside the plausible "
            f"{lo:g}-{hi:g} {unit} band{hint}"
        )
    return canonical, note


# A declared anchor changes Load Score / zones for its OWN sport only, and only
# recent activities feed the metrics the athlete's Claude reads: CTL's time
# constant is 42 days (alpha 1/42 since 2026-09-02), so a 180-day window is
# 4.3 tau and leaves 1.3 % of today's CTL weight on activities older than the
# window (0.02 % under the pre-2026-09-02 2/43 constant) — close enough for
# CTL/ATL/ACWR, not exact. Re-scoring the entire multi-year history on every
# declaration once pushed the (since retired) daily routine's pre-run sync past
# its job budget; a full historical rebuild stays available on demand via
# `traen db retransform --all-history`.
RESCORE_WINDOW_DAYS = 180

def declarable_protocols_for(sport: AnchorSport) -> list[str]:
    """Canonical protocol ids an athlete can declare a result for, in this sport."""
    return sorted(pid for pid, (s, _) in DECLARABLE_TEST_PROTOCOLS.items() if s == sport)


def validate_declared_protocol(sport: AnchorSport, anchor_id: AnchorId, protocol_id: str) -> None:
    """Raise ValueError unless this protocol can actually have produced this anchor.

    Sport, anchor and protocol must all agree. Without this, a declaration could
    claim protocol_test trust while naming a protocol that measures something
    else entirely — the number would set zones on the strength of a label.
    """
    entry = DECLARABLE_TEST_PROTOCOLS.get(protocol_id)
    if entry is None:
        valid = ", ".join(declarable_protocols_for(sport))
        raise ValueError(f"unknown test protocol {protocol_id!r} — valid for {sport_word(sport)}: {valid}")
    protocol_sport, measured = entry
    if protocol_sport is not sport:
        valid = ", ".join(declarable_protocols_for(sport))
        raise ValueError(
            f"{protocol_id!r} is a {sport_word(protocol_sport)} protocol, not {sport_word(sport)} — valid: {valid}"
        )
    if anchor_id not in measured:
        names = ", ".join(sorted(anchor_names(measured)))
        raise ValueError(f"{protocol_id!r} does not measure {anchor_name(anchor_id)} (it measures: {names})")


# How far a declared bpm may sit from the recomputed window mean. Two bpm is
# rounding and sampling slack, not room for judgement — the agent's job is to
# accept or decline the computed value, never to adjust it.
DECLARED_BPM_TOLERANCE = 2

# The same slack for a reviewed output anchor, relative: 1 % of the computed
# value is ~3 W on an FTP or ~0.04 m/s on a threshold pace — enough to declare a
# rounded number ("290 W" for 289.75), not enough to shade the result.
DECLARED_OUTPUT_TOLERANCE = 0.01


def _reviewed_anchor_ids() -> frozenset[AnchorId]:
    from traen.analytics.threshold_state.config import (
        BATTERY_REVIEW_RULES,
        CSS_REVIEW_RULES,
        LTHR_WINDOW_RULES,
        PROTOCOL_EXTRACTION_RULES,
    )

    return frozenset(
        [r.anchor_id for r in LTHR_WINDOW_RULES.values()]
        + [r.anchor_id for r in PROTOCOL_EXTRACTION_RULES.values()]
        + [r.anchor_id for r in CSS_REVIEW_RULES.values()]
        + [a for r in BATTERY_REVIEW_RULES.values() for a in r.anchor_ids]
    )


def verify_against_activity(
    session: Session,
    activity_id: str,
    protocol_id: str,
    anchor_id: AnchorId,
    value: float,
):
    """Recompute the anchor from the activity and refuse anything that does not match.

    This is what separates the reviewed tier from an assertion. Without it,
    "the agent analysed the activity" is a claim the agent makes about itself;
    with it, the arithmetic is the system's and the agent only supplies the
    judgement a machine cannot (heat, illness, disagreement with the standing
    anchor). Raises ValueError — the caller surfaces it; nothing is written.

    Dispatches on the ANCHOR: the LTHR anchors go through the HR-window review,
    the protocol's output anchor (FTP, threshold pace) through the output review.
    Both return evidence with ``usable`` / ``refusals`` and the computed value.
    """
    from traen.analytics.threshold_state.lthr_review import (
        load_activity_for_review,
        review_lthr_window,
    )
    from traen.analytics.threshold_state.output_review import review_output

    if anchor_id not in _reviewed_anchor_ids():
        names = ", ".join(sorted(anchor_names(_reviewed_anchor_ids())))
        raise ValueError(
            f"{anchor_name(anchor_id)} has no reviewed tier — no server-side recomputation exists for it "
            f"(reviewable: {names}); declare it with the protocol alone"
        )
    activity = load_activity_for_review(session, activity_id)
    if activity is None:
        raise ValueError(f"activity {activity_id!r} not found (or ambiguous)")
    if anchor_id in REVIEW_ONLY_ANCHORS:
        evidence = review_lthr_window(session, activity, protocol_id)
        computed, unit, tolerance = evidence.lthr_bpm, "bpm", DECLARED_BPM_TOLERANCE
    else:
        evidence = review_output(session, activity, protocol_id)
        computed, unit = evidence.value, evidence.unit or ""
        tolerance = (computed or 0.0) * DECLARED_OUTPUT_TOLERANCE
    if evidence.anchor_id is not anchor_id:
        raise ValueError(
            f"{protocol_id!r} reviewed from an activity yields {anchor_name(evidence.anchor_id)}, "
            f"not {anchor_name(anchor_id)}"
        )
    if not evidence.usable:
        raise ValueError(
            f"activity {activity_id!r} does not support a reviewed {anchor_name(anchor_id)}: "
            + "; ".join(evidence.refusals)
        )
    if abs(value - computed) > tolerance:
        raise ValueError(
            f"declared {value:g} {unit} does not match the {computed:g} {unit} computed from the "
            f"activity's own samples (tolerance {tolerance:g} {unit}) — declare the computed "
            "value, or decline if you do not trust the test"
        )
    return evidence


def verify_battery(
    session: Session,
    activity_ids: list[str],
    protocol_id: str,
    anchor_id: AnchorId,
    value: float,
):
    """The battery twin of :func:`verify_against_activity` (#148).

    Recomputes the complete ``cp_multi_trial`` / ``cs_multi_trial`` battery from
    its trial activities (``battery_review.review_battery``) and refuses a value
    that does not match the fitted anchor — CP or W', CS or D' — within the same
    1 % slack. A partial battery, a trial out of spacing, a missing effort report
    or an unmatchable lap is a refusal the review names; nothing is written.
    """
    from traen.analytics.threshold_state.battery_review import review_battery
    from traen.analytics.threshold_state.config import BATTERY_REVIEW_RULES
    from traen.analytics.threshold_state.lthr_review import load_activity_for_review

    rule = BATTERY_REVIEW_RULES.get(protocol_id)
    if rule is None:
        raise ValueError(
            f"{protocol_id!r} is not a multi-trial battery — trial activity_keys are for "
            f"{', '.join(sorted(BATTERY_REVIEW_RULES))}; a single-activity protocol takes one activity_key"
        )
    if anchor_id not in rule.anchor_ids:
        names = ", ".join(anchor_names(rule.anchor_ids))
        raise ValueError(f"{protocol_id!r} reviewed from its trials yields {names}, not {anchor_name(anchor_id)}")
    activities = []
    for handle in activity_ids:
        activity = load_activity_for_review(session, handle)
        if activity is None:
            raise ValueError(f"activity {handle!r} not found (or ambiguous)")
        activities.append(activity)
    evidence = review_battery(session, activities, protocol_id)
    if not evidence.usable:
        raise ValueError(
            f"the activities passed do not support a reviewed {anchor_name(anchor_id)}: " + "; ".join(evidence.refusals)
        )
    computed, unit = evidence.values[anchor_id], evidence.units[anchor_id]
    tolerance = computed * DECLARED_OUTPUT_TOLERANCE
    if abs(value - computed) > tolerance:
        raise ValueError(
            f"declared {value:g} {unit} does not match the {computed:g} {unit} fitted from the "
            f"trials' own samples (tolerance {tolerance:g} {unit}) — declare the computed "
            "value, or decline if you do not trust the battery"
        )
    return evidence


#: Float noise a re-parse of the same input may leave; a real change is far larger.
_REPLAY_VALUE_TOLERANCE = 1e-6


def _activity_keys(session: Session, result_ids: list[str]) -> list[str]:
    """The durable ``activity_key`` of each reviewed activity, sorted.

    A declaration names its activities by analytics id, which the next transform
    re-mints — and the declaration itself queues that transform. The replay test
    compares these keys instead, so a declaration repeated after the sync it caused
    is still recognised as the same one."""
    ids = [uuid.UUID(result_id) for result_id in result_ids]
    keys = session.execute(
        select(RawActivity.provider_activity_id)
        .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        .where(ActivityResult.id.in_(ids))
    ).scalars()
    return sorted(keys)


def _reviewed_ids(ref: dict) -> list[str]:
    ids = [ref["activity_id"]] if ref.get("activity_id") else []
    return sorted({*ids, *(ref.get("activity_ids") or ())})


def _same_statement(stored: dict, new: dict) -> bool:
    """Whether two declarations' references name the same evidence: both declared, the
    protocol, the self-report flag, and the reviewed activities — by durable key where
    the stored row carries them, else by the ids it was written with.

    ``declared_via`` counts by presence, not value: it names the adapter that wrote the row
    (``mcp``, ``cli``; ``traen_cli`` on rows written before WP42), and the same statement sent
    through the other adapter is still the one on file. An imported candidate carries none,
    so it is never a declaration's replay."""
    if ("declared_via" in stored) != ("declared_via" in new):
        return False
    if any(stored.get(key) != new.get(key) for key in ("test_protocol_id", "self_reported")):
        return False
    if "activity_keys" in stored:
        return sorted(stored["activity_keys"]) == sorted(new.get("activity_keys") or ())
    return _reviewed_ids(stored) == _reviewed_ids(new)


def _hold_declaration_lock(session: Session, sport: AnchorSport, anchor_id: AnchorId) -> None:
    """Serialize this athlete's declarations of one anchor until the transaction ends.

    The replay test reads and the write then inserts, so two overlapping calls would both
    read nothing and both insert — the duplicate the test exists to prevent (MCP pivot WP4
    review, F3). A transaction-scoped advisory lock, keyed on the athlete (the
    ``app.athlete_id`` setting every transaction is stamped with), the sport and the
    anchor, makes the second call wait for the first to commit and then see its row. It
    is re-entrant inside one transaction and released at commit or rollback, so nothing
    outlives the call that took it."""
    key = func.hashtextextended(
        func.concat(
            "traen.declare_threshold:", sport.value, ":", anchor_id.value, ":",
            func.current_setting("app.athlete_id"),
        ),
        0,
    )
    session.execute(select(func.pg_advisory_xact_lock(key)))


def _declared_replay(
    session: Session,
    *,
    sport: AnchorSport,
    anchor_id: AnchorId,
    source_type: CandidateSourceType,
    source_date: date,
    value: float,
    evidence_ref: dict,
) -> ThresholdAnchorCandidate | None:
    """The declaration already on file that this one repeats, or None.

    A replay used to be an unconditional insert, and the copy then counted as a second
    trustworthy candidate in the agreement summary (MCP pivot WP4). Only a DECLARED row
    can be repeated: an imported candidate carries no ``declared_via`` and is never the
    same statement.

    It repeats the LATEST declaration of the same evidence — sport, anchor, source type,
    date and references — and only when that one has the same value. An older match is
    not a replay but a correction back to it: "250 W", "no, 260", "sorry, 250 after all"
    is three statements, and the last must be recorded to stand (``candidates.
    _STORED_ORDER`` then selects it over the 260). Each declaration commits in its own
    transaction, so ``created_at`` orders them."""
    rows = session.execute(
        select(ThresholdAnchorCandidate)
        .where(
            ThresholdAnchorCandidate.sport == sport,
            ThresholdAnchorCandidate.anchor_id == anchor_id,
            ThresholdAnchorCandidate.source_type == source_type,
            ThresholdAnchorCandidate.source_date == source_date,
        )
        .order_by(ThresholdAnchorCandidate.created_at.desc(), ThresholdAnchorCandidate.id.desc())
    ).scalars()
    latest = next((row for row in rows if _same_statement(row.evidence_ref or {}, evidence_ref)), None)
    if latest is not None and abs(latest.value - value) <= _REPLAY_VALUE_TOLERANCE * max(abs(value), 1.0):
        return latest
    return None


def record_declared_candidate(
    session: Session,
    sport: AnchorSport,
    anchor_id: AnchorId,
    value: float,
    source_date: date,
    note: str | None = None,
    protocol_id: str | None = None,
    activity_id: str | None = None,
    activity_ids: list[str] | None = None,
    *,
    via: str,
) -> tuple[ThresholdAnchorCandidate, bool]:
    """Write one athlete-declared ThresholdAnchorCandidate and flush; returns
    ``(row, already_recorded)``.

    Caller is responsible for session.commit() (or it happens via session_scope).

    **A replay writes nothing.** A declaration equal to the latest one on file of the same
    evidence — the same sport, anchor, source, date and references (``_same_statement``),
    and the same value — returns that row with ``already_recorded=True``, inserts no copy
    and re-queues no activity for re-scoring. The note is not part of the identity: the
    same result declared twice in different words is still one result. A correction back
    to an earlier value is not a replay (``_declared_replay``), and overlapping calls for
    one anchor are serialized (``_hold_declaration_lock``) so a concurrent repeat is
    recognised too.

    Three tiers, by how much evidence came with the number:

    - **No protocol** — MANUAL_ENTRY / UNKNOWN. Low-trust, never sets zones.
    - **Protocol named** — PROTOCOL_TEST / ACCEPTABLE. A real field test can set
      zones; conduct is taken on the athlete's word. See the module docstring. A
      DFA-alpha1 protocol (``config.SUBMAX_MODEL_PROTOCOLS``) is a model's reading,
      not a test: SUBMAX_MODEL / POOR, provisional, never sets zones (WORKLOG D253).
    - **Protocol + ``activity_id``** — PROTOCOL_TEST / HIGH, and *not* marked
      self-reported. The anchor is recomputed here from the stored samples (the
      HR window for LTHR, the output window for FTP / threshold pace) and the
      declared value must match it, so this tier cannot be claimed, only
      earned. ``ACCEPTABLE``'s justification ("we verified the protocol, never
      the conduct") stops applying once the sensor or channel, coverage, window
      and pacing are all checked against the FIT. A multi-trial battery earns
      the same tier through ``activity_ids`` — its trial activities — and
      carries one supporting effort per trial.

    The first two tiers stay legible as self-report — ``derivation_method`` and
    ``evidence_summary`` say so in words, and ``evidence_ref.self_reported``
    says so to code — so no later reader can mistake a typed-in protocol result
    for one parsed out of a FIT file.
    """
    reviewed = activity_id is not None or activity_ids is not None
    if reviewed and protocol_id is None:
        raise ValueError("a reviewed activity needs the protocol it was run under — name the protocol too")
    if activity_id is not None and activity_ids is not None:
        raise ValueError(
            "pass one activity_key for a single-activity protocol or the trial activity_keys for a battery, not both"
        )
    unit = _CANONICAL_UNIT.get(anchor_id, "")
    # The adapter that wrote it (``via``): ``declare_threshold`` passes its caller, the command ``cli``.
    evidence_ref: dict = {"declared_via": via}
    # The conditions the result was measured under (#138). Only a reviewed
    # activity can say; a typed-in result leaves every axis the athlete's to
    # declare, which is a named unknown rather than a silent one. A battery
    # carries its closing trial's conditions, the activity its evidence_ref names.
    conditions = RetestConditions.undeclared()
    if reviewed:
        from traen.analytics.threshold_state.output_review import ProtocolOutputEvidence

        validate_declared_protocol(sport, anchor_id, protocol_id)
        if activity_ids is not None:
            evidence = verify_battery(session, activity_ids, protocol_id, anchor_id, value)
        else:
            evidence = verify_against_activity(session, activity_id, protocol_id, anchor_id, value)
        reviewed_activity = session.get(ActivityResult, uuid.UUID(evidence.activity_id))
        conditions = retest_conditions_for(
            reviewed_activity,
            raw_condition_facts(session, [reviewed_activity.raw_activity_id]).get(reviewed_activity.raw_activity_id),
        )
        source_type = CandidateSourceType.PROTOCOL_TEST
        protocol_quality = ProtocolQuality.HIGH
        evidence_ref |= {
            "test_protocol_id": protocol_id,
            "activity_id": evidence.activity_id,
            "activity_keys": _activity_keys(
                session, list(evidence.activity_ids) if activity_ids is not None else [evidence.activity_id]
            ),
            "self_reported": False,
            "window_seconds": evidence.window_seconds,
        }
        if anchor_id in REVIEW_ONLY_ANCHORS:
            derivation_method = f"{protocol_id}: mean HR over the protocol window (reviewed)"
            evidence_ref |= {
                "computed_bpm": evidence.lthr_bpm,
                "hr_source": evidence.hr_source.value if evidence.hr_source else None,
                "cv": evidence.cv,
                "drift_bpm": evidence.drift_bpm,
            }
            evidence_summary = (
                f"reviewed {protocol_id}: mean HR {evidence.lthr_bpm} bpm over the final "
                f"{(evidence.window_seconds or 0) // 60} min of the effort, from a paired sensor; "
                f"cv {evidence.cv:.1%}, drift {evidence.drift_bpm:+.0f} bpm"
            )
        elif isinstance(evidence, ProtocolOutputEvidence):
            derivation_method = f"{protocol_id}: {evidence.formula} (reviewed)"
            evidence_ref |= {
                "observed_mean": evidence.observed_mean,
                "computed_value": evidence.value,
                "block_means": evidence.block_means,
                "pacing_cv": evidence.pacing_cv,
                "fade": evidence.fade,
                "minute_cv": evidence.minute_cv,
                # The coasting share the mean counts (bug hunt BH-06), as a derived candidate's
                # evidence carries it; None where a 0 could not be told from a pause, which the
                # summary's flag then says.
                "zero_share": evidence.zero_share,
                "resolved_rpe": evidence.resolved_rpe,
            }
            quarters = ", ".join(f"{b:g}" for b in evidence.block_means)
            evidence_summary = (
                f"reviewed {protocol_id}: {evidence.formula} = {evidence.display} over one "
                f"{(evidence.window_seconds or 0) // 60}-min work lap ({evidence.samples} samples); "
                f"quarters {quarters} {evidence.unit}, pacing cv {evidence.pacing_cv:.1%}, "
                f"fade {evidence.fade:+.1%}; RPE {evidence.resolved_rpe:g} ({evidence.resolved_rpe_source})"
            )
        else:
            # css_400_200 and the batteries render their own provenance (#148):
            # two efforts, or three trials and a fit, have no single window.
            derivation_method = evidence.derivation_method()
            evidence_ref |= evidence.evidence_ref_fields()
            evidence_summary = evidence.evidence_summary()
        if evidence.flags:
            evidence_summary = f"{evidence_summary}; {'; '.join(evidence.flags)}"
        if note:
            evidence_summary = f"{evidence_summary}; {note}"
        evidence_summary = evidence_summary[:500]
        # One verified window, same as the automatic extraction — so a reviewed
        # anchor is not out-ranked by a same-day typed-in number. A battery is
        # one verified effort per trial.
        supporting = len(activity_ids) if activity_ids is not None else 1
    elif protocol_id is None:
        source_type = CandidateSourceType.MANUAL_ENTRY
        protocol_quality = ProtocolQuality.UNKNOWN
        # Neutral: the adapter is `declared_via`'s (the tool wrote these words for the CLI's once).
        derivation_method = "athlete declaration (bare number)"
        evidence_summary = note or f"athlete-declared {anchor_id.value} (bare number)"
        supporting = None
    else:
        validate_declared_protocol(sport, anchor_id, protocol_id)
        if anchor_id in REVIEW_ONLY_ANCHORS:
            raise ValueError(
                f"{anchor_name(anchor_id)} can only be declared from a reviewed activity — pass the completed "
                f"{protocol_id} session's activity_key. A reported HR number is not evidence: "
                "the sensor, the window and the steadiness all have to be checked against the samples"
            )
        derivation_method = f"self-reported {protocol_id} result (athlete declaration)"
        evidence_ref |= {"test_protocol_id": protocol_id, "self_reported": True}
        if protocol_id in SUBMAX_MODEL_PROTOCOLS:
            # A DFA-alpha1 LT1 is a model's reading, not a test (WORKLOG D253, E-S244): provisional,
            # it sets no zone, and its sentence travels on the anchor as the selection's reason.
            source_type = CandidateSourceType.SUBMAX_MODEL
            protocol_quality = ProtocolQuality.POOR
            evidence_summary = (
                f"self-reported {protocol_id} reading — DFA-alpha1 agrees with the first ventilatory "
                "threshold across a group, not for one athlete, and reads low when fatigued, so it is "
                f"provisional and sets no zone; {RETEST_PROTOCOLS[anchor_id]} measures it"
            )
        else:
            source_type = CandidateSourceType.PROTOCOL_TEST
            protocol_quality = ProtocolQuality.ACCEPTABLE
            # Provenance leads so it survives the 500-char column even behind a long
            # note; the athlete's own words follow.
            evidence_summary = (
                f"self-reported {protocol_id} result — protocol named by the athlete; "
                "conduct not verified from device data"
            )
        if note:
            evidence_summary = f"{evidence_summary}; {note}"
        evidence_summary = evidence_summary[:500]
        supporting = None
    _hold_declaration_lock(session, sport, anchor_id)
    replayed = _declared_replay(
        session, sport=sport, anchor_id=anchor_id, source_type=source_type, source_date=source_date,
        value=value, evidence_ref=evidence_ref,
    )
    if replayed is not None:
        return replayed, True
    evidence_ref["conditions"] = conditions.model_dump(mode="json")
    candidate = ThresholdAnchorCandidate(
        sport=sport,
        anchor_id=anchor_id,
        value=value,
        unit=unit,
        source_type=source_type,
        source_date=source_date,
        derivation_method=derivation_method,
        evidence_ref=evidence_ref,
        evidence_summary=evidence_summary,
        # Load-bearing, not merely absent: the rank key sorts on
        # -supporting_efforts_count, so leaving a SELF-REPORT at None keeps an
        # automatic FIT extraction (count 1) ahead of it at equal staleness,
        # unless both are rows of one administration that agree within 1 %, which
        # the selector ranks by protocol quality instead (E-S173). A reviewed
        # declaration is itself one verified window, so it carries 1.
        supporting_efforts_count=supporting,
        protocol_quality=protocol_quality,
        outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True,
    )
    session.add(candidate)
    session.flush()
    # Load, zones, intent, and interval analytics depend on the selected anchors,
    # so queue the Garmin mirror for a deterministic rebuild on the next
    # sync/retransform instead of leaving previously NULL/stale load scores — but
    # bound it to the anchor's OWN sport and the recent window that still feeds
    # the load metrics. Re-flagging the whole history (every sport) once made the
    # next sync re-parse every stored FIT and blow past the (since retired) coach
    # job's timeout; `traen db retransform --all-history` still
    # rebuilds everything on demand.
    sport_type = SPORT_TYPES.get(sport)
    if sport_type is not None:
        # The window is the last RESCORE_WINDOW_DAYS of the athlete's OWN days,
        # and the bound is the UTC instant the first of them opens. Stamping a
        # local day-number with `tzinfo=utc` put the cutoff up to a day away from
        # that midnight, so a re-scoring window either missed the oldest day it
        # promised or reached into one it did not (#282). The selection this
        # feeds is a `processed=False` re-flag, not an anchor choice.
        cutoff, _ = utc_bounds_for_local_days(
            athlete_today() - timedelta(days=RESCORE_WINDOW_DAYS), athlete_today()
        )
        recent_sport_raws = select(ActivityResult.raw_activity_id).where(
            ActivityResult.sport_type == sport_type,
            ActivityResult.started_at >= cutoff,
        )
        session.execute(
            update(RawActivity)
            .where(RawActivity.provider == "garmin", RawActivity.id.in_(recent_sport_raws))
            .values(processed=False)
        )
    return candidate, False


def display_canonical(anchor_id: AnchorId, value: float) -> str:
    """A canonical anchor value as a person reads it: ``285 W``, ``158 bpm``, ``4:38 min/km`` (a speed is
    stored in m/s and read as a pace), ``1:45 min/100m``."""
    shown, unit = format_display(anchor_id, value, _CANONICAL_UNIT.get(anchor_id, ""))
    return f"{shown} {unit}".strip()


class DeclaredFromRecording(BaseModel):
    """One reviewed declaration whose evidence names a recording (``evidence_ref.activity_keys``)."""

    model_config = ConfigDict(extra="forbid")

    #: The anchor's published name (``lthr_bike``, ``ftp``).
    anchor: str
    #: The canonical value and unit as stored (speeds in m/s), and as a person reads it.
    value: float
    unit: str
    display: str
    source_date: date


def declarations_from_recording(session: Session, activity_key: str) -> list[DeclaredFromRecording]:
    """The reviewed declarations whose evidence includes the recording ``activity_key``, oldest first.

    ``traen flag``'s warning (WP34, owner choice 3): a declaration stays as the athlete declared it
    when its recording is flagged later, and the operator is told it exists. Matched on the durable
    ``activity_keys`` a reviewed declaration stores (:func:`record_declared_candidate`), never on the
    analytics id, which every transform re-mints. Read here because the threshold store's readers
    live in this package (``threshold-pipeline``); it selects nothing.
    """
    rows = session.execute(
        select(ThresholdAnchorCandidate)
        .where(ThresholdAnchorCandidate.evidence_ref.is_not(None))
        .order_by(ThresholdAnchorCandidate.source_date, ThresholdAnchorCandidate.id)
    ).scalars()
    return [
        DeclaredFromRecording(
            anchor=anchor_name(row.anchor_id), value=row.value, unit=row.unit,
            display=display_canonical(row.anchor_id, row.value), source_date=row.source_date,
        )
        for row in rows
        if isinstance(row.evidence_ref, dict) and activity_key in (row.evidence_ref.get("activity_keys") or ())
    ]


#: What a declaration answers when the anchor's selection after it is provisional: the pipeline
#: selects a value it does not stand behind (a bare number, an estimate, a result in major
#: disagreement), which sets nothing (``status.classify``; the finish list's science pre-review
#: R1, item 5).
PROVISIONAL_NOTE = (
    "Recorded as provisional: the pipeline does not stand behind it, so it sets no zones, session targets "
    "or load; selection says why."
)
#: The same, when the selection is not the declared value but the pipeline's own LTHR estimate,
#: which stays selected and scores HR load (the science post-review of WP42, Must 1).
PROVISIONAL_BESIDE_ESTIMATE_NOTE = (
    "Recorded as provisional: the pipeline does not stand behind it, so it sets no zones, session targets "
    "or load; the pipeline's own LTHR estimate stays selected and scores HR load."
)


class DeclaredThreshold(BaseModel):
    """What a declaration did, as ``declare_threshold`` returns it and ``traen thresholds declare``
    prints it. A field the declaration does not concern is left UNSET, not ``None``, so the dump
    (``published``) carries exactly the keys it always carried: ``test_protocol_id`` only with a
    protocol; ``reviewed_from_activity`` only with one activity (``None`` when its stored keys are not
    exactly one); ``reviewed_from_activities`` only with a battery; ``conversion`` only when the value
    was converted; ``selected`` and ``selection`` only when the pipeline reads the anchor back, and
    ``note`` only when that selection is provisional (:data:`PROVISIONAL_NOTE`)."""

    sport: str
    anchor_id: str
    value: float
    unit: str
    display: str
    source_date: str
    source_type: str
    protocol_quality: str
    already_recorded: bool
    test_protocol_id: str | None = None
    reviewed_from_activity: str | None = None
    reviewed_from_activities: list[str] | None = None
    conversion: str | None = None
    applies_to: str
    selected: bool | None = None
    note: str | None = None
    selection: dict | None = None

    def published(self) -> dict:
        """The result as both adapters show it: the set fields, in this order."""
        return self.model_dump(mode="json", exclude_unset=True)


def declare_threshold_value(
    session: Session,
    *,
    sport: str,
    anchor: str,
    value: float | str,
    protocol: str | None = None,
    activity_key: str | None = None,
    activity_keys: list[str] | None = None,
    declared_date: date | str | None = None,
    note: str | None = None,
    via: str,
) -> DeclaredThreshold:
    """Declare one anchor's threshold, the one way both adapters do it, and read the selection back.

    ``sport`` and ``anchor`` are the plan's words (``threshold_state.vocabulary``); ``value`` is a
    number in the anchor's unit or a pace string ("4:15/km", "1:35/100m"), normalised and held to
    its band (``normalize_declared_value``). ``protocol`` names the test the athlete ran (checked
    against the anchor before the write); ``activity_key`` (one activity) or ``activity_keys`` (a
    battery's trials) earn the reviewed tier (``record_declared_candidate``). ``declared_date``
    defaults to the athlete's today, so call this inside the athlete's scope. The write is flushed,
    not committed: the caller's session owns the transaction. Raises ``ValueError`` with the refusal.
    """
    from traen.analytics.threshold_state.service import SPORT_ANCHORS
    from traen.analytics.threshold_state.vocabulary import anchor_for, sport_for

    # The plan's words in, the pipeline's enums inside: a name outside them is refused in words.
    sport_enum = sport_for(sport)
    valid = ", ".join(anchor_names(SPORT_ANCHORS[sport_enum]))
    try:
        anchor_enum = anchor_for(anchor)
    except ValueError as exc:
        raise ValueError(f"unknown anchor {anchor!r} (valid for {sport}: {valid})") from exc
    if anchor_enum not in SPORT_ANCHORS[sport_enum]:
        raise ValueError(f"anchor {anchor!r} does not belong to {sport} (valid for {sport}: {valid})")

    canonical, conversion = normalize_declared_value(anchor_enum, value)
    # An explicit date is the caller's own historical anchor, parsed here so a malformed one is
    # refused before any session work; the DEFAULT is today on the ATHLETE'S calendar (#206). This
    # date is what every staleness band is measured from.
    if isinstance(declared_date, str):
        declared_date = date.fromisoformat(declared_date) if declared_date else None
    if protocol is not None:
        # Before the write, so a protocol/anchor mismatch is a refusal the caller can correct.
        validate_declared_protocol(sport_enum, anchor_enum, protocol)

    today = athlete_today()
    source_date = declared_date if declared_date is not None else today
    candidate, already_recorded = record_declared_candidate(
        session, sport_enum, anchor_enum, canonical, source_date,
        note=note, protocol_id=protocol, activity_id=activity_key, activity_ids=activity_keys, via=via,
    )
    session.flush()
    display_value, display_unit = format_display(anchor_enum, candidate.value, candidate.unit)
    fields: dict = {
        "sport": sport,
        "anchor_id": anchor_name(candidate.anchor_id),
        "value": candidate.value,
        "unit": candidate.unit,
        # The human echo: "stored 4.25 m/s = 3:55/km" reads wrong at once if 4:15/km was meant.
        "display": f"{display_value} {display_unit}",
        "source_date": candidate.source_date.isoformat(),
        "source_type": candidate.source_type.value,
        "protocol_quality": candidate.protocol_quality.value,
        "already_recorded": already_recorded,
    }
    if protocol is not None:
        fields["test_protocol_id"] = protocol
    # The reviewed activities by their durable activity_key, as the declaration stored them; the
    # analytics ids it also stores are re-minted by the sync it just queued.
    if activity_key is not None:
        reviewed = _reviewed_keys(session, candidate.evidence_ref)
        fields["reviewed_from_activity"] = reviewed[0] if len(reviewed) == 1 else None
    if activity_keys is not None:
        fields["reviewed_from_activities"] = _reviewed_keys(session, candidate.evidence_ref)
    if conversion:
        fields["conversion"] = conversion
    # In-band, because the caller reads the result when deciding what to tell the athlete about
    # sessions already done: the write queued the sport's Garmin rows of the last
    # RESCORE_WINDOW_DAYS, and the next sync re-scores each against the anchors of its OWN day.
    if already_recorded:
        fields["applies_to"] = "nothing new: this declaration was already on file, so nothing was re-queued"
    else:
        since = (today - timedelta(days=RESCORE_WINDOW_DAYS)).isoformat()
        # A swim's load reads no threshold (`traen/swim_load.py`): what moves is how it is read.
        verb, kept = (
            ("re-classifies", "labels. No swim's load moves: it needs no CSS")
            if sport_enum == AnchorSport.SWIMMING else ("re-scores", "scores")
        )
        fields["applies_to"] = (
            f"the next sync {verb} the {sport} Garmin activities since {since}, each against the "
            f"thresholds of its own day: those on or after {candidate.source_date.isoformat()} use this "
            f"value if it is selected. Manual logs and older activities keep their {kept}"
        )
    selection = _selection_after_write(session, sport_enum, anchor_enum)
    if selection is not None:
        # Selected means the value is in force: the targeting pass chose it AND stands behind it
        # (status "current"). A backdated declaration past its staleness band is the anchor's stale
        # evidence, and a value the pass chose without standing behind it (a bare number, a protocol
        # result in major disagreement) is provisional: neither sets anything (WP42, F43).
        chosen = (
            selection["source_type"] == candidate.source_type.value
            and selection["source_date"] == candidate.source_date.isoformat()
            and selection["value"] == round(candidate.value, 3)
        )
        fields["selected"] = chosen and selection["status"] == "current"
        if selection["status"] == "provisional":
            # Beside the pipeline's own LTHR estimate (the one submax_model source) a bare number
            # is not what is selected, and the estimate does score HR load: say so, since "selection
            # says why" would point at a value that scores load (WP42 science post-review, Must 1).
            beside_estimate = not chosen and selection["source_type"] == CandidateSourceType.SUBMAX_MODEL.value
            fields["note"] = PROVISIONAL_BESIDE_ESTIMATE_NOTE if beside_estimate else PROVISIONAL_NOTE
        fields["selection"] = selection
    return DeclaredThreshold(**fields)


def _reviewed_keys(session: Session, evidence_ref: dict) -> list[str]:
    """The reviewed activities' ``activity_key``s: what a declaration since the MCP pivot
    stores (``evidence_ref.activity_keys``), else the keys its stored analytics ids still
    resolve to (a row written before the keys were stored, met again as a replay)."""
    if evidence_ref.get("activity_keys"):
        return list(evidence_ref["activity_keys"])
    from traen.analytics.week import activity_keys

    ids = [evidence_ref["activity_id"]] if evidence_ref.get("activity_id") else []
    ids += [i for i in evidence_ref.get("activity_ids") or () if i not in ids]
    keys = activity_keys(session, ids)
    return sorted({keys[i] for i in ids if i in keys})


def _selection_after_write(session: Session, sport_enum: AnchorSport, anchor_enum: AnchorId) -> dict | None:
    """The declared anchor as the pipeline selects it now, in the thresholds read's row shape,
    with its one status and the non-selected newer candidates named — so a declaration that lost
    selection says so."""
    from traen.analytics.threshold_state.service import get_threshold_state
    from traen.analytics.threshold_state.status import sport_standings
    from traen.analytics.threshold_state.view import anchor_rows_for
    from traen.analytics.zones_view import normalise_as_of
    from traen.memo import analytics_memo

    as_of = normalise_as_of(None)

    def _pass(include_stale: bool):
        return get_threshold_state(
            sports=[sport_enum],
            anchor_ids=[anchor_enum],
            anchor_families=None,
            as_of=as_of,
            include_candidates=not include_stale,
            max_candidates_per_anchor=5,
            include_stale_candidates=include_stale,
            session=session,
            include_execution_flags=False,
        ).sport_states.get(sport_enum)

    # A memo of its own, entered after the write: the two passes share one candidate read and
    # one workout scan, and nothing a caller's memo cached before the write can answer for them.
    with analytics_memo():
        state, stale = _pass(False), _pass(True)
    if state is None:
        return None
    rows = anchor_rows_for(sport_enum, state, standings=sport_standings(sport_enum, state, stale))
    return rows[0] if rows else None
