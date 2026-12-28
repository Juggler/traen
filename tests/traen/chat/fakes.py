"""A stand-in for the Anthropic client the chat streams from: scripted replies, every request kept.

``FakeAnthropic(script)`` answers ``client.beta.messages.stream(**request)`` with the next item of ``script``:
a :class:`Reply` (its blocks streamed as the SDK's events, then the final message), an exception to raise
when the stream opens, or a :class:`Hold` that streams some text and then waits until it is cancelled (a
stop), or a :class:`Breaks` that streams some text and then fails as an overloaded API does mid-stream, or an
:class:`After` that answers once the test lets it.
Each request's keyword arguments are kept in ``requests``, deep-copied as sent.
"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx

MODEL = "claude-opus-5-6"


@dataclass
class Reply:
    blocks: list[dict[str, Any]]
    stop_reason: str = "end_turn"
    usage: dict[str, int] = field(default_factory=lambda: {
        "input_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 1_000,
        "output_tokens": 20})


@dataclass
class Hold:
    """Stream ``text`` as one text block, then wait for the stop."""

    text: str = "Half an ans"


@dataclass
class Breaks:
    """Stream ``text`` (the request already read ``input_tokens``), then fail with ``status``."""

    text: str = "Half an ans"
    status: int = 529
    input_tokens: int = 1_000


@dataclass
class After:
    """``reply``, once ``ready`` is set."""

    ready: asyncio.Event
    reply: Reply


def text(value: str, **kw) -> Reply:
    return Reply([{"type": "text", "text": value}], **kw)


def tool_call(name: str, arguments: dict[str, Any], *, call_id: str = "toolu_1", lead: str = "") -> Reply:
    blocks: list[dict[str, Any]] = [{"type": "thinking", "thinking": "", "signature": "sig-1"}]
    if lead:
        blocks.append({"type": "text", "text": lead})
    blocks.append({"type": "tool_use", "id": call_id, "name": name, "input": arguments})
    return Reply(blocks, stop_reason="tool_use")


def compaction(summary: str = "The athlete trains for a spring marathon.") -> Reply:
    return Reply([{"type": "compaction", "content": summary}], stop_reason="compaction")


def status_error(status: int) -> anthropic.APIStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    cls = {400: anthropic.BadRequestError, 429: anthropic.RateLimitError}.get(status, anthropic.APIStatusError)
    return cls("refused", response=response, body=None)


def _usage(values: dict[str, int]) -> SimpleNamespace:
    ns = SimpleNamespace(**values)
    ns.model_dump = lambda mode="json", exclude_none=False: dict(values)
    return ns


class _Stream:
    def __init__(self, item: Any) -> None:
        self.item = item

    async def __aenter__(self) -> _Stream:
        if isinstance(self.item, BaseException):
            raise self.item
        if isinstance(self.item, After):
            await self.item.ready.wait()
            self.item = self.item.reply
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    def __aiter__(self):
        return self._events()

    async def _events(self):
        item = self.item
        start = {"input_tokens": item.input_tokens if isinstance(item, Breaks) else 50}
        yield SimpleNamespace(type="message_start", message=SimpleNamespace(model=MODEL, usage=_usage(start)))
        if isinstance(item, Breaks):
            yield SimpleNamespace(type="content_block_start", index=0, content_block=SimpleNamespace(type="text"))
            yield SimpleNamespace(type="content_block_delta", index=0,
                                  delta=SimpleNamespace(type="text_delta", text=item.text))
            raise status_error(item.status)
        if isinstance(item, Hold):
            yield SimpleNamespace(type="content_block_start", index=0, content_block=SimpleNamespace(type="text"))
            yield SimpleNamespace(type="content_block_delta", index=0,
                                  delta=SimpleNamespace(type="text_delta", text=item.text))
            await asyncio.Event().wait()  # until the stop cancels the read
        for index, block in enumerate(item.blocks):
            yield SimpleNamespace(type="content_block_start", index=index,
                                  content_block=SimpleNamespace(type=block["type"], name=block.get("name"),
                                                                id=block.get("id")))
            if block["type"] == "text":
                for at in range(0, len(block["text"]), 5):
                    yield SimpleNamespace(type="content_block_delta", index=index,
                                          delta=SimpleNamespace(type="text_delta", text=block["text"][at:at + 5]))
            elif block["type"] == "thinking":
                yield SimpleNamespace(type="content_block_delta", index=index,
                                      delta=SimpleNamespace(type="thinking_delta", thinking="Checking the week."))
            yield SimpleNamespace(type="content_block_stop", index=index, content_block=dict(block))
        yield SimpleNamespace(type="message_delta", delta=SimpleNamespace(stop_reason=item.stop_reason),
                              usage=_usage(item.usage))

    async def get_final_message(self):
        item = self.item
        return SimpleNamespace(content=[dict(b) for b in item.blocks], stop_reason=item.stop_reason, model=MODEL,
                               usage=_usage(item.usage))


class FakeAnthropic:
    def __init__(self, script: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def add(self, *items: Any) -> None:
        self.script.extend(items)

    def _stream(self, **kwargs) -> _Stream:
        self.requests.append(copy.deepcopy(kwargs))
        if not self.script:
            raise AssertionError("the fake has no scripted reply left")
        return _Stream(self.script.pop(0))


async def settle(runtime) -> None:
    """Wait until no turn, no compaction and no review check of the runtime is running."""
    for _ in range(200):
        tasks = [*runtime._turns.values(), *(t for t in runtime._compactions.values() if not t.done()),
                 *runtime._checks]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)
    raise AssertionError("the runtime never settled")
