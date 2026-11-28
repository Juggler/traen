"""The web process's page rebuilder: a listener on the data-version channel, one background build
at a time, and the athletes' local midnights (WP22).

What is rebuilt, for whom and why is ``traen.pages.rebuild``'s; this module is the process's part:

- **The listener** holds a connection of its own (psycopg, autocommit) and LISTENs on
  ``DATA_VERSION_CHANNEL``. A payload is parsed (``DataVersionNote``) and only its athlete's uuid is
  used: that athlete's pages are rebuilt in that athlete's scope, and an athlete who opened none
  (an unknown uuid included) gets none. The connection is pinged every ``PING_S``; on any failure
  the listener logs the error's type and SQLSTATE, waits (``BACKOFF_FIRST_S`` doubling to
  ``BACKOFF_MAX_S``) and connects again. Each connect is followed by a sweep of every athlete
  (``boot``, after ``BOOT_DELAY_S``; ``reconnect``), since a notification may have been missed.
- **The debounce.** A notification makes its athlete due ``DEBOUNCE_S`` after the last one, so a
  burst of commits is one rebuild, yet it starts before the writer's own refetch usually arrives
  (which then waits for it: ``traen.pages.flight``). An athlete whose batch key is held (a pull,
  the Job's sync and rebuild: ``traen.db.locks.athlete_batch``) is put back and looked at again
  every ``DEFER_S``, for at most ``MAX_DEFER_S``.
- **The worker** is one thread that builds one page at a time, so background work never runs two
  builds beside the requests on the one vCPU. Pages queue by rank (Today, then Week, then Stats,
  across athletes), then by arrival: every due Today is built before any Stats.
- **Midnight.** Every ``CLOCK_S`` the worker reads the registry's zones; an athlete whose local day
  has moved on since the last look is due at once (``midnight``).

Started and stopped by the app's lifespan (``traen.app.server``), and only while the page cache is
on (a build named). Never takes the app down: every failure is logged and the thread carries on.
"""

from __future__ import annotations

import datetime as dt
import heapq
import itertools
import threading
import time
import uuid
from collections.abc import Callable

import psycopg
import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.engine import make_url

from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.errors import error_fields
from traen.db.identity import Athlete
from traen.db.locks import athlete_batch_lock_key, is_held
from traen.db.session import open_session
from traen.pages.cache import DATA_VERSION_CHANNEL, PageName, PageRequest, cache_build
from traen.pages.rebuild import REBUILT, Trigger, pages_to_rebuild, rebuild_one
from traen.timezone import local_zone, zone_from_name

logger = structlog.get_logger(__name__)

#: How long after an athlete's last notification their rebuild starts.
DEBOUNCE_S = 0.1
#: The longest a stream of notifications keeps putting an athlete's rebuild off.
DEBOUNCE_MAX_S = 5.0
#: How often an athlete whose batch key is held is looked at again.
DEFER_S = 1.0
#: The longest an athlete waits on a held batch key (a sync's own cap is 15 minutes).
MAX_DEFER_S = 20 * 60.0
#: How long after the app starts its first sweep runs: the boot and first requests go first.
BOOT_DELAY_S = 30.0
#: How often the worker looks for a local midnight.
CLOCK_S = 60.0
#: How long the listener waits for a notification before looking at the stop flag and the ping.
POLL_S = 1.0
#: How often the listener's idle connection is pinged, to find a dead one.
PING_S = 60.0
BACKOFF_FIRST_S = 1.0
BACKOFF_MAX_S = 60.0
#: The most athletes waiting to be rebuilt at once: a flood of payloads cannot grow the process.
MAX_PENDING = 1000

#: The listener connection's ``application_name``, as ``pg_stat_activity`` shows it.
LISTENER_APPLICATION = "traen-page-listener"


class DataVersionNote(BaseModel):
    """The payload of a data-version notification (``traen.pages.cache``): only the athlete is used."""

    model_config = ConfigDict(extra="ignore")

    athlete_id: uuid.UUID
    version: int


class _Due:
    """An athlete waiting to be rebuilt: when, why, and since when they have been waiting."""

    __slots__ = ("at", "trigger", "first")

    def __init__(self, at: float, trigger: Trigger, first: float) -> None:
        self.at, self.trigger, self.first = at, trigger, first


def _local_day(zone_name: str | None) -> dt.date:
    """Today on the athlete's calendar: their stored zone, else the process zone (``traen.timezone``)."""
    try:
        zone = zone_from_name(zone_name) if zone_name else local_zone()
    except ValueError:
        zone = local_zone()
    return dt.datetime.now(zone).date()


class PageRebuilder:
    """The listener, the debounce, the worker and the midnight clock (the module docstring)."""

    def __init__(
        self, *, debounce_s: float = DEBOUNCE_S, defer_s: float = DEFER_S, boot_delay_s: float = BOOT_DELAY_S,
        backoff_first_s: float = BACKOFF_FIRST_S, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._debounce_s, self._defer_s, self._boot_delay_s = debounce_s, defer_s, boot_delay_s
        self._backoff_first_s = backoff_first_s
        self._clock = clock
        self._cond = threading.Condition()
        self._due: dict[uuid.UUID, _Due] = {}
        self._queue: list[tuple[int, int, uuid.UUID, PageRequest, Trigger]] = []
        self._queued: set[tuple[uuid.UUID, PageName]] = set()
        self._seq = itertools.count()
        self._days: dict[uuid.UUID, dt.date] | None = None
        self._next_clock = 0.0
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        #: Set while the listener holds its connection; its backend's pid (tests drop it).
        self.listening = threading.Event()
        self.listener_pid: int | None = None

    # ── lifecycle ────────────────────────────────────────────────────────────────────────────

    def start(self) -> None:
        for target, name in ((self._listen, "page-listener"), (self._work, "page-rebuilder")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout_s: float = 5.0) -> None:
        """Stop both threads; a build in progress is left to finish on its daemon thread."""
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        for thread in self._threads:
            thread.join(timeout_s)

    # ── what is due ──────────────────────────────────────────────────────────────────────────

    def note(self, athlete_id: uuid.UUID, trigger: Trigger, *, delay_s: float | None = None) -> None:
        """Make the athlete due after ``delay_s`` (the debounce by default). A note for an athlete
        already waiting puts their rebuild off again, but never past ``DEBOUNCE_MAX_S`` after the
        first note: a steady stream of writes still gets its pages rebuilt."""
        now = self._clock()
        wanted = now + (self._debounce_s if delay_s is None else delay_s)
        with self._cond:
            due = self._due.get(athlete_id)
            if due is None:
                if len(self._due) >= MAX_PENDING:
                    logger.warning("page_rebuilder.too_many_pending")
                    return
                self._due[athlete_id] = _Due(wanted, trigger, now)
            else:
                due.at = min(max(due.at, wanted), due.first + DEBOUNCE_MAX_S)
                due.trigger = trigger
            self._cond.notify_all()

    def sweep(self, trigger: Trigger, delay_s: float) -> None:
        """Make every athlete in the registry due (one not already waiting)."""
        roster = self._roster()
        for athlete_id in roster or ():
            with self._cond:
                waiting = athlete_id in self._due
            if not waiting:
                self.note(athlete_id, trigger, delay_s=delay_s)

    # ── the worker ───────────────────────────────────────────────────────────────────────────

    def step(self) -> bool:
        """Do what is due now: look for a midnight, queue the due athletes' pages, then rebuild the
        first page in the queue. Whether a page was rebuilt."""
        self._check_clock()
        self._admit_due()
        with self._cond:
            if not self._queue:
                return False
            _rank, _seq, athlete_id, request, trigger = heapq.heappop(self._queue)
            self._queued.discard((athlete_id, request.page))
        with use_athlete(athlete_id):
            rebuild_one(request, trigger)
        return True

    def _work(self) -> None:
        while not self._stop.is_set():
            try:
                if self.step():
                    continue
            except Exception as exc:  # noqa: BLE001 - the worker outlives any one failure
                error, sqlstate = error_fields(exc)
                logger.error("page_rebuilder.failed", error_type=error, sqlstate=sqlstate)
                self._stop.wait(1.0)
            with self._cond:
                if self._stop.is_set():
                    break
                self._cond.wait(self._idle_s())

    def _idle_s(self) -> float:
        """How long the worker may sleep: until the next athlete is due or the next clock look."""
        now = self._clock()
        nearest = min((due.at for due in self._due.values()), default=now + 1.0)
        return max(0.0, min(nearest - now, self._next_clock - now, 1.0))

    def _admit_due(self) -> None:
        """Queue the pages of each athlete whose time has come, unless their batch key is held."""
        now = self._clock()
        with self._cond:
            ready = [(athlete_id, due) for athlete_id, due in self._due.items() if due.at <= now]
            for athlete_id, _due in ready:
                del self._due[athlete_id]
        for athlete_id, due in ready:
            if now - due.first < MAX_DEFER_S and self._batch_held(athlete_id):
                with self._cond:
                    later = self._due.get(athlete_id)
                    first = due.first if later is None else min(due.first, later.first)
                    self._due[athlete_id] = _Due(now + self._defer_s, due.trigger if later is None else later.trigger,
                                                 first)
                continue
            with use_athlete(athlete_id):
                requests = pages_to_rebuild()
            with self._cond:
                for request in requests:
                    if (athlete_id, request.page) not in self._queued:
                        self._queued.add((athlete_id, request.page))
                        heapq.heappush(self._queue, (REBUILT.index(request), next(self._seq), athlete_id, request,
                                                     due.trigger))

    @staticmethod
    def _batch_held(athlete_id: uuid.UUID) -> bool:
        try:
            return is_held(athlete_batch_lock_key(athlete_id))
        except Exception as exc:  # noqa: BLE001 - unknown is not held: a rebuild is never stale
            error, sqlstate = error_fields(exc)
            logger.error("page_rebuilder.failed", step="batch", error_type=error, sqlstate=sqlstate)
            return False

    # ── midnight ─────────────────────────────────────────────────────────────────────────────

    def _check_clock(self, *, force: bool = False) -> None:
        """Every ``CLOCK_S``: make due each athlete whose local day has moved on since the last look."""
        now = self._clock()
        if not force and now < self._next_clock:
            return
        self._next_clock = now + CLOCK_S
        roster = self._roster()
        if roster is None:
            return
        days = {athlete_id: _local_day(zone) for athlete_id, zone in roster.items()}
        if self._days is not None:
            for athlete_id, day in days.items():
                if athlete_id in self._days and day > self._days[athlete_id]:
                    self.note(athlete_id, "midnight", delay_s=0.0)
        self._days = days

    @staticmethod
    def _roster() -> dict[uuid.UUID, str | None] | None:
        """Every athlete and their stored zone (the registry is unscoped); None if the read failed."""
        try:
            with open_session() as session:
                return dict(session.execute(select(Athlete.id, Athlete.timezone)).tuples().all())
        except Exception as exc:  # noqa: BLE001 - the clock looks again in a minute
            error, sqlstate = error_fields(exc)
            logger.error("page_rebuilder.failed", step="roster", error_type=error, sqlstate=sqlstate)
            return None

    # ── the listener ─────────────────────────────────────────────────────────────────────────

    def _listen(self) -> None:
        backoff = self._backoff_first_s
        swept = False
        while not self._stop.is_set():
            conn = None
            try:
                conn = self._connect()
                self.listener_pid = conn.info.backend_pid
                if swept:
                    logger.info("page_listener.reconnected")
                self.sweep("reconnect" if swept else "boot", self._debounce_s if swept else self._boot_delay_s)
                swept = True
                self.listening.set()
                backoff = self._backoff_first_s
                pinged = self._clock()
                while not self._stop.is_set():
                    for notification in conn.notifies(timeout=POLL_S):
                        self._on_payload(notification.payload)
                    if self._clock() - pinged >= PING_S:
                        conn.execute("SELECT 1")
                        pinged = self._clock()
            except Exception as exc:  # noqa: BLE001 - a lost connection is reconnected, never fatal
                self.listening.clear()
                if self._stop.is_set():
                    break
                swept = True  # notifications sent while away are lost: the next connect sweeps
                error, sqlstate = error_fields(exc)
                logger.error("page_listener.failed", error_type=error, sqlstate=sqlstate, retry_s=backoff)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, BACKOFF_MAX_S)
            finally:
                self.listening.clear()
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001 - closing a dead connection
                        pass

    def _on_payload(self, payload: str) -> None:
        try:
            note = DataVersionNote.model_validate_json(payload)
        except ValidationError:
            logger.warning("page_listener.bad_payload")  # SEC: the payload is not echoed
            return
        self.note(note.athlete_id, "write")

    @staticmethod
    def _connect():
        """The listener's own connection, LISTENing; the app's pool is never touched."""
        settings = get_settings()
        url = make_url(settings.app_database_url or settings.database_url).set(drivername="postgresql")
        conn = psycopg.connect(
            url.render_as_string(hide_password=False), autocommit=True, connect_timeout=10,
            application_name=LISTENER_APPLICATION, keepalives=1, keepalives_idle=30, keepalives_interval=10,
            keepalives_count=3,
        )
        try:
            conn.execute(f"LISTEN {DATA_VERSION_CHANNEL}")
        except BaseException:
            conn.close()
            raise
        return conn


def start_page_rebuilder() -> PageRebuilder | None:
    """Start the rebuilder for this process; None while the page cache is off (no build named)."""
    if cache_build() is None:
        return None
    rebuilder = PageRebuilder()
    rebuilder.start()
    logger.info("page_rebuilder.started")
    return rebuilder
