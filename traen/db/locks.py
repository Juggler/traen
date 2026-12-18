"""The lock order: every lock traen takes, in the one order it takes them; and the cross-machine
busy signals, as Postgres advisory locks.

**The order.** A writer takes what it needs from top to bottom, skipping any, and never takes a lock
higher in this list while it holds one lower, so two writers only ever wait in one direction and
Postgres never has to break a cycle (40P01). Code that takes one of these points here; the order is
said nowhere else.

Session scope, each on a pooled connection of its own, held for a whole run (below):

1. ``SYNC_RUN_LOCK_KEY``: the CLI ``traen sync``, the one of these that waits (``hold_advisory_lock``),
   taken while holding nothing.
2. The athlete's batch and pull keys (``athlete_batch``, ``athlete_pull_lock_key``): try-locks that never
   wait, so their order between themselves cannot deadlock (the Job takes the batch's first, the app the
   pull's).

Transaction scope, each released at its transaction's end:

3. **A model job's row** (``swim_parse_jobs``, ``shoe_pick_jobs``; ``traen.job_queue``): its claimant's
   conditional updates, then what its landing writes, below. Its model call runs between the claim and the
   landing, in no transaction.
4. **The athlete's item lock** (``coach.items.write.lock_items``): the first statement of every plan write
   (``put_plan_items``, the item undo and revert, ``put_sessions``' brief check), held by the writing
   transaction itself and by no second connection beside it (WORKLOG D150).
5. **A recording's raw** (``SyncService._lock_raw``, ``sync.manual.lock_recording``, a recording's flag):
   before its week, which its transform's match takes.
6. **A plan week** (``sync.plan_match.lock_plan_week``: its link lock, then its row): every writer of an
   activity's link, and of two of a week's activity rows (below). A plan write takes the row alone
   (``db.scoped.lock_week``, ``coach.write.txn.lock_weeks``) and nothing below it. Several weeks are taken
   in ISO-week order.
7. **The week's activity rows**: a self-report's raw, the post-session records (``session_reports``) and
   the kept set logs (``withdrawn_activities``). A writer that takes two of them holds their week first,
   so their order under it is free (the form's save takes the raw, then the record; the un-tick the
   record, then the raw); a writer of one alone needs no week (a record's fuelling).
8. **Leaves**, taken last or alone: a flag's row (``sync.activity_flags``), a shoe pick (``session_shoes``),
   a check-in's advisory lock and answer row (``interactions.store``), a threshold declaration's advisory
   lock (``analytics.threshold_state.declare``), a swim press's (``interactions.swim_jobs.create_job``).
   One exception stands: the shoe sweep (``shoes.pick_job.enqueue``) writes a run's settled job rows
   before its pick, and the athlete's kind (``set_session_kind``) its pick before them.
9. **The athlete's data version** (``athlete_data_versions``), by its deferred trigger at commit
   (``traen.pages.cache``): last.

A wait for the item lock or a week is bounded (``db.scoped.bound_lock_wait``): one that runs out is
SQLSTATE 55P03, a tool's ``BUSY``, the dashboard's 503, a sync's activity left for its next pass. No
request waits on a second connection of its own while its transaction holds one of these: Postgres
cannot see that wait, so no deadlock check breaks it (a read ahead of the lock, as the item write's
stamps, is fine).

**Across a Garmin call.** The session-scope locks are held for the whole pull, Garmin calls included,
each on its own idle connection that a keepalive touches. The pull's own session commits every write
before its next fetch, so no row or transaction lock is held across a Garmin call; it can still hold an
open read (no row lock, only the share locks of the tables read) across one: the listing call, the
first wellness day's fetch, and an activity's downloads after one that needed no write.

**The busy signals.** The scheduled mirror sync left GitHub Actions (2026-08-31), and Actions gave two
properties for free that the code must now provide itself:

* **Serialization** — the ``concurrency: group: sync`` block queued overlapping
  fires. Here, the CLI ``traen sync`` holds a session-level advisory lock for the
  duration of a run, so a second fire WAITS instead of running concurrently.
* **A deploy that cannot land mid-run** — a deploy replaces the machines a sync
  runs on. The deploy gate (``traen db wait-idle``, the Scaleway ``migrate`` Job)
  therefore runs ``wait_for_idle`` before migrating: nothing is replaced while a
  sync holds its lock. (The scheduled routines held a key of their own until they
  went with the in-app agents, 2026-10-29.)

Advisory locks are the right primitive because they are *connection-scoped*: a
crashed or SIGKILLed holder releases the lock the moment its TCP session dies,
so a dead run can never wedge deploys — where any table- or file-based flag
would need staleness heuristics. They are also per-database and role-independent,
so the RLS-enforcing app role and the owner role (the release machine) see the
same locks.
"""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections.abc import Iterable
from contextlib import contextmanager

import structlog

from traen.db.errors import LOCK_NOT_AVAILABLE, error_fields

logger = structlog.get_logger(__name__)

# The key space is ours to invent (Postgres just sees a bigint, scoped to this
# database). The routine-run key (0x7472_0001) went with the routines.
SYNC_RUN_LOCK_KEY = 0x7472_0002  # "a CLI `traen sync` is in flight"

#: Everything the deploy gate must wait out. The app's own in-process sync paths
#: (the dashboard sync-now button, the ``sync_now`` tool) are deliberately NOT behind
#: these keys — they run inside the web machine, whose replacement mid-request is an
#: ordinary rolling deploy the http layer already handles.
CLI_SYNC_LOCK_KEYS: tuple[int, ...] = (SYNC_RUN_LOCK_KEY,)

#: Every Garmin pull (``traen.garmin.service.sync_current_athlete``: the ``sync_now`` tool, the
#: dashboard's ``POST /api/sync``, ``traen sync``) holds one key per athlete while it runs, in a
#: space of its own (the high 16 bits are 0x7473). A client that gives up on a slow pull leaves
#: it running, and its retry, or a second pull from any caller, is refused rather than started
#: beside it. Deliberately NOT in CLI_SYNC_LOCK_KEYS, for the reason the dashboard button is not.
ATHLETE_PULL_LOCK_SPACE = 0x7473


def athlete_pull_lock_key(athlete_id: uuid.UUID) -> int:
    """The advisory-lock key an athlete's Garmin pull holds while it runs."""
    return _athlete_key(ATHLETE_PULL_LOCK_SPACE, athlete_id)


#: A writer landing a batch of one athlete's data holds one key per athlete while it runs, in a
#: space of its own (high 16 bits 0x7470): every Garmin pull (``sync_current_athlete``), and in the
#: sync Job the athlete's pull and the page rebuild after it. The web's page rebuilder
#: (``traen/app/page_rebuilder.py``) leaves an athlete alone while the key is held, so it neither
#: rebuilds pages mid-pull nor repeats the Job's rebuild (``traen.pages.rebuild``). Advisory only:
#: no writer waits on it. Not in CLI_SYNC_LOCK_KEYS: the sync's own key already holds the deploy.
ATHLETE_BATCH_LOCK_SPACE = 0x7470


def athlete_batch_lock_key(athlete_id: uuid.UUID) -> int:
    """The advisory-lock key a batch of the athlete's writes holds (``athlete_batch``)."""
    return _athlete_key(ATHLETE_BATCH_LOCK_SPACE, athlete_id)


def _athlete_key(space: int, athlete_id: uuid.UUID) -> int:
    low = int.from_bytes(hashlib.sha256(str(athlete_id).encode()).digest()[:6], "big")
    return (space << 48) | low


@contextmanager
def athlete_batch(athlete_id: uuid.UUID):
    """Hold the athlete's batch key for the block (``ATHLETE_BATCH_LOCK_SPACE``), without waiting.

    A block nested in another holder's (the Job's pull inside its own batch), or running beside
    another process's, runs unheld: the outer holder covers it. A failure to take the key is logged
    (type and SQLSTATE) and the block runs anyway, since the key only steers page rebuilds.
    """
    held: HeldAdvisoryLock | None = None
    try:
        held = try_hold_advisory_lock(athlete_batch_lock_key(athlete_id), what="athlete-batch")
    except Exception as exc:  # noqa: BLE001 - a steering lock never stops a write
        error_type, sqlstate = error_fields(exc)
        logger.warning("athlete_batch.lock_failed", error_type=error_type, sqlstate=sqlstate)
    try:
        yield
    finally:
        if held is not None:
            held.release()


class LockWaitTimeout(RuntimeError):
    """``hold_advisory_lock`` waited ``lock_timeout_s`` and the holder never let go.

    With the CLI syncs serialized behind one key, a healthy wait is bounded by the
    slowest sync; a wait past that means a wedged holder (a hung run whose
    connection is somehow still alive) — fail loudly rather than stack up.
    """


def _is_lock_timeout(exc: Exception) -> bool:
    """Whether ``exc`` is Postgres SQLSTATE 55P03 (lock_not_available)."""
    return error_fields(exc)[1] == LOCK_NOT_AVAILABLE


def _keepalive(conn, stop: threading.Event, what: str) -> None:
    """Touch a lock-holding connection every minute until ``stop`` (see hold_advisory_lock)."""
    while not stop.wait(60):
        try:
            conn.exec_driver_sql("SELECT 1")
            conn.commit()
        except Exception:  # noqa: BLE001 — a dead keepalive must not kill the holder
            logger.warning("advisory-lock keepalive failed — lock may be lost", what=what)
            return


#: How long a release waits for a keepalive touch in flight to finish, in seconds.
_KEEPALIVE_JOIN_S = 5


def _release(conn, key: int, stop: threading.Event, toucher: threading.Thread, what: str) -> None:
    """Stop the keepalive, unlock ``key`` and hand ``conn`` back to the pool. Never raises.

    A pooled connection still holding the lock would carry it on to its next borrower, and closing
    the session is what makes Postgres release it, so the connection is discarded instead when its
    unlock fails, or when a touch is still in flight after ``_KEEPALIVE_JOIN_S``: the connection
    is single-threaded, and an unlock beside the touch would race it.
    """
    stop.set()
    toucher.join(timeout=_KEEPALIVE_JOIN_S)
    if toucher.is_alive():
        logger.warning("advisory-lock keepalive still busy — discarding the connection", what=what)
        _discard(conn)
        return
    try:
        conn.exec_driver_sql("SELECT pg_advisory_unlock(%(k)s)", {"k": key})
        conn.commit()
        conn.close()
    except Exception:  # noqa: BLE001 — the run is over; a stuck lock must not outlive it
        logger.warning("advisory unlock failed — discarding the connection", what=what)
        _discard(conn)


def _discard(conn) -> None:
    """Drop ``conn`` from the pool, closing its session (and so any lock it holds). Never raises."""
    try:
        conn.invalidate()
    except Exception:  # noqa: BLE001 — already closed: nothing left to release
        logger.warning("advisory-lock connection could not be discarded")


class HeldAdvisoryLock:
    """A session-level advisory lock held on its own pooled connection until ``release()``.

    The non-blocking sibling of ``hold_advisory_lock``, for a holder that must be
    refused rather than queued: a Garmin pull takes its athlete's key without
    waiting and releases it when the pull ends. The same keepalive thread guards the
    connection meanwhile.
    """

    def __init__(self, conn, key: int, what: str) -> None:
        self._conn, self.key, self._what = conn, key, what
        self._released = False
        self._stop = threading.Event()
        self._toucher = threading.Thread(
            target=_keepalive, args=(conn, self._stop, what), name=f"lock-keepalive-{what}", daemon=True
        )
        self._toucher.start()

    def release(self) -> None:
        """Unlock and hand the connection back. Idempotent, and never raises."""
        if self._released:
            return
        self._released = True
        _release(self._conn, self.key, self._stop, self._toucher, self._what)


def try_hold_advisory_lock(key: int, *, what: str) -> HeldAdvisoryLock | None:
    """Take ``key`` without waiting: the held lock, or None while another session holds it."""
    from traen.db.session import get_engine

    conn = get_engine().connect()
    try:
        got = conn.exec_driver_sql("SELECT pg_try_advisory_lock(%(k)s)", {"k": key}).scalar_one()
        conn.commit()
    except BaseException:
        _discard(conn)  # the try-lock may have been granted: never pool a connection holding it
        raise
    if not got:
        conn.close()
        return None
    return HeldAdvisoryLock(conn, key, what)


@contextmanager
def hold_advisory_lock(key: int, *, lock_timeout_s: int, what: str):
    """Hold session-level advisory lock ``key`` for the duration of the block.

    Blocks until the current holder (if any) releases — that wait IS the
    serialization — but no longer than ``lock_timeout_s``. The lock rides a
    dedicated pooled connection that is committed immediately after acquiring,
    so the session holds the lock (session-level locks survive commit) without
    sitting "idle in transaction" for the length of a run.

    While the block runs, a background thread touches the connection every
    minute. Not ceremony: the server or the network can drop a connection that
    sits idle, and a database that suspends when idle kills every connection at
    once — a holder deep in a long pull makes no query on this connection, so
    without the touch the lock could silently die mid-run and the deploy gate
    would wrongly read "idle". The holder itself never uses this connection
    inside the block, so the thread is the connection's only user.
    """
    from traen.db.session import get_engine

    conn = get_engine().connect()
    try:
        # Transaction-local (``true``): the bound is this acquire's alone, and the commit (or
        # the rollback below) ends it, so the pooled connection's next borrower never inherits it.
        conn.exec_driver_sql(
            "SELECT set_config('lock_timeout', %(t)s, true)", {"t": f"{lock_timeout_s}s"}
        )
        conn.exec_driver_sql("SELECT pg_advisory_lock(%(k)s)", {"k": key})
        conn.commit()
    except BaseException as exc:
        # Discarded, not pooled: an acquire cut short (a timeout, an interrupt between the grant
        # and the commit) may still hold the lock, and closing the session is what releases it.
        _discard(conn)
        if isinstance(exc, Exception) and _is_lock_timeout(exc):
            raise LockWaitTimeout(
                f"gave up waiting for the {what} lock after {lock_timeout_s}s — "
                "another run is holding it far past any healthy duration"
            ) from exc
        raise
    # No "lock acquired" log: structlog prints to stdout, and this runs inside
    # commands whose --json contract owns stdout (test_sync_athlete_json_…
    # pins it). The interesting events — a WAIT, a timeout, a lost keepalive —
    # all still log.
    stop = threading.Event()
    toucher = threading.Thread(
        target=_keepalive, args=(conn, stop, what), name=f"lock-keepalive-{what}", daemon=True
    )
    toucher.start()
    try:
        yield
    finally:
        _release(conn, key, stop, toucher, what)


def is_held(key: int) -> bool:
    """Whether some session (any machine) currently holds ``key``.

    Probe by try-lock: acquiring proves it was free (release immediately);
    failing to proves a holder. The instant of probe-ownership is harmless — a
    concurrent blocking acquirer just waits those microseconds.
    """
    from traen.db.session import get_engine

    conn = get_engine().connect()
    try:
        got = conn.exec_driver_sql(
            "SELECT pg_try_advisory_lock(%(k)s)", {"k": key}
        ).scalar_one()
        if got:
            conn.exec_driver_sql("SELECT pg_advisory_unlock(%(k)s)", {"k": key})
        conn.commit()
    except BaseException:
        _discard(conn)  # the probe may hold the key: never pool a connection holding it
        raise
    conn.close()
    return not got


def wait_for_idle(
    keys: Iterable[int] = CLI_SYNC_LOCK_KEYS,
    *,
    max_wait_s: int,
    poll_s: float = 15.0,
    sleep=time.sleep,
) -> tuple[bool, int]:
    """Wait until no key in ``keys`` is held, or ``max_wait_s`` elapses.

    Returns ``(idle, waited_s)``. The deploy gate, ``traen db wait-idle``, runs
    this before migrating (the Scaleway ``migrate`` Job): a truthful "not idle"
    fails the deploy loudly, to be retried, rather than migrating under a run.
    """
    keys = tuple(keys)
    start = time.monotonic()
    while True:
        busy = [hex(k) for k in keys if is_held(k)]
        waited = int(time.monotonic() - start)
        if not busy:
            return True, waited
        if waited >= max_wait_s:
            return False, waited
        logger.info("a CLI sync holds its lock — waiting", held=busy, waited_s=waited)
        sleep(poll_s)
