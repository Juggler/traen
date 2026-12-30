"""The second opinion's job, in the app process: a row a tool queued, read by a task of its own to whatever end.

The row is the truth (``traen.job_queue``). A tool that queued one says so (``store.queued``) and the running app starts
it at once; the sweep, at start-up and every :data:`SWEEP_EVERY_S`, starts any other nobody is driving: one queued by a
process that has no runner, handed back at a shutdown, or left ``running`` by a process that died. A reading keeps
nothing half done, so one taken up again starts from the beginning; after :data:`MAX_ATTEMPTS` claims it ``failed``.

A reading that ends without a report is ``failed`` with a code and is not tried again: the coach goes on without it, or
asks anew. The record and the logs hold ids, codes and counts, never a word of what was asked or answered.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from functools import partial
from typing import Any

import anyio
import structlog

from traen import job_queue
from traen.config import TraenSettings, get_settings
from traen.db.context import use_athlete
from traen.db.second_opinion_models import SecondOpinion
from traen.db.session import open_session
from traen.detach import detached_context
from traen.llm.drivers import ChatCallFailed
from traen.opinion import reader, store
from traen.opinion.report import Report

logger = structlog.get_logger(__name__)

SWEEP_EVERY_S = 60.0
HEARTBEAT_S = 20.0
#: How long a silent ``running`` row waits before another process may take it.
STALE_S = 120
#: How long one reading may take in all.
TIME_LIMIT = dt.timedelta(minutes=15)
#: Claims of one row: only a process that went away uses more than one.
MAX_ATTEMPTS = 3

class OpinionRunner:
    """The readings this process drives, by opinion id. ``client`` is injected in tests."""

    def __init__(self, *, settings: TraenSettings | None = None, client: Any = None) -> None:
        self.settings = settings or get_settings()
        self.client = client
        self._tasks: dict[str, asyncio.Task] = {}
        self._scopes: dict[str, anyio.CancelScope] = {}
        self._sweeper: asyncio.Task | None = None

    def start(self) -> None:
        """Take what ``store.queued`` tells of, and sweep; off with the chat's own sweep (``coach_sweep``)."""
        store.CLOSING.clear()
        if not self.settings.coach_sweep:
            return
        # In the app's own context: the asking call's would come along, its Stop among it (``use_given_up``), and a
        # reader whose asker has stopped is refused its data queries.
        home = detached_context()
        store.tell(partial(asyncio.get_running_loop().call_soon_threadsafe, self.spawn, context=home))
        self._sweeper = asyncio.create_task(self._sweep_forever(), context=detached_context())

    def stop_waiting(self) -> None:
        """End the calls that wait for a reading, before the chat's turns are closed: each holds a thread."""
        store.CLOSING.set()

    async def shutdown(self, timeout: float = 15.0) -> None:
        """Hand what is being read back as ``queued``, for the next process."""
        store.tell(None)
        store.CLOSING.set()
        if self._sweeper is not None:
            self._sweeper.cancel()
            self._sweeper = None
        tasks = [t for t in self._tasks.values() if not t.done()]
        for opinion_id in list(self._tasks):
            job_queue.interrupt(self._tasks.get(opinion_id), self._scopes.get(opinion_id))
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    def spawn(self, athlete_id: uuid.UUID, opinion_id: str) -> None:
        running = self._tasks.get(opinion_id)
        if running is not None and not running.done():
            return
        task = asyncio.create_task(self._drive(athlete_id, opinion_id), context=detached_context())
        self._tasks[opinion_id] = task
        task.add_done_callback(partial(self._reap, opinion_id))

    def _reap(self, opinion_id: str, task: asyncio.Task) -> None:
        if self._tasks.get(opinion_id) is task:
            del self._tasks[opinion_id]
        if not task.cancelled() and (exc := task.exception()) is not None:
            logger.error("second_opinion_task_died", opinion_id=opinion_id, error_type=type(exc).__name__)

    async def sweep_once(self) -> None:
        for athlete_id, opinion_id in await anyio.to_thread.run_sync(
                partial(job_queue.orphans, SecondOpinion, stale_s=STALE_S)):
            self.spawn(athlete_id, opinion_id)

    async def _sweep_forever(self) -> None:
        while True:
            try:
                await self.sweep_once()
            except Exception as exc:  # a failed sweep is tried again, never fatal
                logger.warning("second_opinion_sweep_failed", error_type=type(exc).__name__)
            await asyncio.sleep(SWEEP_EVERY_S)

    async def _drive(self, athlete_id: uuid.UUID, opinion_id: str) -> None:
        with anyio.CancelScope() as scope:  # entered before any await: how a shutdown stops this task
            self._scopes[opinion_id] = scope
            try:
                await self._work(athlete_id, opinion_id)
            finally:
                self._scopes.pop(opinion_id, None)

    async def _work(self, athlete_id: uuid.UUID, opinion_id: str) -> None:
        async def db(fn, *args, **kwargs):
            def run():
                with use_athlete(athlete_id), open_session() as s:
                    return fn(s, *args, **kwargs)

            return await anyio.to_thread.run_sync(run)

        claimed = await db(job_queue.claim, SecondOpinion, opinion_id, stale_s=STALE_S)
        if claimed is None:
            return  # another process has it, or it is settled
        ended: Report | str | None = None  # None: not ended, so the row is handed back
        stop = asyncio.Event()
        beat = asyncio.create_task(self._beat(partial(db, job_queue.hold, SecondOpinion, opinion_id, claimed.token),
                                              stop))
        limit = asyncio.get_running_loop().call_later(TIME_LIMIT.total_seconds(), stop.set)
        try:
            ended = "gave_up" if claimed.attempt > MAX_ATTEMPTS else await self._read(athlete_id, opinion_id, db, stop)
        finally:
            beat.cancel()
            limit.cancel()
            with anyio.CancelScope(shield=True):  # the row says what happened, whatever ended this task
                await self._settle(db, opinion_id, claimed.token, ended)

    async def _read(self, athlete_id: uuid.UUID, opinion_id: str, db, stop: asyncio.Event) -> Report | str:
        """The report, or the code of what kept the reader from one. Raises only a cancellation."""
        def load(s):
            asked = store.asked_of(store.find(s, opinion_id))
            opening = reader.first(asked, now=dt.datetime.now(dt.timezone.utc))
            return job_queue.login_of(s, athlete_id) or "", asked, opening

        try:
            return await reader.run(*await db(load), settings=self.settings, client=self.client, stop=stop)
        except ChatCallFailed as exc:
            return exc.code
        except Exception as exc:  # by its type alone: the text could quote the draft or a tool's answer
            logger.error("second_opinion_crashed", opinion_id=opinion_id, error_type=type(exc).__name__)
            return "internal"

    async def _settle(self, db, opinion_id: str, token: int, ended: Report | str | None) -> None:
        try:
            if ended is None:
                await db(job_queue.requeue, SecondOpinion, opinion_id, token)
                return
            if isinstance(ended, str):
                values: dict[str, Any] = {"status": "failed", "error": ended}
            else:
                values = {"status": "done", "report": ended.model_dump(mode="json"),
                          "model": self.settings.coach_model, **ended.counts()}
            if await db(job_queue.settle, SecondOpinion, opinion_id, token, **values):
                logger.info("second_opinion_read", opinion_id=opinion_id, status=values["status"],
                            code=values.get("error"), material=values.get("material"), choices=values.get("choices"),
                            withdrawn=values.get("withdrawn"))
        except Exception as exc:  # the row stays running and goes stale: the next sweep takes it
            logger.warning("second_opinion_unrecorded", opinion_id=opinion_id, error_type=type(exc).__name__)

    @staticmethod
    async def _beat(hold, stop: asyncio.Event) -> None:
        """Show that the reader is alive; a row that is no longer this claim's stops it."""
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            try:
                if not await hold():
                    stop.set()
                    return
            except Exception as exc:  # a missed beat is no dead reader
                logger.warning("second_opinion_beat_failed", error_type=type(exc).__name__)
