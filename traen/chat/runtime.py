"""The chat in the app process: sending a message, running its turn, stopping and retrying it, and the sweep.

One :class:`ChatRuntime` per app process (``app.state.chat``, built in ``traen.app.server``'s lifespan). The web
routes (``traen.app.coach_api``) call its verbs; the turn itself runs as an asyncio task beside them, its database
work on worker threads, each step its own transaction inside the athlete's scope.

**A turn** (:meth:`ChatRuntime._run_turn`): claimed (``queued`` to ``running``), then rounds until the coach's
last message answers: the stored history is sent (``traen.chat.request``), the reply streamed to the screen
through the hub and stored whole, its tool calls run in order and their results stored, and round again. It
ends ``done``; ``stopped`` when the athlete asked (what they had seen of an unfinished reply is kept, and a
note says it stopped); or ``failed`` with a code (the provider unavailable, a request refused, too many rounds),
which Retry runs again from where it stood. A turn ends on an assistant message whatever happened, or is closed
on one before the next athlete message (``store.close_open_reply``), so the history always stays a valid
request. While it runs it beats (``heartbeat_at``); a running turn whose beat is stale lost its process and the
sweep runs it again, at most :data:`MAX_ATTEMPTS` times in all.

**An empty reply is never an answer**: one that ends with no tool call and no words (only thinking, say) would
end the turn ``done`` with nothing on the screen. It stays out of the stored history (its cost is in the ledger
like any request's). When it stopped normally the same request, byte for byte, is sent once more in the turn:
the weekly review runs at night, when nobody can press Retry. One that was cut off or refused, or a second
empty one, fails the turn with a code (``empty``, or why it stopped), and Retry goes on from where it stood.

**The sweep** (every :data:`SWEEP_EVERY`) adopts such turns, runs the nightly compaction where it is due
(``traen.chat.compaction``), then the weekly review (``traen.chat.review``), the check of it (``traen.chat.check``)
and the compaction after them, or, between two reviews, a look at what happened or what the coach asked to be woken
for (``traen.chat.looks``) and the push that tells of one. A size compaction starts after a reply passes
``coach_compact_at_tokens``.

**The request form**: a request the API refuses outright (a 400) is sent again in the plain form
(``traen.chat.request.PLAIN``); when that one answers, the process stays plain, logged by code. A 400 the plain
form gets too (a history the API will not take) fails the turn and leaves the form as it was.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import functools
import uuid
from typing import Any

import anyio
import structlog
from sqlalchemy import select, update

from traen.app import athlete_card
from traen.app.surface import use_given_up
from traen.chat import cap, card, check, compaction, display, looks, review, store, subagent
from traen.chat.clock import clock_line
from traen.chat.hub import Hub, LiveReply
from traen.chat.request import FULL, PLAIN, compaction_request, context_tokens, turn_request
from traen.chat.tools import COACH_CALLER, SUBAGENT_TOOL, CoachTools
from traen.config import TraenSettings, get_settings
from traen.db.coach_chat_models import SCHEDULED_KINDS, TURN_START_KINDS, CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.errors import loggable_traceback
from traen.db.session import open_session
from traen.job_queue import athlete_ids, login_of
from traen.llm.accounting import tracked_chat
from traen.llm.drivers import ChatCallFailed
from traen.notifications.dispatch import notify_coach_look, notify_coach_reply, notify_later, pushes_held
from traen.timezone import athlete_day, athlete_zone, zone_label

logger = structlog.get_logger(__name__)

MAX_ROUNDS = 40
MAX_ATTEMPTS = 3
MAX_TEXT = 25_000  # the owner's limit (12-20); a long paste, such as a race report, fits
HEARTBEAT_EVERY = 20.0
STALE_AFTER = dt.timedelta(seconds=90)
SWEEP_EVERY = 300.0
CEILING_WAIT_S = 300.0


class ChatRefused(Exception):  # noqa: N818 (a refusal the screen shows)
    """A verb the chat refuses: ``code`` and ``status`` for the route, ``message`` for the athlete."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _naive(value: dt.datetime) -> dt.datetime:
    return value.astimezone(dt.timezone.utc).replace(tzinfo=None)


def _usage_dict(usage) -> dict[str, Any] | None:
    if usage is None:
        return None
    keys = ("input_tokens", "output_tokens", "reasoning_tokens", "cache_read_tokens", "cache_write_tokens")
    return {k: getattr(usage, k) for k in keys if getattr(usage, k, None) is not None}


class ChatRuntime:
    def __init__(self, *, settings: TraenSettings | None = None, client: Any = None) -> None:
        self.settings = settings or get_settings()
        #: Injected in tests: an Anthropic client stand-in every request goes to.
        self.client = client
        self.hub = Hub()
        self.form = FULL
        self._turns: dict[uuid.UUID, asyncio.Task] = {}
        self._stops: dict[uuid.UUID, asyncio.Event] = {}
        self._compactions: dict[uuid.UUID, asyncio.Task] = {}
        #: The review turns whose compaction after them was tried: once each in a process.
        self._after_review: set[uuid.UUID] = set()
        self._checks: set[asyncio.Task] = set()
        self._sweeper: asyncio.Task | None = None
        self._closing = False

    # ── database steps, each its own transaction in the athlete's scope ─────────────────────────────────────
    @staticmethod
    async def _db(athlete_id: uuid.UUID, fn, *args, **kwargs):
        def run():
            with use_athlete(athlete_id), open_session() as s:
                return fn(s, *args, **kwargs)

        return await anyio.to_thread.run_sync(run)

    # ── reads ─────────────────────────────────────────────────────────────────────────────────────────────
    async def read(self, athlete_id: uuid.UUID, *, before: int | None = None, limit: int = 40) -> dict[str, Any]:
        """The latest page (or the page before ``before``), and the latest turn whatever its status."""

        def run(s):
            thread = store.thread_of(s)
            if thread is None:
                return [], False, None
            messages, more = display.page(s, thread, before=before, limit=limit)
            return messages, more, display.latest_turn(s, thread)

        messages, more, turn = await self._db(athlete_id, run)
        live = self.hub.live.get(athlete_id)
        if before is None and live is not None and turn and turn["id"] == str(live.turn_id) and live.parts:
            messages = [m for m in messages if m["id"] != live.message_id] + [live.snapshot()]
        result: dict[str, Any] = {"messages": messages, "has_more": more}
        if before is None:
            result["turn"] = turn
        return result

    async def replay(self, athlete_id: uuid.UUID, after: int | None) -> list[tuple[str, dict, int | None]]:
        """What a stream sends first: the messages past ``after`` (or the latest page), the latest turn, and the
        answer being written now."""
        def run(s):
            thread = store.thread_of(s)
            if thread is None:
                return [], None
            if after is None:
                messages, _ = display.page(s, thread, limit=20)
            else:
                messages, _ = display.page(s, thread, after=after, limit=200)
            return messages, display.latest_turn(s, thread)

        messages, turn = await self._db(athlete_id, run)
        events: list[tuple[str, dict, int | None]] = []
        live = self.hub.live.get(athlete_id)
        for message in messages:
            if live is not None and message["id"] == live.message_id:
                continue
            events.append(("message", {"message": message}, message.get("seq")))
        if turn is not None:
            events.append(("turn", turn, None))
        if live is not None and turn and turn["id"] == str(live.turn_id):
            events.append(("message", {"message": live.snapshot()}, None))
            if live.note:
                events.append(("note", {"turn_id": str(live.turn_id), "text": live.note.strip()}, None))
        return events

    # ── sending ───────────────────────────────────────────────────────────────────────────────────────────
    async def _release(self, athlete_id: uuid.UUID, subject: str | None, thread_id: uuid.UUID | None):
        def identity(s):
            return compaction.athlete_identity(s, athlete_id)

        name, zone = await self._db(athlete_id, identity)
        tools = CoachTools(athlete_id=athlete_id, subject=subject, thread_id=thread_id or uuid.uuid4(),
                           pubmed_url=self.settings.coach_pubmed_url)
        return compaction.release_config(model=self.settings.coach_model, effort=self.settings.coach_effort,
                                         name=name, zone=zone, tools=tools.definitions())

    @staticmethod
    def _card(athlete_id: uuid.UUID, subject: str | None, now: dt.datetime) -> str | None:
        with use_athlete(athlete_id):
            return athlete_card.card_for(subject, caller=COACH_CALLER, now=now)

    async def send(self, athlete_id: uuid.UUID, text: str) -> dict[str, Any]:
        """Store the athlete's message and its clock line, queue its turn and start it."""
        text = (text or "").strip()
        if not text:
            raise ChatRefused("EMPTY_MESSAGE", 422, "Write something first.")
        if len(text) > MAX_TEXT:
            raise ChatRefused("MESSAGE_TOO_LONG", 422, f"A message holds {MAX_TEXT:,} characters at most.")
        message, turn = await self._queue(athlete_id, kind="athlete", text=text)
        return {"message": message, "turn": turn}

    async def _queue(self, athlete_id: uuid.UUID, *, kind: str, text: str, first=None,
                     record=None) -> tuple[dict[str, Any], dict[str, Any]]:
        """Store a message that starts a turn (the athlete's, or one traen sends: ``SCHEDULED_KINDS``) and its clock
        line, queue the turn and start it; the day's first brings the athlete card between the two
        (``traen.chat.card``). Only the athlete's words are searched. ``first`` runs in the same
        transaction before anything is stored, and refuses the message by returning False; ``record`` runs in it with
        the new turn."""

        def prepare(s):
            thread = store.thread_of(s)
            subject = login_of(s, athlete_id)
            epoch = store.current_epoch(s, thread) if thread else None
            empty = epoch is None or (thread is not None and store.last_seq(s, thread) < epoch.first_seq)
            # A message the write below refuses brings no card: only the lock there settles whether it does.
            refused = thread is not None and (store.active_turn(s, thread) is not None
                                              or cap.reached(s, thread, now=now))
            return subject, (thread.id if thread else None), empty, not refused and card.due(s, thread, now=now)

        built_at = now = _now()
        subject, thread_id, needs_release, needs_card = await self._db(athlete_id, prepare)
        # Built before the write below locks the thread: it reads for a while.
        written = await anyio.to_thread.run_sync(self._card, athlete_id, subject, now) if needs_card else None
        release = await self._release(athlete_id, subject, thread_id) if needs_release else None
        now = _now()

        def write(s):
            thread = store.locked_thread(s, create=True, cap=self.settings.coach_monthly_cap_usd)
            if store.active_turn(s, thread) is not None:
                raise ChatRefused("TURN_RUNNING", 409, "The coach is still answering. Stop it, or wait.")
            if cap.reached(s, thread, now=now):
                raise ChatRefused("COACH_CAP_REACHED", 429,
                                  "This month’s coach budget is used up. It opens again on the 1st.")
            if first is not None and not first(s, thread):
                raise ChatRefused("NOT_NOW", 409, "This message cannot be stored now.")
            store.close_open_reply(s, thread, note=store.UNANSWERED_NOTE, turn_id=None)
            epoch = store.current_epoch(s, thread)
            if epoch is None:
                epoch = compaction.new_epoch(s, thread, number=1, kind="start", config=release,
                                             summary=None, first_seq=store.last_seq(s, thread) + 1)
            elif release is not None:
                compaction.swap_if_empty(s, thread, epoch, release)
            previous = store.previous_athlete_message(s, thread) or review.latest_review(s, thread)
            turn = CoachTurn(thread_id=thread.id, athlete_seq=store.last_seq(s, thread) + 1, status="queued")
            s.add(turn)
            s.flush()
            if record is not None:
                record(s, turn)
            opening = store.append(s, thread, role="user", kind=kind, content=[{"type": "text", "text": text}],
                                   turn_id=turn.id, search_text=text if kind == "athlete" else None)
            if written is not None and athlete_day(built_at) == athlete_day(now) and card.due(s, thread, now=now):
                store.append(s, thread, role="user", kind="card", content=[{"type": "text", "text": written}],
                             turn_id=turn.id)
            zone = athlete_zone()
            line = clock_line(s, now=now, zone=zone, zone_name=zone_label(zone),
                              previous=previous.created_at if previous else None)
            store.append(s, thread, role="system", kind="clock", content=line, turn_id=turn.id)
            s.flush()
            s.refresh(opening)
            return (display.opening_message(opening, turn.id, look=looks.of_turn(s, turn.id)),
                    display.turn_view(turn), turn.id)

        message, turn, turn_id = await self._db(athlete_id, write)
        self.hub.publish(athlete_id, "message", {"message": message}, event_id=message["seq"])
        self.hub.publish(athlete_id, "turn", turn)
        self._start(athlete_id, turn_id)
        return message, turn

    def _start(self, athlete_id: uuid.UUID, turn_id: uuid.UUID) -> None:
        running = self._turns.get(turn_id)
        if self._closing or (running is not None and not running.done()):
            return
        stop = self._stops[turn_id] = asyncio.Event()
        task = asyncio.ensure_future(self._run_turn(athlete_id, turn_id, stop))
        self._turns[turn_id] = task

        def forget(done: asyncio.Task) -> None:
            if self._turns.get(turn_id) is done:  # a later runner of the same turn keeps its entries
                self._turns.pop(turn_id, None)
                self._stops.pop(turn_id, None)

        task.add_done_callback(forget)

    # ── stop and retry ────────────────────────────────────────────────────────────────────────────────────
    async def stop(self, athlete_id: uuid.UUID, turn_id: uuid.UUID) -> dict[str, Any]:
        def run(s):
            turn = store.turn(s, turn_id, lock=True)
            if turn is None:
                raise ChatRefused("NO_TURN", 404, "There is no such reply.")
            if turn.status in ("queued", "running"):
                turn.stop_requested = True
            return display.turn_view(turn), turn.status, turn.status == "queued" or self._lost(turn, _now())

        view, status, unowned = await self._db(athlete_id, run)
        event = self._stops.get(turn_id)
        if event is not None:
            event.set()
        elif status in ("queued", "running") and unowned:
            # Queued or lost with no runner here: end it as stopped now. A turn running in another process
            # (a deploy's overlap) reads its stop at its next beat instead.
            view = await self._finish(athlete_id, turn_id, "stopped", None, partial="") or view
        return view

    async def retry(self, athlete_id: uuid.UUID, turn_id: uuid.UUID) -> dict[str, Any]:
        now = _now()

        def run(s):
            thread = store.locked_thread(s)
            turn = store.turn(s, turn_id, lock=True)
            if thread is None or turn is None:
                raise ChatRefused("NO_TURN", 404, "There is no such reply.")
            latest = store.latest_turn(s, thread)
            if turn.status != "failed" or latest is None or latest.id != turn.id:
                raise ChatRefused("NOT_RETRYABLE", 409, "Only the latest reply that failed can be run again.")
            last = store.last_message(s, thread)
            if last is not None and last.kind == "note":
                raise ChatRefused("NOT_RETRYABLE", 409, "Only the latest reply that failed can be run again.")
            if cap.reached(s, thread, now=now):
                raise ChatRefused("COACH_CAP_REACHED", 429,
                                  "This month’s coach budget is used up. It opens again on the 1st.")
            turn.status, turn.error, turn.attempts, turn.stop_requested = "queued", None, 0, False
            # A fresh stamp, so the sweep does not take the queued turn for a lost one before it starts.
            turn.finished_at, turn.heartbeat_at = None, _naive(now)
            s.flush()
            return display.turn_view(turn)

        view = await self._db(athlete_id, run)
        self.hub.publish(athlete_id, "turn", view)
        self._start(athlete_id, turn_id)
        return view

    # ── the turn ──────────────────────────────────────────────────────────────────────────────────────────
    async def _run_turn(self, athlete_id: uuid.UUID, turn_id: uuid.UUID, stop: asyncio.Event) -> None:
        def claim(s):
            claimed = s.execute(update(CoachTurn).where(CoachTurn.id == turn_id, CoachTurn.status == "queued")
                                .values(status="running", attempts=CoachTurn.attempts + 1, started_at=_naive(_now()),
                                        heartbeat_at=_naive(_now()))
                                .returning(CoachTurn.id, CoachTurn.attempts, CoachTurn.stop_requested,
                                           CoachTurn.created_at)).first()
            if claimed is None:
                return None
            opened_by = s.execute(select(CoachMessage.kind).where(
                CoachMessage.turn_id == turn_id, CoachMessage.kind.in_(TURN_START_KINDS))).scalar_one_or_none()
            return (claimed.attempts, claimed.stop_requested, display.iso(claimed.created_at), login_of(s, athlete_id),
                    opened_by)

        try:
            claimed = await self._db(athlete_id, claim)
        except Exception as exc:
            logger.warning("coach_turn_claim_failed", error_type=type(exc).__name__)
            return
        if claimed is None:
            return
        attempts, stop_requested, created_at, subject, opened_by = claimed
        if stop_requested:
            stop.set()
        self.hub.publish(athlete_id, "turn", {"id": str(turn_id), "status": "running", "error": None})
        live = LiveReply(turn_id, created_at)
        self.hub.live[athlete_id] = live
        beat = asyncio.ensure_future(self._beat(athlete_id, turn_id, stop))
        status, error, partial = "failed", "internal", ""
        try:
            if attempts > MAX_ATTEMPTS:
                status, error = "failed", "too_many_attempts"
            else:
                with pushes_held() if opened_by in SCHEDULED_KINDS else contextlib.nullcontext():
                    status, error, partial = await self._rounds(athlete_id, turn_id, subject, stop, live)
        except asyncio.CancelledError:
            # The process is going down: the turn stays running, and the next process adopts it.
            beat.cancel()
            self.hub.live.pop(athlete_id, None)
            raise
        except Exception as exc:
            logger.error("coach_turn_crashed", error_type=type(exc).__name__, exc_info=loggable_traceback(exc))
            status, error = "failed", "internal"
        finally:
            beat.cancel()
        self.hub.live.pop(athlete_id, None)
        await self._finish(athlete_id, turn_id, status, error, partial=partial)
        # What traen sends is answered in the night: it waits on the screen, with no push to wake the athlete.
        if status == "done" and opened_by not in SCHEDULED_KINDS and not self.hub.listening(athlete_id):
            notify_later(athlete_id, notify_coach_reply, str(turn_id))

    async def _beat(self, athlete_id: uuid.UUID, turn_id: uuid.UUID, stop: asyncio.Event) -> None:
        """Stamp the running turn every :data:`HEARTBEAT_EVERY`, and pick up a stop asked in another process."""
        def run(s):
            return s.execute(update(CoachTurn).where(CoachTurn.id == turn_id, CoachTurn.status == "running")
                             .values(heartbeat_at=_naive(_now())).returning(CoachTurn.stop_requested)).scalar()

        while True:
            await asyncio.sleep(HEARTBEAT_EVERY)
            try:
                if await self._db(athlete_id, run):
                    stop.set()
            except Exception as exc:  # a missed beat only risks an early adoption
                logger.warning("coach_turn_beat_failed", error_type=type(exc).__name__)

    async def _finish(self, athlete_id: uuid.UUID, turn_id: uuid.UUID, status: str, error: str | None, *,
                      partial: str) -> dict[str, Any] | None:
        """Settle the turn; a stopped one keeps the text the athlete saw and ends on a note."""
        def run(s):
            thread = store.locked_thread(s)
            turn = store.turn(s, turn_id, lock=True)
            if thread is None or turn is None:
                return None, None
            if turn.status not in ("queued", "running"):
                # Settled already (a stop from another process): nothing more to write.
                return display.turn_view(turn), None
            if status == "stopped":
                if partial.strip():
                    store.append(s, thread, role="assistant", kind="reply",
                                 content=[{"type": "text", "text": partial}], turn_id=turn_id, search_text=partial)
                store.close_open_reply(s, thread, note=store.STOPPED_NOTE, turn_id=turn_id, always=True)
            turn.status, turn.error, turn.finished_at = status, error, _naive(_now())
            look = looks.settle(s, thread, turn, status)
            review.settle(s, turn, status, now=_now())
            s.flush()
            rows = display._turn_rows(s, [turn_id])[turn_id]
            if look is not None:  # what came of it is on its opening row: the screen draws that again
                opening = s.execute(select(CoachMessage).where(CoachMessage.turn_id == turn_id,
                                                               CoachMessage.kind == "look")).scalar_one()
                openings.append(display.opening_message(opening, turn_id, look=look))
            return display.turn_view(turn, look=look), display.coach_message(turn, rows, look=look)

        openings: list[dict[str, Any]] = []
        try:
            view, message = await self._db(athlete_id, run)
        except Exception as exc:
            logger.error("coach_turn_settle_failed", error_type=type(exc).__name__,
                         exc_info=loggable_traceback(exc))
            return None
        for shown in (*openings, message):
            if shown is not None:
                self.hub.publish(athlete_id, "message", {"message": shown}, event_id=shown.get("seq"))
        if view is not None:
            self.hub.publish(athlete_id, "turn", view)
        if openings:
            await self._tell_of_looks(athlete_id)
        return view

    async def _rounds(self, athlete_id: uuid.UUID, turn_id: uuid.UUID, subject: str | None, stop: asyncio.Event,
                      live: LiveReply) -> tuple[str, str | None, str]:
        """Rounds until the turn ends: its status, error code, and the unsaved text a stop leaves. An empty reply
        is not stored, and its request is sent once more in the turn (the module docstring)."""
        thread_id = await self._db(athlete_id, lambda s: store.thread_of(s).id)
        subagents = subagent.Subagents(athlete_id=athlete_id, subject=subject, settings=self.settings,
                                       client=self.client, stop=stop)
        tools = CoachTools(athlete_id=athlete_id, subject=subject, thread_id=thread_id,
                           pubmed_url=self.settings.coach_pubmed_url, subagent=subagents.run)
        sent_again = False
        for _ in range(MAX_ROUNDS):
            if stop.is_set():
                return "stopped", None, ""
            await self._before_request(athlete_id, stop)
            if stop.is_set():
                return "stopped", None, ""

            def load(s):
                thread = store.thread_of(s)
                epoch = store.current_epoch(s, thread)
                rows = store.context(s, epoch)
                turn_rows = display._turn_rows(s, [turn_id])[turn_id]
                return epoch, rows, display.reply_parts(turn_rows, active=True)

            epoch, rows, parts = await self._db(athlete_id, load)
            last = rows[-1] if rows else None
            calls = store.unanswered_tool_uses(last) if last is not None and last.kind == "reply" else []
            if calls:
                if not live.parts:  # a turn taken over: what it had written stands on the screen while its calls run
                    live.reset(parts)
                await self._run_tools(athlete_id, turn_id, tools, calls, live, stop,
                                      run=last.stop_reason == "tool_use")
                continue
            if last is not None and last.role == "assistant":
                return "done", None, ""
            while True:
                live.reset(parts)
                try:
                    result = await self._request(athlete_id, subject, epoch, rows, live, stop)
                except ChatCallFailed as exc:
                    logger.warning("coach_request_failed", code=exc.code, status=exc.status)
                    return "failed", exc.code, ""
                if result.stopped:
                    return "stopped", None, self._seen_text(result)
                if not store.says_nothing(result.content):
                    break
                if stop.is_set():
                    return "stopped", None, ""
                normal = result.stop_reason in (None, "end_turn")
                send_again = normal and not sent_again
                logger.warning("coach_reply_empty", stop_reason=result.stop_reason, sent_again=send_again)
                if not send_again:
                    return "failed", "empty" if normal else result.stop_reason[:40], ""
                sent_again = True  # from the epoch and rows above, not read again: the same request
            usage = _usage_dict(result.usage)

            def save(s):
                thread = store.locked_thread(s)
                store.append(s, thread, role="assistant", kind="reply", content=result.content, turn_id=turn_id,
                             search_text=store.text_of(result.content), model=result.model,
                             stop_reason=result.stop_reason, usage=usage)

            await self._db(athlete_id, save)
            if context_tokens(usage) >= self.settings.coach_compact_at_tokens:
                self._compact_later(athlete_id, "size")
        return "failed", "too_many_rounds", ""

    @staticmethod
    def _seen_text(result) -> str:
        """The text the athlete saw of a stopped request: its finished text blocks and the unfinished one."""
        done = store.text_of(result.content)
        return "\n\n".join(t for t in (done, result.partial_text) if t)

    async def _request(self, athlete_id, subject, epoch, rows, live: LiveReply, stop: asyncio.Event):
        async def on_event(event: dict[str, Any]) -> None:
            kind = event["type"]
            if kind == "block_start":
                if event["block"] == "text":
                    live.blocks[event["index"]] = len(live.parts)
                    live.parts.append({"type": "text", "text": ""})
                elif event["block"] == "tool_use":
                    at = len(live.parts)
                    live.blocks[event["index"]] = at
                    live.parts.append(display.tool_part({"id": event.get("id"), "name": event.get("name")}, "running"))
                    self._show_call(athlete_id, live, at)
            elif kind == "text":
                at = live.blocks.get(event["index"])
                if at is None:
                    return
                live.parts[at]["text"] += event["text"]
                self.hub.publish(athlete_id, "delta", {"message_id": live.message_id, "turn_id": str(live.turn_id),
                                                       "part_index": at, "text": event["text"]})
            elif kind == "note":
                note = live.add_note(event["index"], event["text"])
                if note:
                    self.hub.publish(athlete_id, "note", {"turn_id": str(live.turn_id), "text": note})

        for form in (FULL, PLAIN) if self.form == FULL else (PLAIN,):
            request, betas = turn_request(epoch, rows, max_tokens=self.settings.coach_max_tokens, form=form)
            try:
                result = await tracked_chat(consumer="coach:turn", subject=subject or "", model_ref=epoch.model,
                                            effort=epoch.effort, request=request, betas=betas, on_event=on_event,
                                            stop=stop, client=self.client)
            except ChatCallFailed as exc:
                if form == FULL and exc.code == "refused_request" and not live.blocks:
                    logger.warning("coach_request_plain", status=exc.status)
                    continue
                raise
            if form != self.form:
                # The plain form answered where the full one was refused: the process stays plain.
                logger.warning("coach_request_form_plain")
                self.form = form
            return result
        raise ChatCallFailed("refused_request")

    def _show_call(self, athlete_id: uuid.UUID, live: LiveReply, at: int) -> None:
        """Tell the listening screens how the tool call at part ``at`` stands."""
        part = {k: v for k, v in live.parts[at].items() if k not in ("type", "id")}
        self.hub.publish(athlete_id, "tool", {"message_id": live.message_id, "turn_id": str(live.turn_id),
                                              "part_index": at, **part})

    async def _run_tools(self, athlete_id, turn_id, tools: CoachTools, calls: list[dict[str, Any]],
                         live: LiveReply, stop: asyncio.Event, *, run: bool) -> None:
        """Answer every call of the last reply: run each (``run``: the reply asked for tools), or answer it as not run
        (a stopped or cut-off reply). The results are stored as one message, once all have run, and a process that
        takes the turn over before then runs them all again. So a subagent, which takes minutes, runs before the others:
        no write waits behind it to be made twice. The rest run in order."""
        index = {p.get("id"): i for i, p in enumerate(live.parts) if p.get("type") == "tool"}
        results: dict[str, dict[str, Any]] = {}
        for call in sorted(calls, key=lambda c: c.get("name") != SUBAGENT_TOOL):
            at = index.get(call.get("id"))
            if at is not None and live.parts[at] != (begun := display.tool_part(call, "running")):
                live.parts[at] = begun  # what a subagent looks into, known once its call was written whole
                self._show_call(athlete_id, live, at)
            if run and not stop.is_set():
                with use_given_up(stop.is_set):  # ends a call that waits its turn; one that has begun runs to its end
                    outcome = await tools.call(call.get("name") or "", call.get("input"))
                text, is_error = outcome.text, outcome.is_error
            else:
                text, is_error = store.TOOL_NOT_RUN, True
            result = {"type": "tool_result", "tool_use_id": call["id"], "content": text}
            if is_error:
                result["is_error"] = True
            results[call["id"]] = result
            if at is not None:
                live.parts[at] = display.tool_part(call, "error" if is_error else "done", text)
                self._show_call(athlete_id, live, at)

        def save(s):
            thread = store.locked_thread(s)
            store.append(s, thread, role="user", kind="results", content=[results[call["id"]] for call in calls],
                         turn_id=turn_id)

        await self._db(athlete_id, save)

    # ── compaction ────────────────────────────────────────────────────────────────────────────────────────
    async def _before_request(self, athlete_id: uuid.UUID, stop: asyncio.Event) -> None:
        """At the ceiling, wait for the size compaction (start it when none is running), or a stop."""
        def size(s):
            thread = store.thread_of(s)
            return compaction.last_context_tokens(s, thread) if thread else 0

        if await self._db(athlete_id, size) < self.settings.coach_ceiling_tokens:
            return
        task = self._compact_later(athlete_id, "size")
        stopped = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({asyncio.shield(task), stopped}, timeout=CEILING_WAIT_S,
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopped.cancel()

    def _compact_later(self, athlete_id: uuid.UUID, kind: str) -> asyncio.Task:
        task = self._compactions.get(athlete_id)
        if task is None or task.done():
            task = asyncio.ensure_future(self._compact(athlete_id, kind))
            self._compactions[athlete_id] = task
        return task

    async def _compact(self, athlete_id: uuid.UUID, kind: str) -> bool:
        """One compaction of ``kind``; True when its epoch was adopted. Never raises."""
        try:
            return await self._compact_once(athlete_id, kind)
        except Exception as exc:
            logger.warning("coach_compaction_failed", kind=kind, error_type=type(exc).__name__)
            return False

    async def _compact_once(self, athlete_id: uuid.UUID, kind: str) -> bool:
        def take(s):
            thread = store.locked_thread(s)
            if thread is None:
                return None
            # A failed latest turn stays as it is (Retry runs it): the thread then ends on no coach message,
            # so there is nothing to summarize until it is answered or the next message closes it.
            snap = compaction.snapshot(s, thread, kind=kind)
            if snap is None:
                return None
            epoch = store.current_epoch(s, thread)
            return snap, epoch, login_of(s, athlete_id), thread.id

        taken = await self._db(athlete_id, take)
        if taken is None:
            return False
        snap, epoch, subject, thread_id = taken
        release = await self._release(athlete_id, subject, thread_id) if kind == "nightly" else None
        rows = snap.rows
        block = None
        for prefix in (rows, compaction.trimmed(rows)):
            if not prefix:
                break
            request, betas = compaction_request(epoch, prefix, form=self.form)
            try:
                result = await tracked_chat(consumer="coach:compact", subject=subject or "", model_ref=epoch.model,
                                            effort=epoch.effort, request=request, betas=betas,
                                            on_event=_ignore, stop=asyncio.Event(), client=self.client)
            except ChatCallFailed as exc:
                logger.warning("coach_compaction_refused", kind=kind, code=exc.code, status=exc.status)
                if exc.code == "refused_request" and prefix is rows:
                    continue
                return False
            block = compaction.compaction_block(result.content)
            if block is None:
                logger.warning("coach_compaction_empty", kind=kind, stop_reason=result.stop_reason)
                return False
            rows = prefix
            break
        if block is None:
            return False

        def adopt(s):
            thread = store.locked_thread(s)
            return compaction.adopt(s, thread, snap, rows, block, kind=kind, release=release, form=self.form) \
                is not None

        adopted = await self._db(athlete_id, adopt)
        logger.info("coach_compacted", kind=kind, adopted=adopted, messages=len(rows))
        return adopted

    # ── the sweep ─────────────────────────────────────────────────────────────────────────────────────────
    async def sweep_once(self) -> None:
        """Adopt the turns a gone process left, run each nightly compaction that is due, then the weekly review or
        what follows it."""
        now = _now()
        for athlete_id in await anyio.to_thread.run_sync(athlete_ids):
            def inspect(s):
                thread = s.execute(select(CoachThread)).scalar_one_or_none()
                if thread is None:
                    return [], False
                lost = [t.id for t in s.execute(select(CoachTurn).where(
                    CoachTurn.thread_id == thread.id, CoachTurn.status.in_(("queued", "running")))).scalars()
                        if t.id not in self._turns and self._lost(t, now)]
                for turn_id in lost:
                    s.execute(update(CoachTurn).where(CoachTurn.id == turn_id, CoachTurn.status == "running")
                              .values(status="queued"))
                return lost, compaction.due_nightly(s, thread, now=now)

            try:
                lost, nightly = await self._db(athlete_id, inspect)
            except Exception as exc:
                logger.warning("coach_sweep_failed", error_type=type(exc).__name__)
                continue
            for turn_id in lost:
                self._start(athlete_id, turn_id)
            if nightly and not lost:
                await self._compact_later(athlete_id, "nightly")
            if not lost and not await self._weekly_review(athlete_id) and self.settings.coach_looks:
                await self._look(athlete_id)
                await self._tell_of_looks(athlete_id)

    async def _weekly_review(self, athlete_id: uuid.UUID) -> bool:
        """Send this week's review, check it once it is answered, or compact after both, whichever is due
        (``traen.chat.review``, ``traen.chat.check``). True while any of it is due or under way."""
        now = _now()

        def inspect(s):
            thread = store.thread_of(s)
            if thread is None:
                return None, None
            if self.settings.coach_review_check:
                check.settle_lost(s, now=now)
            answered = review.due_after_review(s, thread, now=now)
            if answered is not None:
                return (check.step(s, answered) if self.settings.coach_review_check else None) or "compact", answered
            return ("review" if review.due_review(s, thread, now=now) else None), None

        try:
            step, answered = await self._db(athlete_id, inspect)
        except Exception as exc:
            logger.warning("coach_review_due_failed", error_type=type(exc).__name__)
            return True
        running = self._compactions.get(athlete_id)
        compacting = running is not None and not running.done()
        if step == "compact" and answered not in self._after_review and not compacting:
            self._after_review.add(answered)
            await self._compact_later(athlete_id, "nightly")
        elif step == "check":
            task = asyncio.ensure_future(self._check(athlete_id, answered))
            self._checks.add(task)
            task.add_done_callback(self._checks.discard)
        elif step == "review":
            try:
                await self._queue(athlete_id, kind="review", text=review.PROMPT)
                logger.info("coach_review_sent")
            except ChatRefused as exc:  # the cap, or a turn that started meanwhile: no review this time
                logger.info("coach_review_skipped", code=exc.code)
            except Exception as exc:  # one athlete's review never stops the sweep for the others
                logger.warning("coach_review_failed", error_type=type(exc).__name__)
        elif step == "compact":  # tried already: the night is over once no compaction runs
            return compacting
        return step is not None

    async def _look(self, athlete_id: uuid.UUID) -> None:
        """Send a look between two reviews, when one is due (``traen.chat.looks``)."""
        now = _now()

        def inspect(s):
            thread = store.thread_of(s)
            return (looks.due_look(s, thread, now=now), thread.weekly_review) if thread is not None else ([], False)

        try:
            found, reviewed = await self._db(athlete_id, inspect)
            if not found:
                return
            await self._queue(athlete_id, kind="look", text=looks.message(found, reviewed=reviewed),
                              record=lambda s, turn: looks.record(s, turn, found, now=now))
        except ChatRefused as exc:  # the cap, or a turn that started meanwhile: asked again at the next sweep
            logger.info("coach_look_skipped", code=exc.code)
            return
        except Exception as exc:  # one athlete's look never stops the sweep for the others
            logger.warning("coach_look_failed", error_type=type(exc).__name__)
            return
        logger.info("coach_look_sent", events=len(found))

    async def _tell_of_looks(self, athlete_id: uuid.UUID) -> None:
        """One push for a look that changed or asked something, or that the coach had told the athlete of, when the hour
        is right and they are away."""
        now, watching = _now(), self.hub.listening(athlete_id)

        def take(s):
            thread = store.locked_thread(s)
            return looks.to_tell(s, thread, now=now, watching=watching) if thread is not None else None

        try:
            tell = await self._db(athlete_id, take)
        except Exception as exc:
            logger.warning("coach_look_untold", error_type=type(exc).__name__)
            return
        if tell is not None:
            notify_later(athlete_id, notify_coach_look, str(tell.turn_id), changed=tell.changed, asks=tell.asks)

    async def _check(self, athlete_id: uuid.UUID, turn_id: uuid.UUID) -> None:
        """One check of the review this turn answered (``traen.chat.check``), beside the sweep."""
        async def send(text: str, first) -> str | None:
            try:
                await self._queue(athlete_id, kind="check", text=text, first=first)
            except ChatRefused as exc:
                return exc.code
            return None

        await check.run(athlete_id, turn_id, db=functools.partial(self._db, athlete_id), send=send, now=_now(),
                        settings=self.settings, client=self.client)

    @staticmethod
    def _lost(turn: CoachTurn, now: dt.datetime) -> bool:
        stamp = turn.heartbeat_at or turn.created_at
        return now - stamp.replace(tzinfo=dt.timezone.utc) > STALE_AFTER

    async def _sweep_forever(self) -> None:
        while True:
            try:
                await self.sweep_once()
            except Exception as exc:
                logger.warning("coach_sweep_failed", error_type=type(exc).__name__)
            await asyncio.sleep(SWEEP_EVERY)

    async def start(self) -> None:
        if self.settings.coach_sweep:
            self._sweeper = asyncio.ensure_future(self._sweep_forever())

    async def close(self) -> None:
        """Stop the sweep and the tasks; a running turn stays ``running`` for the next process to adopt."""
        self._closing = True
        tasks = [t for t in (self._sweeper, *self._turns.values(), *self._compactions.values(), *self._checks)
                 if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _ignore(_event: dict[str, Any]) -> None:
    return None
