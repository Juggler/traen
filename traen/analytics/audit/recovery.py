"""Recovery-shape section — is there room in this week to adapt?

Counts rest/easy days and consecutive training days (seam-aware), the week's
hard, quality and VO2max sessions, and computes planned monotony/strain over the
estimated daily TSS: Foster's descriptors over the planned week's seven days, by the one
rule the executed load reads (``monotony.monotony_strain``), with no validated threshold, so no
number here is read as a risk (E-S136). Numbers only: the section raises no flag.

EXPOSURE SCOPE: AUTHORED SESSIONS ONLY, and the section says so (issue #268).
Rest days, easy days, the consecutive-training streak, the quality counts and
planned monotony/strain are all computed over what the COACH WROTE. The ramp
section is on a wider scope — authored sessions plus every declared commitment
occurrence — and reading the two as one number is how "no rest day" and "eleven
bike sessions" ended up in the same report about a week holding one authored
ride. Occurrences are passed in for one purpose only: to say how many of the
authored rest days are not actually days off (`rest_days_with_commitments`). A
commitment is never counted as a session, hard or easy — it has no prescription
to judge.

TWO COUNTS, TWO QUESTIONS (issue #227). `hard_count_*` is the RECOVERY-COST
count — the sessions hard-day spacing is about (the whole-plan check
CONSECUTIVE_HARD_SESSIONS that judged it left in plan-store package 5). `quality_count_*` is the
PHASE-STIMULUS count: hard plus the sub-threshold quality types (bike sweet
spot). They are not interchangeable, and this section used the hard count for
both, which is how a week holding three prescribed sweet-spot rides was reported
as "zero hard sessions" and warned about as an "all-easy build week". Neither
count is the share of time ABOVE threshold:
that is zone minutes, and `distribution.py` owns it (bike Z4, sweet spot
included, is the MIDDLE domain there — deliberately).

BOTH COUNTS READ THE EFFECTIVE INTENSITY (session stimulus W1b): the stricter
of the label's word and the structure's, which the assembler derives onto the
week it hands in (`general_info.effective_intensity`). A session labelled easy
whose structure is hard counts as hard and as quality, and a session whose
structure the prescription analysis reads as vo2max counts as a VO2max session
whatever its label (`vo2_by_structure`), when that reading is clean
(`PrescriptionAnalysis.structure_counts`; an RPE-authored session's reading is not).
"""

from __future__ import annotations

import datetime as dt
from typing import Collection, Sequence

from traen.analytics.audit.common import dated_sessions, workout_type
from traen.analytics.audit.constants import VO2_TYPES
from traen.analytics.audit.models import RecoverySection
from traen.analytics.monotony import monotony_strain
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import week_monday
from traen.plan.schema import WeekFile
from traen.plan.validation import is_hard_session, is_quality_session


def build_recovery_section(
    *,
    week: WeekFile,
    prev_week: WeekFile,
    daily_tss: dict[dt.date, float],
    occurrences: Sequence[CommitmentOccurrence] = (),
    vo2_by_structure: Collection[int] = frozenset(),
) -> RecoverySection:
    """``vo2_by_structure`` holds ``id(session)`` of each session of ``week`` whose
    structure the prescription analysis reads as vo2max (the assembler's analyses)."""
    monday = week_monday(week.iso_week)
    span = [monday + dt.timedelta(days=i) for i in range(7)]
    dated = dated_sessions(week)

    sessions_on: dict[dt.date, list] = {}
    for d, s in dated:
        sessions_on.setdefault(d, []).append(s)

    rest_days = sum(1 for d in span if d not in sessions_on)
    # A day with no AUTHORED session is a rest day for this section, and may
    # still be a day the athlete rides to work. Counted, never subtracted: the
    # rest-day count is about what the coach planned (issue #268).
    commitment_days = {occ.day for occ in occurrences}
    rest_days_with_commitments = sum(
        1 for d in span if d not in sessions_on and d in commitment_days
    )
    # An EASY day is a day carrying no quality of any kind. A day whose only
    # session is a sweet-spot ride is not an easy day just because the ride is
    # not hard — calling it one is the same conflation as calling the week
    # all-easy (issue #227).
    easy_days = sum(
        1
        for d in span
        if d in sessions_on and not any(is_quality_session(s) for s in sessions_on[d])
    )

    hard_by_sport: dict[str, int] = {}
    quality_by_sport: dict[str, int] = {}
    vo2_total = 0
    hard_total = 0
    quality_total = 0
    for _, s in dated:
        if is_hard_session(s):
            hard_total += 1
            hard_by_sport[s.sport] = hard_by_sport.get(s.sport, 0) + 1
        if is_quality_session(s):
            quality_total += 1
            quality_by_sport[s.sport] = quality_by_sport.get(s.sport, 0) + 1
        if workout_type(s) in VO2_TYPES.get(s.sport, frozenset()) or id(s) in vo2_by_structure:
            vo2_total += 1

    # Longest run of consecutive training dates that touches the audited week.
    training_dates = {d for d, _ in dated} | {d for d, _ in dated_sessions(prev_week)}
    max_streak = 0
    for d in sorted(training_dates):
        if d - dt.timedelta(days=1) in training_dates:
            continue  # not a streak start
        length = 1
        while d + dt.timedelta(days=length) in training_dates:
            length += 1
        streak_end = d + dt.timedelta(days=length - 1)
        if streak_end >= monday:  # streak reaches into the audited week
            max_streak = max(max_streak, length)

    monotony, strain = monotony_strain([daily_tss.get(d, 0.0) for d in span])

    notes: list[str] = []
    if rest_days_with_commitments:
        notes.append(
            f"EXPOSURE SCOPE authored_only: {rest_days_with_commitments} of the {rest_days} rest "
            "day(s) carry a standing commitment — free of authored training, not free of "
            "activity; the ramp counts the exposure they add."
        )
    elif occurrences:
        notes.append(
            f"EXPOSURE SCOPE authored_only: {len(occurrences)} standing-commitment occurrence(s) "
            "this week are not counted in any figure here; the ramp counts them."
        )

    return RecoverySection(
        rest_days=rest_days,
        easy_days=easy_days,
        rest_days_with_commitments=rest_days_with_commitments,
        max_consecutive_training_days=max_streak,
        hard_count_total=hard_total,
        hard_count_by_sport=hard_by_sport,
        quality_count_total=quality_total,
        quality_count_by_sport=quality_by_sport,
        vo2_count_total=vo2_total,
        planned_monotony=None if monotony is None else round(monotony, 1),
        planned_strain=None if strain is None else round(strain, 1),
        notes=notes,
    )
