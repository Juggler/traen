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

ONE DEFINITION OF A TRAINING DAY, ON BOTH SIDES OF TODAY (WORKLOG D223, E-S207, E-S208). A training
day holds a run, ride, swim or strength session (`TRAINING_SPORTS`) that is not rehab
(`common.is_rehab`: strength typed rehab or mobility) and not a standing commitment:
`is_training_session` for an authored session, `is_training_activity` for a recorded one, which
is rehab when it completed a rehab session and a commitment when it is commitment-shaped
(`week.commitment_shaped_activity_ids`). The other sport (walks, hikes, yoga, the modes traen files
as `other`) makes no training day on either side: a recorded walk carries no intent, and a daily
walk would make every day one. So a rest day is a day with no such session: one holding only rehab
counts, by type and not by duration (E-S24's limit: rehab loads its tissue, so the day line prints
its minutes), and the counts say how many held rehab only, another sport or a commitment.

TRAINING DAYS IN A ROW (`training_days_in_a_row`): the most consecutive training days that hold a
day of the audited week, counted to its Sunday and back from it at most `STREAK_CAP_DAYS`; the days
before the athlete's today read as recorded, today and after as the plan holds them (an authored
session today counts, whether or not it is done yet), so a missed session breaks the run and an
unplanned recorded one makes it. The caller resolves both sides (`dated.assemble_dated_audit`);
given none, the week's and the week before's authored sessions are the days. A description with no
threshold (E-S208): no source counts consecutive training days.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Collection, Literal, NamedTuple, Sequence

from traen.analytics.audit.common import dated_sessions, is_rehab, planned_minutes, session_minutes, workout_type
from traen.analytics.audit.constants import ENDURANCE_SPORTS, VO2_TYPES
from traen.analytics.audit.models import DayCommitment, DaySession, PlannedDay, RecoverySection
from traen.analytics.monotony import monotony_strain
from traen.db.models import ActivityResult
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import iso_week_of, week_monday
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import effective_intensity, is_hard_session, is_quality_session
from traen.timezone import athlete_day, athlete_zone

#: The sports whose sessions make a training day (the module's docstring).
TRAINING_SPORTS = frozenset({"run", "bike", "swim", "strength"})
#: The most training days in a row counted back; a run this long prints ``90+``.
STREAK_CAP_DAYS = 90


def is_training_session(session: PlannedSession) -> bool:
    """Whether an authored session makes a training day: one of :data:`TRAINING_SPORTS`, not rehab."""
    return session.sport in TRAINING_SPORTS and not is_rehab(session)


def is_training_activity(sport: str, *, rehab: bool, commitment: bool) -> bool:
    """Whether a recorded activity makes a training day, by the rule :func:`is_training_session`
    holds an authored one to: one of :data:`TRAINING_SPORTS`, not one that completed a rehab session
    (``rehab``), not a standing commitment's (``commitment``)."""
    return sport in TRAINING_SPORTS and not rehab and not commitment


#: The recorded activities of one ISO week that make no training day by their sport alone, by
#: ``ActivityResult`` id: ``rehab`` (it completed a rehab session) or ``commitment`` (commitment-shaped).
#: ``executed_sessions.activity_kinds`` reads it; an id it does not hold is the activity's sport alone.
ActivityKinds = Callable[[str], Mapping[str, Literal["rehab", "commitment"]]]


class RecordedTraining(NamedTuple):
    """The recorded side of the training days (:func:`recorded_training`)."""

    #: The training days before today the read reached.
    days: frozenset[dt.date]
    #: The recorded activities that completed a rehab session, of every week read.
    rehab_ids: frozenset[str]


def recorded_training(
    activities: Sequence[ActivityResult], kinds: ActivityKinds, *, first_monday: dt.date, last_day: dt.date,
    today: dt.date, authored: Collection[dt.date], zone: dt.tzinfo | None = None,
) -> RecordedTraining:
    """The recorded training days (:func:`is_training_activity`, each activity on its athlete day):
    those from the week before ``first_monday`` to the day before ``today``, at most ``last_day``, and
    back from the earlier of ``first_monday`` and ``today``, day by day while each is one, at most
    :data:`STREAK_CAP_DAYS` before ``first_monday``, when a run of training days can reach
    ``first_monday`` from there (``authored``: the plan's training days from ``today`` on). ``kinds``
    is read only for a week holding an activity on a day asked about; its rehab activities are named
    for every week read, today's too (the previous week's rehab row, ``baselines.previous_week``)."""
    zone = zone or athlete_zone()
    by_day: dict[dt.date, list[ActivityResult]] = {}
    for a in activities:
        by_day.setdefault(athlete_day(a.started_at, zone), []).append(a)
    rehab: set[str] = set()

    def kinds_on(day: dt.date) -> Mapping[str, str]:
        found = kinds(iso_week_of(day))
        rehab.update(key for key, kind in found.items() if kind == "rehab")
        return found

    def training(day: dt.date) -> bool:
        if day not in by_day:
            return False
        found = kinds_on(day)
        kind = {id(a): found.get(str(a.id)) if found else None for a in by_day[day]}
        return any(
            is_training_activity(a.sport_type.value, rehab=kind[id(a)] == "rehab",
                                 commitment=kind[id(a)] == "commitment")
            for a in by_day[day]
        )

    week_before = first_monday - dt.timedelta(days=7)
    days = {d for i in range((min(last_day, today - dt.timedelta(days=1)) - week_before).days + 1)
            if training(d := week_before + dt.timedelta(days=i))}
    if week_before <= today <= last_day and today in by_day:
        kinds_on(today)
    start = min(first_monday, today)
    if first_monday in days or all(start + dt.timedelta(days=i) in authored
                                   for i in range((first_monday - start).days + 1)):
        day = start - dt.timedelta(days=1)
        while day >= first_monday - dt.timedelta(days=STREAK_CAP_DAYS) and training(day):
            days.add(day)
            day -= dt.timedelta(days=1)
    return RecordedTraining(days=frozenset(days), rehab_ids=frozenset(rehab))


def training_days_in_a_row(monday: dt.date, training_days: Collection[dt.date]) -> int:
    """The most consecutive ``training_days`` that hold a day of the week starting ``monday``,
    counted to its Sunday, at most :data:`STREAK_CAP_DAYS`."""
    def ending(day: dt.date) -> int:
        n = 0
        while n < STREAK_CAP_DAYS and day - dt.timedelta(days=n) in training_days:
            n += 1
        return n

    return max(ending(monday + dt.timedelta(days=i)) for i in range(7))


def build_recovery_section(
    *,
    week: WeekFile,
    prev_week: WeekFile,
    daily_tss: dict[dt.date, float],
    occurrences: Sequence[CommitmentOccurrence] = (),
    vo2_by_structure: Collection[int] = frozenset(),
    training_days: Collection[dt.date] | None = None,
    today: dt.date | None = None,
    done: Collection[str] = frozenset(),
) -> RecoverySection:
    """``vo2_by_structure`` holds ``id(session)`` of each session of ``week`` whose
    structure the prescription analysis reads as vo2max (the assembler's analyses).
    ``training_days`` are the training days around the week, both sides of ``today`` resolved
    (the module's docstring); ``done`` the ids of the week's sessions an activity matched, which
    with ``today`` give each day's sessions their status."""
    monday = week_monday(week.iso_week)
    span = [monday + dt.timedelta(days=i) for i in range(7)]
    dated = dated_sessions(week)

    sessions_on: dict[dt.date, list] = {}
    for d, s in dated:
        sessions_on.setdefault(d, []).append(s)
    training_on = {d for d, s in dated if is_training_session(s)}

    rest = [d for d in span if d not in training_on]
    # A day with no AUTHORED training session is a rest day for this section, and may
    # still be a day the athlete rides to work. Counted, never subtracted: the
    # rest-day count is about what the coach planned (issue #268).
    commitment_days = {occ.day for occ in occurrences}
    rest_days_with_commitments = sum(1 for d in rest if d in commitment_days)
    rest_days_other = sum(1 for d in rest if any(s.sport not in TRAINING_SPORTS for s in sessions_on.get(d, ())))
    rest_days_rehab_only = sum(
        1 for d in rest if sessions_on.get(d) and all(is_rehab(s) for s in sessions_on[d])
    )
    # An EASY day is a training day carrying no quality of any kind. A day whose only
    # session is a sweet-spot ride is not an easy day just because the ride is
    # not hard — calling it one is the same conflation as calling the week
    # all-easy (issue #227).
    easy_days = sum(
        1
        for d in span
        if d in training_on and not any(is_quality_session(s) for s in sessions_on[d])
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

    if training_days is None:
        training_days = training_on | {d for d, s in dated_sessions(prev_week) if is_training_session(s)}
    max_streak = training_days_in_a_row(monday, training_days)

    monotony, strain = monotony_strain([daily_tss.get(d, 0.0) for d in span])

    notes: list[str] = []
    if rest_days_with_commitments:
        notes.append(
            f"EXPOSURE SCOPE authored_only: {rest_days_with_commitments} of the {len(rest)} rest "
            "day(s) carry a standing commitment — free of authored training, not free of "
            "activity; the ramp counts the exposure they add."
        )
    elif occurrences:
        notes.append(
            f"EXPOSURE SCOPE authored_only: {len(occurrences)} standing-commitment occurrence(s) "
            "this week are not counted in any figure here; the ramp counts them."
        )

    return RecoverySection(
        rest_days=len(rest),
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
        rest_days_rehab_only=rest_days_rehab_only,
        rest_days_other=rest_days_other,
        days=[
            _planned_day(d, sessions_on.get(d, []), [o for o in occurrences if o.day == d],
                         rest=d not in training_on, load=daily_tss.get(d, 0.0), today=today, done=done)
            for d in span
        ],
    )


def _status(day: dt.date, session: PlannedSession, *, today: dt.date | None,
            done: Collection[str]) -> Literal["done", "missed"] | None:
    if session.id and session.id in done:
        return "done"
    return "missed" if today is not None and day < today else None


def _day_session(day: dt.date, session: PlannedSession, *, today: dt.date | None, done: Collection[str]) -> DaySession:
    """One session as the day line prints it: an endurance session with its effective class, a
    strength one with its workout type and authored difficulty, rehab by its type alone."""
    info = getattr(session.prescription, "general_info", None)
    return DaySession(
        sport=session.sport,
        minutes=planned_minutes(session),
        intensity=effective_intensity(session) if session.sport in ENDURANCE_SPORTS else None,
        workout_type=workout_type(session),
        difficulty=getattr(info, "difficulty", None) if session.sport == "strength" else None,
        rehab=is_rehab(session),
        status=_status(day, session, today=today, done=done),
    )


def _planned_day(
    day: dt.date, sessions: Sequence[PlannedSession], occurrences: Sequence[CommitmentOccurrence], *, rest: bool,
    load: float, today: dt.date | None, done: Collection[str],
) -> PlannedDay:
    """One day as planned: its sessions, its commitments named apart, their minutes, and their
    estimated load (the sessions' ``daily_tss`` and each occurrence's own estimate)."""
    return PlannedDay(
        date=day,
        rest=rest,
        sessions=[_day_session(day, s, today=today, done=done) for s in sessions],
        commitments=[DayCommitment(sport=o.sport, minutes=o.duration_minutes) for o in occurrences],
        minutes=sum(session_minutes(s) for s in sessions) + sum(o.duration_minutes for o in occurrences),
        load=load + sum(o.estimated_load or 0.0 for o in occurrences),
    )
