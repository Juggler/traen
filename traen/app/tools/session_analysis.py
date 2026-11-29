"""The session toolkit — seven read tools over one executed activity (epic #318, #320 + #321).

Toolkit I: ``session_context`` (everything around the session, with
provenance), ``session_structure`` (the segment map — the addressing scheme
every other tool takes), ``session_series`` (bounded channel arrays over a
window) and ``session_stats`` (a closed vocabulary of statistics per segment
× channel). Toolkit II: ``session_kinetics`` (the shape of one channel inside
one segment — climb-then-plateau or continued climb, decided by a printed
rule; on a rest's HR, what it recovered between two reps), ``session_compare``
(segment against segment, in one session or across two) and
``session_history`` (this exact workout, the last N times, by structure
signature). All seven are pure reads over
``traen.analytics.session_analysis``: no write, no coaching judgment, no
clock (``session_context`` and the signature form of ``session_history`` read
on the athlete's today, which they hand the read as ``as_of``). Every result
carries the stream's ``coverage`` block.

**The MCP pivot** (``b5ff3d60:wiki/overall-project/mcp-pivot/``): ``session_context``,
``session_structure`` and ``session_stats`` are published; the other four are
optional (``OPTIONAL_TOOLS``). ``session_recovery`` was folded into
``session_kinetics``. Each docstring is the published description, so it is one
short paragraph: what the tool returns, then when to use it. The semantics
behind it — the bounds, the rules, why each refusal — live in the comments above
each function and in the analytics modules, which are not published. A
description names only published tools, and a statistic is taken as text
(``StatText``), which keeps ``session_stats`` and ``session_compare`` inside
their definition budget.

``session_stats`` publishes the grammar of both its mini-syntaxes as patterns on
the items it takes (the toolkit evaluation's item 5, 2026-10-17): its segments
(``SegmentId``, the segment-id grammar) and its statistics
(``StatTextWithPattern``), each the pattern of the parser that validates it, so a
typo fails argument validation, naming the forms, before any read.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from traen.db.session import open_session
from traen.db.tenancy import athlete_context
from traen.memo import analytics_memo, bounded_reads
from traen.schemas.segment_id import SegmentId
from traen.schemas.stat_vocabulary import StatText, StatTextWithPattern

# Every parameter description is at most 100 characters (the pivot's budget), and
# says only what the name does not: the tool's description carries the meaning.
_ACTIVITY_KEY_DESC = "From recent_activities."
_SEGMENTS_DESC = "From session_structure (rep:2, rest:2, …), or t:START-END in seconds."
_CHANNELS_DESC = "hr, power, speed, cadence, altitude, gct, …"


# session_context composes, in one read: the activity's identity and load (its
# device facts are activity_detail's) and its conditions (the environment resolver's,
# as each comparable's: the weather, or the named reason there is none); the planned
# session it resolved to through week_review's claim resolution (by fit, plus the
# same-day inference), with its purpose, general_info and full prescription tree, or
# a note saying why there is none; the day's other planned sessions and executed
# activities; the executed load per sport over the 72 h before the start (a sum of
# stored load scores, unscored sessions counted apart); the morning-of and
# morning-after wellness (the night and morning metrics), each metric against its
# chronic median, or not_observed, and apart from them the session day's stress and
# Body Battery low (`day_aggregates`: Garmin takes both over the whole day, the session
# included; on the athlete's today, the day so far, unscored); the athlete's words
# verbatim (the post-session record, the row's notes, the comments on the planned
# session); and the newest three comparable sessions by
# structure signature (session_history's read — an empty list under status
# "carried" means none in the window, never "not looked"). Each section carries its
# provenance; `not_carried` names what it leaves to other reads; an unknown or
# ambiguous key is refused.
def session_context(
    activity_key: Annotated[str, Field(description=_ACTIVITY_KEY_DESC)],
) -> dict:
    """One completed activity in context: its identity, load and conditions, the planned
    session it matched (purpose and full prescription), the day's other sessions, the load
    of the 72 h before, the morning-of and morning-after wellness against the athlete's
    medians, their own words (report, notes, comments) and the newest three comparable
    sessions. Read it first; then session_structure."""
    from traen.analytics.session_analysis.toolkit_reads import session_context as read
    from traen.timezone import athlete_today

    with athlete_context(), analytics_memo(), open_session() as session:
        return read(session, activity_key=activity_key, as_of=athlete_today().isoformat())


# session_structure: the alignment (`alignment.basis`) is the comparator's —
# `comparator`: rep:N IS the detected bout the adherence comparator paired with the
# plan's N-th rep (its N-th counted work step: an easy work step leading or trailing the
# repeats is the warmup or cooldown, `adherence.rep_plan`), rest:N the recovery after it, unmatched:N a bout paired with
# no step (recovery:N the gap after it), `missing` the prescribed steps no bout was
# found for; `comparator_laps`: a graded test judged on the recorded laps;
# `bouts_only`: the detector's bouts as work:N / recovery:N when there is no plan or
# the comparator did not apply (`alignment.reason` says why); `lengths`: a pool swim's
# lengths grouped into reps (targets attached positionally only when the counts
# agree); `laps`: a lapped swim's work laps; `none`: one steady segment. `steady` (the
# whole session as one effort) is present whenever reps were not aligned. A target
# resolves through the comparator's anchor rule on the session's own day, on the one
# set its outcome is scored on (`session_analysis/subject.py`, "Which anchors"):
# `resolution` is resolved, no_target (an RPE-only or open step) or no_anchor (that set
# holds no value for the anchor — no target, never one the outcome was not scored on); a
# target resolved on a stale or provisional anchor names it in `anchor_status`, absent when
# fresh (E-S192). Offsets share the stored bins' time base; ids are stable for the stored rows.
def session_structure(
    activity_key: Annotated[str, Field(description=_ACTIVITY_KEY_DESC)],
) -> dict:
    """The segment map of one activity — the ids every session read takes: warmup, rep:N,
    rest:N and cooldown (reps aligned to the plan), work:N and recovery:N (detected bouts,
    no plan), unmatched:N, and steady (the whole session). Each has start_s and end_s, the
    prescribed target resolved on that day's anchors, and the rep's outcome; missing lists
    planned reps not done. Read it before session_stats."""
    from traen.analytics.session_analysis.toolkit_reads import session_structure as read

    with athlete_context(), analytics_memo(), bounded_reads(), open_session() as session:
        return read(session, activity_key=activity_key)


# session_series: each point is the mean of the stored 5 s bins whose centre falls in
# it; smooth_s is a centred moving average that leaves a null gap null, applied as the
# odd multiple of step_s at or above the request (stated in smooth_s_applied). A
# request over MAX_POINTS values (points × carried channels) is REFUSED with the
# smallest step_s that fits, never thinned or truncated. A channel the stream does not
# carry is listed under not_carried (no zero series); a t:START-END span past the
# session's total_s is refused.
def session_series(
    activity_key: Annotated[str, Field(description=_ACTIVITY_KEY_DESC)],
    channels: Annotated[list[str], Field(min_length=1, description=_CHANNELS_DESC)],
    window: Annotated[list[str], Field(min_length=1)],
    step_s: Annotated[int | None, Field(ge=1, description="A multiple of 5. Default 5.")] = None,
    smooth_s: Annotated[int | None, Field(ge=1, description="At least step_s. Default none.")] = None,
) -> dict:
    """Stream channels over a window (segment ids or t:START-END spans), resampled to step_s
    and optionally smoothed by a centred average over smooth_s: t_s, values per channel
    (null for a gap) and segment markers. Over 2,400 values (points × channels) is refused
    with the smallest step_s that fits."""
    from traen.analytics.session_analysis.toolkit_reads import session_series as read

    with athlete_context(), analytics_memo(), open_session() as session:
        return read(
            session, activity_key=activity_key, channels=channels, window=window, step_s=step_s, smooth_s=smooth_s
        )


# session_stats: computed over the stored 5 s bins whose centre falls inside each
# segment, only what was asked. sd is the sample sd (n − 1) and cv sd/mean in %, both
# needing n ≥ 2; slope_per_min is the least-squares slope at the bins' real times;
# the halves and quarters are time halves and quarters; value_at(T) is the segment's
# bin containing T s after its start, else its edge bin (T equal to the segment's
# length reads its last bin, never the next segment's); time_above/below count seconds strictly
# above/below X, with `fraction` the share of observed samples; time_in_band without a
# band counts the segment's PRESCRIBED target — a percent-of-anchor target ±
# tolerance (the comparator's 5 %), a zone target's own bounds — and the band counted
# is returned under `band`. Every value carries a status (ok, not_carried, no_samples,
# insufficient_n, no_target, no_anchor, target_not_on_channel, outside_window), never a
# silent zero. Targets resolve on the anchors in force on the session's day; an
# unknown segment id is refused, naming the ids the structure has. A segment or a
# statistic outside its grammar is refused at validation, naming the forms; the
# statistics need no example in their own description: the pattern shows the forms.
def session_stats(
    activity_key: Annotated[str, Field(description=_ACTIVITY_KEY_DESC)],
    segments: Annotated[list[SegmentId], Field(min_length=1, description=_SEGMENTS_DESC)],
    channels: Annotated[list[str], Field(min_length=1, description=_CHANNELS_DESC)],
    stats: Annotated[list[StatTextWithPattern], Field(min_length=1)],
) -> dict:
    """Statistics per segment and channel over 5 s bins, each with n and a status: mean,
    median, min, max, sd, cv, slope_per_min, first_half_mean, second_half_mean,
    quartile_means, value_at(T) at T s into the segment, time_above(X), time_below(X) in the
    channel's unit, time_in_band (the prescribed target ±5 %, or its zone),
    time_in_band(LO..HI), time_in_band(±P%)."""
    from traen.analytics.session_analysis.toolkit_reads import session_stats as read

    with athlete_context(), analytics_memo(), bounded_reads(), open_session() as session:
        return read(session, activity_key=activity_key, segments=segments, channels=channels, stats=stats)


# session_kinetics reads the model-free numbers off the stored 5 s bins (times are
# bin centres from the segment's start): start/end, the plateau value (the mean over
# the TAIL, the last PLATEAU_TAIL_FRACTION = 1/3 of the segment) and the late slope
# over it, plateau_from_s, the rise, time_to_pct (50/63/90/95 % of the rise; `flat`
# under MIN_RISE_PCT = 1 %), the onset lag and the overshoot. The verdict:
# plateau_reached is true when |late slope| ≤ PLATEAU_SLOPE_BOUND_PCT_PER_MIN = 0.5 %
# of the plateau value per minute, false above it, indeterminate under
# MIN_KINETICS_SAMPLES = 12 observed bins or MIN_TAIL_SAMPLES = 4 in the tail —
# engineering thresholds, never a word about the athlete; `decided_by` prints the
# rule and its numbers. fit=true adds a mono-exponential (tau by a fixed golden-
# section search; fit_quality bands rmse against the rise) that never replaces the
# model-free numbers. On a rest (rest:N / recovery:N) the plateau rule is
# not_applicable, and on hr the `recovery` block — the former session_recovery —
# reads HR at 30/60/120 s into the rest against the preceding rep's last observed
# bin, the nadir, the next rep's first bin and the rest's length against the plan.
def session_kinetics(
    activity_key: Annotated[str, Field(description=_ACTIVITY_KEY_DESC)],
    segment: Annotated[str, Field(
        description="One segment id from session_structure (rep:3, rest:2, …) or t:START-END.",
    )],
    channel: Annotated[str, Field(description="One stream channel: hr, power, speed, cadence, …")],
    fit: Annotated[bool, Field(
        description="Also fit a mono-exponential (tau, asymptote, fit_quality). Default false.",
    )] = False,
) -> dict:
    """How one channel moved inside one segment: start, end, the tail's mean and slope,
    the rise, time to 50/63/90/95 % of it, onset, overshoot, an optional exponential fit.
    Except on a rest, plateau_reached is true when the tail's slope is within 0.5 % of its
    mean per minute; the rule is printed. On a rest's hr it adds the recovery: the drop at
    30/60/120 s, the nadir, its length against the plan."""
    from traen.analytics.session_analysis.toolkit_reads import session_kinetics as read

    with athlete_context(), analytics_memo(), open_session() as session:
        return read(session, activity_key=activity_key, segment=segment, channel=channel, fit=fit)


# session_compare: both sides are ordinary session_stats reads over one segment each,
# so every number is one session_stats would return; deltas are b − a wherever both
# sides are ok (`unavailable` otherwise, with both statuses; quartile_means compares
# quarter by quarter). Each side carries its own day's anchors (anchors_as_of), and
# anchors_differ names any anchor whose value moved between the two days, so a target
# comparison across sessions is never silent about it. HR at matched power: the mean
# HR of each side over the bins whose power lies within ±MATCHED_POWER_TOLERANCE_PCT =
# 5 % of side a's mean power (side a is the reference); a side with fewer than
# MIN_MATCHED_BINS = 6 such bins reads insufficient_n; the rule is printed. An unknown
# segment on either side is refused, naming that side's ids.
def session_compare(
    activity_key: Annotated[str, Field(description="Side a's, from recent_activities.")],
    a: Annotated[str, Field(description="Side a's segment id, the reference, e.g. rep:1.")],
    b: Annotated[str, Field(description="Side b's segment id, e.g. rep:5.")],
    channels: Annotated[list[str], Field(min_length=1)],
    stats: Annotated[list[StatText], Field(min_length=1)],
    b_activity_key: Annotated[str | None, Field(description="Side b's activity, when not side a's.")] = None,
) -> dict:
    """Segment against segment, in one session or across two: each side's session_stats
    rows, target and anchors that day; the deltas b − a; HR at matched power (bins within
    ±5 % of side a's mean power); the anchors that differ between the days. channels and
    stats as in session_stats."""
    from traen.analytics.session_analysis.toolkit_reads import session_compare as read

    with athlete_context(), analytics_memo(), open_session() as session:
        return read(
            session, activity_key=activity_key, a=a, b=b, channels=channels, stats=stats,
            b_activity_key=b_activity_key,
        )


# session_history: the signature `sport|basis:label|structure|Nx|work=band|rest=band|
# target=mode` comes from the PLAN when the activity resolved to one (workout_type, the
# flattened work-step count, the bands of the median work-step and rest durations, the
# first work step's targeting mode), else from the stored intent and bouts. The bands
# are engineering ladders bracketing the common rep lengths; two sessions match when
# the strings are equal. Every candidate's plan is resolved the way the subject's is.
# With activity_key only sessions BEFORE the subject count (the read is clock-free);
# with a signature the window ends on the athlete's today. Matches come newest first,
# at most MAX_HISTORY = 10 (`truncated` says when more matched), over HISTORY_MONTHS = 6
# by default; each has its anchors on its own day, its conditions, has_stream and a
# one-line session_stats summary over its reps.
def session_history(
    activity_key: Annotated[str | None, Field(
        description="The subject's activity_key; the window ends at its day. Give this or signature.",
    )] = None,
    signature: Annotated[str | None, Field(
        description="A signature string a result printed; the window then ends today.",
    )] = None,
    months: Annotated[int | None, Field(ge=1, le=24, description="Months back. Default 6.")] = None,
) -> dict:
    """Past sessions with the same structure (sport, workout type, rep count, rep and rest
    length bands, target mode): newest first, at most 10, from the 6 months before the
    activity — or before today, given a printed signature — each with its anchors that day,
    its conditions and a one-line summary over its reps."""
    from traen.analytics.session_analysis.toolkit_reads import session_history as read
    from traen.timezone import athlete_today

    with athlete_context(), analytics_memo(), open_session() as session:
        as_of = athlete_today().isoformat() if (signature and not activity_key) else None
        return read(session, activity_key=activity_key, signature=signature, months=months, as_of=as_of)
