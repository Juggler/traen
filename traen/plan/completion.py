"""Which activity completes each planned session — the ONE rule the week summary and the check-ins read (D263).

A planned session is done when an activity completes it, and :func:`completions` names that activity,
for every session it is handed:

1. **A stored link claims its session.** ``ActivityResult.planned_session_id`` is the session's own ``s_``
   id (``traen.plan.match_source``): the sync writes it, a date-shifted match a day off included, and a
   self-report keeps the one it named. A link claims the session it names when the activity lies within
   :data:`OFF_DAY_REACH` of that session's day; past the reach, or naming no session, it dangles, and the
   activity is read as though unlinked. Of several claimants (the sync matches each activity on its own
   and cannot see the next one, so a run a day early and the run on the day can both carry one link) one
   completes the session, by fit: on the planned day first, then the closest duration, then the earliest
   start, a tie on all three by :func:`claim_winner`'s rule. A claimant that loses completes nothing, and
   is no candidate below.
2. **Same-day inference, for a session no link claims.** The sync is the only writer of the link, so a
   plan written after an activity synced has none. The session is completed by the best activity of its
   day and its sport that completes no other session and whose own link claims nothing: the closest
   duration, then the earliest start, then the tie rule, the sessions of one day taken in the plan's order.
   Same day only: a move across days is the sync matcher's judgment, not a guess on read. A
   **commitment-shaped** activity (a standing commitment's occurrence, or one two commitments fit:
   :func:`commitment_shaped_activity_ids`) is never inferred, since a commute leg must not complete a
   planned ride; a link that claims still wins over its shape.

The answer for a session is exact when the caller hands in the plan and the activities within the reach
of its day. Two readers call the rule:

- **The week summary** (``traen.analytics.week.week_completions``) hands in one ISO week's sessions and
  activities, so a link across the week's edge claims nothing there: the session it names reads missed,
  and its activity is read as unlinked (unplanned, or inferred for a same-day session of its own week).
  Through it read the screens, ``week_review``, the execution report and its adherence (``activity_detail``'s
  planned session), sync health's ``PLANNED_NOT_RECORDED`` and the past/done guard's executed read
  (``traen.analytics.executed_sessions``); ``recent_activities``' session column calls it for each ISO week
  its page touches (``traen.analytics.activity_view``), so it names the session these name.
- **The check-in schedule** (``traen.interactions.schedule``) reads :func:`completions_between`, which
  reads the plan and the activities within the reach of its range, so a check-in follows a session done
  across the edge. It reads the plan's rows as stored, where the week summary reads the weeks its schema
  loads: a stored week that fails to load matches nothing there (its note says so), and here its sessions
  are still read.

No current writer links across an ISO week's edge (:data:`OFF_DAY_REACH`'s note), so the two disagree
only on a stale or legacy link: there the week summary reads the named session missed, and may infer the
activity for a same-day session of its own week, while the check-in credits it to the session it names.

Some readers pair an activity with the session its stored link names directly, outside this rule: the
load calibration (``traen.analytics.load_calibration``), the spike agreement
(``traen.analytics.spike_agreement``), the threshold candidates
(``traen.analytics.threshold_state.candidates``) and a linked session's workout type
(``traen.plan.match_source.linked_workout_types``).

Pure but for its reads: no write, and the activity's day is the athlete's (``traen.timezone.athlete_day``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterable, Sequence
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from traen.db.models import ActivityResult, RawActivity
from traen.schemas.strength import performed_set_count
from traen.timezone import athlete_day, athlete_zone, utc_bounds_for_local_days

#: How far from its planned day an activity can complete a session through its stored link. A named
#: heuristic (E-S251): no source defines how far off its day a session can be done. The writers link at most
#: a day off and inside the ISO week (the sync's DATE_SHIFTED; a tick on the session's own day), so the reach
#: only stops a stale link (a session moved after its activity linked) from completing it. Seven days is one
#: microcycle, and OSTRC's participation window (E-S125).
OFF_DAY_REACH = dt.timedelta(days=7)


class PlannedRef(NamedTuple):
    """One planned session as the rule reads it: its ``s_`` id, its day on the athlete's calendar, its
    sport and its planned minutes (``traen.plan.drift.content_minutes``; None when unknown)."""

    id: str
    day: dt.date
    sport: str | None
    minutes: float | None


class Completion(NamedTuple):
    """The activity that completes a session, and whether it was inferred (rule 2) rather than linked."""

    activity: ActivityResult
    inferred: bool


def completions(
    db: Session, sessions: Sequence[PlannedRef], activities: Sequence[ActivityResult],
) -> dict[str, Completion]:
    """``{session id -> its Completion}`` for each of ``sessions`` an activity of ``activities`` completes,
    by the module docstring's rule. ``sessions`` come in the plan's order (a day's in its week's order);
    reads the standing commitments when an activity is left to infer, and the raws on a full tie."""
    zone = athlete_zone()
    by_id = {p.id: p for p in sessions}
    day_of = {a.id: athlete_day(a.started_at, zone) for a in activities}

    def claimed(a: ActivityResult) -> PlannedRef | None:
        """The session ``a``'s stored link claims: one handed in, within the reach of its day."""
        named = by_id.get(a.planned_session_id) if a.planned_session_id else None
        return named if named is not None and abs(day_of[a.id] - named.day) <= OFF_DAY_REACH else None

    claims: dict[str, list[ActivityResult]] = {}
    for a in activities:
        if (named := claimed(a)) is not None:
            claims.setdefault(named.id, []).append(a)

    out: dict[str, Completion] = {}
    for sid, claimants in claims.items():
        p = by_id[sid]
        out[sid] = Completion(claim_winner(db, claimants, lambda a, p=p: (
            day_of[a.id] != p.day, _misfit(a, p), a.started_at,
        )), inferred=False)

    # Rule 2's pool: no link of theirs claims a session, and none completes one. Their links dangle, so
    # none shields its activity from the commitment attribution (its rule 1).
    taken = {c.activity.id for c in out.values()}
    pool = [a for a in activities if a.id not in taken and claimed(a) is None]
    if not pool or len(out) == len(by_id):
        return out
    shaped = commitment_shaped_activity_ids(db, pool, resolving_session_ids=set())
    pool = [a for a in pool if str(a.id) not in shaped]
    for p in sorted((p for p in sessions if p.id not in out), key=lambda p: p.day):  # stable: the plan's order
        candidates = [a for a in pool if a.id not in taken and day_of[a.id] == p.day and a.sport_type.value == p.sport]
        if not candidates:
            continue
        best = claim_winner(db, candidates, lambda a, p=p: (_misfit(a, p), a.started_at))
        out[p.id] = Completion(best, inferred=True)
        taken.add(best.id)
    return out


def _misfit(activity: ActivityResult, planned: PlannedRef) -> float:
    """How far the activity's minutes are from the session's; 0 when the session states none."""
    return abs(activity.duration_minutes - planned.minutes) if planned.minutes is not None else 0.0


#: The columns the rule reads of an activity: its day, sport, minutes, distance and link (the claim, the
#: inference and the commitment attribution), its set log and raw (the tie rule). Others load on access, so a
#: reader that loads activities for the rule alone loads these (``load_only``).
RULE_COLUMNS = (
    ActivityResult.id, ActivityResult.raw_activity_id, ActivityResult.started_at, ActivityResult.sport_type,
    ActivityResult.duration_minutes, ActivityResult.distance_km, ActivityResult.planned_session_id,
    ActivityResult.strength_sets,
)


def stored_refs(db: Session, start: dt.date, end: dt.date) -> list[PlannedRef]:
    """The plan's sessions dated ``start`` … ``end`` as the rule reads them, from their rows as stored (their
    id, date, sport and minutes, no schema), by date in each week's order: a row that no longer validates is
    read like any other. A row whose date does not parse is left out."""
    from traen.plan.drift import content_minutes
    from traen.plan.session_read import dated_rows

    _weeks, _rows, dated = dated_rows(db, start, end)
    return [PlannedRef(row.id, day, row.sport, content_minutes({"prescription": row.prescription}))
            for day, row in dated]


def completions_between(db: Session, start: dt.date, end: dt.date) -> dict[str, Completion]:
    """:func:`completions` of the plan's sessions dated ``start`` … ``end`` (athlete days), read over the
    plan's rows (:func:`stored_refs`) and the activities within :data:`OFF_DAY_REACH` of the range: one plan
    read and one activity read, whatever the range, so each session's answer is exact, across an ISO week's
    edge too."""
    if end < start:
        return {}
    lo, hi = start - OFF_DAY_REACH, end + OFF_DAY_REACH
    sessions = stored_refs(db, lo, hi)
    first, last = utc_bounds_for_local_days(lo, hi)
    activities = list(db.execute(
        select(ActivityResult)
        .where(ActivityResult.started_at >= first, ActivityResult.started_at <= last)
        .options(load_only(*RULE_COLUMNS))
        .order_by(ActivityResult.started_at)
    ).scalars())
    wanted = {p.id for p in sessions if start <= p.day <= end}
    return {sid: c for sid, c in completions(db, sessions, activities).items() if sid in wanted}


#: Sorts after every raw the lookup finds: a raw deleted since the activities were read (an un-tick in
#: flight) never wins a tie.
_RAW_GONE = (dt.datetime.max, "", "")


def _raw_order(db: Session, raw_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[dt.datetime, str, str]]:
    """``{raw id -> (ingested_at, provider, provider_activity_id)}``: when each raw was logged, then
    its natural key. A transform updates its raw in place, so none of the three ever changes."""
    rows = db.execute(
        select(RawActivity.id, RawActivity.ingested_at, RawActivity.provider, RawActivity.provider_activity_id)
        .where(RawActivity.id.in_(raw_ids))
    ).all()
    return {raw_id: (ingested_at, provider, key) for raw_id, ingested_at, provider, key in rows}


def claim_winner(
    db: Session,
    contenders: list[ActivityResult],
    fit: Callable[[ActivityResult], tuple],
) -> ActivityResult:
    """The one activity of ``contenders`` that claims a planned session.

    ``fit`` is the claim's own keys, best first: the linked claim's planned day, duration fit and start;
    the same-day inference's duration fit and start. A tie on all of them goes by the owner's rule
    (WORKLOG D43): to the log with more sets done (``performed_set_count``), then to the one logged first
    (``RawActivity.ingested_at``), then to the provider's activity key (``provider``,
    ``provider_activity_id``). Never to the order the rows arrived in: two hand logs of one session can
    tie on every fit key (an untimed log starts at the 12:00 placeholder, and a tick takes the plan's
    minutes), and a retransform re-inserts every result row, so they took turns claiming it. Each tie key
    is the raw's or its set log's, which a retransform keeps.
    """
    if len(contenders) == 1:
        return contenders[0]
    keys = {id(a): (*fit(a), -performed_set_count(a.strength_sets)) for a in contenders}
    best = min(keys.values())
    tied = [a for a in contenders if keys[id(a)] == best]
    if len(tied) == 1:
        return tied[0]
    # Only a tie on every key above reads the raws: one small query, and rare.
    logged = _raw_order(db, [a.raw_activity_id for a in tied])
    return min(tied, key=lambda a: logged.get(a.raw_activity_id, _RAW_GONE))


def commitment_shaped_activity_ids(
    db: Session,
    activities: Iterable[ActivityResult],
    *,
    resolving_session_ids: set[str] | None,
) -> set[str]:
    """ActivityResult ids (str) that read as a standing commitment's occurrence.

    ``resolving_session_ids`` is the set of plan-session links that resolve (the week reader's:
    ``traen.analytics.week.resolving_session_links``); only those shield an activity. None only when the
    week's plan cannot load: then any stored link shields it.

    Same attribution the execution report and the sync-side filter use, so the surfaces cannot disagree
    about what a commute looks like. `ambiguous` counts as commitment-shaped for the same reason it does
    at sync time: the activity is commitment-like by definition, and claiming it for a planned session is
    strictly worse than leaving it unmatched.
    """
    from traen.analytics.commitment_match import attribute_activities
    from traen.plan.commitment_read import list_commitments

    activities = list(activities)
    commitments = [c for c in list_commitments(db) if c.match_rule is not None]
    if not commitments or not activities:
        return set()
    attributions = attribute_activities(
        activities, commitments, zone=athlete_zone(), resolving_session_ids=resolving_session_ids,
    )
    out: set[str] = set()
    for a in activities:
        attribution = attributions.get(a.raw_activity_id)
        if attribution is None:
            continue
        if attribution.commitment_id is not None or attribution.unattributed_reason == "ambiguous":
            out.add(str(a.id))
    return out
