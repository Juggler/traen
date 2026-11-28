"""Flag a glitched recording, so its efforts leave the records and the evidence (WP11, WORKLOG D31).

What a flag is and what it does is said once, on the model (``traen.db.models.ActivityFlag``): the athlete's
word that a recording is a glitch, kept and never deleted, which every transform of the activity turns into
the ``athlete_flagged`` anomaly. This module is the table's one writer, and its one reader but for the
reason a read names (``traen.analytics.flagged_recording``, beside the words every read says a flagged
recording in, WP34's wording rules):

- :func:`flagged`, the transform's read (``sync.transform.write_result``, which ``SyncService._transform_raw``
  calls under the raw's lock);
- :func:`flag_activity` and :func:`unflag_activity`, which apply at once, in the caller's transaction: the
  flag row, then the one activity retransformed as ``traen db retransform`` would (:func:`_apply`);
- :func:`list_flags`, the operator's read (``traen flags``).

Every reader of a recording's efforts reads them on request from the activity's row, so the anomaly the
retransform writes is all it needs, through the one predicate ``threshold_state.candidates.athlete_flagged``
or the ``BLOCKING_ANOMALIES`` set it belongs to; the harness's ``flag-readers`` check holds the list
(``FLAG_READERS``, the WP34 census). They are: the duration curve and with it Stats' Personal bests and Best
efforts, and the farthest-session record; the output, CSS and battery reviews with the protocol scan; the
provisional LTHR pool and the LTHR review (so ``declare_threshold`` refuses a flagged test); the execution
flags (``week_review``, and the ``thresholds`` retest reason they drive); ``benchmarks``; the week's
efficiency trend and the Stats efficiency card; the VO2max readings; ``session_context``'s comparables; and
the overview's bests, credible runs, aerobic efficiency, yearly HR maxima, swim paces, test list and key
sessions. ``activity_detail`` says the flag and its reason. No derived store holds them: the capability
ledger, which did, stopped being derived in WP30.

**The recording's own load.** Its time, distance and load still count, scored against thresholds that no
longer rest on it, except one declared from it, which stays as declared (``traen flag`` warns): the
threshold read still selects such a declaration (owner choice 3), and the outcome lists it.
:func:`_apply` writes the flag into the recording's current row before the one retransform, so the
thresholds that transform reads already leave it out (on an unflag, already count it again). Other
sessions keep the load they were scored with until ``traen db retransform`` (owner choice 1, WORKLOG
D63); the outcome names the command.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from traen.db.models import ATHLETE_FLAGGED, ActivityFlag, ActivityResult, RawActivity
from traen.timezone import athlete_day, athlete_local

_CFG = ConfigDict(extra="forbid")

class FlagError(ValueError):
    """The request names no activity to flag, or a flag that cannot change as asked. Nothing was written."""


class FlagRequest(BaseModel):
    """``traen flag``'s input."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    #: The ``activity_key`` (``traen tool recent_activities`` lists it), or an id prefix: ``resolve_activity``'s handle.
    activity: str = Field(min_length=1)
    #: Why the recording is a glitch.
    reason: str = Field(min_length=1, max_length=500)


class UnflagRequest(BaseModel):
    """``traen unflag``'s input: the flagged activity's key, or an id prefix of its current row."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    activity: str = Field(min_length=1)


class FlagView(BaseModel):
    """One flag, as the operator reads it. Instants on the athlete's clock."""

    model_config = _CFG

    activity_key: str
    provider: str
    reason: str
    flagged_at: dt.datetime
    #: None while the flag stands.
    unflagged_at: dt.datetime | None = None
    #: The activity's day on the athlete's calendar, and its sport. None when the mirror holds no result for it.
    activity_day: dt.date | None = None
    sport: str | None = None


class ThresholdChange(BaseModel):
    """One threshold the load model scores with that a flag or an unflag moved, on one day."""

    model_config = _CFG

    #: The day it moved on: the recording's own day (what its own load was scored with), or today.
    as_of: dt.date
    #: The anchor's published name (``lthr_run``, ``ftp``, ``threshold_pace``).
    anchor: str
    #: The value before and after, in the pipeline's canonical unit (speeds in m/s); None = none usable.
    before: float | None
    after: float | None
    #: The same two as a person reads them (a speed as a pace); None = none usable.
    before_display: str | None = None
    after_display: str | None = None


class DeclaredWarning(BaseModel):
    """A threshold declared from the flagged recording: it stays as declared (owner choice 3)."""

    model_config = _CFG

    anchor: str
    value: float
    unit: str
    display: str
    source_date: dt.date


class FlagOutcome(BaseModel):
    """What a flag or an unflag did."""

    model_config = _CFG

    flag: FlagView
    #: The activity's anomalies after its retransform: ``athlete_flagged`` among them while the flag stands.
    anomalies: list[str]
    #: False when the mirror no longer holds the activity, so nothing was retransformed (an unflag only).
    retransformed: bool
    #: The thresholds the load model scores with (``build_threshold_dict``, stale and provisional anchors
    #: admitted, as the transform reads them) that this flag or unflag moved, on the recording's own day
    #: and today; empty when none did.
    thresholds_changed: list[ThresholdChange] = Field(default_factory=list)
    #: The command that re-scores the other sessions against the thresholds as they now stand: only the
    #: flagged recording itself is retransformed (owner choice 1). None when nothing was retransformed.
    retransform_command: str | None = None
    #: On a flag: the reviewed declarations whose evidence is this recording. They stay as declared.
    declared_from_recording: list[DeclaredWarning] = Field(default_factory=list)


def _live(provider: str, provider_activity_id: str):
    return select(ActivityFlag).where(
        ActivityFlag.provider == provider,
        ActivityFlag.provider_activity_id == provider_activity_id,
        ActivityFlag.unflagged_at.is_(None),
    )


def flagged(db: Session, raw: RawActivity) -> bool:
    """Whether a flag stands on this raw's activity: the transform's one read of the table."""
    return db.execute(
        select(ActivityFlag.id).where(
            ActivityFlag.provider == raw.provider,
            ActivityFlag.provider_activity_id == raw.provider_activity_id,
            ActivityFlag.unflagged_at.is_(None),
        ).limit(1)
    ).first() is not None


def _lock(db: Session, raw: RawActivity) -> None:
    """The raw's row lock, the one a transform takes (``SyncService._lock_raw``): a flag, an unflag and a
    transform of one activity queue behind each other, so none reads the flag the other is changing."""
    db.execute(select(RawActivity.id).where(RawActivity.id == raw.id).with_for_update())


def _raw_for(db: Session, handle: str) -> RawActivity:
    from traen.analytics.activity_view import resolve_activity

    result = resolve_activity(db, handle)
    if result is None:
        raise FlagError(
            f"activity {handle!r} not found, ambiguous, or without a result: pass the activity_key "
            "`traen tool recent_activities` lists"
        )
    return db.get(RawActivity, result.raw_activity_id)


def _view(flag: ActivityFlag, activity: ActivityResult | None) -> FlagView:
    return FlagView(
        activity_key=flag.provider_activity_id,
        provider=flag.provider,
        reason=flag.reason,
        flagged_at=athlete_local(flag.flagged_at),
        unflagged_at=athlete_local(flag.unflagged_at) if flag.unflagged_at is not None else None,
        activity_day=athlete_day(activity.started_at) if activity is not None else None,
        sport=activity.sport_type.value if activity is not None else None,
    )


def _load_thresholds(db: Session, days: list[dt.date]) -> dict[dt.date, dict[str, float | None]]:
    """The thresholds the load model scores with on each of ``days``, as the transform reads them."""
    from traen.analytics.zones_view import build_threshold_dict

    return {day: build_threshold_dict(db, as_of=day, include_stale=True) for day in days}


def _days_read(db: Session, raw: RawActivity) -> list[dt.date]:
    """The recording's own day (the thresholds its own load is scored with) and today, once each."""
    from traen.timezone import athlete_today

    started = db.execute(
        select(ActivityResult.started_at).where(ActivityResult.raw_activity_id == raw.id)
    ).scalar_one_or_none()
    days = [athlete_day(started)] if started is not None else []
    today = athlete_today()
    return days if today in days else [*days, today]


def _stamp(db: Session, raw: RawActivity, *, live: bool) -> None:
    """Write the flag's state into the recording's current row before its retransform.

    The retransform resolves its thresholds (``SyncService._transform_inputs_for``) BEFORE it replaces the
    row, and the provisional LTHR pool and the protocol scan read the row as stored. Without this, a flag
    would score the recording against thresholds still resting on it and an unflag against thresholds
    without it: the two directions asymmetric, and a flag-then-unflag not back where it began (the WP34
    science review's census ruling 1). Stamping the row the transform is about to replace is one
    transform where a second pass would be two, and it is the same code on a flag and an unflag.
    """
    current = db.execute(
        select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)
    ).scalar_one_or_none()
    if current is None:
        return
    codes = [code for code in current.anomalies or [] if code != ATHLETE_FLAGGED]
    current.anomalies = [*codes, ATHLETE_FLAGGED] if live else (codes or None)
    db.flush()


def _apply(db: Session, flag: ActivityFlag, raw: RawActivity | None) -> FlagOutcome:
    """Retransform the activity the flag names, at once, against thresholds that already see the flag.

    Under :func:`traen.memo.memo_suspended`: the thresholds read before the write, the transform's own
    reads and the read after it each compute from the database as it then stands, so no answer cached
    before the flag (the provisional LTHR pool, the protocol scan, the selection) serves a read after it.
    """
    from traen.memo import memo_suspended
    from traen.sync.service import SyncService

    db.flush()
    db.refresh(flag)  # the stamps are the server's
    if raw is None:
        return FlagOutcome(flag=_view(flag, None), anomalies=[], retransformed=False)
    live = flag.unflagged_at is None
    with memo_suspended():
        days = _days_read(db, raw)
        before = _load_thresholds(db, days)
        _stamp(db, raw, live=live)
        # As `traen db retransform` transforms it: plan matching on, the anchors of its own day.
        activity = SyncService(db, match_plan=True).transform_one(raw)
        after = _load_thresholds(db, days)
    view = _view(flag, activity)
    from traen.analytics.threshold_state.declare import display_canonical
    from traen.analytics.threshold_state.vocabulary import FIELD_ANCHORS, field_name

    def shown(field: str, value: float | None) -> str | None:
        if value is None:
            return None
        anchor_id = FIELD_ANCHORS.get(field)
        return display_canonical(anchor_id, value) if anchor_id is not None else f"{value:g}"

    changed = [
        ThresholdChange(
            as_of=day, anchor=field_name(field), before=before[day].get(field), after=after[day].get(field),
            before_display=shown(field, before[day].get(field)), after_display=shown(field, after[day].get(field)),
        )
        for day in days
        for field in sorted(set(before[day]) | set(after[day]))
        if before[day].get(field) != after[day].get(field)
    ]
    command = None
    if view.activity_day is not None:
        command = f"traen db retransform --since {view.activity_day.isoformat()}"
    declared: list[DeclaredWarning] = []
    if live:
        from traen.analytics.threshold_state.declare import declarations_from_recording

        declared = [
            DeclaredWarning.model_validate(row.model_dump())
            for row in declarations_from_recording(db, raw.provider_activity_id)
        ]
    return FlagOutcome(
        flag=view,
        anomalies=list(activity.anomalies or []) if activity is not None else [],
        retransformed=True,
        thresholds_changed=changed,
        retransform_command=command,
        declared_from_recording=declared,
    )


def flag_activity(db: Session, request: FlagRequest) -> FlagOutcome:
    """Flag one activity as a glitch and apply it at once. Refuses an activity already flagged.

    Does not commit: the caller's transaction holds the flag and the retransform together.
    """
    raw = _raw_for(db, request.activity)
    _lock(db, raw)
    standing = db.execute(_live(raw.provider, raw.provider_activity_id)).scalar_one_or_none()
    if standing is not None:
        raise FlagError(
            f"{raw.provider_activity_id} is already flagged, since {athlete_day(standing.flagged_at).isoformat()}: "
            f"{standing.reason!r}. Unflag it first to change the reason."
        )
    flag = ActivityFlag(provider=raw.provider, provider_activity_id=raw.provider_activity_id, reason=request.reason)
    db.add(flag)
    return _apply(db, flag, raw)


def _standing(db: Session, handle: str) -> ActivityFlag:
    """The live flag a handle names: by the activity key, else by the activity an id prefix resolves to."""
    rows = list(db.execute(
        select(ActivityFlag).where(ActivityFlag.provider_activity_id == handle, ActivityFlag.unflagged_at.is_(None))
    ).scalars())
    if not rows:
        from traen.analytics.activity_view import resolve_activity

        result = resolve_activity(db, handle)
        raw = db.get(RawActivity, result.raw_activity_id) if result is not None else None
        if raw is not None:
            rows = list(db.execute(_live(raw.provider, raw.provider_activity_id)).scalars())
    if not rows:
        raise FlagError(f"{handle!r} has no live flag (`traen flags` lists them)")
    if len(rows) > 1:
        raise FlagError(f"{handle!r} names a live flag under {len(rows)} providers; nothing was changed")
    return rows[0]


def unflag_activity(db: Session, request: UnflagRequest) -> FlagOutcome:
    """Take a flag back and apply it at once: its ``unflagged_at`` is stamped, the row stays.

    Does not commit. An activity the mirror no longer holds is only stamped: there is nothing to retransform.
    """
    standing = _standing(db, request.activity)
    raw = db.execute(
        select(RawActivity).where(
            RawActivity.provider == standing.provider,
            RawActivity.provider_activity_id == standing.provider_activity_id,
        )
    ).scalar_one_or_none()
    if raw is not None:
        _lock(db, raw)
    # Re-read under the locks: an unflag that won the race has stamped it already.
    flag = db.execute(
        select(ActivityFlag)
        .where(ActivityFlag.id == standing.id, ActivityFlag.unflagged_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if flag is None:
        raise FlagError(f"{request.activity!r} has no live flag (`traen flags` lists them)")
    flag.unflagged_at = func.now()
    return _apply(db, flag, raw)


def list_flags(db: Session, *, include_unflagged: bool = False) -> list[FlagView]:
    """The flags, newest first: the live ones, or with ``include_unflagged`` every one ever set."""
    query = (
        select(ActivityFlag, ActivityResult)
        .outerjoin(
            RawActivity,
            and_(
                RawActivity.provider == ActivityFlag.provider,
                RawActivity.provider_activity_id == ActivityFlag.provider_activity_id,
            ),
        )
        .outerjoin(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        .order_by(ActivityFlag.flagged_at.desc(), ActivityFlag.id.desc())
    )
    if not include_unflagged:
        query = query.where(ActivityFlag.unflagged_at.is_(None))
    return [_view(flag, activity) for flag, activity in db.execute(query).all()]
