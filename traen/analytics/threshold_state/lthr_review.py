"""Reviewed LTHR — compute the anchor from stored samples, gate it, hand the
judgement to the athlete's Claude.

LTHR is never auto-derived (``candidates.py`` says why) and no protocol declares
it from a typed-in number. This module is the middle path the LTHR spec calls
for: **code does the arithmetic and the mechanical gates; the athlete's Claude
judges the day.** Heat, illness, dehydration and disagreement with the standing
anchor are not gateable from a stored row, so they are surfaced as context and
left to the reviewer. Everything a machine can settle is settled here.

The split matters because of what LTHR costs to get wrong. ``build_threshold_dict``
returns usable anchors only, and it feeds ``sync._get_athlete_metrics`` ->
``_sport_lthr`` -> ``_compute_hr_load_score``: with no usable LTHR a bike or run
session with no power meter and no pace anchor gets **no load score at all**. And
``STALENESS_BANDS[LTHR_*]`` keeps an LTHR fresh for half a year and usable for a
whole one (aging to 365 days; past that the targeting read drops it as stale). A
wrong value sets HR zones and load for a year unless something replaces it, which
is why the gates here are refusals rather than warnings.

The evidence this returns is consumed twice: by the ``test_review`` MCP tool
so the athlete's Claude can judge, and by ``declare_threshold`` at write time, which
recomputes it and refuses a declared value that does not match. The agent
therefore cannot inflate its own evidence — it can only accept or decline what
the samples say.
"""

from __future__ import annotations

import statistics

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from traen.analytics.threshold_state.candidates import (
    athlete_flagged,
    lap_wall_clock_end,
    main_protocol_split,
    population_cv,
    protocol_window,
)
from traen.analytics.threshold_state.config import (
    LTHR_DRIFT_FLAG_BPM,
    LTHR_MAX_CV,
    LTHR_WINDOW_RULES,
    MIN_PROTOCOL_RPE,
)
from traen.analytics.threshold_state.maximality import credible_maximality
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES, sport_word
from traen.db.models import ActivityResult, ActivityStream, AnchorId, AnchorSport
from traen.enums import HrSource
from traen.schemas.streams import decode_stream

# The reviewed path admits ONE sensor value. Owner decision, 2026-07-31: "we only
# trust real data from strap". WRIST_OPTICAL degrades exactly where a threshold
# test is measured; UNKNOWN means the FIT did not say; NULL means no FIT was ever
# read. None of the three is evidence, and a permanent wrong anchor is worse than
# a missing one.
_TRUSTED_HR_SOURCE = HrSource.PAIRED_SENSOR



class LthrWindowEvidence(BaseModel):
    """What the stored samples say about one protocol's LTHR window."""

    protocol_id: str
    activity_id: str
    anchor_id: AnchorId | None = None
    sport: AnchorSport | None = None

    lthr_bpm: int | None = Field(None, description="The computed anchor — mean HR over the window.")
    window_seconds: int | None = None
    samples: int = 0
    mean_bpm: float | None = None
    median_bpm: float | None = None
    cv: float | None = Field(None, description="Coefficient of variation over the window (0-1).")
    drift_bpm: float | None = Field(
        None, description="Second-half mean minus first-half mean. ~6 bpm is normal, not a defect."
    )

    hr_source: HrSource | None = None
    # Context the athlete's Claude judges; deliberately NOT gated.
    weather: dict | None = None
    #: The athlete's effort, as every read publishes it (``output_review.publish_effort``): the
    #: RPE the maximality gate used (1-10) and its source, the watch's own when it differs, the
    #: feel (1-5) and its source.
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None
    watch_rpe: float | None = None
    feel: int | None = None
    feel_source: str | None = None

    usable: bool = False
    refusals: list[str] = Field(default_factory=list, description="Why it cannot be declared. Empty when usable.")
    flags: list[str] = Field(default_factory=list, description="Advisory — worth weighing, never blocking.")


def review_lthr_window(session: Session, activity: ActivityResult, protocol_id: str) -> LthrWindowEvidence:
    """Compute and gate the LTHR window for one completed protocol session.

    Never raises for a failed gate — a refusal is data the caller reports. Only a
    protocol id with no LTHR window is an outright error, because that is a bug in
    the caller rather than a fact about the activity.
    """
    evidence = LthrWindowEvidence(protocol_id=protocol_id, activity_id=str(activity.id))
    rule = LTHR_WINDOW_RULES.get(protocol_id)
    if rule is None:
        declarable = ", ".join(sorted(LTHR_WINDOW_RULES))
        raise ValueError(f"{protocol_id!r} has no LTHR window — protocols that do: {declarable}")

    evidence.anchor_id = rule.anchor_id
    evidence.sport = rule.sport
    evidence.window_seconds = rule.window_seconds
    evidence.hr_source = activity.hr_source
    evidence.weather = activity.weather

    refusals = evidence.refusals
    if activity.sport_type is not SPORT_TYPES.get(rule.sport):
        refusals.append(
            f"{protocol_id} is a {sport_word(rule.sport)} protocol but this activity is {activity.sport_type.value}"
        )
    # A recording flagged as a glitch is no evidence, whatever its HR channel looks like: the flag
    # is the athlete's or the operator's word (WP34). Only the flag: the rest of
    # ``BLOCKING_ANOMALIES`` would change verdicts for athletes with no flag at all.
    if athlete_flagged(activity.anomalies):
        from traen.analytics.flagged_recording import flag_reason, flagged_refusal

        refusals.append(flagged_refusal(flag_reason(session, activity)))
    # Part of its heart rate estimated or withheld by a correction (WP47): no threshold reads an estimate.
    from traen.hr_quality.reads import hr_not_measured, hr_not_measured_refusal

    if hr_not_measured(activity.anomalies):
        refusals.append(hr_not_measured_refusal())
    if activity.hr_source is not _TRUSTED_HR_SOURCE:
        seen = activity.hr_source.value if activity.hr_source else "not recorded"
        refusals.append(
            f"HR came from {seen}, not a paired sensor — a reviewed LTHR needs a strap "
            "(wrist optical is unreliable at threshold intensity)"
        )
    from traen.analytics.threshold_state.output_review import publish_effort
    from traen.db.scoped import session_reports_by_raw_id

    stored = session_reports_by_raw_id(session, [activity.raw_activity_id]).get(
        activity.raw_activity_id
    )
    # Record the value the gate actually used, and where it came from. Without
    # this the payload could say usable=true with both columns null and no effort
    # shown at all — a pass an audit could not explain.
    publish_effort(evidence, activity, stored)
    if not credible_maximality(activity, stored):
        refusals.append(f"no reported effort at or above RPE {MIN_PROTOCOL_RPE} — maximality is not established")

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
        evidence.usable = False
        return evidence

    main_split, effort_start_s = main

    stream_row = session.execute(
        select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
    ).scalars().one_or_none()
    if stream_row is None:
        refusals.append("no stored HR stream for this activity")
        evidence.usable = False
        return evidence

    stream = decode_stream(stream_row.payload)
    # The window is the TAIL of the effort: ftp_20min's tail is the whole 20 min,
    # threshold_pace_30min's is the final 20 of 30 (skipping the ramp-up, which is
    # the entire point of Friel's derivation). The effort ends where its lap does on
    # the wall clock, not at its offset plus its timer, which a pause inside the lap
    # cuts short (BH-69).
    effort_end_s, paused = lap_wall_clock_end(activity.splits, main_split, stream)
    if rule.window_seconds >= rule.target_duration_seconds:
        # The whole effort lap — the window its output is read over — whatever pauses it held.
        window_start_s, active_s = effort_start_s, main_split.duration_seconds
    else:
        # The final window_seconds of the lap's wall clock. Where a pause fell inside the
        # lap is not on record, so one inside the tail costs coverage, as a dropout would.
        window_start_s = max(effort_start_s, effort_end_s - rule.window_seconds)
        active_s = effort_end_s - window_start_s

    window = protocol_window(
        stream,
        channel="hr",
        start_seconds=window_start_s,
        end_seconds=effort_end_s,
        active_seconds=active_s,
        paused=paused,
    )
    if window is None:
        refusals.append(
            f"HR samples over the {rule.window_seconds // 60}-minute window are missing or below "
            "the coverage floor"
        )
        evidence.usable = False
        return evidence

    values = window.values
    evidence.samples = len(values)
    evidence.mean_bpm = round(statistics.mean(values), 1)
    evidence.median_bpm = round(statistics.median(values), 1)
    evidence.cv = round(population_cv(values), 4)
    midpoint = len(values) // 2
    evidence.drift_bpm = round(statistics.mean(values[midpoint:]) - statistics.mean(values[:midpoint]), 1)
    evidence.lthr_bpm = round(evidence.mean_bpm)

    if evidence.cv > LTHR_MAX_CV:
        refusals.append(
            f"HR varied too much across the window (cv {evidence.cv:.1%} > {LTHR_MAX_CV:.0%}) — "
            "this reads as an interval set, not a steady time trial"
        )
    if evidence.drift_bpm > LTHR_DRIFT_FLAG_BPM:
        # Advisory by owner decision: drift is contextual, and ~6 bpm is normal.
        evidence.flags.append(
            f"cardiovascular drift {evidence.drift_bpm:.0f} bpm is high (typical is ~6) — "
            "check heat, hydration, or a start that was too hard before accepting this value"
        )

    evidence.usable = not refusals
    return evidence


def load_activity_for_review(session: Session, activity_id: str) -> ActivityResult | None:
    """Fetch one activity with its splits, by either handle.

    Through the shared resolver, so the test-review tools accept the durable
    ``activity_key`` the activity reads publish as well as the analytics id —
    one handle contract across every tool that names an activity.
    """
    from traen.analytics.activity_view import resolve_activity

    activity = resolve_activity(session, activity_id)
    if activity is None:
        return None
    return session.execute(
        select(ActivityResult)
        .where(ActivityResult.id == activity.id)
        .options(selectinload(ActivityResult.splits))
    ).scalars().one()
