"""Manual-activity write path — persist a self-reported completed session.

The one place a non-Garmin activity enters the store. Every entry point builds a
validated :class:`ManualActivityLog`, stores it verbatim as a
``RawActivity(provider="manual")``, and derives the ``ActivityResult`` through
``SyncService.transform_one`` — the same replace-and-rebuild pipeline Garmin rows
use, so ``traen db retransform`` and the reprocess semantics apply unchanged.

Callers (the MCP tool, the dashboard completion endpoint) run inside the
athlete's RLS scope and commit via their ``open_session`` context — one
transaction per request, which is why the dashboard completion CLAIMS its
planned session in the insert (``uq_raw_activity_completion_claim``) instead of
trusting a lookup a concurrent request cannot see (issue #262).
"""

from __future__ import annotations

import datetime as dt
import uuid

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanRevision
from traen.db.models import (
    LIVE_COMPLETION_CLAIM,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    PeakEffort,
    RawActivity,
    WithdrawnActivity,
)
from traen.db.scoped import get_plan_session, newest_detached_report, newest_withdrawn_log
from traen.enums import SportType, load_basis_key
from traen.interactions.input_log import APP, note_input
from traen.schemas.activity_detail import is_activity_key
from traen.schemas.manual_activity import MAX_LOGGED_LOAD, MAX_LOGGED_MINUTES, ManualActivityLog
from traen.schemas.strength import StrengthCompletionLog, StrengthSetActual, StrengthSetComparison
from traen.schemas.swim_report import SwimReport
from traen.sync.plan_match import lock_plan_week, self_report_day
from traen.sync.service import SyncService
from traen.timezone import athlete_day, athlete_today, athlete_zone
from traen.transformers.garmin import recorded_swim_minutes

logger = structlog.get_logger(__name__)


class ManualLogError(ValueError):
    """A manual log was refused (duplicate, unknown session, device-locked)."""


class NoPlanSession(ManualLogError):
    """No plan session holds the id: the REST layer's 404, where every other refusal is a 409."""


class SessionMoved(ManualLogError):
    """The session moved to another week while the tick waited for its week's lock: nothing was written, and
    the REST layer answers busy (503, ``app.interactions_api.busy_as_503``), whose resend waits for the week the
    session is in now."""


def refuse_a_day_ahead(day: dt.date, *, what: str) -> None:
    """Refuse a self-report dated after the athlete's today. Call inside the athlete's scope.

    A manual activity books its load on the day it is dated, so a day that has not
    happened yet took load it never had — and in a week whose ramp, ATL and TSB the
    athlete is training by (the pipeline bug hunt's BH-49). The bound is the athlete's
    calendar (``athlete_today``), never the server's: at 01:00 on the 15th in Copenhagen
    it is still the 14th in New York. ``what`` opens the sentence ("this session is
    planned for").
    """
    today = athlete_today()
    if day > today:
        raise ManualLogError(
            f"{what} {day.isoformat()}, after today ({today.isoformat()}) on the athlete's calendar — "
            "it can be recorded on or after that day"
        )


class ManualLogResult(BaseModel):
    """Echo of a persisted (or found-existing) manual activity — every surface
    shows this back to the athlete so a mistaken entry is visible immediately.

    It speaks the words every read speaks (the pipeline bug hunt's BH-82, BH-83):
    ``load_basis`` is the column's ``LoadBasis`` value (``duration``, ``planned``,
    ``rpe``…) that ``activity_detail`` and ``training_load`` say, never the manual
    ladder's rung name (``sport_default``, ``planned_session``, ``swim_report``) the
    payload freezes; and ``session_id`` is the planned session's ``s_`` id, when the
    activity's link names a stored session."""

    model_config = ConfigDict(extra="forbid")

    activity_key: str  # RawActivity.provider_activity_id ("man_…") — the detail-view key
    sport: str
    title: str
    date: str  # ISO date
    duration_minutes: int
    load_score: float | None
    load_basis: str  # a LoadBasis value
    session_id: str | None = None  # the planned session's durable id, when matched or preset
    rpe: int | None = None
    strength_sets_count: int = 0
    swim_sets_count: int = 0
    display: str
    #: True when this tick brought back the report an un-tick left detached. None otherwise, so
    #: the echo of a tool that drops empty fields says nothing about it.
    report_reattached: bool | None = None
    #: The sets this tick brought back from a kept log, only those: a capture's own are not named. A
    #: form open on the session fills its pending rows from it (``adoptRestoredSets``). None otherwise.
    restored_sets: list[StrengthSetActual] | None = None


def _display(log: ManualActivityLog, load: float, basis: str, matched: bool) -> str:
    line = (
        f"Logged: {log.title} — {log.duration_minutes} min {log.sport.value}, "
        f"{log.date.isoformat()}, load ≈ {load:g} ({basis})"
    )
    if matched:
        line += " — matched planned session"
    if log.strength_sets:
        line += f" — {len(log.strength_sets)} strength sets captured"
    if log.swim_report:
        line += f" — {len(log.swim_report.sets)} swim sets parsed"
    return line


def _result(db: Session, log: ManualActivityLog, key: str, activity: ActivityResult) -> ManualLogResult:
    """The answer, from the row the transform stored: its load and basis are read back, not
    re-derived, so the answer can never name a load the row does not carry (a swim's
    payload may state one, which its row does not)."""
    from traen.plan.match_source import plan_sessions_for_links

    basis = load_basis_key(activity.load_basis)
    link = activity.planned_session_id
    planned = plan_sessions_for_links(db, [link]).get(link) if link else None
    return ManualLogResult(
        activity_key=key,
        sport=log.sport.value,
        title=log.title,
        date=log.date.isoformat(),
        duration_minutes=log.duration_minutes,
        load_score=activity.load_score,
        load_basis=basis,
        session_id=planned.id if planned is not None else None,
        rpe=log.rpe,
        strength_sets_count=len(log.strength_sets or []),
        swim_sets_count=len(log.swim_report.sets) if log.swim_report else 0,
        display=_display(log, activity.load_score, basis, link is not None),
    )


# ── duplicate guard ──────────────────────────────────────────────────────────


def overlapping_activities(db: Session, log: ManualActivityLog) -> list[ActivityResult]:
    """Existing same-sport activities that plausibly ARE this report.

    With a reported start time: interval overlap on the UTC instant the
    athlete-local ``date`` + ``start_time`` converts to (``started_at_utc``,
    the same conversion the transformer stores). Without one (the 12:00-local
    placeholder), any same-sport activity on the same ATHLETE-LOCAL date counts
    — looser on purpose, since the placeholder carries no time information.
    ``log.date`` is already on the athlete's calendar; the stored UTC instants
    are converted onto it (``athlete_day``), so a 00:30 local session and its
    same-day report meet even though they sit on different UTC dates. A log that
    meets a recorded swim's clock alone, inside a pause, is this report only if
    the sync would supersede it for that: their minutes agree
    (``sync/supersession.py``). Otherwise it is taken, and the pair reads as kept.
    """
    # DB datetimes read back naive-UTC (see UTCDateTime) — compare naive.
    started = log.started_at_utc().replace(tzinfo=None)
    lo = started - dt.timedelta(days=1)
    hi = started + dt.timedelta(days=1)
    rows = (
        db.execute(
            select(ActivityResult).where(
                ActivityResult.sport_type == log.sport,
                ActivityResult.started_at >= lo,
                ActivityResult.started_at <= hi,
            )
        )
        .scalars()
        .all()
    )
    if log.start_time_defaulted:
        zone = athlete_zone()
        return [a for a in rows if meets_report(log, a.started_at, a.duration_minutes, zone=zone)]
    from traen.sync.supersession import durations_agree

    end = started + dt.timedelta(minutes=log.duration_minutes)
    out = []
    for a in rows:
        if meets_report(log, a.started_at, a.duration_minutes):
            out.append(a)
        elif (a.started_at < end and log.sport == SportType.SWIM
              and (raw := db.get(RawActivity, a.raw_activity_id)) is not None):
            clock = recorded_swim_minutes(raw.raw_data, raw.detail_data)
            if started < a.started_at + dt.timedelta(minutes=clock) and durations_agree(log.duration_minutes, clock):
                out.append(a)
    return out


def meets_report(
    log: ManualActivityLog, started_at: dt.datetime, minutes: float, *, zone: dt.tzinfo | None = None,
) -> bool:
    """Whether a same-sport activity that started at ``started_at`` (naive UTC, as the store reads
    it back) and lasted ``minutes`` plausibly IS ``log``, by :func:`overlapping_activities`' rule
    bar a recorded swim's clock: their intervals overlap, or, with no reported start time, the
    activity is on the log's athlete-local date (``zone``, default the athlete's). Pure, so a
    reader of reports not yet written asks it too (``traen import-activities``' dry run)."""
    if log.start_time_defaulted:
        return athlete_day(started_at, zone) == log.date
    started = log.started_at_utc().replace(tzinfo=None)
    return started_at < started + dt.timedelta(minutes=log.duration_minutes) and (
        started < started_at + dt.timedelta(minutes=minutes))


def _conflict_message(conflicts: list[ActivityResult]) -> str:
    zone = athlete_zone()
    parts = []
    for a in conflicts[:3]:
        label = a.title or a.sport_type.value
        # DB datetimes read back naive-UTC; the athlete reported, and reads
        # back, their own local clock time — the same zone `started_at_utc`
        # converts from.
        started = a.started_at if a.started_at.tzinfo else a.started_at.replace(tzinfo=dt.timezone.utc)
        parts.append(
            f"{label} at {started.astimezone(zone):%Y-%m-%d %H:%M} local "
            f"({a.duration_minutes} min, {a.generated_by})"
        )
    return (
        "an activity already covers this window: "
        + "; ".join(parts)
        + ". Not logged — pass allow_duplicate=true only if this really was a separate session."
    )


# ── write verbs ──────────────────────────────────────────────────────────────


def log_manual_activity(
    db: Session,
    log: ManualActivityLog,
    *,
    match_plan: bool = False,
    allow_duplicate: bool = False,
    completion_claim: str | None = None,
) -> ManualLogResult | None:
    """Persist one self-reported session: raw (provider="manual") + derived
    result, plan-matched like any synced activity. Raises :class:`ManualLogError`
    when the duplicate guard fires. Does not commit — the caller's session
    context does.

    ``completion_claim`` turns the insert into the CLAIM on one planned
    session's single completion (issue #262). The row is written with
    ``ON CONFLICT DO NOTHING`` against ``uq_raw_activity_completion_claim``, so
    two requests that both looked and both saw nothing cannot both write: the
    loser's insert waits for the winner to commit, then returns no row and this
    returns ``None`` having written nothing. **Only a claiming call can return
    ``None``** — without a claim there is no conflict target and a row always
    comes back.

    A log from the app (``source`` ``input_log.APP``: the tick, the swim report) is noted as the
    athlete's input; one through a tool is not.
    """
    if not allow_duplicate:
        conflicts = overlapping_activities(db, log)
        if conflicts:
            raise ManualLogError(_conflict_message(conflicts))

    key = f"man_{uuid.uuid4().hex[:12]}"
    insert = pg_insert(RawActivity).values(
        provider="manual",
        provider_activity_id=key,
        raw_data=log.model_dump(mode="json"),
        generated_by=log.source,
        processed=False,
        completion_claim=completion_claim,
    )
    if completion_claim is not None:
        # Inferred by INDEX, not named as a constraint: the arbiter is a partial
        # unique index, and Postgres needs its predicate to identify it. Note
        # `athlete_id` leads the key and is deliberately absent from the values
        # above — the column default (`current_setting('app.athlete_id')`) fills
        # it, so one athlete's click can never conflict with another's, and this
        # write names no tenant.
        insert = insert.on_conflict_do_nothing(
            index_elements=["athlete_id", "completion_claim"],
            index_where=text(LIVE_COMPLETION_CLAIM),
        )
    raw_id = db.execute(insert.returning(RawActivity.id)).scalar_one_or_none()
    if raw_id is None:
        return None  # the claim is held — the caller resolves to its holder
    raw = db.get(RawActivity, raw_id)

    activity = SyncService(db, match_plan=match_plan).transform_one(raw)
    assert activity is not None  # a fresh manual raw is never superseded
    if log.source == APP:
        note_input(db, "activity", key)
    return _result(db, log, key, activity)


def mirror_report_into_manual_raw(
    db: Session,
    raw: RawActivity,
    *,
    session_rpe: int | None = None,
    feel: int | None = None,
    notes: str | None = None,
    fields: frozenset[str] = frozenset(),
) -> bool:
    """Project the record's subjective fields onto a manual raw, and retransform.

    The post-session record (``session_reports``) is the AUTHORITY for what the
    athlete said; this is its projection into the one place that has to stay
    pure. ``ManualTransformer.transform`` takes no database — the manual load
    ladder re-derives ``rpe``-based load from the frozen payload on every
    transform, which is what makes ``traen db retransform`` replay a formula fix
    over stored rows. So the value has to be IN the payload, and the write path
    puts it there rather than the transformer reaching for it.

    ``fields`` names which of ``session_rpe``/``feel``/``notes`` the caller
    actually MENTIONED, so a value of ``None`` can mean "clear" rather than
    "unspecified". **RPE alone was mirrored at first, and that leaked**: clearing
    `feel` or `notes` left the old value on the ``RawActivity``, and
    ``execution.py`` falls back to the activity whenever the record's field is
    null — so the clear appeared to work in the record and the old value
    reappeared downstream.

    Same route ``materialize_completion`` already takes for a strength capture
    and a swim report: apply to the log, rewrite the raw, retransform. Returns
    whether anything changed.

    Device raws are left alone and that is correct, not an omission: a synced
    session carries a measured load, so the manual RPE ladder does not apply to
    it. Its record is read from ``session_reports`` by everything that needs it.

    **A swim sits outside the order below** (WORKLOG D146, E-S107): its load is the flat
    rate on its minutes (``traen/swim_load.py``), recorded or logged. Nothing reads a load
    frozen in its payload, so no write path nulls or withholds one: a stated load and a
    tick's plan estimate stay stored as they were.

    **The order of authority for an activity's load**, highest first, every other sport
    (finish list D106; science pre-review R1 item 3; ``science/evidence.md`` E-S40). Said
    here once; the write paths below and ``transformers/manual.py::estimate_manual_load``
    keep it:

    1. A device recording's own load. An RPE never moves it (this function leaves a
       recording's raw alone), even when that load is the flat per-hour fallback.
    2. An explicit stated load (``log_activity``'s ``load_score``): frozen, kept.
    3. The athlete's session RPE, whichever path delivered it: ``record_session_report``
       and the dashboard's report form (here), the strength form (``materialize_completion``'s
       capture) and a re-tick that re-attaches a report (``materialize_completion``, which
       then freezes no plan estimate). It scores an RPE estimate (Friel's table, the ladder's
       ``rpe`` rung): an RPE observes the session done, the plan only intended it.
    4. The plan's frozen estimate (a tick's ``planned_session`` rung), restored here when the
       RPE that outranked it is cleared.
    5. The sport default.

    Two RPEs for one session: the latest written wins. That is a heuristic (no source
    ranks two ratings of one session), and it holds because every path writes the one
    ``rpe`` field of the payload.
    """
    if raw.provider != "manual" or raw.superseded_by is not None:
        return False
    log = ManualActivityLog.model_validate(raw.raw_data)
    incoming = {"rpe": session_rpe, "feel": feel, "notes": notes}
    mentioned = {
        "rpe": "session_rpe" in fields,
        "feel": "feel" in fields,
        "notes": "notes" in fields,
    }
    changes = {
        name: incoming[name]
        for name, was_mentioned in mentioned.items()
        if was_mentioned and getattr(log, name) != incoming[name]
    }
    if not changes:
        return False
    updated = log.model_copy(update=changes)
    # Only an RPE change can move the load at all; the order of authority above says how.
    if "rpe" in changes and _rpe_may_score(updated):
        updated = updated.model_copy(update={"load_score": None, "load_basis": None})
        if updated.rpe is None and updated.planned_session_id is not None:
            updated = _with_plan_estimate(db, updated)
    raw.raw_data = updated.model_dump(mode="json")
    raw.processed = False
    SyncService(db, match_plan=True).transform_one(raw)
    return True


def _rpe_may_score(log: ManualActivityLog) -> bool:
    """Whether an RPE outranks the load frozen in ``log`` (the order of authority,
    :func:`mirror_report_into_manual_raw`): it does over nothing, a derived rung or the
    plan's estimate, never over an explicit load, and never on a swim. A ``load_score``
    with no basis is an explicit one (``log_activity`` stores it so; the ladder reads it so)."""
    if log.sport == SportType.SWIM:
        return False
    if log.load_score is None:
        return True
    return log.load_basis in ("rpe", "sport_default", "planned_session")


def _plan_estimate(db: Session, log: ManualActivityLog) -> float | None:
    """The estimate a tick of ``log``'s planned session freezes now (:func:`_planned_load`), or
    None when the session no longer resolves or has no estimate."""
    found = find_plan_session(db, log.planned_session_id) if log.planned_session_id else None
    if found is None:
        return None
    d, session = found
    return _planned_load(db, session, d["week_start"] + dt.timedelta(days=d["day_of_week"]))


def _with_plan_estimate(db: Session, log: ManualActivityLog) -> ManualActivityLog:
    """``log`` with its planned session's estimate frozen again, as a tick freezes it, or
    unchanged when the session no longer resolves or has no estimate (the sport default
    then scores it)."""
    load = _plan_estimate(db, log)
    if load is None:
        return log
    return log.model_copy(update={"load_score": load, "load_basis": "planned_session"})


class StrengthRefreezeRow(BaseModel):
    """One strength tick whose frozen plan estimate moves: ids, its day, minutes and loads only."""

    activity_key: str
    date: dt.date
    minutes: int
    before: float
    after: float


class StrengthRefreeze(BaseModel):
    """What :func:`refreeze_strength_plan_loads` found (and, unless a dry run, rewrote)."""

    model_config = ConfigDict(frozen=True)

    examined: int
    unresolved: int
    changed: list[StrengthRefreezeRow]


def refreeze_strength_plan_loads(db: Session, *, write: bool) -> StrengthRefreeze:
    """Freeze each live strength tick's plan estimate again, as a tick would freeze it today.

    A tick freezes its planned session's load into the payload (the ``planned_session`` rung,
    :func:`_planned_load`), so a change to the strength rate never reaches a stored tick through
    ``traen db retransform``, which replays the payload as stored: the ticks made before issue 829
    kept 40/h beside later ones at 30/h (the 11-23 read survey). This is that rate change's replay. It reads only
    non-superseded manual strength rows on the ``planned_session`` rung; an explicit load, an RPE
    and the sport default are left alone, as is a row whose planned session no longer resolves
    (``unresolved``: it keeps what it froze). An authored plan load is frozen again unchanged, a
    load equal to the old default on a row written after 829 included (``is_legacy_frozen_tss``).
    With ``write`` each changed payload is rewritten and transformed (``transform_one``, as
    :func:`mirror_report_into_manual_raw` does); without it nothing is written. Call inside the
    athlete's scope; the caller commits."""
    from traen.memo import analytics_memo

    raws = db.execute(
        select(RawActivity)
        .where(RawActivity.provider == "manual", RawActivity.superseded_by.is_(None))
        .order_by(RawActivity.id)
    ).scalars().all()
    examined = unresolved = 0
    changed: list[StrengthRefreezeRow] = []
    rewrites: list[tuple[RawActivity, float]] = []
    with analytics_memo():
        for raw in raws:
            data = raw.raw_data or {}
            if data.get("sport") != SportType.STRENGTH.value or data.get("load_basis") != "planned_session":
                continue
            log = ManualActivityLog.model_validate(data)
            if log.load_score is None or log.planned_session_id is None:
                continue
            examined += 1
            load = _plan_estimate(db, log)
            if load is None:
                unresolved += 1
                continue
            if load == log.load_score:
                continue
            changed.append(StrengthRefreezeRow(
                activity_key=raw.provider_activity_id, date=log.date, minutes=log.duration_minutes,
                before=log.load_score, after=load,
            ))
            rewrites.append((raw, load))
    # Written after the memo closes: the transform's own reads must see each row as written. Only
    # the load moves; the rest of the stored payload stays as it was. Each tick's week is taken
    # before its raw is rewritten, in day order, and held to the caller's commit (the lock order,
    # `plan_match.lock_plan_week`).
    zone = athlete_zone()
    days = {raw.id: self_report_day(raw, zone) for raw, _ in rewrites}
    for raw, load in sorted(rewrites, key=lambda r: (days[r[0].id], r[0].provider_activity_id)) if write else ():
        lock_plan_week(db, days[raw.id])
        raw.raw_data = {**raw.raw_data, "load_score": load}
        raw.processed = False
        SyncService(db, match_plan=True).transform_one(raw)
    changed.sort(key=lambda r: (r.date, r.activity_key))
    return StrengthRefreeze(examined=examined, unresolved=unresolved, changed=changed)


def _watch_feel(raw: RawActivity) -> int | None:
    """A recording's own feel, derived as its transform derives it (the detail's
    ``directWorkoutFeel``, ``GarminTransformer.normalize_extras``)."""
    from traen.transformers.garmin import GarminTransformer

    return GarminTransformer().normalize_extras(raw.detail_data, None)["feel"]


def carried_fields(result: ActivityResult, raw: RawActivity, fields: frozenset[str]) -> frozenset[str]:
    """Which of the record fields ``fields`` a recording's result holds a CARRIED copy of.

    The watch never writes the athlete's 1-10 ``rpe`` or ``athlete_notes``, so any value
    there came from a self-report the recording superseded
    (``strength_capture.apply_strength_capture``). It does write its own ``feel``, and the carry
    fills that column only where the watch left it empty, so a feel is carried when it is
    not the watch's.
    """
    held = set()
    if "session_rpe" in fields and result.rpe is not None:
        held.add("session_rpe")
    if "notes" in fields and result.athlete_notes:
        held.add("notes")
    if "feel" in fields and result.feel is not None and result.feel != _watch_feel(raw):
        held.add("feel")
    return frozenset(held)


def carried_words(db: Session, raw: RawActivity, fields: frozenset[str]) -> frozenset[str]:
    """The record fields among ``fields`` that a RECORDING's result still holds a copy of,
    carried from a self-report it superseded; empty for a self-report's own raw.

    Those words were carried because no post-session record had them. Once the athlete
    writes one of those fields on the recording's key — a value, or a clear — the record
    speaks for it, and :func:`release_carried_words` drops the column's copy. Without that a
    clear could not withdraw a carried rating at all: an all-null patch against no record is
    a blank form (``put_session_report``), so ``record_session_report(key, {"session_rpe":
    null})`` answered "nothing was supplied" and the rating went on reading as the athlete's
    (the WP8 review, from WP3's: the rating resolver reads a device row's carried RPE while
    no record row exists).

    When there is something to release, the recording's raw is locked FIRST — before the
    caller touches the record, and re-read under the lock with its result — so the order is
    the sync's own: recording raw, then record, then result. A transform of the recording in
    flight is waited out, and what it re-carried is what gets released.
    """
    if raw.provider != "garmin" or not fields:
        return frozenset()
    query = select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)
    result = db.execute(query).scalar_one_or_none()
    if result is None or not carried_fields(result, raw, fields):
        return frozenset()
    lock_recording(db, raw)
    result = db.execute(query.execution_options(populate_existing=True)).scalar_one_or_none()
    return carried_fields(result, raw, fields) if result is not None else frozenset()


def lock_recording(db: Session, raw: RawActivity) -> None:
    """Take a recording's raw row ``FOR UPDATE`` and re-read it, before its post-session
    record is written: the order a sync takes (``SyncService._lock_raw``, then the records
    ``session_reports.repoint_session_reports`` locks), so a report write and a transform of the same
    recording queue instead of deadlocking.

    A FIRST record needs it as much as a release does (``put_session_report``): its insert
    holds the record's unique slot and then waits on the raw for the foreign-key check, while
    a sync holding the raw re-points a superseded self-report's record onto that very slot —
    each waits for the other. Waiting here first, the writer finds that record when it looks
    again and writes into it.
    """
    db.execute(
        select(RawActivity)
        .where(RawActivity.id == raw.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def release_carried_words(db: Session, raw: RawActivity, fields: frozenset[str]) -> None:
    """Drop the carried copy of ``fields`` from a recording's result, now that its record
    speaks for them (:func:`carried_words`, which took the lock): the RPE and the notes to
    empty, the feel to the watch's own. It is what the next transform makes of the columns
    anyway, a record row being there; this makes it so at the athlete's word. Nothing is
    deleted: the words stay in the superseded self-report's frozen payload.
    """
    result = db.execute(
        select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)
    ).scalar_one_or_none()
    if result is None:
        return
    if "session_rpe" in fields:
        result.rpe = None
    if "notes" in fields:
        result.athlete_notes = None
    if "feel" in fields:
        result.feel = _watch_feel(raw)
    db.flush()


def delete_manual_activity(db: Session, activity_key: str) -> dict:
    """Remove one manually-logged activity (result + raw) by its ``man_…`` key, keeping its
    post-session record and its payload (:func:`_delete_rows_for_raw`).

    Garmin rows are untouchable from this path — the guard is the
    ``provider == "manual"`` filter, not the caller's good behaviour.

    **A superseded self-report is refused, and the refusal names the recording.** It no
    longer counts — the watch's recording of the session replaced it — but it is not
    inert: ``strength_capture.restore_superseded_strength_capture`` re-reads it on every
    retransform of that recording, so deleting it stripped the carried set log from the
    device row at its next rebuild, while the echo reported nothing deleted (the pipeline
    bug hunt's BH-84). The session is the recording now; there is nothing here to undo.
    """
    # A key of no activity's shape is never sent to Postgres, which refuses a NUL byte as an error.
    raw = db.execute(
        select(RawActivity).where(
            RawActivity.provider == "manual",
            RawActivity.provider_activity_id == activity_key,
        )
    ).scalar_one_or_none() if is_activity_key(activity_key) else None
    if raw is None:
        raise ManualLogError(f"no manually-logged activity with key {activity_key!r}")
    if raw.superseded_by is not None:
        raise ManualLogError(
            f"{activity_key} was replaced by the synced activity {raw.superseded_by}, which records "
            "the session and carries what was reported; it no longer counts and is kept as the "
            "source of what was carried — nothing to delete"
        )
    summary = _delete_rows_for_raw(db, raw)
    return summary


def _planned_session_of(db: Session, raw: RawActivity, results: list[ActivityResult]) -> str | None:
    """The durable ``s_`` id of the planned session a self-report's record came from, if any.

    The session the athlete named (a tick's claim, the log's own link), else the one the matcher
    linked it to if the supersession rule would take it for that session: the matcher links on the
    calendar alone, and the words about a 20-minute commute logged on a ride's day must not come
    back on the ride (BH-04)."""
    from traen.plan.match_source import plan_sessions_for_links
    from traen.sync.supersession import is_the_planned_session

    named = [raw.completion_claim, (raw.raw_data or {}).get("planned_session_id")]
    resolved = plan_sessions_for_links(db, named)
    for link in named:
        if link in resolved:
            return link
    for a in results:
        found = find_plan_session(db, a.planned_session_id) if a.planned_session_id else None
        if found is not None and is_the_planned_session(
            sport=a.sport_type,
            planned_minutes=found[0]["duration_minutes"],
            planned_title=found[0]["title"],
            minutes=a.duration_minutes,
            title=a.title,
            type_key=None,
        ):
            return a.planned_session_id
    return None


def _delete_rows_for_raw(db: Session, raw: RawActivity) -> dict:
    """Delete a manual raw and its derived rows; echo what was removed.

    This path is the athlete taking an activity back, so load and stats follow. What they provided
    is never deleted, so two things stay, out of every read, and the echo names them:

    - **The post-session record attached to this raw, detached** (OD-8, :meth:`SessionReport.detach`).
    - **The raw's payload, verbatim, in one** :class:`WithdrawnActivity` **row per raw**, plain ticks
      included; ``kept_strength_sets`` says how many sets it holds, when it holds any.

    A tick of the planned session they came from brings them back (:func:`materialize_completion`); with
    no session nothing does, and they stay, kept and invisible.
    """
    from traen.db.session_report_models import SessionReport

    # The self-report's week, then its record, then its raw (`traen.db.locks`): the form's save holds the
    # week while it takes the raw and then the record, so without the week the two waited on each other
    # (40P01). The record is read as it is under its lock: an autosave in flight is waited out, so the
    # stamp the detach keeps is that write's, and the result read next is the one its mirror's transform left.
    lock_plan_week(db, self_report_day(raw, athlete_zone()))
    report = db.execute(
        select(SessionReport)
        .where(SessionReport.raw_activity_id == raw.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    # The raw's lock next, which its delete would have taken anyway, and the row as it is under it. A save
    # of the form holds the raw while it rewrites the payload, with no report to wait on when the log has
    # no words: the payload kept is the one that save wrote, and the result read next the one it left.
    # Gone by then: another un-tick of this raw got there first, and its row is the one kept. Superseded by
    # then (F71): a device sync took the session while this waited, and the raw is now the source a retransform
    # of that recording re-applies the carried account from (`strength_capture.restore_superseded_strength_capture`),
    # so nothing is deleted, as `delete_manual_activity` refuses a superseded raw.
    still_there = db.execute(
        select(RawActivity)
        .where(RawActivity.id == raw.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if still_there is None or still_there.superseded_by is not None:
        return {"activity_key": raw.provider_activity_id, "deleted": []}
    results = (
        db.execute(select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id))
        .scalars()
        .all()
    )
    ids = [a.id for a in results]
    zone = athlete_zone()
    summary = {
        "activity_key": raw.provider_activity_id,
        "deleted": [
            {
                "sport": a.sport_type.value,
                "title": a.title,
                "date": athlete_day(a.started_at, zone).isoformat(),
                "duration_minutes": a.duration_minutes,
                "load_score": a.load_score,
            }
            for a in results
        ],
    }
    came_from = _planned_session_of(db, raw, results)
    logged_sets = (raw.raw_data or {}).get("strength_sets")
    kept_sets = len(logged_sets) if isinstance(logged_sets, list) else 0
    db.add(WithdrawnActivity(
        activity_key=raw.provider_activity_id, session_id=came_from, set_count=kept_sets, raw_data=raw.raw_data,
    ))
    db.flush()
    if kept_sets:
        summary["kept_strength_sets"] = kept_sets
    if report is not None:
        summary["detached_session_report"] = {
            "session_rpe": report.session_rpe,
            "feel": report.feel,
            "had_notes": bool(report.notes),
            "had_fuelling": any(
                v is not None
                for v in (report.carbs_g, report.fluid_ml, report.sodium_mg, report.gi_severity)
            ),
            "session_id": came_from,
        }
        report.detach(activity_key=raw.provider_activity_id, session_id=came_from)
        db.flush()  # before the raw's delete: the row's foreign key lets go of it first
    if ids:
        # Manual rows never carry children, but the defensive deletes keep this
        # safe if that ever changes (FKs are non-nullable, no cascade).
        db.execute(delete(ActivitySplit).where(ActivitySplit.activity_result_id.in_(ids)))
        db.execute(delete(PeakEffort).where(PeakEffort.activity_result_id.in_(ids)))
        db.execute(delete(ActivityStream).where(ActivityStream.activity_result_id.in_(ids)))
        db.execute(delete(ActivityResult).where(ActivityResult.id.in_(ids)))
    db.delete(raw)
    db.flush()
    return summary


# ── dashboard completion (planned session → manual row) ─────────────────────


def find_plan_session(db: Session, session_id: str, *, as_it_stands: bool = False):
    """Locate a plan session by its ``s_…`` id: ``(match_dict, planned_session)`` or ``None``.

    Read in the caller's session, so a session it has written and not committed is found, and
    only the session's own week is loaded and validated (``plan.loader.load_weeks``, which
    shares the per-week request memo). ``as_it_stands`` reads the week with no memo
    (``plan.loader.load_week_in``), for a caller that holds its lock."""
    from traen.plan.loader import load_week_in, load_weeks, session_week
    from traen.plan.match_source import planned_session_to_dict

    iso_week = session_week(db, session_id)
    if iso_week is None:
        weeks = []
    elif as_it_stands:
        weeks = [week for week in (load_week_in(db, iso_week),) if week is not None]
    else:
        weeks = load_weeks(db, [iso_week])
    for week in weeks:
        for s in week.sessions:
            if s.id == session_id:
                return planned_session_to_dict(week.iso_week, s), s
    return None


#: The words a self-report's payload holds and a strength capture speaks for, by their names there.
_LOG_WORDS = frozenset({"rpe", "feel", "notes"})


def _planned_estimate(db: Session, session, session_date: dt.date):
    """The planned session's forecast on its day, on the one anchor snapshot read at that day's
    scoring horizon, as the transform scores the completion (:func:`_planned_load` says why; E-S185)."""
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.zones_view import resolver_inputs, scoring_horizon

    profile, zone_sets = resolver_inputs(db, as_of=scoring_horizon(session_date))
    return estimate_session_tss(session, profile, zone_sets)


def _strength_load_set_at(db: Session, session_id: str, tss: float | None) -> str | None:
    """When the stored strength load ``tss`` was set on plan session ``session_id``: the ``ts`` of
    the first revision of the newest unbroken run of revisions that hold it, which tells a pre-829
    frozen default from an authored load (``is_legacy_frozen_tss``, E-S94).

    The revision history, not ``PlanSession.updated_at``: any later revision of the row (an
    ordinal shift, a new title, a revert) moves ``updated_at`` but not the value. A session with
    no revision holding it falls back to ``updated_at``; None when ``tss`` is None or the row is gone."""
    if tss is None:
        return None
    rows = db.execute(
        select(PlanRevision.content, PlanRevision.ts)
        .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
        .order_by(PlanRevision.revision.desc())
    ).all()
    set_at = None
    for content, ts in rows:
        held = (((content or {}).get("prescription") or {}).get("general_info") or {}).get("estimated_tss")
        if held is None or float(held) != float(tss):
            break
        set_at = ts
    if set_at is not None:
        return set_at
    row = get_plan_session(db, session_id)
    return row.updated_at if row is not None else None


def _planned_load(db: Session, session, session_date: dt.date, estimate=None) -> float | None:
    """The planned session's estimated TSS — the completion's load (ladder rung
    2, frozen into the payload at write time).

    Forecast as every other reader forecasts a planned session, on the one anchor
    snapshot (``zones_view.resolver_inputs``) as of the session's day: an HR-anchored
    bout takes the instrument the transform would choose, the observed resting HR and the
    HR load's weighting (session stimulus W3c; the phase-4 review, P4-04). ``estimate``
    is that forecast when the caller already holds it."""
    from traen.plan.prescriptions.strength import executed_strength_tss

    if session.sport == "strength":
        general_info = session.prescription.general_info
        set_at = _strength_load_set_at(db, session.id, general_info.estimated_tss)
        return round(executed_strength_tss(general_info, set_at), 1)
    est = estimate or _planned_estimate(db, session, session_date)
    if est.tss <= 0:
        return None
    # A session planned past what a payload may hold (a swim past twelve hours; a run or ride of
    # many hours, which an easy rating's all-day reading, E-S130, can carry past it) freezes the
    # cap: a tick never fails on its own plan. No swim's load reads what is frozen.
    return min(round(est.tss, 1), MAX_LOGGED_LOAD)


def _same_planned_set(actual: StrengthSetActual, target: StrengthSetComparison) -> bool:
    """Whether a logged set is what the plan has there: one exercise, measured one way. What a capture is
    refused by and a kept log is judged by."""
    return (
        actual.title == target.title
        and actual.mode == target.mode
        and actual.load_unit == target.load_unit
        and actual.load_semantics == target.load_semantics
        and actual.side == target.side
        and actual.program_exercise_id == target.program_exercise_id
        and actual.prescription_id == target.prescription_id
    )


def _coordinate(actual: StrengthSetActual) -> tuple[int, int, int]:
    return actual.block_index, actual.item_index, actual.set_index


def kept_log_that_fits(kept: WithdrawnActivity, session) -> ManualActivityLog | None:
    """A kept row's log if it can come back on the planned ``session``, or None, which refuses nothing: the row
    stays waiting, and the plan may change again.

    It fits when the session is still strength, the payload still validates, and every set's full coordinate is
    in the plan as the same set (:func:`_same_planned_set`). A capture may log a set beyond the prescription, an
    athlete saying so; a kept set there is a plan that lost a set, and which of them it was is not ours to guess.
    Says why with ids and counts only: the payload is the athlete's text, and a validation error quotes it."""
    from traen.analytics.strength_execution import build_planned_strength_rows

    if session.sport != SportType.STRENGTH.value:
        logger.info("kept log %s not restored: session %s is not strength", kept.activity_key, kept.session_id)
        return None
    try:
        log = ManualActivityLog.model_validate(kept.raw_data)
    except ValidationError as exc:
        logger.warning(
            "kept log %s not restored: its payload no longer validates (%d errors)",
            kept.activity_key, exc.error_count(),
        )
        return None
    planned = {
        (row.block_index, row.item_index, row.set_index): row for row in build_planned_strength_rows(session)
    }
    sets = log.strength_sets or []
    misfits = sum(
        1 for actual in sets
        if (target := planned.get(_coordinate(actual))) is None or not _same_planned_set(actual, target)
    )
    if misfits or not sets:
        logger.info(
            "kept log %s not restored: %d of %d sets do not fit session %s",
            kept.activity_key, misfits, len(sets), kept.session_id,
        )
        return None
    return log


def _capture_with_kept_sets(
    strength: StrengthCompletionLog | None, kept_log: ManualActivityLog | None
) -> tuple[StrengthCompletionLog | None, list[StrengthSetActual]]:
    """The capture a fresh tick writes with a kept log that fits, and the sets it took from that log.

    No capture sent: as if the kept log's sets and duration had come as one, naming no word. One sent: its sets win
    per coordinate, kept sets fill the coordinates it does not state, and its duration wins if it gave one."""
    if kept_log is None:
        return strength, []
    if strength is None:
        kept_sets = kept_log.strength_sets
        return StrengthCompletionLog(duration_minutes=kept_log.duration_minutes, sets=kept_sets), kept_sets
    stated = {_coordinate(actual) for actual in strength.sets}
    restored = [actual for actual in kept_log.strength_sets if _coordinate(actual) not in stated]
    return strength.model_copy(update={
        "duration_minutes": strength.duration_minutes or kept_log.duration_minutes,
        "sets": sorted([*strength.sets, *restored], key=_coordinate),
    }), restored


def completion_rows(session_id: str):
    """The activities that already record this planned session (``session_id``, its ``s_`` id).

    Two ways in, and both are needed:

    - ``ActivityResult.planned_session_id`` — the link every reader uses, and the
      only one a SYNCED activity can carry (which is how the device lock below
      sees one at all).
    - ``RawActivity.completion_claim`` — the claim the completed-click takes.
      It is the same value, so this widens nothing in the ordinary case; it
      matters when matching left the link unset, where without it the claim
      holder would be invisible to its own writer and the athlete could never
      re-mark or un-mark the session. A superseded raw produces no
      ``ActivityResult``, so the inner join drops it even though the column
      keeps the value it once claimed.

    Ordered so a synced activity is seen FIRST. Both forms can match at once (a
    device row linked to the session plus a manual claim on it), and the device
    lock has to win that whatever order Postgres would have returned. Then the
    self-report holding the claim, then the oldest: a link may be many-to-one (a
    second log the athlete confirmed separate, matched to the same session), and
    the first self-report is the completion a capture upgrades and a swim report
    is read from (``interactions/swim_jobs.py::existing_report``), never whichever
    the scan meets first.
    """
    return (
        select(ActivityResult, RawActivity.provider, RawActivity.provider_activity_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(
            or_(
                ActivityResult.planned_session_id == session_id,
                RawActivity.completion_claim == session_id,
            )
        )
        .order_by(
            (RawActivity.provider == "manual").asc(),
            RawActivity.completion_claim.is_distinct_from(session_id).asc(),
            RawActivity.ingested_at.asc(),
            RawActivity.id.asc(),
        )
    )


def _existing_completion(db: Session, session_id: str, apply_capture):
    """This planned session's completion as already stored, or ``None``.

    ``apply_capture`` is the capture-application callable when the caller brought
    a strength or swim capture, and ``None`` when it did not: a capture sent for
    a session already marked done UPGRADES it (apply to the log, rewrite the raw
    payload, retransform) rather than conflicting. Raises when a SYNCED activity
    holds the session — device data is locked.

    An upgrade that changed the log is noted as the athlete's input
    (``traen.interactions.input_log``): this is reached only through
    :func:`materialize_completion`, whose callers are the dashboard's completion
    route (``interactions.completion.complete_session``) and its swim reports
    (``interactions.swim_jobs._record``: the job's ``write_owned`` and a draft's
    ``confirm_report``); no tool calls it. The same capture
    sent again changes nothing and notes nothing.
    """
    for activity, provider, key in db.execute(completion_rows(session_id)).all():
        if provider != "manual":
            raise ManualLogError(
                "this session is already recorded by a synced activity — nothing to mark"
            )
        raw = db.execute(
            select(RawActivity).where(RawActivity.id == activity.raw_activity_id)
        ).scalar_one()
        log = ManualActivityLog.model_validate(raw.raw_data)
        if apply_capture is None:
            return _result(db, log, key, activity)

        before = log.model_dump(mode="json")
        log = apply_capture(log)
        after = log.model_dump(mode="json")
        raw.raw_data = after
        raw.processed = False
        updated = SyncService(db, match_plan=True).transform_one(raw)
        assert updated is not None
        if after != before:
            note_input(db, "activity", key)
        return _result(db, log, key, updated)
    return None


#: What a tick books for a plan that says no minutes.
DEFAULT_TICK_MINUTES = 60


def _ticked_minutes(sport: SportType, planned: float | None, *, untimed: bool) -> int:
    """The minutes a tick books: the plan's, :data:`DEFAULT_TICK_MINUTES` for a plan with none.

    A swim's load is these minutes, so a swim alone rounds them (halves up, at least one,
    at most what a log holds) and takes no partial sum for its length: when the estimator
    says the stored minutes leave work untimed (``untimed``, ``no_duration``) it books no
    less than a plan with none. Every other sport's are truncated."""
    if sport != SportType.SWIM or not planned:
        return int(planned or DEFAULT_TICK_MINUTES)
    minutes = max(1, int(planned + 0.5))
    if untimed:
        minutes = max(minutes, DEFAULT_TICK_MINUTES)
    return min(minutes, MAX_LOGGED_MINUTES)


def completion_minutes(db: Session, session_id: str) -> int | None:
    """The minutes :func:`materialize_completion` would book for this planned swim from a report
    that states no total: the completion's already logged, else the tick's. None when it would
    book none (no such swim, or a synced recording holds it)."""
    found = find_plan_session(db, session_id)
    if found is None or found[0]["session_type"] != SportType.SWIM.value:
        return None
    d, session = found
    for activity, provider, _key in db.execute(completion_rows(session_id)).all():
        if provider != "manual":
            return None
        raw = db.get(RawActivity, activity.raw_activity_id)
        return ManualActivityLog.model_validate(raw.raw_data).duration_minutes
    day = d["week_start"] + dt.timedelta(days=d["day_of_week"])
    untimed = _planned_estimate(db, session, day).untimed
    return _ticked_minutes(SportType.SWIM, d["duration_minutes"], untimed=untimed)


def materialize_completion(
    db: Session,
    session_id: str,
    *,
    strength: StrengthCompletionLog | None = None,
    swim_report: SwimReport | None = None,
) -> ManualLogResult:
    """The dashboard completed-click: persist a manual activity shaped like the
    planned session (its sport, date, duration, estimated load). Idempotent —
    a second click returns the existing row; a session already claimed by a
    synced activity is refused (device data is locked).

    Idempotent under CONCURRENT clicks too, and that is a different property
    (issue #262): the lookup below cannot see a request that has not committed,
    so the write CLAIMS the session with a unique index
    (``uq_raw_activity_completion_claim``) rather than trusting what it just
    read. A double-click, a browser retry or two dashboards open at once
    therefore produce one completion and two answers naming it — not two rows
    both counting toward load.

    ``strength`` and ``swim_report`` are the two structured captures the athlete
    can attach, and both take the same route: apply to the log, rewrite the raw
    payload, retransform. A capture sent for a session already marked done
    UPGRADES it rather than conflicting — which is the point for swim, where the
    plan-shaped row it replaces was only ever the plan compared to itself.

    **A tick that writes the completion brings back the report an un-tick left** (OD-8,
    :func:`_delete_rows_for_raw`): the newest detached one of this session, re-attached to the new
    raw, its words in the payload as they were in the one the un-tick deleted, and
    ``report_reattached`` on the answer. A word the capture states wins that word, and on this save
    only a value does: a null does not clear (``interactions.completion.complete_session`` says
    why). Nothing else changes on the row (:meth:`SessionReport.attach`). A tick that finds the
    session already recorded answers with that row and writes nothing, so a report already attached
    is never overwritten and the detached one stays detached.

    **So does the set log** (WORKLOG D23): the newest kept log of this session that still fits the plan
    (:func:`kept_log_that_fits`), through the capture route (:func:`_capture_with_kept_sets`), so the load is
    what that route gives. The row stays as history, naming the new key, and ``restored_sets`` on the answer
    names the sets that came from it. Only this path: a repeat tick restores nothing. No swim report comes
    back (:class:`WithdrawnActivity`).

    **A word a capture leaves out is left alone; a word it sends as null is cleared** (the patch
    semantics of the record it mirrors). The strength form sends a word once it has held one
    (``web/src/lib/strength.js``), so a save from a form that never showed a word cannot empty it.

    **A session planned after the athlete's today is refused** (the pipeline bug hunt's
    BH-49). The completion books its load on the planned day — the tick carries no other
    — so next week's ride ticked today put its load on a day that had not happened, and a
    future-dated activity headed every recent list. The SPA does not offer the toggle
    there (``web/src/lib/sessionView.js``); this is the refusal behind it, for the tick
    and for both captures, which are completions too."""
    from traen.plan.dates import week_monday
    from traen.plan.loader import session_week

    # The session's week before the plan is read and before anything else the tick holds (the lock
    # order, `plan_match.lock_plan_week`), then the session as it stands under it: a plan write that
    # moved it while the tick waited has committed, and its day is the one refused or booked below.
    # One moved to another week meanwhile is busy (`SessionMoved`), to be ticked again under that week's lock.
    iso_week = session_week(db, session_id)
    if iso_week is not None:
        lock_plan_week(db, week_monday(iso_week))
    found = find_plan_session(db, session_id, as_it_stands=True)
    if found is None:
        raise NoPlanSession(f"no plan session with id {session_id!r}")
    d, session = found
    if iso_week is None or d["week_start"] != week_monday(iso_week):
        raise SessionMoved("this session moved to another week while it was being marked; mark it again")
    session_date = d["week_start"] + dt.timedelta(days=d["day_of_week"])
    refuse_a_day_ahead(session_date, what="this session is planned for")
    if strength is not None and d["session_type"] != SportType.STRENGTH.value:
        raise ManualLogError("strength capture is only valid for a planned strength session")
    if swim_report is not None and d["session_type"] != SportType.SWIM.value:
        raise ManualLogError("a swim report is only valid for a planned swim session")
    if strength is not None:
        from traen.analytics.strength_execution import build_planned_strength_rows

        targets = {
            (row.block_index, row.item_index): row
            for row in build_planned_strength_rows(session)
        }
        for actual in strength.sets:
            target = targets.get((actual.block_index, actual.item_index))
            if target is None:
                raise ManualLogError(
                    "strength set coordinates do not identify a prescribed exercise"
                )
            if not _same_planned_set(actual, target):
                raise ManualLogError(
                    "strength set identity or measurement semantics do not match the plan"
                )

    #: The capture's words, by the log's field names: those it mentions, and those it states.
    mentioned = _LOG_WORDS & strength.model_fields_set if strength is not None else frozenset()
    stated = frozenset(word for word in mentioned if getattr(strength, word) is not None)

    def with_capture(
        log: ManualActivityLog, said: frozenset[str] = mentioned, capture: StrengthCompletionLog | None = strength
    ) -> ManualActivityLog:
        """Apply the complete editable capture payload to a plan-shaped log; ``said`` names the
        words it speaks for, and the log keeps the rest. ``capture`` is the request's own unless a
        fresh tick filled it from a kept log.

        Session RPE is the primary internal-load input. Set tonnage remains an
        exercise-specific progression measure and is never converted into a
        mixed-sport load score. Without RPE, keep the plan's coarse fallback.

        A swim report sets the minutes to its stated total, dead time included; one
        that states none leaves them, and the load then counts at least what the sets
        swam (``transformers/swim_report.py::scored_seconds``), the minutes unchanged.
        It leaves a frozen load stored: no swim's load reads one.
        """
        if swim_report is not None:
            return log.model_copy(update={
                "swim_report": swim_report,
                "duration_minutes": (
                    swim_report.total_minutes or log.duration_minutes
                ),
            })
        if capture is None:
            return log
        words = {word: getattr(capture if word in said else log, word) for word in _LOG_WORDS}
        rpe_load = words["rpe"] is not None
        return log.model_copy(update={
            "duration_minutes": capture.duration_minutes or log.duration_minutes,
            **words,
            "strength_sets": capture.sets,
            "load_score": None if rpe_load else _planned_load(db, session, session_date),
            "load_basis": None if rpe_load else "planned_session",
        })

    apply_capture = with_capture if (strength is not None or swim_report is not None) else None
    existing = _existing_completion(db, session_id, apply_capture)
    if existing is not None:
        return existing

    # Locked before the claim, by every tick that finds one: the second of two waits here, and
    # finds it attached. The words go in with the payload, so the first transform has them. The
    # same for the kept log, and in this order: report, then kept row, then claim.
    detached = newest_detached_report(db, session_id)
    kept = newest_withdrawn_log(db, session_id)
    kept_log = kept_log_that_fits(kept, session) if kept is not None else None
    capture, restored = _capture_with_kept_sets(strength, kept_log)
    # A re-attached report's RPE outranks the plan's estimate (the order of authority,
    # `mirror_report_into_manual_raw`), so the tick freezes none beside it. A swim is
    # outside that order: its tick freezes the estimate either way.
    rpe_scores = (
        detached is not None and detached.session_rpe is not None and d["session_type"] != SportType.SWIM.value
    )
    sport = SportType(d["session_type"])
    estimate = _planned_estimate(db, session, session_date) if sport == SportType.SWIM else None
    log = with_capture(
        ManualActivityLog(
            sport=sport,
            title=session.title,
            date=session_date,
            duration_minutes=_ticked_minutes(
                sport, d["duration_minutes"], untimed=estimate is not None and estimate.untimed,
            ),
            load_score=None if rpe_scores else _planned_load(db, session, session_date, estimate),
            load_basis=None if rpe_scores else "planned_session",
            planned_session_id=session_id,
            source="dashboard",
            **(
                {"rpe": detached.session_rpe, "feel": detached.feel, "notes": detached.notes}
                if detached is not None else {}
            ),
        ),
        said=stated,
        capture=capture,
    )
    # No generic overlap guard here: completing two planned sessions of the same
    # sport on one day is legitimate, and double-marking THIS session is stopped
    # by the claim below — NOT by the lookup above, which another request in its
    # own transaction cannot see (issue #262).
    written = log_manual_activity(
        db, log, match_plan=True, allow_duplicate=True, completion_claim=session_id
    )
    if written is not None:
        answer: dict = {}
        if detached is not None:
            detached.attach(
                db.execute(
                    select(RawActivity.id).where(RawActivity.provider_activity_id == written.activity_key)
                ).scalar_one()
            )
            answer["report_reattached"] = True
        if kept_log is not None:
            # Spent even when the capture stated every set of it and nothing came back: this log is the whole
            # log now, and a later un-tick keeps it, so the older one must not come back behind it.
            kept.restored_to = written.activity_key
            kept.restored_at = func.now()
            if restored:
                answer["restored_sets"] = restored
        db.flush()
        return written.model_copy(update=answer)

    # The claim was already held, so a concurrent request wrote this session's
    # completion and has COMMITTED (the insert above waited for it). Read it back
    # and answer with it: the second caller of a double-click gets exactly what
    # the sequential second click gets — the same row, upgraded with any capture
    # it carried. READ COMMITTED gives each statement a fresh snapshot, so this
    # re-read sees the winner even though this transaction started before it.
    existing = _existing_completion(db, session_id, apply_capture)
    if existing is None:
        # Unreachable by construction — the claim holder is live (the index
        # excludes superseded rows) and `completion_rows` finds a row by its
        # claim even when its plan link did not survive. Kept because the
        # alternative to a truthful refusal here is returning None from a verb
        # whose callers all dereference the result.
        raise ManualLogError(
            "another request is recording this session's completion — try again"
        )
    return existing


def remove_completion(db: Session, session_id: str) -> dict | None:
    """The dashboard un-toggle: delete the manual row the completed-click
    created (owner decision 2026-07-09: untoggle = delete), keeping its post-session
    record and its payload for a re-tick (:func:`_delete_rows_for_raw`). Only rows the
    dashboard materialised qualify — log_activity rows and synced activities linked to
    the session are left alone. Returns the deletion echo, or None if there was
    nothing to remove. Its one caller is the dashboard's route, so each activity it
    removes is noted as the athlete's input (``traen.interactions.input_log``)."""
    if find_plan_session(db, session_id) is None:
        raise NoPlanSession(f"no plan session with id {session_id!r}")

    # Link OR claim, the pair `completion_rows` reads — and here it is what keeps
    # the claim releasable: a row matching left without a link still holds its claim
    # (that is the point of the column), and matching only on the link would leave
    # the athlete unable to un-mark the session and unable to re-mark it either.
    raws = (
        db.execute(
            select(RawActivity)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
            .where(
                RawActivity.provider == "manual",
                RawActivity.generated_by == "dashboard",
                or_(
                    ActivityResult.planned_session_id == session_id,
                    RawActivity.completion_claim == session_id,
                ),
            )
        )
        .scalars()
        .all()
    )
    if not raws:
        return None
    zone = athlete_zone()
    for day in sorted({self_report_day(raw, zone) for raw in raws}):  # weeks in order (`traen.db.locks`)
        lock_plan_week(db, day)
    summaries = [_delete_rows_for_raw(db, raw) for raw in raws]
    for summary in summaries:
        if summary["deleted"]:
            note_input(db, "activity", summary["activity_key"])
    return summaries[0] if len(summaries) == 1 else {"removed": summaries}
