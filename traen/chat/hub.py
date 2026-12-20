"""The live side of the chat in this process: who is listening, and the answer being written now.

A Coach screen holds one stream (``GET /api/coach/stream``); each is a queue here, per athlete. The turn
runner publishes to every queue of its athlete; a queue that falls behind (a stalled connection) is dropped
and its stream ends, and the screen reads the thread again when it reconnects. Events carry what the screen's
store applies (``web/src/lib/coach.js``): ``message``, ``turn``, ``delta``, ``tool``, ``note``; a ``message``
event's id is its seq, which the screen hands back on reconnect (``Last-Event-ID``).

:class:`LiveReply` is the answer a running turn is writing, as parts: what a reconnecting screen is shown
first, and what the deltas index into. One app process serves the chat (min = max one container); a stream
opened on another during a deploy's overlap sees no live events and reads the thread again on its own clock.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

QUEUE_SIZE = 2_000


class LiveReply:
    """The answer of the turn running now: its parts so far and its latest progress note."""

    def __init__(self, turn_id: uuid.UUID, created_at: str | None) -> None:
        self.turn_id = turn_id
        self.created_at = created_at
        self.parts: list[dict[str, Any]] = []
        self.note: str | None = None
        #: The live part each block of the request streaming now became (block index -> part index).
        self.blocks: dict[int, int] = {}
        self._note_index: int | None = None

    @property
    def message_id(self) -> str:
        return f"reply-{self.turn_id}"

    def reset(self, parts: list[dict[str, Any]]) -> None:
        """Start a new request from the turn's stored parts."""
        self.parts = [dict(p) for p in parts]
        self.blocks = {}
        self._note_index = None
        self.note = None

    def snapshot(self) -> dict[str, Any]:
        return {"id": self.message_id, "seq": None, "role": "coach", "created_at": self.created_at,
                "turn_id": str(self.turn_id), "state": "streaming", "parts": [dict(p) for p in self.parts]}

    def add_note(self, index: int, text: str) -> str:
        """Fold a thinking delta into the latest note (a new block starts a new one)."""
        if self._note_index != index:
            self._note_index = index
            self.note = ""
        self.note = ((self.note or "") + text)[-300:]
        return self.note.strip()


class Hub:
    def __init__(self) -> None:
        self._queues: dict[uuid.UUID, set[asyncio.Queue]] = {}
        self.live: dict[uuid.UUID, LiveReply] = {}

    def subscribe(self, athlete_id: uuid.UUID) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._queues.setdefault(athlete_id, set()).add(queue)
        return queue

    def unsubscribe(self, athlete_id: uuid.UUID, queue: asyncio.Queue) -> None:
        queues = self._queues.get(athlete_id)
        if queues is not None:
            queues.discard(queue)
            if not queues:
                self._queues.pop(athlete_id, None)

    def listening(self, athlete_id: uuid.UUID) -> bool:
        return bool(self._queues.get(athlete_id))

    def publish(self, athlete_id: uuid.UUID, name: str, data: dict[str, Any], *, event_id: int | None = None) -> None:
        for queue in list(self._queues.get(athlete_id, ())):
            try:
                queue.put_nowait((name, data, event_id))
            except asyncio.QueueFull:
                # A stream this far behind is dropped (its handler ends it); its screen reads the thread again.
                self.unsubscribe(athlete_id, queue)

    def subscribed(self, athlete_id: uuid.UUID, queue: asyncio.Queue) -> bool:
        return queue in self._queues.get(athlete_id, ())
