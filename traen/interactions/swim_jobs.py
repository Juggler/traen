"""Detached swim-report parses — the per-session job registry.

A press of Send used to hold one HTTP request open for the whole parse: three
model samples in series at the highest effort, plus an escalation, against a
browser that gave up after two minutes. The parse routinely took longer, the
spinner died, and the athlete's words died with it. So the press now writes a
row (``swim_parse_jobs``) and returns at once; a background asyncio task owned
by the app process drives the parse to whatever end it reaches and lands the
outcome on the row. The dashboard polls the row. A closed tab, a dropped
connection, a phone in a locker — none of them touch the parse.

What makes the job survive the process as well as the connection:

- **The row is the truth, the task is a worker.** A job is ``queued`` until a
  pump claims it, ``running`` while one owns it, and settles to ``draft``,
  ``written``, ``failed`` or ``cancelled``. Every transition is a conditional
  UPDATE, and a pump's own are bound to the claim it took (``job_queue``
  says how), so two pumps cannot both own a row and a cancelled row cannot be
  resurrected by the pump that was still parsing it. The write of a clean
  report is the last look, the activity and the settle in one transaction
  (:func:`write_owned`): a job never reads ``cancelled`` over an activity it
  recorded. One press at a time per session (:func:`create_job`).
- **A heartbeat proves the owner is alive.** The pump beats every
  ``HEARTBEAT_S`` and after every sample. A ``running`` row whose heartbeat is
  older than ``STALE_S`` belongs to a process that died without saying so —
  a container the platform stopped under it, a crash — and the next sweep adopts it.
- **Shutdown hands work back, boot picks it up.** A deploy interrupts every
  pump; the shielded teardown flips the row back to ``queued``. The replacement
  process adopts every ``queued`` row at boot, and a sweeper re-checks every
  ``SWEEP_INTERVAL_S`` after that, so a job never waits on a boot that is not
  coming. A pump is interrupted through its cancel scope, never through
  ``task.cancel()``: a native cancel lands inside whatever thread call is in
  flight and drops its result, and it is the claim's result that makes the row
  ours to hand back — an anyio cancellation waits for the call to return and
  lands at the pump's next await, inside the region that hands back.
- **Retries are bounded and the text is never lost.** A transport failure
  (the provider unreachable), a reply cut off at the output ceiling, or a session
  that moved weeks under the write re-queues the job for another try — none is
  the athlete's wording; ``attempts`` counts claims and ``MAX_ATTEMPTS`` ends the
  loop with a sentence the athlete can act on. A bad parse fails immediately —
  rewording is the only fix and it is theirs to make. In every ending the
  athlete's words are on the row and come back into the box.

Single-process by design: ``traen serve`` runs one uvicorn worker in the one
Scaleway container instance. A second instance running the
same code is safe — the conditional claims make ownership exactly-once and
the sweeper on either side adopts what the other drops — it just costs a
duplicate parse in the rare case a live pump's heartbeat goes stale, whose
outcome the slow pump then drops.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import secrets
import uuid
from functools import partial

import anyio
import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from traen import job_queue
from traen.analytics.swim_css import resolve_css_seconds_per_100m
from traen.analytics.swim_fill import fill_report, planned_pool_m, unfill_report
from traen.analytics.swim_report_gate import apply_choice, describe_canonical, run_gate
from traen.db.context import use_athlete
from traen.db.errors import safe_text
from traen.db.interactions_models import SwimParseJob
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.detach import detached_context
from traen.enums import SportType
from traen.job_queue import QUEUED, RUNNING
from traen.llm.swim_parse import (
    SwimParseError,
    SwimParseTruncatedError,
    SwimParseUnavailableError,
    parse_swim_report,
)
from traen.refusal import Refused
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport
from traen.sync.manual import (
    ManualLogError,
    NoPlanSession,
    SessionMoved,
    completion_minutes,
    completion_rows,
    find_plan_session,
    materialize_completion,
    refuse_a_day_ahead,
)

logger = structlog.get_logger(__name__)

DRAFT = "draft"
WRITTEN = "written"
FAILED = "failed"
CANCELLED = "cancelled"
ACTIVE = (QUEUED, RUNNING)

# How often a live pump proves it is alive, and how long silence has to last
# before another process may take the row. Six missed beats: a thread pool
# briefly saturated by a snapshot compute must not look like a dead machine.
HEARTBEAT_S = 20.0
STALE_S = 120
# One attempt's wall-clock ceiling. Generous on purpose — a highest-effort
# sample on a rate-limited provider legitimately takes minutes — and NOT
# retried: twenty minutes of nothing is a reason to stop, not to go again.
ATTEMPT_CEILING_S = 20 * 60
# Claims per job, across processes. Reached only by a job that keeps being
# handed back — transport failures, or a process that dies every time.
MAX_ATTEMPTS = 3
SWEEP_INTERVAL_S = 60.0

# The sentences the athlete reads. Kept here, once, beside the code that decides
# which one is true; the API and the dashboard pass them through untouched.
MSG_UNREADABLE = "Couldn't read that as a swim session. Reword it and send it again."
MSG_UNAVAILABLE = (
    "The reader couldn't be reached. Your text is saved — try sending it again in a little while."
)
MSG_TOO_LONG = "This took too long and was stopped. Your text is saved — try sending it again."
MSG_CUT_SHORT = "The reader ran out of room before it finished. Your text is saved — try sending it again."
MSG_GAVE_UP = "This kept failing. Your text is saved — try sending it again, or reword it."


class SessionBusyError(Refused):
    """The session already has a queued or running job — one parse at a time."""

    code = "SESSION_BUSY_ERROR"


class _Abandoned(Exception):
    """The row stopped being this claim's mid-parse (cancelled, or adopted by
    another pump). Unwinds the parse; the row is settled or someone else's, so
    there is nothing to write."""


# ── store: pure functions over a scoped Session ──────────────────────────────


def _new_id() -> str:
    return f"spj_{secrets.token_hex(6)}"


def create_job(s: Session, *, session_id: str, text: str, css_seconds_per_100m: float | None) -> SwimParseJob:
    """A queued job for one press. Refused (``SessionBusyError``) while the session has an active job:
    two presses at once wait on one transaction-scoped advisory lock (the athlete's and the session's),
    so the second looks once the first has committed and finds its row."""
    key = func.concat("traen.swim_parse:", func.current_setting("app.athlete_id"), ":", session_id)
    s.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    if active_job(s, session_id) is not None:
        raise SessionBusyError("that session is already being read — wait for it to finish")
    job = SwimParseJob(
        id=_new_id(), session_id=session_id, text=text, css_seconds_per_100m=css_seconds_per_100m, status=QUEUED,
    )
    s.add(job)
    s.flush()
    s.refresh(job)  # server-side created_at
    return job


def get_job(s: Session, job_id: str) -> SwimParseJob | None:
    return s.get(SwimParseJob, job_id)


def latest_job(s: Session, session_id: str, statuses: tuple[str, ...] | None = None) -> SwimParseJob | None:
    """The most recent job for a plan session: of one of ``statuses``, or whatever its state."""
    q = select(SwimParseJob).where(SwimParseJob.session_id == session_id)
    if statuses is not None:
        q = q.where(SwimParseJob.status.in_(statuses))
    return s.execute(
        q.order_by(SwimParseJob.created_at.desc(), SwimParseJob.id.desc()).limit(1)
    ).scalar_one_or_none()


def active_job(s: Session, session_id: str) -> SwimParseJob | None:
    return latest_job(s, session_id, ACTIVE)


def claim(s: Session, job_id: str) -> job_queue.Claim | None:
    """Take ownership (``job_queue.claim``), the progress counted again from 0. The claim, or
    None when the row is not claimable."""
    return job_queue.claim(s, SwimParseJob, job_id, stale_s=STALE_S, progress_done=0)


def beat(s: Session, job_id: str, token: int, *, done: int | None = None, total: int | None = None) -> bool:
    """Prove the owner is alive (and record progress): ``job_queue.hold``. False when the row is
    no longer this claim's (the athlete cancelled it, or another pump adopted it), which tells
    the pump to stop."""
    values: dict = {}
    if done is not None:
        values["progress_done"] = done
    if total is not None:
        values["progress_total"] = total
    return job_queue.hold(s, SwimParseJob, job_id, token, **values)


def finish(
    s: Session, job_id: str, token: int, *, status: str, result: dict | None = None,
    error: str | None = None, error_detail: str | None = None,
) -> bool:
    """Land the outcome on a row this claim still owns (``job_queue.settle``). False when it
    was cancelled or adopted meanwhile: the outcome is then dropped, which is what a cancel means."""
    return job_queue.settle(
        s, SwimParseJob, job_id, token, status=status, result=result, error=error, error_detail=error_detail,
    )


def requeue(s: Session, job_id: str, token: int) -> bool:
    """Hand a running job back (``job_queue.requeue``): shutdown, or a transport failure worth
    another try."""
    return job_queue.requeue(s, SwimParseJob, job_id, token)


def cancel_active(s: Session, session_id: str) -> SwimParseJob | None:
    """The athlete withdrew the session's active job. Returns the row, now
    ``cancelled``, or None when there was nothing active: a conditional UPDATE,
    so a cancel that waited on a pump's write (:func:`write_owned`) finds the
    row settled and withdraws nothing."""
    job = active_job(s, session_id)
    if job is None:
        return None
    now = dt.datetime.now(dt.timezone.utc)
    landed = s.execute(
        update(SwimParseJob)
        .where(SwimParseJob.id == job.id, SwimParseJob.status.in_(ACTIVE))
        # Dismissed as well: the athlete withdrew it, so a reload should show a
        # clean box (their words are already in it), not a cancelled read-back.
        .values(status=CANCELLED, finished_at=now, dismissed_at=now)
        .returning(SwimParseJob.id)
        .execution_options(synchronize_session=False)
    ).first()
    if landed is None:
        return None
    s.refresh(job)
    return job


def dismiss_settled(s: Session, session_id: str) -> SwimParseJob | None:
    """The athlete closed a finished job's read-back (Discard on a draft, or a
    failure they are done with). The row stays; the composer stops showing it."""
    job = latest_job(s, session_id)
    if job is None or job.status in ACTIVE or job.dismissed_at is not None:
        return None
    job.dismissed_at = dt.datetime.now(dt.timezone.utc)
    s.flush()
    return job


def settle_drafts(s: Session, session_id: str, result: dict) -> int:
    """A confirm wrote the session's draft: mark every open draft job for it
    ``written`` so a reload does not offer the same draft again."""
    rows = s.execute(
        update(SwimParseJob)
        .where(SwimParseJob.session_id == session_id, SwimParseJob.status == DRAFT)
        .values(status=WRITTEN, result=result, finished_at=func.now())
        .returning(SwimParseJob.id)
    ).all()
    return len(rows)


def _iso(value: dt.datetime | None) -> str | None:
    # UTCDateTime reads back naive UTC; say so on the wire.
    return None if value is None else value.replace(tzinfo=dt.timezone.utc).isoformat().replace("+00:00", "Z")


def job_view(job: SwimParseJob) -> dict:
    """The shape the dashboard reads. One shape for every state, so the client
    has one renderer and the server has one thing to keep true."""
    result = job.result or {}
    return {
        "id": job.id,
        "session_id": job.session_id,
        "status": job.status,
        "text": job.text,
        "attempts": job.attempts,
        "progress": {"done": job.progress_done, "total": job.progress_total},
        "created_at": _iso(job.created_at),
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
        "error": job.error,
        "report": result.get("report"),
        "gate": result.get("gate"),
        "activity": result.get("activity"),
    }


def settled_view(session_id: str, result: dict) -> dict:
    """A ``written`` view with no row behind it — the answer to re-sending the
    exact words already recorded, which must not buy a second parse. The row is
    never added to a session: :func:`job_view` of it is the one shape."""
    return job_view(SwimParseJob(
        id=None, session_id=session_id, status=WRITTEN, text=result["report"]["text"], attempts=0,
        progress_done=0, progress_total=0, result=result,
    ))


# ── the gate view and the write, shared by the pump and the confirm endpoint ──


def gate_view(report: SwimReport, logged_minutes: float | None = None) -> dict:
    """The gate's findings, flattened for the read-back.

    ``info`` flags are dropped on the way out. ``PACE_NOT_STATED`` fires on
    nearly every set by design — the parser FILLS an unstated pace rather than
    leaving it blank — so passing them through would bury the one or two flags
    the athlete can actually act on. The read-back already distinguishes stated
    from inferred per field, which is the same information where it is useful.
    """
    def _flag(f) -> dict:
        out = f.model_dump(mode="json")
        # The options are canonical shorthand — right for comparing readings,
        # unusable for choosing between them. Ship a readable label alongside so
        # the client renders the phrase and returns the option it stands for.
        if f.options:
            out["option_labels"] = [describe_canonical(o, f.set_order or 1) for o in f.options]
        return out

    result = run_gate(report, logged_minutes)
    return {
        "flags": [_flag(f) for f in result.flags if f.severity != "info"],
        "canonical": result.canonical,
        "swum_seconds": result.swum_seconds,
        "dead_time_seconds": result.dead_time_seconds,
        "estimated_tss": result.estimated_tss,
        "clean": result.clean,
    }


def session_gate(athlete_id: uuid.UUID, session_id: str, report: SwimReport) -> dict:
    """:func:`gate_view` for this session: with no stated total it shows the load on the minutes
    the write would book (``sync/manual.py::completion_minutes``), read only then."""
    minutes = None
    if report.total_minutes is None:
        with use_athlete(athlete_id), open_session() as s:
            minutes = completion_minutes(s, session_id)
    return gate_view(report, minutes)


def _record(s: Session, session_id: str, report: SwimReport, gate: dict) -> dict:
    """Record a gated report as the session's manual activity, in ``s``'s transaction
    (``materialize_completion`` commits nothing); what a written job's ``result`` holds. Raises
    ``ManualLogError`` when the session cannot take it."""
    # Freeze the dead-time residual the gate just measured. It is a real part of
    # the session — the minutes nobody records — and the schema carries it so the
    # read-back can say "4:45 unaccounted" instead of silently dropping it. The
    # swim's load counts it: the flat rate runs on the whole stated time, and with
    # none stated on at least the swimming.
    confirmed = report.model_copy(update={"confirmed": True, "dead_time_seconds": gate["dead_time_seconds"]})
    activity = materialize_completion(s, session_id, swim_report=confirmed)
    return {"report": confirmed.model_dump(mode="json"), "gate": gate, "activity": activity.model_dump()}


def write_owned(s: Session, job_id: str, token: int, session_id: str, report: SwimReport, gate: dict) -> dict:
    """The pump's write of a clean report, in ``s``'s one transaction: the last look locks the row
    for this claim (:func:`beat`), the report is recorded (:func:`_record`), and the job settles
    ``written``. Raises ``_Abandoned`` with nothing written when the row is no longer this claim's,
    and ``ManualLogError`` (nothing written either) when the session cannot take the report."""
    if not beat(s, job_id, token):
        raise _Abandoned(job_id)
    result = _record(s, session_id, report, gate)
    if not finish(s, job_id, token, status=WRITTEN, result=result):
        raise _Abandoned(job_id)  # the row is locked for this claim; never record without the settle
    return result


# ── the registry ─────────────────────────────────────────────────────────────


class SwimJobRegistry:
    """Every pump this process is running, keyed by job id — the API's seam."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._scopes: dict[str, anyio.CancelScope] = {}
        self._sweeper: asyncio.Task | None = None
        # Jobs whose row this process already settled (cancel) before cancelling
        # the task — the pump's teardown must not hand those back as queued.
        self._settled_locally: set[str] = set()

    def is_running(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        return task is not None and not task.done()

    async def submit(
        self, *, athlete_id: uuid.UUID, session_id: str, text: str, css_seconds_per_100m: float | None,
    ) -> dict:
        """Accept one press: write the row, spawn its pump, return the view.

        Refuses (before anything is written, :func:`create_job`) while the session
        already has an active job — a double-press must not buy a second parse."""

        def _create() -> dict:
            with use_athlete(athlete_id), open_session() as s:
                job = create_job(s, session_id=session_id, text=text, css_seconds_per_100m=css_seconds_per_100m)
                return job_view(job)

        view = await anyio.to_thread.run_sync(_create)
        self.spawn(athlete_id, view["id"])
        return view

    def spawn(self, athlete_id: uuid.UUID, job_id: str) -> None:
        if self.is_running(job_id):
            return
        # context=detached_context(): the pump OUTLIVES the request that started
        # it, so it must not inherit that request's per-request observability
        # (see traen/detach.py). The athlete scope is re-entered per DB call.
        task = asyncio.create_task(self._pump(athlete_id, job_id), context=detached_context())
        self._tasks[job_id] = task
        task.add_done_callback(partial(self._reap, job_id))

    async def cancel(self, *, athlete_id: uuid.UUID, session_id: str) -> dict | None:
        """The athlete's Cancel. The row is settled FIRST, then the local task is
        cancelled — so a pump on another machine, which sees only the row, stops
        at its next beat, and our own pump's teardown knows not to re-queue."""

        def _cancel() -> dict | None:
            with use_athlete(athlete_id), open_session() as s:
                job = cancel_active(s, session_id)
                return None if job is None else job_view(job)

        view = await anyio.to_thread.run_sync(_cancel)
        if view is not None:
            if self.is_running(view["id"]):  # cleared by its pump's reap; with no pump here, by none
                self._settled_locally.add(view["id"])
            self._interrupt(view["id"])
        return view

    async def adopt_orphans(self) -> int:
        """Claim every job nobody is driving — queued, or running with a stale
        heartbeat — across athletes. Called at boot and by the sweeper."""
        found = await anyio.to_thread.run_sync(partial(job_queue.orphans, SwimParseJob, stale_s=STALE_S))
        adopted = 0
        for athlete_id, job_id in found:
            if self.is_running(job_id):
                continue
            self.spawn(athlete_id, job_id)
            adopted += 1
        if adopted:
            logger.info("swim parse jobs adopted", count=adopted)
        return adopted

    def start_sweeper(self) -> None:
        if self._sweeper is None or self._sweeper.done():
            self._sweeper = asyncio.create_task(self._sweep_loop(), context=detached_context())

    async def shutdown(self, timeout: float = 15.0) -> None:
        """Deploy/SIGTERM path: interrupt every pump and wait for the shielded
        hand-backs, so in-flight parses land as ``queued`` rows the next boot
        picks up, not as work that silently vanished."""
        if self._sweeper is not None:
            self._sweeper.cancel()
            self._sweeper = None
        tasks = [t for t in self._tasks.values() if not t.done()]
        for job_id in list(self._tasks):
            self._interrupt(job_id)
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    # ── internals ────────────────────────────────────────────────────────────

    def _interrupt(self, job_id: str) -> None:
        """Stop a pump this process owns — through its scope, so a thread call
        in flight returns first and the cancellation lands at the pump's next
        await. A task that has not taken its first step has no scope yet and is
        cancelled outright: it has claimed nothing."""
        job_queue.interrupt(self._tasks.get(job_id), self._scopes.get(job_id))

    def _reap(self, job_id: str, task: asyncio.Task) -> None:
        # A pump for the same job may have been spawned between this one ending and this
        # callback running (``is_running`` was already False): that one stays tracked.
        if self._tasks.get(job_id) is task:
            del self._tasks[job_id]
            self._settled_locally.discard(job_id)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error("swim parse job task died unexpectedly", job_id=job_id, error=safe_text(exc))

    async def _sweep_loop(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_INTERVAL_S)
            try:
                await self.adopt_orphans()
            except Exception:  # noqa: BLE001 — a sweep failure is logged, never fatal
                logger.exception("swim parse job sweep failed")

    async def _pump(self, athlete_id: uuid.UUID, job_id: str) -> None:
        # The scope is how this pump is interrupted (see _interrupt): entered
        # before any await, so a task that has taken one step can be stopped
        # without abandoning a thread call in flight.
        with anyio.CancelScope() as scope:
            self._scopes[job_id] = scope
            try:
                await self._drive(athlete_id, job_id)
            finally:
                self._scopes.pop(job_id, None)

    async def _drive(self, athlete_id: uuid.UUID, job_id: str) -> None:
        run = anyio.to_thread.run_sync

        def _scoped(fn):
            def _call():
                with use_athlete(athlete_id), open_session() as s:
                    return fn(s)
            return _call

        claimed = await run(_scoped(lambda s: claim(s, job_id)))
        if claimed is None:
            return  # claimed elsewhere, or settled before we got to it
        token, attempt = claimed

        async def _progress(done: int, total: int) -> None:
            alive = await run(_scoped(lambda s: beat(s, job_id, token, done=done, total=total)))
            if not alive:
                raise _Abandoned(job_id)

        # From the claim on the row is ours, and every way out of this block —
        # the snapshot read included — has to leave it saying what happened:
        # handed back, or settled.
        heartbeat: asyncio.Task | None = None
        status = error = detail = None
        result: dict | None = None
        hand_back = False
        try:
            try:
                job = await run(_scoped(lambda s: _snapshot(get_job(s, job_id), subject=_login_of(s, athlete_id))))
                # An interruption the read deferred lands here — before a model
                # call is started only to be abandoned.
                await anyio.lowlevel.checkpoint()
                if job is None:
                    return
                if attempt > MAX_ATTEMPTS:
                    status, error = FAILED, MSG_GAVE_UP
                    detail = f"attempt {attempt} exceeds the ceiling of {MAX_ATTEMPTS}"
                    return
                heartbeat = asyncio.create_task(self._beat_loop(athlete_id, job_id, token))
                async with asyncio.timeout(ATTEMPT_CEILING_S):
                    report = await parse_swim_report(
                        job["text"],
                        subject=job["subject"],
                        css_seconds_per_100m=job["css"],
                        progress=_progress,
                    )
                # After the vote, before the gate: a vague description is completed
                # to its stated totals, and the gate judges the filled sets. A
                # written-out swim comes back as it went in.
                pool_m = await run(partial(_planned_pool_in_scope, athlete_id, job["session_id"]))
                report = await run(partial(fill_report, report, planned_pool_m=pool_m))
                gate = await run(partial(session_gate, athlete_id, job["session_id"], report))
                if gate["clean"]:
                    # The last look, the write and the settle, in one transaction: a cancel
                    # that landed while the model was answering wins here, and one landing
                    # now waits on the row and finds it written.
                    await run(_scoped(lambda s: write_owned(s, job_id, token, job["session_id"], report, gate)))
                    return
                result = {"report": report.model_dump(mode="json"), "gate": gate}
                status = DRAFT
            finally:
                if heartbeat is not None:
                    heartbeat.cancel()
        except _Abandoned:
            return  # the row is settled, or another claim's; nothing to write
        except asyncio.CancelledError:
            # Shutdown, or the athlete's Cancel (in which case the row is already
            # settled and the hand-back below finds nothing to flip).
            hand_back = job_id not in self._settled_locally
            raise
        except SwimParseUnavailableError as exc:
            # Nothing reached the model. Not the athlete's problem to reword —
            # hand the job back for another try, bounded by MAX_ATTEMPTS.
            if attempt < MAX_ATTEMPTS:
                hand_back = True
                logger.warning("swim parse unavailable; re-queued", job_id=job_id, attempt=attempt, error=str(exc))
            else:
                status, error, detail = FAILED, MSG_UNAVAILABLE, str(exc)
        except SwimParseTruncatedError as exc:
            # The reply ran out of output room — our budget, not their words.
            # Sampling is stochastic, so another try can land: hand it back,
            # bounded like a transport failure, and never answer with "reword".
            if attempt < MAX_ATTEMPTS:
                hand_back = True
                logger.warning(
                    "swim parse cut short at the output ceiling; re-queued",
                    job_id=job_id, attempt=attempt, error=str(exc),
                )
            else:
                status, error, detail = FAILED, MSG_CUT_SHORT, str(exc)
        except SwimParseError as exc:
            status, error, detail = FAILED, MSG_UNREADABLE, str(exc)
        except TimeoutError as exc:
            status, error, detail = FAILED, MSG_TOO_LONG, f"attempt exceeded {ATTEMPT_CEILING_S}s: {exc}"
        except SessionMoved as exc:
            # The session moved to another week while the write waited for its week: busy, as the
            # confirm and the tick answer it, not a refusal. Handed back, the next attempt writes
            # under the week it is in now, bounded like a transport failure. The last attempt says the
            # moved session's own sentence: nothing in the athlete's wording failed.
            if attempt < MAX_ATTEMPTS:
                hand_back = True
                logger.warning("swim report write met a moved session; re-queued", job_id=job_id, attempt=attempt)
            else:
                status, error, detail = FAILED, str(exc), f"write refused: {exc}"
        except ManualLogError as exc:
            status, error, detail = FAILED, str(exc), f"write refused: {exc}"
        except Exception as exc:  # noqa: BLE001 — a bug around the parse, not in it
            logger.exception("swim parse job failed unexpectedly", job_id=job_id)
            if attempt < MAX_ATTEMPTS:
                hand_back = True
            else:
                status, error, detail = FAILED, MSG_GAVE_UP, f"{type(exc).__name__}: {safe_text(exc)}"
        finally:
            # Shielded: this teardown must survive the cancellation that reached
            # us — the row has to say what happened, or it stays `running` with a
            # heartbeat that goes stale and gets adopted as though we had crashed.
            with anyio.CancelScope(shield=True):
                try:
                    if hand_back:
                        await run(_scoped(lambda s: requeue(s, job_id, token)))
                    elif status is not None:
                        landed = await run(_scoped(lambda s: finish(
                            s, job_id, token, status=status, result=result, error=error, error_detail=detail,
                        )))
                        if not landed:
                            logger.info("swim parse outcome dropped; job no longer this claim's", job_id=job_id)
                except Exception:  # noqa: BLE001
                    logger.exception("swim parse job teardown failed", job_id=job_id)

    async def _beat_loop(self, athlete_id: uuid.UUID, job_id: str, token: int) -> None:
        """Prove the pump is alive between samples, and notice a cancel that came
        from a request this process never saw (another machine, or a dismiss), or
        another pump's adoption of the row."""
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            try:
                def _beat() -> bool:
                    with use_athlete(athlete_id), open_session() as s:
                        return beat(s, job_id, token)

                alive = await anyio.to_thread.run_sync(_beat)
            except Exception:  # noqa: BLE001 — a missed beat is not a dead pump
                logger.warning("swim parse heartbeat failed", job_id=job_id)
                continue
            if not alive:
                self._settled_locally.add(job_id)
                self._interrupt(job_id)
                return


def _snapshot(job: SwimParseJob | None, *, subject: str) -> dict | None:
    if job is None:
        return None
    return {"text": job.text, "css": job.css_seconds_per_100m, "session_id": job.session_id, "subject": subject}


def _login_of(s: Session, athlete_id: uuid.UUID) -> str:
    """The login the cost ledger resolves back to this athlete (``job_queue.login_of``). An
    athlete with no login cannot have pressed Send; if one ever turns up, the parse runs
    unaccounted, and says so."""
    subject = job_queue.login_of(s, athlete_id)
    if subject is None:
        logger.warning("swim parse job has no login for its athlete; it runs unaccounted", athlete_id=str(athlete_id))
        return str(athlete_id)
    return subject


# The process-wide registry the API layer talks to (one uvicorn worker, one loop).
JOBS = SwimJobRegistry()


# ── the press and the confirm: the rules behind the swim-report routes ───────
#
# `POST /api/sessions/{session_id}/swim-report` and `.../swim-report/confirm` parse the
# request, call these and shape the answer: each refusal below reaches the app, which answers it
# by its code (`traen.app.refusals`), and a confirm that could not wait for the session's week (a
# lock wait that ran out, or `sync.manual.SessionMoved`) is a 503. Each of these is raised around
# exactly the calls the routes' handlers once caught it around, so an error anywhere else
# reaches the route as it did before the move (a 500). Tenancy is implicit: each enters the
# athlete's scope it is handed.


class SessionRefusedError(Refused):
    """The planned session cannot take a swim report: unknown, not a swim, after the athlete's
    today (the press), or refused by the write (the confirm). The message is the sentence."""

    code = "SESSION_REFUSED_ERROR"


class NoSwimSession(SessionRefusedError):
    """No plan session holds the id."""

    code = "NO_SWIM_SESSION"


class UnreadableAnswerError(Refused):
    """An answer the confirm could not apply to the report's sets."""

    code = "UNREADABLE_ANSWER_ERROR"


class BlockingFlagError(Refused):
    """The gate still blocks the report the confirm assembled; the message is its first blocking flag's."""

    code = "BLOCKING_FLAG_ERROR"


def planned_swim_date(session_id: str) -> dt.date:
    """The planned session's date, refusing anything that is not a planned swim — and a
    swim planned after the athlete's today, which no completion may record yet (BH-49).

    Checked BEFORE the model is called: a parse costs real money, and a session
    that can never accept a report should not buy one. Call inside the athlete's scope.
    """
    with open_session() as s:
        found = find_plan_session(s, session_id)
    if found is None:
        raise NoSwimSession(f"no plan session with id {session_id!r}")
    d, _session = found
    if d["session_type"] != SportType.SWIM.value:
        raise SessionRefusedError("a swim report is only valid for a planned swim session")
    session_date = d["week_start"] + dt.timedelta(days=d["day_of_week"])
    try:
        refuse_a_day_ahead(session_date, what="this session is planned for")
    except ManualLogError as e:
        raise SessionRefusedError(str(e)) from e
    return session_date


def session_pool_m(session_id: str) -> int | None:
    """The planned swim's pool, in the metres the fill shares in (``swim_fill.planned_pool_m``), or
    None. Call inside the athlete's scope."""
    with open_session() as s:
        found = find_plan_session(s, session_id)
    if found is None:
        return None
    general_info = getattr(found[1].prescription, "general_info", None)
    return planned_pool_m(getattr(general_info, "pool_length", None))


def _planned_pool_in_scope(athlete_id: uuid.UUID, session_id: str) -> int | None:
    """``session_pool_m`` inside the athlete's scope: what the job and the confirm hand the fill."""
    with use_athlete(athlete_id):
        return session_pool_m(session_id)


def existing_report(session_id: str) -> SwimReport | None:
    """The report already stored against this session, if any: on the self-report a report's write
    lands on, the session's completion (``sync/manual.py::completion_rows``, the first manual row).
    A link may be many-to-one, so a second swim the matcher linked to the session is no reason to fail."""
    with open_session() as s:
        for activity, provider, _key in s.execute(completion_rows(session_id)).all():
            if provider != "manual":
                continue
            raw = s.get(RawActivity, activity.raw_activity_id)
            return ManualActivityLog.model_validate(raw.raw_data).swim_report
        return None


async def submit_or_reuse(*, athlete_id: uuid.UUID, session_id: str, text: str) -> tuple[dict, bool]:
    """One press of Send: the job view, and whether a parse was started.

    The session must be a planned swim not after the athlete's today (``planned_swim_date``,
    which raises ``SessionRefusedError``). The exact words already recorded buy no second parse:
    the answer is the settled read-back, and False. Otherwise the job is submitted
    (``SessionBusyError`` while another runs for the session) with the athlete's CSS on the
    session's day, and True."""

    def _prepare() -> tuple[float | None, SwimReport | None]:
        # Each step opens and closes its own session; nothing is held open
        # across another. The CSS read in particular gets a scope containing
        # only itself — see `resolve_css_seconds_per_100m` for what sharing a
        # transaction with the threshold pipeline costs.
        with use_athlete(athlete_id):
            session_date = planned_swim_date(session_id)
            existing = existing_report(session_id)
            with open_session() as s:
                css = resolve_css_seconds_per_100m(s, as_of=session_date)
            return css, existing

    css, existing = await anyio.to_thread.run_sync(_prepare)

    if existing is not None and existing.text.strip() == text:
        gate = await anyio.to_thread.run_sync(session_gate, athlete_id, session_id, existing)
        result = {"report": existing.model_dump(mode="json"), "gate": gate}
        return settled_view(session_id, result), False

    job = await JOBS.submit(
        athlete_id=athlete_id, session_id=session_id, text=text, css_seconds_per_100m=css
    )
    return job, True


def _server_css(athlete_id: uuid.UUID, session_id: str) -> float | None:
    """The CSS a confirmed report is checked and filled on: the one the session's latest draft job froze when
    the pipeline resolved it for the parse, else the pipeline's for the session's day. Each read in
    a session of its own, as :func:`resolve_css_seconds_per_100m` asks."""
    with use_athlete(athlete_id):
        with open_session() as s:
            draft = latest_job(s, session_id, (DRAFT,))
            if draft is not None:
                return draft.css_seconds_per_100m
        session_date = planned_swim_date(session_id)
        with open_session() as s:
            return resolve_css_seconds_per_100m(s, as_of=session_date)


def confirm_report(athlete_id: uuid.UUID, session_id: str, report: SwimReport, answers: dict[int, str]) -> dict:
    """Record a draft the athlete resolved. No model call.

    The gate runs again on the submitted structure. The client is not trusted to
    have kept it valid — same fail-closed posture as a plan put — so a blocking
    flag refuses here (``BlockingFlagError``) even though the draft that produced it was
    returned by us.

    Nor is it trusted with the fill. The draft is unfilled back to its parse, the
    answers apply to that (they are readings of the parse's sets; one that does not apply
    is an ``UnreadableAnswerError``), and the fill runs again: an answer that changes a
    set changes what is left for the parts filled in around it, and a number no rule
    produced never reaches the record. A write the session cannot take is a
    ``SessionRefusedError``; the draft job that produced the read-back is settled in the write's
    transaction, so the two land or fail together. A session that moved to another week while the
    write waited for its week is ``sync.manual.SessionMoved``, busy rather than refused.

    Nor with the CSS the report is checked and filled on: it is the server's (:func:`_server_css`),
    whatever the posted report carries, so a threshold enters a report only through the pipeline.
    """
    report = report.model_copy(update={"css_seconds_per_100m": _server_css(athlete_id, session_id)})
    report = unfill_report(report)
    for set_order, option in answers.items():
        try:
            report = apply_choice(report, set_order, option)
        except (ValueError, KeyError) as e:
            raise UnreadableAnswerError(f"could not apply the chosen reading: {e}") from e

    report = fill_report(report, planned_pool_m=_planned_pool_in_scope(athlete_id, session_id))
    gate = session_gate(athlete_id, session_id, report)
    blocking = [f for f in gate["flags"] if f["severity"] == "blocking"]
    if blocking:
        raise BlockingFlagError(blocking[0]["message"])
    with use_athlete(athlete_id), open_session() as s:
        try:
            result = _record(s, session_id, report, gate)
        except NoPlanSession as e:
            raise NoSwimSession(str(e)) from e
        except SessionMoved:
            raise  # busy, not a refusal: sent again, it waits for the week the session is in now
        except ManualLogError as e:
            raise SessionRefusedError(str(e)) from e
        # The draft job that produced this read-back is done with: settle it so a
        # reload does not offer the same questions again.
        settle_drafts(s, session_id, result)
    return result
