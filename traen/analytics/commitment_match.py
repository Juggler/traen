"""Which synced activity was a standing commitment (gap 22) — computed on READ.

Attribution exists for exactly three jobs, and the rule is not built past them:

1. keeping commutes out of the coach's adherence signal,
2. computing the realisation rate,
3. splitting the dose.

NEVER STORED ON `ActivityResult`. That row is deleted and re-inserted by every
transform — the failure that stranded gap 1's `peak:{ActivityResult.id}:…`
evidence keys on 2026-07-31 and the reason gap 9's post-session record keys on
`raw_activity_id`. Attribution is recomputed from the declared rule every read,
so a retransform cannot strand it and a corrected rule takes effect immediately.

THREE RESOLUTION RULES, IN ORDER, and each closes a way of being wrong:

1. **A prescribed session wins.** An activity already linked to a planned session
   (`planned_session_id`) is that session, whatever it looks like. An interval
   ride that happens to be commute-length is still the interval ride, and
   misfiling it would delete a real adherence record — the one direction where a
   wrong answer destroys data rather than merely omitting it.
2. **Two commitments matching means NEITHER.** The ambiguity is reported and
   nothing is attributed. Guessing produces a wrong realisation rate for both.
3. **A stated basis, never a confidence number.** `matched_on` lists the
   predicates that fired. A reader can check a list; nobody can check a 0.82.

The result carries `unattributed_reason` when nothing matched, because "no
commitment" and "two commitments, so we declined" are different facts and a
caller that cannot tell them apart will report the second as the first.
"""

from __future__ import annotations

import datetime as _dt
import uuid as _uuid
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field

from traen.db.models import ActivityResult
from traen.plan.commitments import StandingCommitment

_CFG = ConfigDict(extra="forbid")

UnattributedReason = Literal["no_rule_matched", "ambiguous", "prescribed_session"]


class Attribution(BaseModel):
    """What one activity was attributed to, and on what basis."""

    model_config = _CFG

    raw_activity_id: _uuid.UUID = Field(
        description="The durable activity key. NEVER ActivityResult.id — that one is re-minted."
    )
    commitment_id: str | None = Field(
        None, description="The commitment this activity is attributed to, or None."
    )
    label: str | None = Field(None, description="That commitment's label, for rendering.")
    matched_on: list[str] = Field(
        default_factory=list,
        description=(
            "The predicates that fired: sport, weekday, duration, distance, time_of_day. "
            "A stated basis rather than a score — a reader can check a list."
        ),
    )
    unattributed_reason: UnattributedReason | None = Field(
        None,
        description=(
            "Why nothing was attributed. 'ambiguous' (two commitments matched, so we "
            "declined) is a different fact from 'no_rule_matched', and a caller that "
            "cannot tell them apart reports a modelling refusal as an absence."
        ),
    )
    candidates: list[str] = Field(
        default_factory=list, description="Commitment ids that matched, when ambiguous."
    )


def _local_day_and_time(
    activity: ActivityResult, zone: _dt.tzinfo | None
) -> tuple[_dt.date, _dt.time]:
    """The athlete-local calendar day and clock time of an activity's start.

    NOT `started_at.date()`. Gap 9's rehab series shipped exactly this bug: a
    22:30Z session in Copenhagen filed its answer as next-day, and **CI runs UTC
    and structurally cannot see this class of defect**. A commitment's whole
    identity is which weekday it falls on, so a UTC day would misfile every late
    evening or early morning occurrence — which is precisely when a commute
    happens.

    An absent tzinfo is STAMPED as UTC, never guessed — the rule the rehab
    series (removed in WP30) followed too. Stored datetimes read back naive-UTC
    (`UTCDateTime` strips tzinfo), and `astimezone` on a naive value assumes it
    is process-local, which with the deployment zone pinned to the athlete's
    made the conversion an identity: both predicates compared the UTC clock
    face and weekday against the athlete-local declarations. That is the
    2026-08-19 FTP-test mispairing — a morning commute inside its declared
    window read as outside (its UTC clock face fell before the window), escaped
    this filter, and was DATE_SHIFTED onto the next day's planned test.
    """
    started = activity.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=_dt.timezone.utc)
    if zone is not None:
        started = started.astimezone(zone)
    return started.date(), started.time()


def _match(
    commitment: StandingCommitment,
    *,
    day: _dt.date,
    clock: _dt.time,
    sport: str,
    duration_minutes: float,
    distance_km: float | None,
) -> list[str] | None:
    """The predicates that fired, or None if this commitment does not match."""
    rule = commitment.match_rule
    if rule is None:
        return None
    if sport != commitment.sport:
        return None
    if not commitment.stands_on(day):
        return None
    from traen.plan.dates import weekday_code

    if weekday_code(day) not in commitment.recurrence.days:
        return None
    if any(skip.covers(day) for skip in commitment.recurrence.skips):
        return None

    matched = ["sport", "weekday"]

    if not (rule.duration_minutes_min <= duration_minutes <= rule.duration_minutes_max):
        return None
    matched.append("duration")

    if rule.distance_km_min is not None or rule.distance_km_max is not None:
        if distance_km is None:
            return None
        lo = rule.distance_km_min if rule.distance_km_min is not None else float("-inf")
        hi = rule.distance_km_max if rule.distance_km_max is not None else float("inf")
        if not (lo <= distance_km <= hi):
            return None
        matched.append("distance")

    # An ABSENT constraint never narrows a match: no declared windows means the
    # predicate does not participate, rather than matching nothing.
    if rule.local_time_windows:
        if not any(w.contains(clock) for w in rule.local_time_windows):
            return None
        matched.append("time_of_day")

    return matched


def attribute_activities(
    activities: Sequence[ActivityResult],
    commitments: Sequence[StandingCommitment],
    *,
    zone: _dt.tzinfo | None = None,
    resolving_session_ids: set[str] | None = None,
) -> dict[_uuid.UUID, Attribution]:
    """Attribute each activity to a standing commitment, or explain why not.

    Keyed on `raw_activity_id` throughout — see the module docstring.

    `resolving_session_ids`: when a caller knows which plan-session ids
    currently RESOLVE (the week reader does), rule 1 honours only links into
    that set. A link to a session since removed dangles, as does a place-form
    link no session answered when links became session ids (migration
    ``c5d8e2a7f914``), and a dangling link is not a prescribed session, it is
    the ghost of one. Left `None`, any stored link wins (the safe default for
    callers with no plan in hand).
    """
    out: dict[_uuid.UUID, Attribution] = {}
    if not commitments:
        return out
    for activity in activities:
        key = activity.raw_activity_id
        # RULE 1. A linked planned session wins outright, and it is checked first
        # so no amount of rule-shape can override it.
        link = activity.planned_session_id
        if link and (resolving_session_ids is None or link in resolving_session_ids):
            out[key] = Attribution(
                raw_activity_id=key, unattributed_reason="prescribed_session"
            )
            continue

        day, clock = _local_day_and_time(activity, zone)
        sport = activity.sport_type.value if activity.sport_type else ""
        hits: list[tuple[StandingCommitment, list[str]]] = []
        for c in commitments:
            matched = _match(
                c,
                day=day,
                clock=clock,
                sport=sport,
                duration_minutes=float(activity.duration_minutes or 0),
                distance_km=activity.distance_km,
            )
            if matched is not None:
                hits.append((c, matched))

        if not hits:
            out[key] = Attribution(raw_activity_id=key, unattributed_reason="no_rule_matched")
        elif len(hits) > 1:
            # RULE 2. Report the ambiguity; attribute to nothing. Picking one
            # produces a wrong realisation rate for BOTH.
            out[key] = Attribution(
                raw_activity_id=key,
                unattributed_reason="ambiguous",
                candidates=sorted(c.id or c.label for c, _ in hits),
            )
        else:
            c, matched = hits[0]
            out[key] = Attribution(
                raw_activity_id=key, commitment_id=c.id, label=c.label, matched_on=matched
            )
    return out
