"""The provider port: both structured drivers, and the Responses-dialect client.

Every test drives a stubbed client, so the whole path — request shape, usage
normalisation, refusal handling — is exercised without a key and without spending.
"""

from __future__ import annotations

from types import SimpleNamespace

import anyio
import pytest
from pydantic import BaseModel

from traen.llm.drivers import StructuredSpec, get_structured_driver
from traen.llm.models import Effort, Provider, resolve


class _Out(BaseModel):
    value: str = ""


def _spec(ref: str, effort: Effort = Effort.NONE) -> StructuredSpec:
    return StructuredSpec(
        model=resolve(ref),
        effort=effort,
        system="sys",
        prompt="p",
        output_format=_Out,
        max_tokens=999,
    )


# ── Anthropic ────────────────────────────────────────────────────────────────


class _AnthropicClient:
    def __init__(self, response):
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(parse=self._parse)
        self._response = response

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def test_anthropic_disables_thinking_and_sends_the_wire_id():
    """An extraction has nothing to reason about, and the model default is not stable
    across tiers — measured, that default quadrupled the price of a parse and truncated
    two of them. Effort.NONE renders as the explicit disable."""
    client = _AnthropicClient(
        SimpleNamespace(
            parsed_output=_Out(value="ok"),
            model="claude-sonnet-5",
            stop_reason="end_turn",
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=20,
                cache_read_input_tokens=5,
                cache_creation_input_tokens=7,
            ),
        )
    )
    driver = get_structured_driver(Provider.ANTHROPIC)
    result = anyio.run(lambda: driver.parse(_spec("anthropic:claude-sonnet-5"), client=client))

    assert client.calls[0]["thinking"] == {"type": "disabled"}
    assert client.calls[0]["model"] == "claude-sonnet-5"  # the bare wire id, not the ref
    assert result.parsed.value == "ok"
    # Anthropic already reports disjoint buckets — a straight rename, no arithmetic.
    assert result.usage.input_tokens == 100
    assert result.usage.cache_read_tokens == 5
    assert result.usage.cache_write_tokens == 7


def test_a_summarization_call_is_counted_from_its_compaction_iteration():
    """The 12-22 probe on Opus 5.6: a compaction response says zero at the top level and bills its summary in
    `usage.iterations`, so every coach:compact row had been priced at nothing."""
    from anthropic.types.beta import BetaUsage

    from traen.llm.drivers.anthropic import _usage

    raw = BetaUsage.model_validate({
        "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "iterations": [{"type": "compaction", "input_tokens": 144, "output_tokens": 276,
                        "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 0}],
    })
    usage = _usage(raw)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens) == (
        144, 276, 9000, 0)


def test_a_turns_message_iteration_is_not_counted_twice():
    """Near miss: a turn's own iteration is already the top level (here as the stream's dict view)."""
    from traen.llm.drivers.anthropic import _usage, _UsageView

    raw = _UsageView({"input_tokens": 5, "output_tokens": 40, "cache_read_input_tokens": 900,
                      "cache_creation_input_tokens": 60,
                      "iterations": [{"type": "message", "input_tokens": 5, "output_tokens": 40,
                                      "cache_read_input_tokens": 900, "cache_creation_input_tokens": 60}]})
    usage = _usage(raw)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens) == (
        5, 40, 900, 60)


# ── OpenAI ───────────────────────────────────────────────────────────────────


class _OpenAIClient:
    def __init__(self, response):
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(parse=self._parse)
        self._response = response

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def _openai_response(*, parsed=None, usage=None, output=None, status="completed"):
    resp = SimpleNamespace(
        model="gpt-5.6-terra",
        usage=usage,
        status=status,
        output=output or [],
    )
    resp.output_parsed = parsed
    return resp


def _usage(total_input, cached, written, out, reasoning):
    """The real ``ResponseUsage``, not a stand-in.

    A ``SimpleNamespace`` would pass every field assertion here and silently drop
    ``detail`` (no ``model_dump``) — losing the escape hatch that makes the bucket
    arithmetic reversible. Tests are not scanned by the SDK-import guard, so the
    faithful object is available and is what production actually receives.
    """
    from openai.types.responses import ResponseUsage
    from openai.types.responses.response_usage import InputTokensDetails, OutputTokensDetails

    return ResponseUsage(
        input_tokens=total_input,
        output_tokens=out,
        total_tokens=total_input + out,
        input_tokens_details=InputTokensDetails(cached_tokens=cached, cache_write_tokens=written),
        output_tokens_details=OutputTokensDetails(reasoning_tokens=reasoning),
    )


def test_openai_never_stores_the_request():
    """`store` is documented as automatically enabled when unspecified. traen carries
    athlete health data, so leaving it alone would quietly make a second copy of every
    coaching prompt outside our Postgres. This is an invariant, not a preference."""
    client = _OpenAIClient(_openai_response(parsed=_Out(value="ok")))
    driver = get_structured_driver(Provider.OPENAI)
    anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))
    assert client.calls[0]["store"] is False


def test_a_reply_cut_off_by_the_output_ceiling_is_reported_as_such():
    """A reasoning model pays for its hidden reasoning out of the SAME ceiling as the
    answer. Meta's Muse Spark (on this dialect until D199) at xhigh spent all 8 000 tokens
    reasoning and came back `status="incomplete"` with nothing visible — every swim parse
    in production on 2026-09-14. A bare `parsed=None` with `stop_reason="incomplete"` could
    not say why, so the athlete was told to reword a session nothing was wrong with."""
    ref = "openai:gpt-5.6-terra"
    resp = _openai_response(parsed=None, status="incomplete")
    resp.incomplete_details = SimpleNamespace(reason="max_output_tokens")
    driver = get_structured_driver(resolve(ref).provider)
    result = anyio.run(lambda: driver.parse(_spec(ref, Effort.XHIGH), client=_OpenAIClient(resp)))

    assert result.parsed is None
    assert result.truncated is True
    assert result.stop_reason == "incomplete:max_output_tokens"


def test_an_incomplete_reply_for_another_reason_is_not_a_truncation():
    """Only the ceiling is a budget failure; a content filter is something else, and
    the reason still reaches the caller."""
    resp = _openai_response(parsed=None, status="incomplete")
    resp.incomplete_details = SimpleNamespace(reason="content_filter")
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=_OpenAIClient(resp)))

    assert result.truncated is False
    assert result.stop_reason == "incomplete:content_filter"


def test_a_completed_reply_is_not_truncated():
    client = _OpenAIClient(_openai_response(parsed=_Out(value="ok")))
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))

    assert result.truncated is False
    assert result.stop_reason == "completed"


@pytest.mark.parametrize("stop_reason", ["max_tokens", "model_context_window_exceeded"])
def test_anthropic_reports_a_reply_cut_off_by_max_tokens_or_the_context_window(stop_reason):
    client = _AnthropicClient(
        SimpleNamespace(parsed_output=None, model="claude-sonnet-5", stop_reason=stop_reason, usage=None)
    )
    driver = get_structured_driver(Provider.ANTHROPIC)
    result = anyio.run(lambda: driver.parse(_spec("anthropic:claude-sonnet-5"), client=client))

    assert result.parsed is None
    assert result.truncated is True
    assert result.stop_reason == stop_reason


def test_anthropic_reports_a_refusal_as_one_and_keeps_no_object_it_left_behind():
    """E-6: Anthropic says a refusal only in `stop_reason`, and a consumer that read `refusal` alone (the swim
    parse) took it for a reply, or used the partial object it left (E-A48)."""
    client = _AnthropicClient(
        SimpleNamespace(parsed_output=_Out(value="partial"), model="claude-sonnet-5", stop_reason="refusal", usage=None)
    )
    driver = get_structured_driver(Provider.ANTHROPIC)
    result = anyio.run(lambda: driver.parse(_spec("anthropic:claude-sonnet-5"), client=client))

    assert (result.refusal, result.parsed, result.stop_reason) == ("refused", None, "refusal")


def test_openai_maps_effort_onto_reasoning():
    client = _OpenAIClient(_openai_response(parsed=_Out()))
    driver = get_structured_driver(Provider.OPENAI)
    anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra", Effort.NONE), client=client))
    assert client.calls[0]["reasoning"] == {"effort": "none"}

    client = _OpenAIClient(_openai_response(parsed=_Out()))
    anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-luna", Effort.HIGH), client=client))
    assert client.calls[0]["reasoning"] == {"effort": "high"}


def test_openai_usage_is_converted_to_disjoint_buckets():
    """OpenAI reports input_tokens as the TOTAL, with cached and cache-write as subsets.
    traen's ledger convention is disjoint buckets, so the subsets are subtracted out —
    get this wrong and nothing raises, every row is just mispriced."""
    client = _OpenAIClient(
        _openai_response(parsed=_Out(), usage=_usage(1000, cached=300, written=200, out=50, reasoning=40))
    )
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))

    assert result.usage.input_tokens == 500  # 1000 - 300 cached - 200 written
    assert result.usage.cache_read_tokens == 300
    assert result.usage.cache_write_tokens == 200
    assert result.usage.output_tokens == 50
    assert result.usage.reasoning_tokens == 40
    # The provider's own payload survives, so a wrong split can be re-derived later.
    assert result.usage.detail is not None


def test_openai_usage_never_goes_negative():
    """Guard the arithmetic rather than trusting the reported shape."""
    client = _OpenAIClient(
        _openai_response(parsed=_Out(), usage=_usage(100, cached=90, written=90, out=1, reasoning=0))
    )
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))
    assert result.usage.input_tokens == 0


def test_openai_surfaces_a_refusal_distinctly():
    """A refusal is not an error — the call succeeded and the model said no. Keeping it
    distinct is what stops the swim parse escalating to a stronger model just to be
    declined again, more expensively."""
    refusal_item = SimpleNamespace(content=[SimpleNamespace(type="refusal", refusal="I can't help with that")])
    client = _OpenAIClient(_openai_response(parsed=None, output=[refusal_item]))
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))
    assert result.refusal == "I can't help with that"
    assert result.parsed is None


# ── the port ─────────────────────────────────────────────────────────────────


def test_unknown_provider_has_no_driver():
    with pytest.raises(ValueError, match="no structured driver"):
        get_structured_driver("gemini")


def test_structured_anthropic_sends_a_cache_breakpoint_on_the_system_prefix():
    """The bounded path samples k times over an IDENTICAL prompt, so the stable system
    prefix must carry a `cache_control` breakpoint or every sample pays full input rate
    for the same bytes.

    The agent path never had this problem — the Agent SDK sets its own breakpoints, which
    is why production agent runs show ~99 % cache reads while these calls showed exactly
    zero. A bare `system=` string cannot carry a breakpoint at all, so the block-list form
    is the fix rather than a stylistic choice.
    """
    client = _AnthropicClient(
        SimpleNamespace(
            parsed_output=_Out(value="ok"),
            model="claude-sonnet-5",
            stop_reason="end_turn",
            usage=None,
        )
    )
    driver = get_structured_driver(Provider.ANTHROPIC)
    anyio.run(lambda: driver.parse(_spec("anthropic:claude-sonnet-5"), client=client))

    system = client.calls[0]["system"]
    assert isinstance(system, list), "a bare string cannot carry a cache breakpoint"
    assert system[-1]["cache_control"] == {"type": "ephemeral"}
    assert system[-1]["text"] == "sys"
    # The volatile half must stay AFTER the breakpoint. If the per-call report drifted
    # into the cached prefix the prefix would change every call and the breakpoint would
    # buy nothing — the failure mode is silent, so it is asserted rather than assumed.
    assert client.calls[0]["messages"] == [{"role": "user", "content": "p"}]


# ── the Responses-dialect client ─────────────────────────────────────────────


def test_the_client_takes_its_key_from_the_model_spec(monkeypatch):
    """The credential follows the ref: the key is read by the name the spec gives, not left to
    the SDK's own lookup."""
    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-secret")

    client = mod._client(resolve("openai:gpt-5.6-sol"))
    assert client.api_key == "sk-openai-secret"
    assert str(client.base_url).rstrip("/") == "https://api.openai.com/v1"


def test_a_missing_key_names_the_variable_the_operator_has_to_set(monkeypatch):
    """The boot preflight is the first line of defence; this is the backstop for a path
    that reached spend anyway (a CLI run, a surface the preflight does not cover)."""
    from traen.llm.drivers import openai as mod

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as exc:
        mod._client(resolve("openai:gpt-5.6-terra"))
    assert "OPENAI_API_KEY" in str(exc.value)
    assert "openai:gpt-5.6-terra" in str(exc.value)


def test_xhigh_reaches_structured_requests():
    """The selected effort reaches the request without a driver downgrade."""
    client = _OpenAIClient(_openai_response(parsed=_Out()))
    driver = get_structured_driver(Provider.OPENAI)
    parse_spec = _spec("openai:gpt-5.6-terra", Effort.XHIGH)
    anyio.run(lambda: driver.parse(parse_spec, client=client))
    assert client.calls[0]["model"] == "gpt-5.6-terra"
    assert client.calls[0]["reasoning"] == {"effort": "xhigh"}


# ── the prompt-cache key ─────────────────────────────────────────────────────


def test_a_bounded_call_names_its_cache_group():
    """The bounded path sends the same system prompt call after call (a swim parse and its
    retry). Without a key the retry went wherever it was sent: on 2026-09-28 two parses
    five seconds apart came back 97 % and 0 % cached."""
    driver = get_structured_driver(Provider.OPENAI)
    spec = _spec("openai:gpt-5.6-terra", Effort.XHIGH)

    client = _OpenAIClient(_openai_response(parsed=_Out()))
    anyio.run(lambda: driver.parse(spec.model_copy(update={"cache_group": "swim:parse"}), client=client))
    assert client.calls[0]["prompt_cache_key"] == "traen:swim:parse"

    client = _OpenAIClient(_openai_response(parsed=_Out()))
    anyio.run(lambda: driver.parse(spec, client=client))
    assert "prompt_cache_key" not in client.calls[0]


# ── adaptive thinking with an effort (WP46 tuning round 3; E-A68) ────────────


def _haiku_reply(**usage):
    return SimpleNamespace(
        parsed_output=_Out(value="ok"),
        model="claude-haiku-5-5",
        stop_reason="end_turn",
        usage=SimpleNamespace(
            input_tokens=100, output_tokens=40, cache_read_input_tokens=0, cache_creation_input_tokens=0, **usage
        ),
    )


@pytest.mark.parametrize("effort", [Effort.LOW, Effort.HIGH, Effort.MAX])
def test_anthropic_renders_an_effort_as_adaptive_thinking(effort):
    client = _AnthropicClient(_haiku_reply())
    driver = get_structured_driver(Provider.ANTHROPIC)
    anyio.run(lambda: driver.parse(_spec("anthropic:claude-haiku-5-5", effort), client=client))
    call = client.calls[0]
    assert call["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert call["output_config"] == {"effort": effort.value}
    assert call["output_format"] is _Out  # the answer's schema is unchanged: one object, no reasoning field


def test_anthropic_thinking_off_sends_no_output_config():
    """Effort.NONE is the request it always was: thinking disabled, nothing else added."""
    client = _AnthropicClient(_haiku_reply())
    driver = get_structured_driver(Provider.ANTHROPIC)
    anyio.run(lambda: driver.parse(_spec("anthropic:claude-haiku-5-5"), client=client))
    assert client.calls[0]["thinking"] == {"type": "disabled"}
    assert "output_config" not in client.calls[0]


def test_anthropic_reports_the_thinking_tokens():
    client = _AnthropicClient(_haiku_reply(output_tokens_details=SimpleNamespace(thinking_tokens=31)))
    driver = get_structured_driver(Provider.ANTHROPIC)
    result = anyio.run(lambda: driver.parse(_spec("anthropic:claude-haiku-5-5", Effort.HIGH), client=client))
    assert (result.usage.output_tokens, result.usage.reasoning_tokens) == (40, 31)


# ── Client lifetime ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("ref", ["anthropic:claude-sonnet-5", "openai:gpt-5.6-terra"])
@pytest.mark.parametrize("ends", ["answer", "error"])
def test_a_client_the_driver_makes_is_closed_when_the_call_ends(monkeypatch, ref, ends):
    """Each call that makes its own client opens an HTTP connection pool; left unclosed, every
    parse leaked one. A client the driver makes is closed whether the call answers or raises."""
    from traen.llm.drivers import anthropic as anthropic_mod
    from traen.llm.drivers import openai as openai_mod

    made: list = []
    anthropic_reply = SimpleNamespace(parsed_output=_Out(value="ok"), model="m", stop_reason="end_turn", usage=None)

    class _Owned:
        def __init__(self, *args, **kwargs):
            self.closed = False
            self.messages = SimpleNamespace(parse=self._parse)
            self.responses = SimpleNamespace(parse=self._parse)
            made.append(self)

        async def _parse(self, **kwargs):
            if ends == "error":
                raise RuntimeError("the host refused")
            return anthropic_reply if ref.startswith("anthropic") else _openai_response(parsed=_Out(value="ok"))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            await self.close()

        async def close(self):
            self.closed = True

    monkeypatch.setattr(anthropic_mod, "AsyncAnthropic", _Owned)
    monkeypatch.setattr(openai_mod, "_client", lambda model, **kwargs: _Owned())
    spec = _spec(ref)
    driver = get_structured_driver(spec.model.provider)
    if ends == "error":
        with pytest.raises(RuntimeError, match="refused"):
            anyio.run(lambda: driver.parse(spec))
    else:
        assert anyio.run(lambda: driver.parse(spec)).parsed.value == "ok"
    assert [c.closed for c in made] == [True]


@pytest.mark.parametrize("ref", ["anthropic:claude-sonnet-5", "openai:gpt-5.6-terra"])
def test_an_injected_client_is_the_callers_and_stays_open(ref):
    """The seam the tests and any caller use: a client handed in is never closed by the driver."""

    class _Injected(_AnthropicClient if ref.startswith("anthropic") else _OpenAIClient):
        async def close(self):  # pragma: no cover - the assertion is that it never runs
            raise AssertionError("the driver closed a client it did not make")

    reply = (
        SimpleNamespace(parsed_output=_Out(value="ok"), model="m", stop_reason="end_turn", usage=None)
        if ref.startswith("anthropic")
        else _openai_response(parsed=_Out(value="ok"))
    )
    spec = _spec(ref)
    result = anyio.run(lambda: get_structured_driver(spec.model.provider).parse(spec, client=_Injected(reply)))
    assert result.parsed.value == "ok"
