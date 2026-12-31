"""A model run of its own that only reads: the rounds the check of the weekly review (``traen.chat.check``), the
second opinion (``traen.opinion``) and the coach's subagent (``traen.chat.subagent``) share.

A :class:`Reading` is one conversation with a fresh model. It holds a system prompt, the tools it was given (traen's
published reads, recorded under a caller of their own, so they never look like the coach's) and one answer shape: a
JSON schema (:func:`read_answer`), or none, for words (:func:`read_words`). It gets nothing of the chat but what its
caller writes into the questions, and it can change nothing. Each question (:meth:`Reading.ask`) runs rounds of tool
calls until the model answers in that shape. The history is append-only, and the shape is the same in every request,
so each request reads the cache the last one wrote.

A reply that ended and holds no answer is discarded and the same request sent once more; anything else that keeps a
reading from its answer is a code: the time limit (``stop``), too many requests, or why the model stopped. The code is
all a record or a log ever holds. A reading given an :class:`Ending` is asked for its answer before a limit ends it.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple, TypeVar

import anyio
import structlog
from pydantic import BaseModel, ValidationError

from traen.app import tools as app_tools
from traen.app.mcp.calls import INVALID_ARGUMENTS, CallClient, record_call
from traen.app.mcp.toolspec import ToolExecutionResult, ToolSpec, build_specs
from traen.chat import store
from traen.chat.request import CACHE, context_tokens
from traen.config import TraenSettings
from traen.llm.accounting import tracked_chat
from traen.schemas.storable import all_storable

logger = structlog.get_logger(__name__)

Answer = TypeVar("Answer", bound=BaseModel)
Read = TypeVar("Read")

#: The codes of a reply that ended and holds no answer: it is discarded, and the same request sent once more.
SENT_AGAIN = ("schema_enforcement_failed", "empty_reply", "invalid_reply")


class Shape(NamedTuple):
    """What a reading sends in every request beside its messages."""

    consumer: str
    system: str
    schema: dict[str, Any] | None


class Words(NamedTuple):
    """An answer in words, of a reading whose shape has no schema."""

    text: str


#: The requests a reading has left when its :class:`Ending` is told: one to answer in, and one more should it not.
LAST_REQUESTS = 2


class Ending(NamedTuple):
    """What asks a reading for its answer while it can still give one, so that no limit costs its work: ``text`` follows
    the results of its calls once ``soon`` is set, its context has passed ``tokens`` or :data:`LAST_REQUESTS` are left,
    and it has no more than those from then on."""

    soon: asyncio.Event
    tokens: int
    text: str


def read_tools(subject: str, caller: str) -> dict[str, ToolSpec]:
    """Every published tool that changes nothing, less ``read_authoring_contract`` (how to write a plan, and long)."""
    names = {name for name, fn in app_tools.iter_tools() if app_tools.is_read_only(fn)} - {"read_authoring_contract"}
    return {spec.name: spec for spec in build_specs(subject, caller=caller, allow=names)}


def chat_tool(definition: dict[str, Any], run: Callable[[dict[str, Any]], Awaitable[ToolExecutionResult]], *,
              subject: str, caller: str) -> ToolSpec:
    """A tool of the chat's own in a reader's hands: ``run`` under the ``definition`` the coach has, each call recorded
    under the reader's ``caller`` by name and outcome. Never raises: a failure is an error the reader reads."""
    name = definition["name"]

    async def handler(arguments: dict[str, Any]) -> ToolExecutionResult:
        started = time.perf_counter()
        outcome, code = "ok", None
        try:
            result = await run(arguments)
            if result.is_error:
                outcome = "error"
        except ValidationError as exc:
            outcome, code = "refused", INVALID_ARGUMENTS
            result = ToolExecutionResult(output=f"ERROR: invalid arguments for {name}: {exc}", is_error=True)
        except Exception as exc:  # by its type alone: the text could quote the call
            logger.warning("reader_tool_failed", tool=name, error_type=type(exc).__name__)
            outcome = "error"
            result = ToolExecutionResult(output=f"ERROR: {name} failed ({type(exc).__name__}).", is_error=True)

        def record() -> None:
            record_call(subject, tool=name, caller=caller, outcome=outcome,  # type: ignore[arg-type]
                        duration_ms=round((time.perf_counter() - started) * 1000), client=CallClient(),
                        refusal_code=code)

        await anyio.to_thread.run_sync(record)
        return result

    return ToolSpec(name=name, description=definition["description"], json_schema=definition["input_schema"],
                    handler=handler)


def request(shape: Shape, tools: dict[str, ToolSpec], messages: list[dict[str, Any]], *, effort: str,
            max_tokens: int) -> dict[str, Any]:
    """One request, written whole; ``traen chat probe`` sends the same. Generally available fields only, no beta. The
    cache is the chat's 1-hour one because ``traen.llm.pricing`` prices this model's writes at that rate alone."""
    answers_in = {} if shape.schema is None else {"format": {"type": "json_schema", "schema": shape.schema}}
    return {
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": shape.system, "cache_control": CACHE}],
        "messages": messages,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": effort, **answers_in},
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


def read_words(result) -> Words | str:
    """The words of a reply, or the code of why it holds none."""
    if result.stop_reason != "end_turn":
        return (result.stop_reason or "empty_reply")[:40]
    text = store.text_of(result.content).strip()
    if not text:
        return "empty_reply"
    return Words(text) if all_storable(text) else "invalid_reply"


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
    every question together; ``ending`` asks for the answer before either is met."""

    def __init__(self, *, subject: str, shape: Shape, tools: dict[str, ToolSpec], settings: TraenSettings,
                 client: Any, stop: asyncio.Event, max_requests: int, ending: Ending | None = None) -> None:
        self.subject = subject
        self.shape = shape
        self.tools = tools
        self.settings = settings
        self.client = client
        self.stop = stop
        self.left = max_requests
        self.ending = ending
        self.messages: list[dict[str, Any]] = []

    async def ask(self, question: str, read: Callable[[Any], Read | str]) -> Read | str:
        """The reader's answer to ``question``, as ``read`` finds it in a reply (:func:`read_answer`,
        :func:`read_words`), or the code of what kept it from one."""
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
                if self._must_end(result):
                    self.left = min(self.left, LAST_REQUESTS)
                    answers.append({"type": "text", "text": self.ending.text})
                self.messages += [{"role": "assistant", "content": result.content},
                                  {"role": "user", "content": answers}]
                continue
            answer = read(result)
            if not isinstance(answer, str):
                self.messages.append({"role": "assistant", "content": result.content})
                return answer
            if answer not in SENT_AGAIN or sent_again:
                return answer
            sent_again = True
        return "too_many_requests"

    def _must_end(self, result) -> bool:
        ending = self.ending
        if ending is None:
            return False
        used = context_tokens(result.usage.model_dump() if result.usage else None)
        return self.left <= LAST_REQUESTS or ending.soon.is_set() or used >= ending.tokens

    async def _send(self):
        effort, limit = self.settings.coach_effort, self.settings.coach_max_tokens
        return await tracked_chat(
            consumer=self.shape.consumer, subject=self.subject, model_ref=self.settings.coach_model, effort=effort,
            request=request(self.shape, self.tools, list(self.messages), effort=effort, max_tokens=limit),
            on_event=_ignore, stop=self.stop, client=self.client)


async def _ignore(_event: dict[str, Any]) -> None:
    return None
