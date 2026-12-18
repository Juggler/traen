"""Reviewed protocol OUTPUT — compute a power or pace anchor from the stored
samples, run the extractor's gates, hand the judgement to the athlete's Claude.

The automatic extractor (``candidates.py``) turns a completed ``ftp_20min`` or
``threshold_pace_30min`` into a candidate on its own — when every machine gate
passes. When one does not, the result used to reach the pipeline only by the
coach applying the protocol's formula by hand and declaring the number as a
self-report: PROTOCOL_TEST / ACCEPTABLE, ``self_reported: True``, no window,
no pacing, no coverage on record. That is how the 2026-08-19 FTP test landed —
correct to the watt, and indistinguishable in the store from a number typed in
from memory.

This module is the output-channel twin of ``lthr_review.py``: **the arithmetic
is the system's, the gates are the extractor's, and the athlete's Claude supplies only the
judgement a machine cannot** (the day, the athlete, disagreement with the
standing anchor). ``declare_threshold(..., activity_id=...)`` recomputes the
same evidence at write time and refuses a value that disagrees, so the reviewed
tier for FTP and threshold pace is earned exactly the way LTHR's is.

One definition of "what a test looks like": the window, the coverage floor, the
pacing profile and the blocking anomalies are imported from the extractor, not
restated. A refusal here is the refusal the extractor made — now with the
numbers attached, so the coach can say *why* and open a dated loop instead of
guessing.

**#148 widened the reviewed tier beyond the two steady time trials**, on the
same principle — the arithmetic is the system's, the formula is the protocol
reference's, the athlete's Claude judges the day. ``css_review.review_css`` recomputes
``css_400_200`` from its two timed laps; ``battery_review.review_battery``
recomputes a complete ``cp_multi_trial`` / ``cs_multi_trial`` battery from one
trial activity per trial, inside the spacing the registry declares, and fits
the form the reference states; :func:`review_output` here is the
single-activity dispatcher, and it REFUSES ``ftp_ramp`` by name because the
reference gives its formula but not the rule for reading a stage off the file, and
the talk tests because their stage is the athlete's speech, the refusal saying how
to declare one (``config.PROTOCOL_REVIEW_REFUSALS``, D254). Every review returns its provenance —
which activities and laps, the number each came from, the gates it passed — and
a refusal names what is missing. The helpers the three share live here.
"""

from __future__ import annotations

import statistics
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.candidates import (
    BLOCKING_ANOMALIES,
    Coasting,
    PacingProfile,
    ProtocolWindow,
    athlete_flagged,
    coasting_in,
    failed_pacing_gates,
    lap_wall_clock_end,
    main_protocol_split,
    max_stored_protocol_value,
    pacing_profile,
    protocol_id_of,
    protocol_window,
    run_course_is_credible,
)
from traen.analytics.threshold_state.config import (
    BATTERY_REVIEW_RULES,
    CSS_REVIEW_RULES,
    DECLARABLE_TEST_PROTOCOLS,
    HIGH_OUTLIER_RATIO,
    MAX_MINUTE_BLOCK_CV,
    MAX_ZERO_SHARE,
    MIN_PROTOCOL_RPE,
    PACING_BLOCKS,
    PROTOCOL_EXTRACTION_RULES,
    PROTOCOL_REVIEW_REFUSALS,
    ProtocolExtractionRule,
)
from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.maximality import credible_maximality
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES, sport_word
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, ActivitySplit, ActivityStream, AnchorId, AnchorSport
from traen.plan.match_source import plan_sessions_for_links
from traen.refusal import Refused
from traen.schemas.streams import StreamPayload, decode_stream
from traen.timezone import athlete_today

if TYPE_CHECKING:  # pragma: no cover - typing only
    from traen.analytics.threshold_state.css_review import CssEvidence
    from traen.analytics.threshold_state.lthr_review import LthrWindowEvidence
    from traen.db.session_report_models import SessionReport

class ProtocolOutputEvidence(BaseModel):
    """What the stored samples say about one protocol's output anchor."""

    protocol_id: str
    activity_id: str
    anchor_id: AnchorId | None = None
    sport: AnchorSport | None = None
    channel: str | None = Field(None, description="The stream channel the protocol measures: power or speed.")
    unit: str | None = None

    window_seconds: int | None = None
    samples: int = 0
    observed_mean: float | None = Field(None, description="Mean output over the protocol window, canonical unit.")
    value: float | None = Field(
        None, description="The anchor to declare: observed_mean × the protocol's multiplier."
    )
    display: str | None = Field(None, description="The value in human form (W, or min/km).")
    formula: str | None = None

    block_means: list[float] = Field(
        default_factory=list,
        description=f"Mean output of each of the {PACING_BLOCKS} equal blocks of the window — the pacing picture.",
    )
    pacing_cv: float | None = Field(None, description="Coefficient of variation ACROSS the block means (0-1).")
    fade: float | None = Field(
        None, description="First-half mean minus second-half mean, as a fraction of the first half. Positive = faded."
    )
    minute_cv: float | None = Field(
        None, description="Coefficient of variation across one-minute block means — an interval set reads ≥ 20 %."
    )
    zero_share: float | None = Field(
        None,
        description=(
            "Share of the window's readings at 0 — coasting on a ride, standing on a run — counted in the mean. "
            "None when a 0 could not be told from a pause (see flags)."
        ),
    )

    anomalies: list[str] = Field(default_factory=list)
    standing_protocol_max: float | None = Field(
        None, description="The highest stored protocol/lab result for this anchor, for context."
    )

    # Context the athlete's Claude judges; deliberately NOT gated.
    weather: dict | None = None
    #: The athlete's effort, as every read publishes it (``publish_effort``): the RPE the
    #: maximality gate used (1-10) and its source, the watch's own when it differs, the feel
    #: (1-5) and its source.
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None
    watch_rpe: float | None = None
    feel: int | None = None
    feel_source: str | None = None

    usable: bool = False
    refusals: list[str] = Field(default_factory=list, description="Why it cannot be declared. Empty when usable.")
    flags: list[str] = Field(default_factory=list, description="Advisory — worth weighing, never blocking.")


def review_protocol_output(
    session: Session, activity: ActivityResult, protocol_id: str
) -> ProtocolOutputEvidence:
    """Compute and gate the output anchor for one completed protocol session.

    Never raises for a failed gate — a refusal is data the caller reports. Only a
    protocol id with no extraction rule is an outright error, because that is a
    bug in the caller rather than a fact about the activity.
    """
    evidence = ProtocolOutputEvidence(protocol_id=protocol_id, activity_id=str(activity.id))
    rule = PROTOCOL_EXTRACTION_RULES.get(protocol_id)
    if rule is None:
        reviewable = ", ".join(sorted(PROTOCOL_EXTRACTION_RULES))
        raise Refused(
            f"{protocol_id!r} has no server-side extraction — protocols that do: {reviewable}"
        )

    evidence.anchor_id = rule.anchor_id
    evidence.sport = rule.sport
    evidence.channel = rule.output_channel
    evidence.unit = rule.unit
    evidence.window_seconds = rule.target_duration_seconds
    evidence.formula = (
        f"{rule.value_multiplier:g} × {rule.target_duration_seconds // 60}-min mean {rule.output_channel}"
    )
    # The flag is said in words (the refusal below), never as its bare code in this list.
    evidence.anomalies = [code for code in activity.anomalies or [] if code != ATHLETE_FLAGGED]
    evidence.weather = activity.weather

    refusals = evidence.refusals
    if activity.sport_type != SPORT_TYPES[rule.sport]:
        refusals.append(
            f"{protocol_id} is a {sport_word(rule.sport)} protocol but this activity is {activity.sport_type.value}"
        )
    if athlete_flagged(activity.anomalies):
        from traen.analytics.flagged_recording import flag_reason, flagged_refusal

        refusals.append(flagged_refusal(flag_reason(session, activity)))
    blocking = sorted(BLOCKING_ANOMALIES.intersection(evidence.anomalies))
    if blocking:
        refusals.append(
            f"the transform flagged {', '.join(blocking)} — the {rule.output_channel} channel is not trustworthy"
        )

    from traen.db.scoped import session_reports_by_raw_id

    stored = session_reports_by_raw_id(session, [activity.raw_activity_id]).get(
        activity.raw_activity_id
    )
    publish_effort(evidence, activity, stored)
    if not credible_maximality(activity, stored):
        refusals.append(
            f"no reported effort at or above RPE {MIN_PROTOCOL_RPE} — maximality is not established"
        )

    main = main_protocol_split(
        activity.splits,
        target_duration_seconds=rule.target_duration_seconds,
        duration_tolerance_seconds=rule.duration_tolerance_seconds,
    )
    if main is None:
        minutes = rule.target_duration_seconds // 60
        refusals.append(
            f"no single unambiguous {minutes}-minute work lap with a stream offset — "
            "the effort must be one lap so the window is not guessed"
        )
        return evidence
    main_split, effort_start_s = main
    if rule.sport is AnchorSport.RUNNING and not run_course_is_credible(main_split):
        refusals.append(
            f"the effort lap climbs or descends more than 15 m (gain {main_split.elevation_gain_m}, "
            f"loss {main_split.elevation_loss_m}) — a threshold pace needs a flat course"
        )

    stream_row = session.execute(
        select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
    ).scalars().one_or_none()
    if stream_row is None:
        refusals.append(f"no stored {rule.output_channel} stream for this activity")
        return evidence
    stream = decode_stream(stream_row.payload)
    end_seconds, paused = lap_wall_clock_end(activity.splits, main_split, stream)
    window = protocol_window(
        stream,
        channel=rule.output_channel,
        start_seconds=effort_start_s,
        end_seconds=end_seconds,
        active_seconds=main_split.duration_seconds,
        paused=paused,
    )
    if window is None:
        refusals.append(
            f"{rule.output_channel} samples over the {rule.target_duration_seconds // 60}-minute effort "
            "are missing or below the coverage floor"
        )
        return evidence

    values = window.values
    evidence.zero_share = window.zero_share
    if (flag := zeros_read_as_pause_flag(window, rule.unit)) is not None:
        evidence.flags.append(flag)
    evidence.samples = len(values)
    evidence.observed_mean = round(statistics.mean(values), 3)
    evidence.value = round(evidence.observed_mean * rule.value_multiplier, 3)
    display_value, display_unit = format_display(rule.anchor_id, evidence.value, rule.unit)
    evidence.display = f"{display_value} {display_unit}"
    if not window.sustained:
        # Before the pacing gates (F7): a window this much at 0 is no effort they can judge, and
        # each of their words ("an interval set", "ridden with coasting") would be half the story.
        refusals.append(not_sustained_refusal(window.zero_share, rule.unit))
        return evidence

    profile = pacing_profile(values, step_s=stream.step_s)
    if profile is None:
        refusals.append("the effort is too short to judge its pacing")
        return evidence
    evidence.block_means = [round(b, 1) for b in profile.block_means]
    evidence.pacing_cv = round(profile.cv, 4)
    evidence.fade = round(profile.fade, 4)
    evidence.minute_cv = round(profile.minute_cv, 4)
    refusals.extend(pacing_refusals(values, profile, rule, step_s=stream.step_s))

    cap = max_stored_protocol_value(session, rule.sport, rule.anchor_id, athlete_today())
    evidence.standing_protocol_max = cap
    if cap is not None and evidence.value > cap * HIGH_OUTLIER_RATIO:
        evidence.flags.append(
            f"{evidence.display} is more than {HIGH_OUTLIER_RATIO - 1:.0%} above the highest stored "
            f"protocol result ({cap:g} {rule.unit}) — a breakthrough or a bad file; weigh the day before accepting"
        )

    evidence.usable = not refusals
    return evidence


def publish_effort(
    evidence: ProtocolOutputEvidence | LthrWindowEvidence | CssEvidence,
    activity: ActivityResult,
    report: SessionReport | None,
) -> None:
    """Set the review's effort fields from the one resolution every read uses (bug hunt BH-42).

    The evidence published the device's raw encodings — ``workout_rpe`` on 10-100 and ``feel`` on
    0-100 — beside a resolved 1-10 RPE: a watch RPE of 9 read ``workout_rpe: 90``. It carries
    ``efficiency.resolve_effort`` now (OD-1): the RPE and its source (``athlete``,
    ``athlete_log`` or ``watch``), the watch's own figure only when the athlete's differs, and
    the feel on 1-5 with its source. ``report`` is the raw's record, which the caller loaded (None
    means it holds none). The maximality gate resolves through the same chain
    (``maximality.resolve_maximality_rpe``), so ``resolved_rpe`` is the effort it judged.
    """
    from traen.analytics.efficiency import resolve_effort

    effort = resolve_effort(activity, report)
    evidence.resolved_rpe, evidence.resolved_rpe_source = effort.rpe, effort.rpe_source
    evidence.watch_rpe = effort.watch_rpe
    evidence.feel, evidence.feel_source = effort.feel, effort.feel_source


def _pacing_failures(profile: PacingProfile, rule: ProtocolExtractionRule) -> dict[str, tuple[str, str]]:
    """The pacing gates ``profile`` fails (``candidates.failed_pacing_gates``, the extractor's own
    bar), in the order the review reports them, each with its own refusal and its statistic as a
    coasting refusal names it."""
    words = {
        "minute_cv": (
            f"output swings minute to minute (cv {profile.minute_cv:.1%} > {MAX_MINUTE_BLOCK_CV:.0%}) — "
            "this reads as an interval set, not a steady time trial",
            f"the minute-to-minute cv to {profile.minute_cv:.1%} (> {MAX_MINUTE_BLOCK_CV:.0%})",
        ),
        "cv": (
            f"uneven pacing: the {PACING_BLOCKS} block means vary by cv {profile.cv:.1%} "
            f"(> {rule.max_cv:.0%}) — this reads as surges, not a steady time trial",
            f"the {PACING_BLOCKS} block means' cv to {profile.cv:.1%} (> {rule.max_cv:.0%})",
        ),
        "fade": (
            f"the second half faded {profile.fade:.1%} below the first (> {rule.max_positive_fade:.0%}) — "
            "a start that was too hard, not a sustainable output",
            f"the second half to {profile.fade:.1%} below the first (> {rule.max_positive_fade:.0%})",
        ),
    }
    return {gate: words[gate] for gate in failed_pacing_gates(profile, rule)}


#: How a coasting refusal names the readings at 0, by the channel's unit: what the test was, what
#: makes it so, the readings that stay, and where the protocol's even output is had instead.
_STILLNESS: dict[str, tuple[str, str, str, str]] = {
    "W": (
        "ridden with coasting", "as a hilly or technical outdoor course makes it", "pedalled",
        "ride it on a trainer, a flat road or a steady climb",
    ),
    "m/s": (
        "run with stops", "as crossings or lights make it", "moving",
        "run it on a track or a loop without stops",
    ),
}


def pacing_refusals(
    values: list[float], profile: PacingProfile, rule: ProtocolExtractionRule, *, step_s: float
) -> list[str]:
    """The pacing gates' refusals for one protocol window. The gates judge every reading,
    coasting included (the bug hunt's F1 decision): an outdoor test swung by its coasting is
    refused, never averaged into an anchor the athlete cannot hold at even power.

    What changes is the words. A gate the window's coasting alone carried past its bar says the
    test was ridden with coasting and names the share, instead of "an interval set" or
    "surges": the coasting is material (:class:`Coasting`: enough of it, and all of it in
    coasts shorter than a minute; a longer stretch at 0 is an interval's recovery or a stop) and
    the pedalled readings alone pass that gate. Every other failing gate keeps its own refusal.
    """
    failures = _pacing_failures(profile, rule)
    if not failures:
        return []
    coasting = coasting_in(values, step_s=step_s)
    carried: list[str] = []
    if coasting.material:
        pedalled = pacing_profile([value for value in values if value > 0], step_s=step_s)
        if pedalled is not None:
            still_failing = _pacing_failures(pedalled, rule)
            carried = [gate for gate in failures if gate not in still_failing]
    refusals: list[str] = []
    if carried:
        refusals.append(_coasting_refusal(coasting, [failures[gate][1] for gate in carried], rule.unit))
    refusals.extend(message for gate, (message, _statistic) in failures.items() if gate not in carried)
    return refusals


def not_sustained_refusal(zero_share: float, unit: str, what: str = "the lap") -> str:
    """The refusal of a window with more than ``config.MAX_ZERO_SHARE`` of its readings at 0 (F7):
    an interval set with stopped recoveries, or a course with that much coasting — no test."""
    stillness = "standing" if unit == "m/s" else "coasting"
    return (
        f"not a sustained effort: {zero_share:.1%} of the readings over {what} are 0 {unit}, more than "
        f"{MAX_ZERO_SHARE:.0%} — this reads as an interval set, or a course with that much {stillness}, "
        "not a test at even output"
    )


def _coasting_refusal(coasting: Coasting, carried: list[str], unit: str) -> str:
    how, why, kept, instead = _STILLNESS.get(unit, _STILLNESS["W"])
    return (
        f"the test was {how}: {coasting.share:.1%} of the lap's readings are 0 {unit}, in stretches of "
        f"up to {coasting.longest_s} s ({why}), and they alone carry {' and '.join(carried)} — the {kept} "
        f"effort passes; the protocol asks for an even output, so {instead}"
    )


def zeros_read_as_pause_flag(window: ProtocolWindow, unit: str, what: str = "this lap") -> str | None:
    """The advisory a window whose zeros had to be read as a pause carries (BH-06), or None."""
    if not window.zeros_read_as_pause:
        return None
    return (
        f"the stored stream predates pause masking and {what} held a pause, or its pause cannot be read, so a "
        f"0 {unit} bin in it cannot be told from the pause and is left out: any coasting or standing is missing "
        "from the mean, which reads high by its share (a retransform rebuilds the stream)"
    )


# ── Shared by the #148 reviews (css_review.py, battery_review.py) ───────────────────────────────────────────────


def prescribed_test_protocol(session: Session, activity: ActivityResult) -> str | None:
    """The test protocol the activity's linked plan session prescribed, if any.

    Read through the one link resolver both pipelines use. The agent names the
    protocol it is reviewing; this is the cross-check that the session was not
    prescribed as something else — a durability ride passed off as a fresh
    five-minute trial, say. An unlinked activity is not refused: the review is
    attested by the caller, as it is for ``ftp_20min``.
    """
    link = activity.planned_session_id
    if link is None:
        return None
    row = plan_sessions_for_links(session, [link]).get(link)
    return protocol_id_of(row.prescription) if row is not None else None


def stream_for(session: Session, activity_id) -> StreamPayload | None:
    row = session.execute(
        select(ActivityStream).where(ActivityStream.activity_result_id == activity_id)
    ).scalars().one_or_none()
    return decode_stream(row.payload) if row is not None else None


def lap_inventory(laps: list[ActivitySplit], limit: int = 12) -> str:
    """The laps on record, for a refusal that says what WAS found."""
    parts = []
    for lap in laps[:limit]:
        distance = f"{lap.distance_meters:g} m" if lap.distance_meters else "no distance"
        parts.append(f"#{lap.split_order} {distance} / {lap.duration_seconds} s ({lap.split_type or 'untyped'})")
    if len(laps) > limit:
        parts.append(f"… {len(laps) - limit} more")
    return "; ".join(parts) or "none"


# ── The single-activity dispatcher ───────────────────────────────────────────


def reviewable_protocols() -> list[str]:
    """Every protocol id with a server-side review, batteries included."""
    return sorted(set(PROTOCOL_EXTRACTION_RULES) | set(CSS_REVIEW_RULES) | set(BATTERY_REVIEW_RULES))


def review_output(
    session: Session, activity: ActivityResult, protocol_id: str
) -> ProtocolOutputEvidence | CssEvidence:
    """The output review for one completed single-activity protocol session.

    Dispatches on the protocol: a steady time trial goes to
    :func:`review_protocol_output`, ``css_400_200`` to :func:`review_css`, and
    a protocol in ``PROTOCOL_REVIEW_REFUSALS`` comes back as a refusal that
    names the rule the protocol reference lacks — data, not an exception, so the
    coach reads why. A battery id is a caller error here (it takes trial
    activities, not one), as is a protocol with no review of any kind.
    """
    reason = PROTOCOL_REVIEW_REFUSALS.get(protocol_id)
    if reason is not None:
        sport, anchors = DECLARABLE_TEST_PROTOCOLS[protocol_id]
        (anchor_id,) = tuple(anchors)
        return ProtocolOutputEvidence(
            protocol_id=protocol_id, activity_id=str(activity.id), anchor_id=anchor_id, sport=sport, refusals=[reason]
        )
    if protocol_id in CSS_REVIEW_RULES:
        from traen.analytics.threshold_state.css_review import review_css

        return review_css(session, activity, protocol_id)
    if protocol_id in PROTOCOL_EXTRACTION_RULES:
        return review_protocol_output(session, activity, protocol_id)
    if protocol_id in BATTERY_REVIEW_RULES:
        raise Refused(
            f"{protocol_id!r} is a multi-trial battery reviewed from its trial activities — pass activity_keys, "
            "one per trial, not one activity"
        )
    raise Refused(
        f"{protocol_id!r} has no server-side review — protocols that do: {', '.join(reviewable_protocols())}"
    )
