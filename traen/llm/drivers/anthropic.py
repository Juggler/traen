"""The Anthropic drivers — the bounded call and the tool-loop turn, both over the Messages API.

This file and ``openai.py`` are the only places the repo may import a vendor SDK. This
one binds ``anthropic`` and nothing else.

Reaching for the Agent SDK for a bounded call would be expensive and was a real mistake
once: it sends ~16k tokens of harness context per call whatever ``allowed_tools=[]``
says, and ``output_format`` spends a *second* turn (the model answers in prose, then
re-expresses it as the object). A schema-constrained extraction wants neither.

Thinking is disabled explicitly, not left to the model's default. A schema-constrained
extraction has nothing to reason about — the grammar already fixes the shape — and the
default is not a stable thing to rely on: Haiku 4.5 does not think unless given a
budget, while Sonnet 5 runs adaptive thinking whenever the parameter is unset. Measured
on the swim corpus, that default cost 2 231 output tokens per sample against Haiku's
430, roughly quadrupling the price of a parse, and it spent enough of ``max_tokens`` on
thinking that two samples were truncated before they finished the object. An extraction
should cost the same on whichever tier it runs.

``Effort.NONE`` renders as exactly that disable, and stays the request it always was.
Every other rung renders as adaptive thinking at that effort (WP46 tuning round 3;
E-A68): ``thinking={"type": "adaptive", "display": "omitted"}`` and
``output_config={"effort": ...}``, which the SDK merges with the answer's schema. The
thinking is never read (no reasoning field, no summary kept), so it is not displayed. A
model takes only the rungs its registration lists (``ModelSpec.structured_efforts``):
Sonnet 5.5 refuses thinking off, the older models take nothing but. A reply cut off at
``max_tokens`` or at the context window (:data:`_CUT_OFF`) is reported as truncated, and every
caller treats it as a failure.

**The turn** (:class:`AnthropicTurnDriver`, the port's second verb) is one ``messages.create`` with
tools attached, for the data-quiz eval's tool loop. Thinking is rendered as ``parse`` renders it
(:func:`_thinking`). Three cache breakpoints make the loop's caching incremental: the system prompt
as one cached block, as ``parse`` sends it; the last tool definition, so the definitions (the
render order is tools, system, messages) are written once and read on every later turn; and the
last block of the last message, so each turn reads the conversation the turn before wrote and
writes only its own new tail. Four is the API's limit, and three is all a loop needs. Every content
block comes back as a plain dict (``model_dump(mode="json", exclude_none=True)``), thinking blocks
included: with thinking on, the API requires the previous turn's thinking blocks back unchanged in
the next request, so the caller appends the assistant turn exactly as it came.

**The chat** (:class:`AnthropicChatDriver`, the third verb) streams one request the coach chat wrote
whole (``client.beta.messages.stream``): the request carries its own breakpoints, betas and thinking
settings, so nothing here adds to it. Each block's start, its text and its thinking's progress notes
are handed to the caller as they arrive. A stop asked mid-stream cancels the read, which closes the
response; the blocks that had finished come back, and the text of the one that had not. Usage is
taken from the stream's own events (``message_start``, then ``message_delta``), so a stopped request
is still accounted for what it read and wrote.
"""

from __future__ import annotations

import asyncio
from typing import Any

from anthropic import APIConnectionError, APIStatusError, AsyncAnthropic

from traen.llm.drivers import (
    ChatCallFailed,
    ChatResult,
    ChatSpec,
    StructuredResult,
    StructuredSpec,
    TurnResult,
    TurnSpec,
)
from traen.llm.events import TokenUsage
from traen.llm.models import Effort

# The stop reasons that leave a reply unfinished: the output cap, and the context window
# (`model_context_window_exceeded`, a value of the SDK's `StopReason`).
_CUT_OFF = frozenset({"max_tokens", "model_context_window_exceeded"})


def _thinking(effort: Effort) -> dict[str, Any]:
    """The request's thinking: off is the request it always was; any other rung is adaptive
    thinking at that effort, never displayed (nothing reads it)."""
    if effort is Effort.NONE:
        return {"thinking": {"type": "disabled"}}
    return {"thinking": {"type": "adaptive", "display": "omitted"}, "output_config": {"effort": effort.value}}


def _field(entry: Any, name: str) -> Any:
    """One field of a usage entry, read the same from the SDK's object and a streamed dict."""
    return entry.get(name) if isinstance(entry, dict) else getattr(entry, name, None)


def _usage(raw: Any) -> TokenUsage | None:
    """Anthropic's usage block → traen's buckets.

    Anthropic already reports disjoint buckets (``input_tokens`` excludes both cache reads
    and cache creations), which is where traen's convention comes from. The top-level counts
    leave out a summarization call, which is billed all the same: its tokens are the
    ``compaction`` entries of ``iterations``, added here (on a compaction request the top level
    is zero; Anthropic, "Compaction on demand", "Count compaction usage", read 2026-12-22). No
    reasoning split — thinking tokens are billed inside ``output_tokens``.
    """
    if raw is None:
        return None
    compactions = [e for e in getattr(raw, "iterations", None) or [] if _field(e, "type") == "compaction"]

    def billed(name: str) -> int | None:
        parts = [v for v in [getattr(raw, name, None), *(_field(e, name) for e in compactions)] if v is not None]
        return sum(parts) if parts else None

    details = getattr(raw, "output_tokens_details", None)
    return TokenUsage(
        input_tokens=billed("input_tokens"),
        output_tokens=billed("output_tokens"),
        # The thinking share of the output, when the API itemises it (it is billed inside output_tokens).
        reasoning_tokens=getattr(details, "thinking_tokens", None) if details is not None else None,
        cache_read_tokens=billed("cache_read_input_tokens"),
        cache_write_tokens=billed("cache_creation_input_tokens"),
        detail=raw.model_dump(mode="json") if hasattr(raw, "model_dump") else None,
    )


class AnthropicStructuredDriver:
    """``client.messages.parse`` — the SDK constrains generation to the schema and
    validates the reply, so there is no JSON to extract and no repair retry: a
    malformed shape is not something the model can emit."""

    async def parse(self, spec: StructuredSpec, *, client: Any = None) -> StructuredResult:
        # Injected in tests so the whole path is exercised without a key or a token. A client made
        # here is this call's own, closed when it ends: each one opens an HTTP connection pool, and
        # the calls run on event loops of their own, so one per process could not be shared safely.
        if client is None:
            async with AsyncAnthropic() as owned:
                return await self.parse(spec, client=owned)

        thinking_kwargs = _thinking(spec.effort)
        response = await client.messages.parse(
            model=spec.model.wire_id,
            max_tokens=spec.max_tokens,
            # The system prompt is the stable prefix and the per-call report is the
            # volatile suffix, which is already the right order for a prefix cache — so
            # the only thing missing was the breakpoint. Sending `system` as a block list
            # rather than a bare string is what lets it carry one.
            #
            # This matters because the bounded path is sampled k times over an IDENTICAL
            # prompt (`swim_parse.settings.swim_parse_samples`): without a breakpoint every
            # sample pays full input rate for the same prefix. The agent path never had
            # this problem — the Agent SDK sets its own breakpoints, which is why
            # production agent runs already show ~99 % cache reads and these calls show 0.
            #
            # Below the model's minimum cacheable prefix this is silently inert rather
            # than an error, so a short system prompt simply behaves as it does today.
            system=[
                {
                    "type": "text",
                    "text": spec.system,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": spec.prompt}],
            output_format=spec.output_format,
            **thinking_kwargs,
        )
        stop_reason = getattr(response, "stop_reason", None)
        # Anthropic says a refusal only in ``stop_reason``, with no text, and the object a refusal
        # leaves behind need not hold to the schema (E-A48): it is a refusal, and nothing is parsed.
        refused = stop_reason == "refusal"
        return StructuredResult(
            parsed=None if refused else getattr(response, "parsed_output", None),
            model=getattr(response, "model", spec.model.wire_id),
            usage=_usage(getattr(response, "usage", None)),
            stop_reason=stop_reason,
            truncated=stop_reason in _CUT_OFF,
            refusal="refused" if refused else None,
        )


_BREAKPOINT = {"type": "ephemeral"}


def _block(raw: Any) -> dict[str, Any]:
    """One response content block as the plain dict the API sent: what the next request takes back."""
    if isinstance(raw, dict):
        return dict(raw)
    return raw.model_dump(mode="json", exclude_none=True)


def _tools_with_breakpoint(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The definitions with a breakpoint on the last one; the caller's list is left as it was."""
    out = [dict(tool) for tool in tools]
    if out:
        out[-1]["cache_control"] = _BREAKPOINT
    return out


def _messages_with_breakpoint(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The conversation with a breakpoint on the last block of its last message (the user's: the
    question, or the tool results of the turn before). A string content becomes one text block,
    the form that can carry one. Only that message is copied; the caller's are left as they were,
    so no breakpoint stays behind in the history the next turn sends (the API takes four at most).
    """
    if not messages:
        return []
    last = dict(messages[-1])
    content = last.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [dict(b) for b in content or []]
    if blocks:
        blocks[-1]["cache_control"] = _BREAKPOINT
    last["content"] = blocks
    return [*messages[:-1], last]


class AnthropicTurnDriver:
    """``client.messages.create`` with tools: one turn of a loop the caller drives. No
    ``tool_choice`` is sent (``auto``): Sonnet 5.5 refuses a forced choice, and the question is
    which calls the model makes on its own."""

    async def turn(self, spec: TurnSpec, *, client: Any = None) -> TurnResult:
        # Injected in tests; a client made here is this call's own and closed when it ends (``parse``).
        if client is None:
            async with AsyncAnthropic() as owned:
                return await self.turn(spec, client=owned)

        response = await client.messages.create(
            model=spec.model.wire_id,
            max_tokens=spec.max_tokens,
            system=[{"type": "text", "text": spec.system, "cache_control": _BREAKPOINT}],
            tools=_tools_with_breakpoint(spec.tools),
            messages=_messages_with_breakpoint(spec.messages),
            **_thinking(spec.effort),
        )
        stop_reason = getattr(response, "stop_reason", None)
        return TurnResult(
            content=[_block(block) for block in getattr(response, "content", None) or []],
            stop_reason=stop_reason,
            model=getattr(response, "model", None) or spec.model.wire_id,
            usage=_usage(getattr(response, "usage", None)),
            truncated=stop_reason in _CUT_OFF,
        )


def _failure(exc: Exception) -> ChatCallFailed:
    """A provider error as a stable code; its message is not kept (it can quote the request)."""
    if isinstance(exc, APIStatusError):
        status = exc.status_code
        if status == 429:
            return ChatCallFailed("rate_limited", status)
        if status in (500, 502, 503, 504, 529):
            return ChatCallFailed("overloaded", status)
        if status in (400, 404, 409, 413, 422):
            return ChatCallFailed("refused_request", status)
        return ChatCallFailed("unavailable", status)
    return ChatCallFailed("unavailable")


def _merge_usage(into: dict[str, Any], raw: Any) -> None:
    """Fold a stream event's usage into the running totals (``message_delta`` repeats them cumulatively)."""
    if raw is None:
        return
    data = raw.model_dump(mode="json", exclude_none=True) if hasattr(raw, "model_dump") else dict(raw)
    for key, value in data.items():
        if value is not None:
            into[key] = value


class _UsageView:
    """The running usage dict read as the SDK's usage object (what :func:`_usage` takes)."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getattr__(self, name: str) -> Any:
        return self._data.get(name)

    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        return dict(self._data)


def usage_from_detail(detail: dict) -> TokenUsage | None:
    """A ledger row's stored usage payload (``detail``) read again, for ``traen chat reprice``."""
    return _usage(_UsageView(detail))


class AnthropicChatDriver:
    """``client.beta.messages.stream`` of a request the chat wrote whole, read event by event."""

    async def stream(self, spec: ChatSpec, *, on_event: Any, stop: asyncio.Event, client: Any = None) -> ChatResult:
        # Injected in tests; a client made here is this call's own and closed when it ends (``parse``).
        if client is None:
            async with AsyncAnthropic() as owned:
                return await self.stream(spec, on_event=on_event, stop=stop, client=owned)

        finished: dict[int, dict[str, Any]] = {}
        texts: dict[int, str] = {}
        usage: dict[str, Any] = {}
        state: dict[str, Any] = {"final": None, "stop_reason": None, "model": None}

        async def consume() -> None:
            kwargs = dict(spec.request)
            if spec.betas:
                kwargs["betas"] = list(spec.betas)
            async with client.beta.messages.stream(model=spec.model.wire_id, **kwargs) as stream:
                async for event in stream:
                    kind = getattr(event, "type", None)
                    if kind == "message_start":
                        message = getattr(event, "message", None)
                        state["model"] = getattr(message, "model", None)
                        _merge_usage(usage, getattr(message, "usage", None))
                    elif kind == "message_delta":
                        _merge_usage(usage, getattr(event, "usage", None))
                        state["stop_reason"] = getattr(getattr(event, "delta", None), "stop_reason", None)
                    elif kind == "content_block_start":
                        block = event.content_block
                        texts[event.index] = ""
                        await on_event({"type": "block_start", "index": event.index, "block": block.type,
                                        "name": getattr(block, "name", None), "id": getattr(block, "id", None)})
                    elif kind == "content_block_delta":
                        delta = event.delta
                        if delta.type == "text_delta":
                            texts[event.index] = texts.get(event.index, "") + delta.text
                            await on_event({"type": "text", "index": event.index, "text": delta.text})
                        elif delta.type == "thinking_delta" and delta.thinking:
                            await on_event({"type": "note", "index": event.index, "text": delta.thinking})
                    elif kind == "content_block_stop":
                        block = getattr(event, "content_block", None)
                        if block is not None:
                            finished[event.index] = _block(block)
                        await on_event({"type": "block_stop", "index": event.index})
                state["final"] = await stream.get_final_message()

        reader = asyncio.ensure_future(consume())
        waiter = asyncio.ensure_future(stop.wait())
        try:
            done, _ = await asyncio.wait({reader, waiter}, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:  # the caller itself is ended (a deploy): the request is not left running
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            raise
        finally:
            waiter.cancel()
        if reader not in done:
            reader.cancel()
            try:
                await reader
            except (asyncio.CancelledError, Exception):  # the read is abandoned: what it saw stays
                pass
            open_index = max((i for i in texts if i not in finished), default=None)
            return ChatResult(
                content=[finished[i] for i in sorted(finished)],
                stop_reason=None,
                model=state["model"] or spec.model.wire_id,
                usage=_usage(_UsageView(usage)) if usage else None,
                stopped=True,
                partial_text=texts.get(open_index, "") if open_index is not None else "",
            )
        try:
            reader.result()
        except (APIStatusError, APIConnectionError) as exc:
            failed = _failure(exc)
            failed.usage = _usage(_UsageView(usage)) if usage else None
            raise failed from None
        final = state["final"]
        stop_reason = getattr(final, "stop_reason", None)
        return ChatResult(
            content=[_block(block) for block in getattr(final, "content", None) or []],
            stop_reason=stop_reason,
            model=getattr(final, "model", None) or spec.model.wire_id,
            usage=_usage(getattr(final, "usage", None)),
        )
