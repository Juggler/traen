"""Recovery-shape section — is there room in this week to adapt?

Counts rest/easy days and consecutive training days (seam-aware), the week's
hard, quality and VO2max sessions, and computes planned monotony/strain over the
estimated daily TSS: Foster's descriptors over the planned week's seven days, by the one
rule the executed load reads (``monotony.monotony_strain``), with no validated threshold, so no
number here is read as a risk (E-S136). Numbers only: the section raises no flag.

EXPOSURE SCOPE (issue #268): every count here but one is over AUTHORED SESSIONS ONLY
(``exposure_scope`` ``authored_only``). Rest days, easy days, the quality counts and planned
monotony/strain answer what the COACH WROTE. The ramp section is on a wider scope — authored
sessions plus every declared commitment occurrence — and reading the two as one number is how
"no rest day" and "eleven bike sessions" ended up in the same report about a week holding one
authored ride. Occurrences are passed in for one purpose only: to say how many of the authored
rest days are not actually days off (`rest_days_with_commitments`). A commitment is never counted
as a session, hard or easy — it has no prescription to judge. The one count on another scope is
the training days in a row (``max_consecutive_training_days_scope`` ``recorded_then_authored``,
below): what was recorded before today, then what is authored.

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

ONE DEFINITION OF A TRAINING DAY, ON BOTH SIDES OF TODAY (WORKLOG D223, E-S207, E-S208), said here
once. A training day holds a run, ride, swim or strength session (`TRAINING_SPORTS`) that is not
rehab and not a standing commitment's: :func:`is_training_session` for an authored session,
:func:`is_training_activity` for a recorded one. Rehab is a strength session typed ``rehab`` or
``mobility`` (``common.is_rehab``): a routine for a tissue, not a strength stimulus, by type and
never by duration, so a long one is rehab too. A recorded activity the week's matcher linked to an
authored session counts as that session does, whatever its own sport (its kind is the session's
row, ``executed_sessions.activity_kinds``): one that completed a rehab session makes none, and a
planned race or ride recorded as a multisport file or an e-bike ride makes one. One linked to none
counts by its own sport, unless it is commitment-shaped (``completion.commitment_shaped_activity_ids``).
The ``other`` sport makes no training day on either side (the repo's convention, no source): a
recorded walk carries no intent, and a daily walk would make every day one. ``other`` is walks,
hikes and yoga, and also rowing, elliptical, stair climbing, gym equipment, resort skiing,
bouldering, e-bike and hand-cycle rides and a multisport file
(``transformers.garmin.GARMIN_OTHER_TYPE_KEYS``); the sync links an activity only to a session of
its own sport (``transformers.matching``), so such a recording is linked to a training session only
by a hand log naming it. So a cross-training day, or a race or brick recorded as one multisport
file, reads as no training day and the count reads low.

A rest day is a day with no authored session that makes a training day. One holding only rehab is
one, by type and not by duration (E-S207; E-S24's limit: rehab loads its tissue, so the day line
prints its minutes), and so is one holding only an ``other`` session; the counts say how many held
rehab only, an ``other`` session or a commitment (``rest_days_rehab_only``, ``rest_days_other``,
``rest_days_with_commitments``).

TRAINING DAYS IN A ROW (`training_days_in_a_row`): the most consecutive training days that hold a
day of the audited week, counted to its Sunday and back from it at most `STREAK_CAP_DAYS`. The days
before the athlete's today read as recorded (:func:`recorded_training`), today and after as the
plan holds them (an authored session today counts whether or not it is done yet), so a missed
session breaks the run and an unplanned recorded one makes it. A session already done counts on its
activity's day, not its own date: one done today counts today, one done before today only as that
day's recording. The caller resolves both sides (``dated.assemble_dated_audit``). A description with
no threshold (E-S208): no source counts consecutive training days.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Collection, Literal, NamedTuple, Sequence

from traen.analytics.audit.common import (
    REHAB,
    dated_sessions,
    is_rehab,
    planned_minutes,
    row_sport,
    session_minutes,
    workout_type,
)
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
#: The kind of a recorded activity that completed no session and is commitment-shaped (:data:`ActivityKinds`).
COMMITMENT = "commitment"


def is_training_session(session: PlannedSession) -> bool:
    """Whether an authored session makes a training day (the module's docstring): its row
    (``common.row_sport``, rehab apart) is one of :data:`TRAINING_SPORTS`."""
    return row_sport(session) in TRAINING_SPORTS


def is_training_activity(sport: str, kind: str | None) -> bool:
    """Whether a recorded activity makes a training day (the module's docstring): as the session it
    completed does (``kind``, that session's row), else by its own ``sport``, a :data:`COMMITMENT`
    making none."""
    return kind != COMMITMENT and (kind or sport) in TRAINING_SPORTS


#: What the recorded activities of one ISO week count as, by ``ActivityResult`` id: the row
#: (``common.row_sport``) of the authored session the week's matcher gave each, or :data:`COMMITMENT`
#: for one it gave none that is commitment-shaped; an id it does not hold is its own sport.
#: ``executed_sessions.activity_kinds`` reads it.
ActivityKinds = Callable[[str], Mapping[str, str]]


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
        rehab.update(key for key, kind in found.items() if kind == REHAB)
        return found

    def training(day: dt.date) -> bool:
        if day not in by_day:
            return False
        found = kinds_on(day)
        return any(is_training_activity(a.sport_type.value, found.get(str(a.id)) if found else None)
                   for a in by_day[day])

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
    daily_tss: dict[dt.date, float],
    training_days: Collection[dt.date],
    occurrences: Sequence[CommitmentOccurrence] = (),
    vo2_by_structure: Collection[int] = frozenset(),
    untimed: Collection[int] = frozenset(),
    today: dt.date | None = None,
    done: Collection[str] = frozenset(),
) -> RecoverySection:
    """``vo2_by_structure`` holds ``id(session)`` of each session of ``week`` whose
    structure the prescription analysis reads as vo2max (the assembler's analyses), and
    ``untimed`` of each whose load estimate left work it could not time (``SessionEstimate.untimed``).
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
    # A day with no AUTHORED training session is a rest day for this section (the module's
    # docstring), and may still be a day the athlete rides to work. Counted, never subtracted:
    # the rest-day count is about what the coach planned (issue #268).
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
        rest_days_rehab_only=rest_days_rehab_only or None,
        rest_days_other=rest_days_other or None,
        days=[
            _planned_day(d, sessions_on.get(d, []), [o for o in occurrences if o.day == d],
                         rest=d not in training_on, load=daily_tss.get(d, 0.0), today=today, done=done,
                         untimed=untimed)
            for d in span
        ],
    )


def _status(day: dt.date, session: PlannedSession, *, today: dt.date | None,
            done: Collection[str]) -> Literal["done", "missed"] | None:
    if session.id and session.id in done:
        return "done"
    return "missed" if today is not None and day < today else None


def _day_session(day: dt.date, session: PlannedSession, *, today: dt.date | None, done: Collection[str],
                 untimed: bool) -> DaySession:
    """One session as the day line prints it: an endurance session with its effective class, a
    strength one with its workout type and authored difficulty, rehab by its type alone. ``untimed``:
    its load estimate left work it could not time, so its minutes are unresolved (None) whatever the
    row stores: a write stores such a session's partial sum (``estimator.minutes_to_store``), a lower
    bound that is not its duration."""
    info = getattr(session.prescription, "general_info", None)
    return DaySession(
        sport=session.sport,
        minutes=None if untimed else planned_minutes(session),
        intensity=effective_intensity(session) if session.sport in ENDURANCE_SPORTS else None,
        workout_type=workout_type(session),
        difficulty=getattr(info, "difficulty", None) if session.sport == "strength" else None,
        rehab=is_rehab(session),
        status=_status(day, session, today=today, done=done),
    )


def _planned_day(
    day: dt.date, sessions: Sequence[PlannedSession], occurrences: Sequence[CommitmentOccurrence], *, rest: bool,
    load: float, today: dt.date | None, done: Collection[str], untimed: Collection[int],
) -> PlannedDay:
    """One day as planned: its sessions, its commitments named apart, their minutes, and their
    estimated load (the sessions' ``daily_tss`` and each occurrence's own estimate); a session whose
    duration is unresolved (``untimed`` among them) adds only what is timed (``PlannedDay.lower_bound``)."""
    return PlannedDay(
        date=day,
        rest=rest,
        sessions=[_day_session(day, s, today=today, done=done, untimed=id(s) in untimed) for s in sessions],
        commitments=[DayCommitment(sport=o.sport, minutes=o.duration_minutes) for o in occurrences],
        minutes=sum(session_minutes(s) for s in sessions) + sum(o.duration_minutes for o in occurrences),
        load=load + sum(o.estimated_load or 0.0 for o in occurrences),
    )
