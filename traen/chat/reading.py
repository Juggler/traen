"""A model run of its own that only reads: the rounds the check of the weekly review (``traen.chat.check``) and the
second opinion (``traen.opinion``) share.

A :class:`Reading` is one conversation with a fresh model. It holds a system prompt, the tools it was given (traen's
published reads, recorded under a caller of their own, so they never look like the coach's) and one answer shape. It
gets nothing of the chat but what its caller writes into the questions, and it can change nothing. Each question
(:meth:`Reading.ask`) runs rounds of tool calls until the model answers in that shape. The history is append-only, and
the shape is the same in every request, so each request reads the cache the last one wrote.

A reply that ended and holds no answer is discarded and the same request sent once more; anything else that keeps a
reading from its answer is a code: the time limit (``stop``), too many requests, or why the model stopped. The code is
all a record or a log ever holds.
"""

from __future__ import annotations

import asyncio
from typing import Any, NamedTuple, TypeVar

from pydantic import BaseModel, ValidationError

from traen.app import tools as app_tools
from traen.app.mcp.toolspec import ToolSpec, build_specs
from traen.chat.request import CACHE
from traen.config import TraenSettings
from traen.llm.accounting import tracked_chat
from traen.schemas.storable import all_storable

Answer = TypeVar("Answer", bound=BaseModel)

#: The codes of a reply that ended and holds no answer: it is discarded, and the same request sent once more.
SENT_AGAIN = ("schema_enforcement_failed", "empty_reply", "invalid_reply")


class Shape(NamedTuple):
    """What a reading sends in every request beside its messages."""

    consumer: str
    system: str
    schema: dict[str, Any]


def read_tools(subject: str, caller: str) -> dict[str, ToolSpec]:
    """Every published tool that changes nothing, less ``read_authoring_contract`` (how to write a plan, and long)."""
    names = {name for name, fn in app_tools.iter_tools() if app_tools.is_read_only(fn)} - {"read_authoring_contract"}
    return {spec.name: spec for spec in build_specs(subject, caller=caller, allow=names)}


def request(shape: Shape, tools: dict[str, ToolSpec], messages: list[dict[str, Any]], *, effort: str,
            max_tokens: int) -> dict[str, Any]:
    """One request, written whole; ``traen chat probe`` sends the same. Generally available fields only, no beta. The
    cache is the chat's 1-hour one because ``traen.llm.pricing`` prices this model's writes at that rate alone."""
    return {
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": shape.system, "cache_control": CACHE}],
        "messages": messages,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": shape.schema}},
        "cache_control": CACHE,
        "tools": [{"name": t.name, "description": t.description, "input_schema": t.json_schema}
                  for t in tools.values()],
    }


def read_answer(result, model: type[Answer]) -> Answer | str:
    """The answer in a reply (its last text block), or the code of why it holds none."""
    if result.stop_reason != "end_turn":
        return (result.stop_reason or "empty_reply")[:40]
    texts = [b["text"] for b in result.content if b["type"] == "text"]
    if not texts:
        return "empty_reply"
    try:
        read = model.model_validate_json(texts[-1])
    except ValidationError:
        return "invalid_reply"
    return read if all_storable(read.model_dump(mode="json")) else "invalid_reply"  # Postgres logs what it can't store


async def _call(tools: dict[str, ToolSpec], call: dict[str, Any]) -> dict[str, Any]:
    """Run one call. A tool the reader was not given is an error it reads, whatever that name does elsewhere."""
    tool, arguments = tools.get(call["name"]), call["input"]
    if tool is None:
        text, is_error = f"ERROR: there is no tool {call['name']!r} here: you can only read here.", True
    elif not isinstance(arguments, dict):
        text, is_error = f"ERROR: {tool.name} takes an object of arguments.", True
    else:
        outcome = await tool.handler(arguments)
        text, is_error = outcome.output, outcome.is_error
    result = {"type": "tool_result", "tool_use_id": call["id"], "content": text}
    return {**result, "is_error": True} if is_error else result


class Reading:
    """One reader's conversation. ``stop`` is set at the caller's time limit; ``max_requests`` bounds the whole of it,
    every question together."""

    def __init__(self, *, subject: str, shape: Shape, tools: dict[str, ToolSpec], settings: TraenSettings,
                 client: Any, stop: asyncio.Event, max_requests: int) -> None:
        self.subject = subject
        self.shape = shape
        self.tools = tools
        self.settings = settings
        self.client = client
        self.stop = stop
        self.left = max_requests
        self.messages: list[dict[str, Any]] = []

    async def ask(self, question: str, model: type[Answer]) -> Answer | str:
        """The reader's answer to ``question``, or the code of what kept it from one."""
        self.messages.append({"role": "user", "content": [{"type": "text", "text": question}]})
        sent_again = False
        while self.left > 0:
            if self.stop.is_set():
                return "time_limit"
            self.left -= 1
            result = await self._send()
            if result.stopped:
                return "time_limit"
            if result.stop_reason == "tool_use":
                calls = [b for b in result.content if b["type"] == "tool_use"]
                answers = [await _call(self.tools, call) for call in calls if not self.stop.is_set()]
                self.messages += [{"role": "assistant", "content": result.content},
                                  {"role": "user", "content": answers}]
                continue
            answer = read_answer(result, model)
            if not isinstance(answer, str):
                self.messages.append({"role": "assistant", "content": result.content})
                return answer
            if answer not in SENT_AGAIN or sent_again:
                return answer
            sent_again = True
        return "too_many_requests"

    async def _send(self):
        effort, limit = self.settings.coach_effort, self.settings.coach_max_tokens
        return await tracked_chat(
            consumer=self.shape.consumer, subject=self.subject, model_ref=self.settings.coach_model, effort=effort,
            request=request(self.shape, self.tools, list(self.messages), effort=effort, max_tokens=limit),
            on_event=_ignore, stop=self.stop, client=self.client)


async def _ignore(_event: dict[str, Any]) -> None:
    return None
