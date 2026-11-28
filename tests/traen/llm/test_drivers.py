"""The provider port: both structured drivers, and the Responses-dialect client.

Every test drives a stubbed client, so the whole path — request shape, usage
normalisation, refusal handling — is exercised without a key and without spending.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import anyio
import httpx
import pytest
from pydantic import BaseModel

from traen.llm.drivers import StructuredSpec, get_structured_driver
from traen.llm.models import Effort, Provider, resolve


class _Out(BaseModel):
    value: str = ""


def _spec(ref: str, effort: Effort = Effort.NONE) -> StructuredSpec:
    return StructuredSpec(
        model=resolve(ref), effort=effort, system="sys", prompt="p",
        output_format=_Out, max_tokens=999,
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
            parsed_output=_Out(value="ok"), model="claude-sonnet-5", stop_reason="end_turn",
            usage=SimpleNamespace(
                input_tokens=100, output_tokens=20,
                cache_read_input_tokens=5, cache_creation_input_tokens=7,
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
        model="gpt-5.6-terra", usage=usage, status=status, output=output or [],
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


@pytest.mark.parametrize("ref", ["openai:gpt-5.6-terra", "meta:muse-spark-1.3-contributor"])
def test_a_reply_cut_off_by_the_output_ceiling_is_reported_as_such(ref):
    """A reasoning model pays for its hidden reasoning out of the SAME ceiling as the
    answer. Muse Spark at xhigh spent all 8 000 tokens reasoning and came back
    `status="incomplete"` with nothing visible — every swim parse in production on
    2026-09-14. A bare `parsed=None` with `stop_reason="incomplete"` could not say why,
    so the athlete was told to reword a session nothing was wrong with."""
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


def test_anthropic_reports_a_reply_cut_off_by_max_tokens():
    client = _AnthropicClient(
        SimpleNamespace(parsed_output=None, model="claude-sonnet-5", stop_reason="max_tokens", usage=None)
    )
    driver = get_structured_driver(Provider.ANTHROPIC)
    result = anyio.run(lambda: driver.parse(_spec("anthropic:claude-sonnet-5"), client=client))

    assert result.parsed is None
    assert result.truncated is True
    assert result.stop_reason == "max_tokens"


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
    refusal_item = SimpleNamespace(
        content=[SimpleNamespace(type="refusal", refusal="I can't help with that")]
    )
    client = _OpenAIClient(_openai_response(parsed=None, output=[refusal_item]))
    driver = get_structured_driver(Provider.OPENAI)
    result = anyio.run(lambda: driver.parse(_spec("openai:gpt-5.6-terra"), client=client))
    assert result.refusal == "I can't help with that"
    assert result.parsed is None


# ── the port ─────────────────────────────────────────────────────────────────


def test_unknown_provider_has_no_driver():
    with pytest.raises(ValueError, match="no structured driver"):
        get_structured_driver("gemini")


# ── Meta's transient 404 model_not_found (m002 D-013) ─────────────────────────


def _model_not_found() -> httpx.Response:
    return httpx.Response(404, json={"error": {
        "code": "model_not_found", "message": "The requested model was not found.",
        "param": None, "type": "invalid_request_error",
    }})


async def _no_sleep(_seconds: float) -> None:
    return None


def _post_through(transport: httpx.AsyncBaseTransport, body: dict | None = None) -> httpx.Response:
    async def main():
        async with httpx.AsyncClient(transport=transport, base_url="https://api.meta.ai/v1") as client:
            response = await client.post(
                "/responses", json=body or {"model": "muse-spark-1.3-contributor", "input": "hi"},
            )
            await response.aread()
            return response

    return anyio.run(main)


def test_meta_model_not_found_is_sent_again_until_a_server_has_the_model():
    """From Scaleway on 2026-10-05, Meta refused a share of identical requests with
    404 model_not_found, at random, and the same request sent again succeeded. The
    retry re-sends the very same body, backing off a little longer each time."""
    from traen.llm.drivers.openai import _RetryModelNotFound

    answers = [_model_not_found(), _model_not_found(), httpx.Response(200, json={"id": "resp_1"})]
    bodies: list[bytes] = []
    slept: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return answers.pop(0)

    async def record_sleep(seconds: float) -> None:
        slept.append(seconds)

    response = _post_through(_RetryModelNotFound(httpx.MockTransport(handler), sleep=record_sleep))

    assert response.status_code == 200 and response.json() == {"id": "resp_1"}
    assert len(bodies) == 3 and len(set(bodies)) == 1
    assert slept == [0.5, 1.0]


def test_a_keyed_request_is_sent_again_under_a_key_of_its_own():
    """The prompt-cache key places a request: Meta routes a key to the server holding its
    prefix, so the very same body sent again would go back to the server that just refused
    it, six times over, and a whole surface would fail where an unkeyed call fails one time
    in hundreds. Each retry asks under `<key>:retry<n>` instead, placed afresh, and stable
    per attempt so a run's retries still share a warm prefix. Nothing else in the body
    changes, and its length is declared anew."""
    from traen.llm.drivers.openai import _RetryModelNotFound

    answers = [_model_not_found(), _model_not_found(), httpx.Response(200, json={"id": "resp_1"})]
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answers.pop(0)

    body = {"model": "muse-spark-1.3-contributor", "input": "hej, ø", "prompt_cache_key": "traen:routine:daily"}
    response = _post_through(_RetryModelNotFound(httpx.MockTransport(handler), sleep=_no_sleep), body)

    assert response.status_code == 200
    payloads = [json.loads(r.content) for r in sent]
    assert [p.pop("prompt_cache_key") for p in payloads] == [
        "traen:routine:daily", "traen:routine:daily:retry1", "traen:routine:daily:retry2",
    ]
    assert payloads == [{"model": "muse-spark-1.3-contributor", "input": "hej, ø"}] * 3
    assert [int(r.headers["content-length"]) for r in sent] == [len(r.content) for r in sent]


def test_a_keyed_call_refused_on_every_attempt_asks_under_a_new_key_each_time():
    """The same through openai-python's own request, which is what the drivers send: every
    attempt after the first asks under a key of its own, and a spent retry still surfaces
    the NotFoundError an unretried refusal did."""
    from openai import AsyncOpenAI, NotFoundError

    from traen.llm.drivers.openai import META_MODEL_NOT_FOUND_ATTEMPTS, _RetryModelNotFound

    keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(json.loads(request.content)["prompt_cache_key"])
        return _model_not_found()

    async def main():
        transport = _RetryModelNotFound(httpx.MockTransport(handler), sleep=_no_sleep)
        client = AsyncOpenAI(
            api_key="k", base_url="https://api.meta.ai/v1", max_retries=0,
            http_client=httpx.AsyncClient(transport=transport),
        )
        await client.responses.create(
            model="muse-spark-1.3-contributor", input="hi", prompt_cache_key="traen:chat:plan",
        )

    with pytest.raises(NotFoundError, match="model_not_found"):
        anyio.run(main)
    assert keys == ["traen:chat:plan"] + [
        f"traen:chat:plan:retry{n}" for n in range(1, META_MODEL_NOT_FOUND_ATTEMPTS)
    ]


def test_another_404_is_not_retried_and_arrives_intact():
    """Only `model_not_found` is Meta's transient refusal; any other 404 is a real
    answer, passed through after one attempt with its body readable."""
    from traen.llm.drivers.openai import _RetryModelNotFound

    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "No such thing."}})

    response = _post_through(_RetryModelNotFound(httpx.MockTransport(handler), sleep=_no_sleep))

    assert response.status_code == 404 and len(calls) == 1
    assert response.json()["error"]["code"] == "not_found"


def test_model_not_found_surfaces_unchanged_once_the_attempts_are_spent():
    """An exhausted retry ends exactly as an unretried refusal did: openai-python's
    NotFoundError carrying Meta's own message, after the configured attempts."""
    from openai import AsyncOpenAI, NotFoundError

    from traen.llm.drivers.openai import META_MODEL_NOT_FOUND_ATTEMPTS, _RetryModelNotFound

    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _model_not_found()

    async def main():
        transport = _RetryModelNotFound(httpx.MockTransport(handler), sleep=_no_sleep)
        client = AsyncOpenAI(
            api_key="k", base_url="https://api.meta.ai/v1", max_retries=0,
            http_client=httpx.AsyncClient(transport=transport),
        )
        await client.responses.create(model="muse-spark-1.3-contributor", input="hi")

    with pytest.raises(NotFoundError, match="model_not_found"):
        anyio.run(main)
    assert len(calls) == META_MODEL_NOT_FOUND_ATTEMPTS


def test_only_a_meta_client_carries_the_model_not_found_retry(monkeypatch):
    """The retry answers a Meta behaviour; an OpenAI client keeps openai-python's own
    transport, where a 404 is never transient."""
    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("MODEL_API_KEY", "meta-key")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")

    meta = mod._client(resolve("meta:muse-spark-1.3-contributor"), max_retries=10)
    other = mod._client(resolve("openai:gpt-5.6-terra"))

    assert isinstance(meta._client._transport, mod._RetryModelNotFound)
    assert meta.max_retries == 10
    assert not isinstance(other._client._transport, mod._RetryModelNotFound)


# ── Meta's route through the meta-relay Worker (m002 D-014) ───────────────────

_RELAY = "https://meta-relay.example.workers.dev/v1"


def test_a_meta_call_takes_the_relay_route_on_the_wire(monkeypatch):
    """Production sends its Meta calls through the meta-relay Worker: the request goes to
    the relay, carries the relay's gate key, and keeps Meta's own key in Authorization."""
    from openai import NotFoundError

    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("MODEL_API_KEY", "meta-key")
    monkeypatch.setenv("META_BASE_URL", _RELAY)
    monkeypatch.setenv("META_RELAY_KEY", "gate")
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["gate"] = request.headers.get("x-relay-key")
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "stop here"}})

    async def main():
        client = mod._client(
            resolve("meta:muse-spark-1.3-contributor"), max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        with pytest.raises(NotFoundError):
            await client.responses.create(model="muse-spark-1.3-contributor", input="hi")

    anyio.run(main)

    assert seen == {"url": f"{_RELAY}/responses", "gate": "gate", "auth": "Bearer meta-key"}


def test_without_a_route_a_meta_client_goes_straight_to_meta(monkeypatch):
    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("MODEL_API_KEY", "meta-key")
    monkeypatch.delenv("META_BASE_URL", raising=False)
    monkeypatch.delenv("META_RELAY_KEY", raising=False)

    meta = mod._client(resolve("meta:muse-spark-1.3-contributor"))

    assert str(meta.base_url) == "https://api.meta.ai/v1/"
    assert "x-relay-key" not in meta.default_headers


def test_the_relay_route_is_meta_only(monkeypatch):
    """The route and its gate key belong to Meta's calls: an OpenAI client keeps its own host
    and never carries the gate key."""
    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("META_BASE_URL", _RELAY)
    monkeypatch.setenv("META_RELAY_KEY", "gate")

    other = mod._client(resolve("openai:gpt-5.6-terra"))

    assert "meta-relay" not in str(other.base_url)
    assert "x-relay-key" not in other.default_headers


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
            parsed_output=_Out(value="ok"), model="claude-sonnet-5",
            stop_reason="end_turn", usage=None,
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


# ── Meta rides the Responses dialect ─────────────────────────────────────────


def test_meta_resolves_to_the_responses_dialect_driver():
    """One driver, two vendors. Meta is not a third driver module — it cannot be: the
    accounting chokepoint forbids a driver importing a sibling's vendor-bound names,
    so a delegating `meta.py` fails the harness and a copied one duplicates the dialect.
    The factory must route META to the same place OPENAI goes."""
    from traen.llm.drivers import get_structured_driver

    assert type(get_structured_driver(Provider.META)) is type(
        get_structured_driver(Provider.OPENAI)
    )


def test_the_client_takes_its_host_and_key_from_the_model_not_the_environment(monkeypatch):
    """The credential must follow the ref, not the ambient environment.

    This is THE bug the spec-carried host exists to prevent: `AsyncOpenAI()` resolves
    its key from OPENAI_API_KEY and its host from OpenAI's default, so a Meta ref built
    that way would send an OpenAI credential to api.meta.ai. A key sent to the wrong
    vendor is not a failed request — it is a disclosed secret.
    """
    from traen.llm.drivers import openai as mod

    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-secret")
    monkeypatch.setenv("MODEL_API_KEY", "meta-key")

    meta = mod._client(resolve("meta:muse-spark-1.3-contributor"))
    assert str(meta.base_url).rstrip("/") == "https://api.meta.ai/v1"
    assert meta.api_key == "meta-key"
    assert "sk-openai-secret" not in str(meta.api_key)

    openai_client = mod._client(resolve("openai:gpt-5.6-sol"))
    assert openai_client.api_key == "sk-openai-secret"
    assert "meta.ai" not in str(openai_client.base_url)


def test_a_missing_key_names_the_variable_the_operator_has_to_set(monkeypatch):
    """The boot preflight is the first line of defence; this is the backstop for a path
    that reached spend anyway (a CLI run, a surface the preflight does not cover). It
    has to name the RIGHT variable — the SDK's own error would say OPENAI_API_KEY even
    for a Meta ref, sending the operator to the wrong secret."""
    from traen.llm.drivers import openai as mod

    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as exc:
        mod._client(resolve("meta:muse-spark-1.3"))
    assert "MODEL_API_KEY" in str(exc.value)
    assert "meta:muse-spark-1.3" in str(exc.value)


def test_spark_xhigh_reaches_structured_requests():
    """The selected effort reaches the request without a driver downgrade."""
    client = _OpenAIClient(_openai_response(parsed=_Out()))
    driver = get_structured_driver(Provider.META)
    parse_spec = _spec("meta:muse-spark-1.3-contributor", Effort.XHIGH)
    anyio.run(lambda: driver.parse(parse_spec, client=client))
    assert client.calls[0]["model"] == "muse-spark-1.3-contributor"
    assert client.calls[0]["reasoning"] == {"effort": "xhigh"}


# ── the prompt-cache key ─────────────────────────────────────────────────────


def test_a_bounded_call_names_its_cache_group():
    """The bounded path sends the same system prompt call after call (a swim parse and its
    retry). Without a key the retry went wherever it was sent: on 2026-09-28 two parses
    five seconds apart came back 97 % and 0 % cached."""
    driver = get_structured_driver(Provider.META)
    spark = _spec("meta:muse-spark-1.3-contributor", Effort.XHIGH)

    client = _OpenAIClient(_openai_response(parsed=_Out()))
    anyio.run(lambda: driver.parse(spark.model_copy(update={"cache_group": "swim:parse"}), client=client))
    assert client.calls[0]["prompt_cache_key"] == "traen:swim:parse"

    client = _OpenAIClient(_openai_response(parsed=_Out()))
    anyio.run(lambda: driver.parse(spark, client=client))
    assert "prompt_cache_key" not in client.calls[0]




# ── adaptive thinking with an effort (WP46 tuning round 3; E-A68) ────────────


def _haiku_reply(**usage):
    return SimpleNamespace(
        parsed_output=_Out(value="ok"), model="claude-haiku-5-5", stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=100, output_tokens=40, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0, **usage),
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
        if ref.startswith("anthropic") else _openai_response(parsed=_Out(value="ok"))
    )
    spec = _spec(ref)
    result = anyio.run(lambda: get_structured_driver(spec.model.provider).parse(spec, client=_Injected(reply)))
    assert result.parsed.value == "ok"
