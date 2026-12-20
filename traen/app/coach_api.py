"""The Coach screen's routes: the in-app coach chat (``traen.chat``), under the dashboard's own login.

- ``GET /api/coach``: the latest page of the thread and its latest turn, whatever its status.
- ``GET /api/coach/messages?before=<seq>&limit=<n>``: the page before a message.
- ``POST /api/coach/messages`` ``{text}``: the athlete's message; answers it and its turn, and the turn runs.
  Refused while a turn runs (409 ``TURN_RUNNING``), at the month's cap (429 ``COACH_CAP_REACHED``), and when
  empty or too long (422).
- ``POST /api/coach/turns/<id>/stop`` and ``.../retry``: stop the running turn; run the latest failed one again.
- ``GET /api/coach/stream``: the live events (``text/event-stream``): first what the screen lacks (the messages
  past ``Last-Event-ID``, or the ``last_event_id`` query a new EventSource sends, the latest turn, the answer
  being written), then each event as it happens, and a ``ping`` every :data:`PING_EVERY` seconds.

A refusal's body is ``{"detail": <the sentence the screen shows>, "code": <its code>}``, as every route's.
"""

from __future__ import annotations

import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field

from traen.app.web_auth import require_athlete
from traen.chat.runtime import ChatRefused, ChatRuntime
from traen.schemas.storable import StorableBody

router = APIRouter(prefix="/api/coach", tags=["coach"])

PING_EVERY = 15.0


class MessageIn(StorableBody):
    """The athlete's message: its words (the length is the chat's to refuse, with a sentence)."""

    text: str = Field(max_length=100_000)


def _chat(request: Request) -> ChatRuntime:
    chat = getattr(request.app.state, "chat", None)
    if chat is None:  # an app built without its lifespan (a test client): one runtime for its life
        chat = request.app.state.chat = ChatRuntime()
    return chat


def _refused(exc: ChatRefused) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.message, "code": exc.code})


@router.get("")
async def read_thread(request: Request, athlete_id: uuid.UUID = Depends(require_athlete)):
    return await _chat(request).read(athlete_id)


@router.get("/messages")
async def read_older(request: Request, before: int = Query(ge=1), limit: int = Query(40, ge=1, le=100),
                     athlete_id: uuid.UUID = Depends(require_athlete)):
    return await _chat(request).read(athlete_id, before=before, limit=limit)


@router.post("/messages")
async def send_message(body: MessageIn, request: Request, athlete_id: uuid.UUID = Depends(require_athlete)):
    try:
        return await _chat(request).send(athlete_id, body.text)
    except ChatRefused as exc:
        return _refused(exc)


@router.post("/turns/{turn_id}/stop")
async def stop_turn(turn_id: uuid.UUID, request: Request, athlete_id: uuid.UUID = Depends(require_athlete)):
    try:
        return await _chat(request).stop(athlete_id, turn_id)
    except ChatRefused as exc:
        return _refused(exc)


@router.post("/turns/{turn_id}/retry")
async def retry_turn(turn_id: uuid.UUID, request: Request, athlete_id: uuid.UUID = Depends(require_athlete)):
    try:
        return await _chat(request).retry(athlete_id, turn_id)
    except ChatRefused as exc:
        return _refused(exc)


def _frame(name: str, data: dict, event_id: int | None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {name}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _last_seen(request: Request, query: str | None) -> int | None:
    for value in (request.headers.get("last-event-id"), query):
        if value and value.strip().isascii() and value.strip().isdecimal():  # "²" is a digit int() refuses
            return int(value.strip())
    return None


@router.get("/stream")
async def stream(request: Request, last_event_id: str | None = Query(None, max_length=20),
                 athlete_id: uuid.UUID = Depends(require_athlete)):
    chat = _chat(request)
    after = _last_seen(request, last_event_id)

    async def events():
        # Subscribed inside the generator, so a response cancelled before it starts leaves no queue behind
        # (a queue left behind reads as a listener, and the reply's push is skipped).
        queue = chat.hub.subscribe(athlete_id)
        try:
            yield "retry: 3000\n\n"
            for name, data, event_id in await chat.replay(athlete_id, after):
                yield _frame(name, data, event_id)
            while chat.hub.subscribed(athlete_id, queue):
                try:
                    name, data, event_id = await asyncio.wait_for(queue.get(), timeout=PING_EVERY)
                except TimeoutError:
                    if await request.is_disconnected():
                        return
                    yield _frame("ping", {}, None)
                    continue
                yield _frame(name, data, event_id)
        finally:
            chat.hub.unsubscribe(athlete_id, queue)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
