"""The port's second verb: one Messages API turn with tools (``AnthropicTurnDriver``) and its accounted
wrapper (``accounting.tracked_turn``), the data-quiz eval's tool loop.

Every test drives an injected client that returns the SDK's own response types, so the request shape,
the block conversion and the cost events are exercised without a key and without spending.
"""

from __future__ import annotations

import copy

import anyio
import pytest
from anthropic.types import Message, TextBlock, ThinkingBlock, ToolUseBlock, Usage

from traen.llm import accounting
from traen.llm.drivers import TurnSpec, get_turn_driver
from traen.llm.models import Effort, EffortNotSupportedError, MaxTokensNotSupportedError, Provider, resolve

TOOLS = [
    {"name": "week_review", "description": "A week.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "recent_activities", "description": "Rows.", "input_schema": {"type": "object", "properties": {}}},
]


def _message(*blocks, stop_reason: str = "tool_use", usage: Usage | None = None) -> Message:
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="claude-sonnet-5-5",
        content=list(blocks),
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=usage
        or Usage(input_tokens=120, output_tokens=40, cache_read_input_tokens=900, cache_creation_input_tokens=300),
    )


THINKING = ThinkingBlock(type="thinking", thinking="", signature="sig-abc")
CALL = ToolUseBlock(type="tool_use", id="toolu_1", name="week_review", input={"iso_week": "last", "detail": True})


class _Client:
    """An injected Anthropic client: records each ``messages.create`` and answers the next reply."""

    def __init__(self, *replies: Message):
        self.calls: list[dict] = []
        self._replies = list(replies)

        class _Messages:
            async def create(inner, **kwargs):  # noqa: N805 — the SDK's own method shape
                self.calls.append(copy.deepcopy(kwargs))
                return self._replies.pop(0)

        self.messages = _Messages()


def _spec(messages: list[dict], effort: Effort = Effort.MEDIUM, ref: str = "anthropic:claude-sonnet-5-5") -> TurnSpec:
    return TurnSpec(model=resolve(ref), effort=effort, system="sys", messages=messages, tools=TOOLS, max_tokens=8000)


def _turn(spec: TurnSpec, client: _Client):
    return anyio.run(lambda: get_turn_driver(Provider.ANTHROPIC).turn(spec, client=client))


# ── the request ──────────────────────────────────────────────────────────────


def test_a_turn_sends_three_breakpoints_system_last_tool_and_last_message():
    """Incremental caching across the loop: the system prompt as one cached block, the definitions up to the last
    one, and the conversation up to its newest block, so each turn reads what the one before wrote."""
    client = _Client(_message(THINKING, CALL))
    _turn(_spec([{"role": "user", "content": "How was last week?"}]), client)
    call = client.calls[0]

    assert call["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert [t.get("cache_control") for t in call["tools"]] == [None, {"type": "ephemeral"}]
    assert call["messages"] == [
        {
            "role": "user",
            "content": [{"type": "text", "text": "How was last week?", "cache_control": {"type": "ephemeral"}}],
        },
    ]
    assert call["model"] == "claude-sonnet-5-5" and call["max_tokens"] == 8000
    assert "tool_choice" not in call  # auto: Sonnet 5.5 refuses a forced choice


def test_only_the_newest_message_carries_a_breakpoint_and_the_callers_list_is_untouched():
    """The API takes four breakpoints at most: an earlier turn's must not stay behind in the history."""
    history = [
        {"role": "user", "content": "q"},
        {
            "role": "assistant",
            "content": [
                THINKING.model_dump(mode="json", exclude_none=True),
                CALL.model_dump(mode="json", exclude_none=True),
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "{}"}]},
    ]
    before = copy.deepcopy(history)
    client = _Client(_message(TextBlock(type="text", text="done"), stop_reason="end_turn"))
    _turn(_spec(history), client)

    sent = client.calls[0]["messages"]
    assert sent[0] == {"role": "user", "content": "q"}
    assert "cache_control" not in str(sent[:-1])
    assert sent[-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert sent[1]["content"] == before[1]["content"]  # the thinking block goes back unchanged
    assert history == before


@pytest.mark.parametrize("effort", [Effort.LOW, Effort.MEDIUM, Effort.HIGH])
def test_a_turn_renders_its_effort_as_parse_does(effort):
    client = _Client(_message(CALL))
    _turn(_spec([{"role": "user", "content": "q"}], effort), client)
    assert client.calls[0]["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert client.calls[0]["output_config"] == {"effort": effort.value}


def test_effort_none_disables_thinking_and_sends_no_output_config():
    client = _Client(_message(CALL))
    _turn(_spec([{"role": "user", "content": "q"}], Effort.NONE, "anthropic:claude-haiku-5-5"), client)
    assert client.calls[0]["thinking"] == {"type": "disabled"}
    assert "output_config" not in client.calls[0]


# ── the result ───────────────────────────────────────────────────────────────


def test_every_block_comes_back_as_the_api_sent_it_thinking_included():
    """With thinking on the API requires the thinking blocks back unchanged in the next request, so the caller
    appends the assistant turn exactly as it came: plain dicts, no field the API did not send."""
    client = _Client(_message(THINKING, TextBlock(type="text", text="Reading the week."), CALL))
    result = _turn(_spec([{"role": "user", "content": "q"}]), client)

    assert result.content == [
        {"type": "thinking", "thinking": "", "signature": "sig-abc"},
        {"type": "text", "text": "Reading the week."},
        {"type": "tool_use", "id": "toolu_1", "name": "week_review", "input": {"iso_week": "last", "detail": True}},
    ]
    assert "citations" not in result.content[1]  # None fields are left out, not sent back as null
    assert result.stop_reason == "tool_use" and result.truncated is False
    assert result.model == "claude-sonnet-5-5"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (120, 40)
    assert (result.usage.cache_read_tokens, result.usage.cache_write_tokens) == (900, 300)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "model_context_window_exceeded"])
def test_a_turn_cut_off_at_max_tokens_or_the_context_window_is_truncated(stop_reason):
    client = _Client(_message(THINKING, stop_reason=stop_reason))
    result = _turn(_spec([{"role": "user", "content": "q"}]), client)
    assert result.truncated is True and result.stop_reason == stop_reason


def test_only_anthropic_serves_a_turn():
    with pytest.raises(ValueError, match="no turn driver for provider.*openai"):
        get_turn_driver(Provider.OPENAI)


def test_a_client_the_turn_driver_makes_is_closed(monkeypatch):
    from traen.llm.drivers import anthropic as anthropic_mod

    made: list = []

    class _Owned(_Client):
        def __init__(self, *args, **kwargs):
            super().__init__(_message(CALL))
            self.closed = False
            made.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            self.closed = True

    monkeypatch.setattr(anthropic_mod, "AsyncAnthropic", _Owned)
    anyio.run(lambda: get_turn_driver(Provider.ANTHROPIC).turn(_spec([{"role": "user", "content": "q"}])))
    assert [c.closed for c in made] == [True]


# ── tracked_turn ─────────────────────────────────────────────────────────────


def _tracked(client, *, ledger_writer, **overrides):
    kwargs = dict(
        consumer="eval:data-quiz",
        subject="luka@example.com",
        model_ref="anthropic:claude-sonnet-5-5",
        effort="medium",
        system="sys",
        messages=[{"role": "user", "content": "q"}],
        tools=TOOLS,
        max_tokens=8000,
        client=client,
        ledger_writer=ledger_writer,
    )
    kwargs.update(overrides)
    return anyio.run(lambda: accounting.tracked_turn(**kwargs))


def test_tracked_turn_hands_its_priced_event_to_the_injected_writer():
    """The eval runs on production's read-only role, which cannot insert a ledger row: its writer collects."""
    written: list = []
    result = _tracked(
        _Client(_message(THINKING, CALL)), ledger_writer=lambda *, subject, events: written.append((subject, events))
    )

    assert result.content[-1]["name"] == "week_review"
    ((subject, events),) = written
    assert subject == "luka@example.com"
    (event,) = events
    assert (event.consumer, event.provider, event.model) == ("eval:data-quiz", "anthropic", "claude-sonnet-5-5")
    assert (event.input_tokens, event.output_tokens, event.cache_read_tokens, event.cache_write_tokens) == (
        120,
        40,
        900,
        300,
    )
    assert event.cost_source == "computed" and event.cost_usd > 0


def test_tracked_turn_without_a_writer_uses_the_modules_own(monkeypatch):
    recorded: list = []
    monkeypatch.setattr(accounting, "record_cost_events", lambda *, subject, events: recorded.extend(events))
    _tracked(_Client(_message(CALL)), ledger_writer=None)
    assert len(recorded) == 1


def test_a_failing_writer_never_costs_the_turn():
    def broken(*, subject, events):
        raise RuntimeError("the ledger is gone")

    result = _tracked(_Client(_message(CALL)), ledger_writer=broken)
    assert result.content[0]["type"] == "tool_use"


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"effort": "none"}, EffortNotSupportedError),  # Sonnet 5.5 refuses thinking off
        ({"max_tokens": 64_000}, MaxTokensNotSupportedError),  # beyond the non-streaming ceiling
        ({"consumer": "DataQuiz"}, ValueError),
        ({"model_ref": "openai:gpt-5.6-terra"}, ValueError),  # no turn driver
    ],
)
def test_tracked_turn_refuses_before_spending(overrides, error):
    client = _Client()
    with pytest.raises(error):
        _tracked(client, ledger_writer=lambda **_: None, **overrides)
    assert client.calls == []
