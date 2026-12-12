"""What the two model-job queues share: a job row's claim and hand-back, the orphans across athletes,
the login the cost ledger reads, and how a pump or a sweeper is stopped.

The swim parse (``traen.interactions.swim_jobs``) and the shoe pick (``traen.shoes.pick_job``) each keep
their jobs in a table of their own, and each row has ``status`` (``queued``, ``running``, then the
queue's own settled states), ``attempts``, ``started_at``, ``heartbeat_at`` and ``created_at``. A job is
unowned while it is ``queued`` or ``running`` with a heartbeat older than the queue's ``stale_s``: a
process died holding it, and the next sweep adopts it. Everything else (what a job reads, how it
settles, how often it sweeps, whether it reports progress) stays in its own module.

**Ownership is the attempt.** A claim returns the attempt number it set, and every later write of that
claimant (its beat, its settle, its hand-back) matches the row only while it is ``running`` at that
attempt (:func:`owned`). A claimant that was only slow, whose row a later claim adopted as stale,
therefore beats, settles and hands back nothing: its next write tells it the row is gone. Each of those
writes is an UPDATE, so it also locks the row until its transaction ends. A job that writes athlete data
takes that lock first (:func:`hold`), writes, and settles in the same transaction: a cancel or an
adoption that comes meanwhile waits on the row and finds it settled, and one that came first leaves
nothing written. The limit: this holds while an attempt number is never handed out twice, and the shoe
pick sets ``attempts`` back to 0 when it queues a settled job again (``traen.shoes.pick_job``). A claimant
stalled past ``stale_s`` while its row was adopted, settled, queued again and claimed back to its number
would own the row again; its pick still meets the job's own re-read of the session (``pick_job._current``).
Closing that takes a claim token on the row, a migration.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import anyio
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session

from traen.db.context import use_athlete
from traen.db.session import open_session

QUEUED, RUNNING = "queued", "running"


def unowned(job, stale_s: float) -> ColumnElement[bool]:
    """Rows of ``job`` (the queue's ORM model) nobody is driving: queued, or running with a stale heartbeat."""
    stale = func.now() - dt.timedelta(seconds=stale_s)
    return (job.status == QUEUED) | ((job.status == RUNNING) & (job.heartbeat_at < stale))


def claim(db: Session, job, job_id: str, *, stale_s: float, **values) -> int | None:
    """Take ownership: ``queued`` (or stale ``running``) → ``running``, one attempt more, the heartbeat now
    and ``values`` (a queue's own reset, such as the swim parse's progress). The attempt number, or None
    when the row is not claimable (someone else got there, or it settled)."""
    row = db.execute(
        update(job)
        .where(job.id == job_id, unowned(job, stale_s))
        .values(status=RUNNING, attempts=job.attempts + 1, started_at=func.coalesce(job.started_at, func.now()),
                heartbeat_at=func.now(), **values)
        .returning(job.attempts)
    ).first()
    return None if row is None else int(row[0])


def owned(job, job_id: str, attempt: int) -> ColumnElement[bool]:
    """The row ``job_id`` while the claim that returned ``attempt`` still holds it: running, and claimed
    by no one since."""
    return (job.id == job_id) & (job.status == RUNNING) & (job.attempts == attempt)


def _update_owned(db: Session, job, job_id: str, attempt: int, **values) -> bool:
    row = db.execute(update(job).where(owned(job, job_id, attempt)).values(**values).returning(job.id)).first()
    return row is not None


def hold(db: Session, job, job_id: str, attempt: int, **values) -> bool:
    """The claimant's beat: the heartbeat now and ``values`` (a queue's own, such as the swim parse's
    progress), the row locked until the transaction ends. False when the row is no longer this
    attempt's: settled, cancelled, or adopted by a later claim."""
    return _update_owned(db, job, job_id, attempt, heartbeat_at=func.now(), **values)


def settle(db: Session, job, job_id: str, attempt: int, **values) -> bool:
    """Land the claimant's outcome: ``values`` (the queue's settled status and what it says) and
    ``finished_at`` now. False when the row is no longer this attempt's; the outcome is then dropped."""
    return _update_owned(db, job, job_id, attempt, finished_at=func.now(), **values)


def requeue(db: Session, job, job_id: str, attempt: int) -> bool:
    """Hand a running job back (shutdown, or a failure worth another try). The heartbeat is cleared so the
    next sweep adopts it at once. False when the row is no longer this attempt's."""
    return _update_owned(db, job, job_id, attempt, status=QUEUED, heartbeat_at=None)


def orphan_ids(db: Session, job, *, stale_s: float) -> list[str]:
    """The athlete's unowned jobs (``db`` in their scope), oldest first."""
    return list(db.execute(
        select(job.id).where(unowned(job, stale_s)).order_by(job.created_at, job.id)
    ).scalars())


def athlete_ids() -> list[uuid.UUID]:
    """Every athlete with a login: the users registry reads with no athlete scope."""
    from traen.db.identity import User

    with open_session() as s:
        return list(s.execute(select(User.athlete_id)).scalars())


def orphans(job, *, stale_s: float) -> list[tuple[uuid.UUID, str]]:
    """Every unowned job across athletes, with its athlete: one scoped read per athlete, since RLS scopes
    each read."""
    found: list[tuple[uuid.UUID, str]] = []
    for athlete_id in athlete_ids():
        with use_athlete(athlete_id), open_session() as s:
            found.extend((athlete_id, job_id) for job_id in orphan_ids(s, job, stale_s=stale_s))
    return found


def login_of(db: Session, athlete_id: uuid.UUID) -> str | None:
    """The login the cost ledger resolves back to this athlete, or None when the athlete has none.

    A call is accounted through ``resolve_athlete_id(subject)``, a lookup on ``users.subject``; the
    athlete's UUID resolves to nobody, so handing it over leaves the call unaccounted (as the swim parse
    did from its first day). ``users`` is the unscoped registry and ``athlete_id`` is unique on it, so
    the reverse lookup is exact. With no login the call still runs and only its accounting is lost,
    which is the ledger's own rule; each queue says whether that is worth a warning."""
    from traen.db.identity import User

    return db.execute(select(User.subject).where(User.athlete_id == athlete_id)).scalar_one_or_none()


def interrupt(task: asyncio.Task | None, scope: anyio.CancelScope | None) -> None:
    """Stop a pump or a sweeper this process runs, through its cancel scope: a thread call in flight
    returns first and the cancellation lands at the next await, inside the job's hand-back. A native
    ``task.cancel()`` would abandon that call, and a claim landing after it would leave its row
    ``running`` until the heartbeat goes stale. A task with no scope yet has taken no step and claimed
    nothing, so it is cancelled outright."""
    if scope is not None:
        scope.cancel()
    elif task is not None and not task.done():
        task.cancel()
