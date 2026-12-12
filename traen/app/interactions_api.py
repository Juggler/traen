"""The interactive-layer REST endpoints — completions, comments, check-in answers,
timers, swim reports and the dashboard state. Computed over Postgres, athlete-scoped
via ``require_athlete``."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import anyio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy.exc import DBAPIError

from traen.app.web_auth import require_athlete
from traen.db.context import use_athlete
from traen.db.errors import LOCK_NOT_AVAILABLE, error_fields
from traen.db.session import open_session
from traen.interactions import store, swim_jobs
from traen.schemas.activity_detail import is_activity_key
from traen.schemas.plan_vocabulary import is_session_id
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.storable import StorableBody
from traen.schemas.strength import StrengthCompletionLog
from traen.schemas.swim_report import SwimReport
from traen.sync.manual import SessionMoved
from traen.timezone import athlete_today

router = APIRouter(prefix="/api", tags=["interactions"])

_QUESTION_ID_RE = re.compile(r"^q_[0-9a-f]{6,}$")


def require_session_id(session_id: str) -> None:
    """Refuse a path that cannot name a planned session — the plan's own shape
    (``is_session_id``), so a session the plan stored is never refused here. Called
    first by every ``{session_id}`` route; ``tests/traen/app/test_session_id_shape.py``
    holds each one to the plan's verdict."""
    if not is_session_id(session_id):
        raise HTTPException(status_code=400, detail="invalid session id")


@contextmanager
def busy_as_503() -> Iterator[None]:
    """A write whose wait for a lock ran out (SQLSTATE 55P03, ``db.scoped.bound_lock_wait``), or a tick whose
    session moved to another week while it waited (``sync.manual.SessionMoved``), as 503: its transaction
    rolled back, so nothing was written, and the dashboard sends it again (``web/src/lib/api.js``,
    ``RETRY_STATUSES``). A tool answers the same wait ``BUSY`` (``app.tools.plan_gate.refused_when_busy``)."""
    try:
        yield
    except SessionMoved:
        raise HTTPException(
            status_code=503, detail="this session moved to another week meanwhile; nothing was written"
        ) from None
    except DBAPIError as exc:
        if error_fields(exc)[1] != LOCK_NOT_AVAILABLE:
            raise
        raise HTTPException(
            status_code=503, detail="another write of this athlete's is still running; nothing was written"
        ) from None


def _today() -> str:
    """Today on the ATHLETE'S calendar — call it INSIDE ``use_athlete``.

    The fallback when the browser did not send its own local date. It has to
    agree with the other writers of the same day key: ``answer_check_in`` records
    a check-in's answer on ``athlete_today()``, so a host-local fallback here would
    file the dashboard's answer under a different day than Claude's (#206)."""
    return athlete_today().isoformat()


def _is_real_date(value: str) -> bool:
    try:
        dt.date.fromisoformat(value)
        return True
    except (ValueError, TypeError):
        return False


# Request bodies — Pydantic so the boundary validates strictly (project rule: no
# raw dicts at API boundaries). StrictBool in particular refuses a JSON string
# like ``"false"`` (which ``bool("false")`` would silently read as True).
class CompletionIn(StorableBody):
    model_config = ConfigDict(extra="forbid")

    completed: StrictBool
    strength: StrengthCompletionLog | None = None

    @model_validator(mode="after")
    def validate_completion_shape(self) -> "CompletionIn":
        if not self.completed and self.strength is not None:
            raise ValueError("strength capture is only accepted when completed is true")
        return self


class SwimReportIn(StorableBody):
    """The athlete's written description, verbatim. Bounded to the same length
    the report schema stores, so an oversized paste is refused at the boundary
    rather than after a billable parse."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4_000)

    @field_validator("text")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("swim report text must not be empty")
        return v


class SwimReportConfirmIn(StorableBody):
    """A draft the athlete resolved, coming back to be written: the whole draft report as it
    was read back, and ``answers``, the readings the athlete picked, keyed by set order, each
    the option string exactly as it was offered.

    The report is not written as posted (``swim_jobs.confirm_report``): every number its fill
    marks as estimated is opened again, the answers apply to that parse server-side, the fill
    runs again, the CSS is replaced by the server's, and the gate re-runs over the result.
    """

    model_config = ConfigDict(extra="forbid")

    report: SwimReport
    answers: dict[int, str] = Field(default_factory=dict, max_length=40)


class CommentIn(StorableBody):
    body: str

    @field_validator("body")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("comment body must not be empty")
        return v.strip()


class AnswerIn(StorableBody):
    value: str
    date: str | None = None

    @field_validator("value")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("answer value must not be empty")
        return v.strip()


@router.get("/state")
def state(date: str | None = None, athlete_id: uuid.UUID = Depends(require_athlete)) -> dict:
    """Live overlay for a day: comments, the day's check-ins (``due_questions``), and
    the session timers a reload has to restore, with the ``date`` they were read for.
    (Completion state now lives on the plan payload itself — a marked-done session is
    a real manual activity row, computed into the snapshot like any synced activity.)

    The dashboard names no date: the day is the ATHLETE's, as Today's plan is, and as
    ``answer_check_in`` and ``list_interactions`` key a check-in's answers; the card
    answers for the ``date`` it was given. ``date`` is for a reader that names its own."""
    explicit = date if (date and _is_real_date(date)) else None
    with use_athlete(athlete_id), open_session() as s:
        # `_today()` is read inside the scope so it is the ATHLETE's day (#206).
        return store.get_state(s, explicit or _today())


@router.put("/sessions/{session_id}/completion")
def set_completion(
    session_id: str,
    payload: CompletionIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Mark a plan session done / not done. Done materialises a real manual
    activity row shaped like the planned session (its date, duration, estimated
    load) so it counts in load and stats; not-done deletes that row again
    (owner decision: untoggle = delete), and its session report and set log wait, out of
    every read, for a new mark to bring them back (OD-8, WORKLOG D23): the answer's
    ``restored_sets`` names the sets that came back. Sessions recorded by a synced device
    activity are locked, and a session planned after the athlete's today is
    refused (409): its load would land on a day that has not happened (BH-49). The rule,
    the strength form's words in the post-session record included, is
    ``traen.interactions.completion.complete_session``."""
    from traen.interactions.completion import complete_session
    from traen.sync.manual import ManualLogError, NoPlanSession, remove_completion

    require_session_id(session_id)
    try:
        with busy_as_503(), use_athlete(athlete_id), open_session() as s:
            if payload.completed:
                result = complete_session(s, session_id, strength=payload.strength)
                return {"session_id": session_id, "completed": True, "activity": result.model_dump()}
            removed = remove_completion(s, session_id)
            return {"session_id": session_id, "completed": False, "removed": removed}
    except ManualLogError as e:
        raise HTTPException(status_code=404 if isinstance(e, NoPlanSession) else 409, detail=str(e)) from e


@router.post("/sessions/{session_id}/timer/start")
def start_session_timer(
    session_id: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Start the session clock. The instant is stamped here, not in the browser,
    so a lost connection or a reload cannot lose it — and the elapsed total the
    dashboard shows is always this server's arithmetic. Pressing start twice
    keeps the first press."""
    require_session_id(session_id)
    with use_athlete(athlete_id), open_session() as s:
        return store.start_timer(s, session_id)


@router.post("/sessions/{session_id}/timer/stop")
def stop_session_timer(
    session_id: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Stop the session clock and freeze its total (the save that ends a session
    calls this). Idempotent; 404 when the session was never started."""
    require_session_id(session_id)
    with use_athlete(athlete_id), open_session() as s:
        timer = store.stop_timer(s, session_id)
    if timer is None:
        raise HTTPException(status_code=404, detail="no timer for this session")
    return timer


@router.delete("/sessions/{session_id}/timer")
def discard_session_timer(
    session_id: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Throw away the session clock — the way out of a start left running
    overnight. Idempotent."""
    require_session_id(session_id)
    with use_athlete(athlete_id), open_session() as s:
        discarded = store.discard_timer(s, session_id)
    return {"session_id": session_id, "discarded": discarded}


class SessionReportIn(StorableBody, SessionReportPatch):
    """The record's write body — the patch model, unchanged.

    Reusing it rather than declaring a parallel body is what preserves the
    tri-state contract across the wire: a field the client omits is left alone,
    an explicit ``null`` clears, and an empty body is a no-op that creates
    nothing. A hand-written body model would have to re-derive
    ``model_fields_set``, and the first thing to go wrong would be a form
    autosaving a blank record onto every session the athlete merely opened.
    """


@router.put("/activities/{activity_key}/report")
def put_activity_report(
    activity_key: str,
    payload: SessionReportIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Record what the athlete says about a session — the post-session record.

    Works on ANY activity, device-synced or self-reported, which is the hole
    this closes: ``ActivityResult.rpe`` is re-derived from the raw payload on
    every transform, and a Garmin raw has no place for the athlete's own rating,
    so before this there was no durable surface for it at all.

    Returns ``{"report": null}`` when an empty patch targeted an activity with no
    record — nothing was written, and saying so is more useful than inventing a
    blank one.
    """
    from traen.interactions.session_report import SessionReportError
    from traen.interactions.session_report_write import put_session_report

    if not is_activity_key(activity_key):
        raise HTTPException(status_code=400, detail="invalid activity key")
    try:
        with busy_as_503(), use_athlete(athlete_id), open_session() as s:
            view = put_session_report(s, activity_key, payload, source="dashboard")
            return {"report": view.model_dump(mode="json") if view is not None else None}
    except SessionReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/activities/{activity_key}/report")
def get_activity_report(
    activity_key: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """The record for one activity (``{"report": null}`` when none exists), and ``watch``, the
    watch's answers the card shows (``null`` when none; ``efficiency.watch_effort``)."""
    from traen.interactions.session_report import SessionReportError
    from traen.pages.dashboard.session_report import report_with_watch

    if not is_activity_key(activity_key):
        raise HTTPException(status_code=400, detail="invalid activity key")
    try:
        with use_athlete(athlete_id), open_session() as s:
            view, watch = report_with_watch(s, activity_key)
            return {"report": view.model_dump(mode="json") if view is not None else None,
                    "watch": watch.model_dump(mode="json") if watch is not None else None}
    except SessionReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/comments", status_code=201)
def add_comment(
    session_id: str,
    payload: CommentIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Add a free-text comment to a plan session."""
    require_session_id(session_id)
    with use_athlete(athlete_id), open_session() as s:
        return store.add_comment(s, session_id, payload.body)


@router.post("/sessions/{session_id}/swim-report")
async def submit_swim_report(
    session_id: str,
    payload: SwimReportIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
):
    """Accept the athlete's written description as a parse JOB, and answer at once.

    One press. The parse — several highest-effort model samples plus an
    escalation — takes minutes, longer than any browser request should stay
    open (it timed out at two, and took the athlete's words with it). So the
    press writes a ``swim_parse_jobs`` row and a detached task drives the parse
    (``traen/interactions/swim_jobs.py``); the client polls the job endpoint
    below. When the parse lands clean it is recorded without another press;
    anything the gate wants to ask about comes back as a draft, written only
    once they have answered.

    202 with the job for a fresh parse. 200 when the exact words are already
    recorded — re-sending them must not buy a second parse. The rule is
    ``swim_jobs.submit_or_reuse``.
    """
    require_session_id(session_id)
    text = payload.text.strip()
    try:
        job, started = await swim_jobs.submit_or_reuse(athlete_id=athlete_id, session_id=session_id, text=text)
    except swim_jobs.SessionRefusedError as e:
        status = 404 if isinstance(e, swim_jobs.NoSwimSession) else 409
        raise HTTPException(status_code=status, detail=str(e)) from e
    except swim_jobs.SessionBusyError as e:
        raise HTTPException(
            status_code=409, detail="that session is already being read — wait for it to finish"
        ) from e
    if not started:
        return {"job": job}
    return JSONResponse(status_code=202, content={"job": job})


@router.get("/sessions/{session_id}/swim-report/job")
def swim_report_job(
    session_id: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """The session's latest parse job, or null.

    This is what the composer polls while a parse runs, and what it asks on
    mount so a reload — or another device — picks up a running parse, an
    unanswered draft, or a failure with the text to reword. A job the athlete
    dismissed is null here: their words are still on the row, but they said they
    were done with it.
    """
    require_session_id(session_id)
    with use_athlete(athlete_id), open_session() as s:
        job = swim_jobs.latest_job(s, session_id)
        if job is None or job.dismissed_at is not None:
            return {"job": None}
        return {"job": swim_jobs.job_view(job)}


@router.delete("/sessions/{session_id}/swim-report/job")
async def drop_swim_report_job(
    session_id: str,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Withdraw the session's parse: cancel it while it runs, or dismiss its
    read-back once it has settled (Discard on a draft, closing a failure).

    Cancelling costs whatever the model has already spent and records nothing;
    the text stays on the row and comes back into the box. Dismissing changes
    no ledger — the row stays as it settled, the composer stops showing it. A
    Cancel that waited on the parse's write finds the job settled, so it answers
    the ``written`` job: the swim is recorded, and its read-back is the session's.
    """
    require_session_id(session_id)
    view = await swim_jobs.JOBS.cancel(athlete_id=athlete_id, session_id=session_id)
    if view is not None:
        return {"job": view}

    def _dismiss() -> dict | None:
        with use_athlete(athlete_id), open_session() as s:
            job = swim_jobs.dismiss_settled(s, session_id)
            return None if job is None else swim_jobs.job_view(job)

    return {"job": await anyio.to_thread.run_sync(_dismiss)}


@router.post("/sessions/{session_id}/swim-report/confirm")
def confirm_swim_report(
    session_id: str,
    payload: SwimReportConfirmIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Record a draft the athlete resolved. No model call.

    The gate runs again on the submitted structure, over the parse the draft is unfilled
    back to, with the athlete's answers applied and the fill run again
    (``swim_jobs.confirm_report``): an answer that does not apply is a 400, a blocking
    flag a 409, a session that cannot take the report a 404 or 409, and a write that could
    not wait for the session's week a 503 (:func:`busy_as_503`).
    """
    require_session_id(session_id)
    try:
        with busy_as_503():
            result = swim_jobs.confirm_report(athlete_id, session_id, payload.report, payload.answers)
    except swim_jobs.UnreadableAnswerError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except swim_jobs.BlockingFlagError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except swim_jobs.SessionRefusedError as e:
        status = 404 if isinstance(e, swim_jobs.NoSwimSession) else 409
        raise HTTPException(status_code=status, detail=str(e)) from e
    return {"session_id": session_id, "written": True, **result}


@router.post("/questions/{question_id}/answers", status_code=201)
def submit_answer(
    question_id: str,
    payload: AnswerIn,
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """Submit (or revise) a check-in's answer for one day (the browser's day, else the
    athlete's today), through the writer ``answer_check_in`` uses, with the dashboard as
    its source: a day that is not a date, a day after the athlete's today, a day outside
    the check-in's window or a value that does not fit its kind is refused (409, the writer's reason as ``detail``,
    which the card shows). The body is the writer's (``changed``, ``previous``)."""
    if not _QUESTION_ID_RE.match(question_id):
        raise HTTPException(status_code=400, detail="invalid question id")
    with use_athlete(athlete_id), open_session() as s:
        today = athlete_today()  # read inside the scope: the ATHLETE's day (#206)
        # A day the browser named goes to the writer as sent: the writer parses it (one
        # rule for every caller), and a day that is not a date is refused, not replaced.
        answer_date = payload.date if payload.date is not None else today.isoformat()
        # The question must exist in *this* athlete's scope — else the answer would
        # reference a foreign/absent question id (RLS-hidden) and orphan itself.
        if store.get_question(s, question_id) is None:
            raise HTTPException(status_code=404, detail="unknown question")
        try:
            return store.record_check_in_answer(
                s, question_id, payload.value, answer_date, source="dashboard", today=today,
            )
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
