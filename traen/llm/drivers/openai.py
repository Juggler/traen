"""The Responses-dialect structured driver — the Responses API, and the client every
Responses-dialect call is made with.

This file and ``anthropic.py`` are the only places the repo may import a vendor SDK. This
one binds ``openai`` and nothing else: the client (:func:`_client`: host, key, the
meta-relay route and the model-not-found retry), the usage conversion (:func:`_usage`)
and the cache key (:func:`prompt_cache_key`).

**It serves more than one vendor.** OpenAI and Meta both speak the Responses dialect,
so both ride this file; what differs between them is the host and the credential, which
arrive on the ``ModelSpec`` (``base_url``, ``api_key_env``) rather than being baked in
here. That split is deliberate and it is also forced: the accounting chokepoint forbids
a second driver from importing this one's vendor-bound names, so "a thin ``meta.py``
that delegates" is not available — the only alternatives are one dialect-driver or two
copies of the dialect, and two copies is how the 2026-08-30 rate-limit fix would have
landed in one of them.
Everything below that says "OpenAI" and is not a name from the SDK means *the dialect*,
not the vendor.

**The defaults here are wrong for us, so none of them are left alone.** ``store`` is
documented as "automatically enabled when not specified" on the Responses API. traen
carries athlete health data; left alone, the first OpenAI call quietly makes a second
copy of it outside our Postgres. So ``store=False`` is set on every request — an
invariant, not a preference.

**Every request names its cache group** (:func:`prompt_cache_key`). Meta's prefix cache
lives on the replica that served a request, and from 2026-09-30 its routing stopped
sending a request without the key back there: the in-app agents re-paid their whole
context on every turn until the key was named here.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import structlog
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from traen.config import get_settings
from traen.llm.drivers import StructuredResult, StructuredSpec
from traen.llm.events import TokenUsage
from traen.llm.models import ModelSpec, Provider

logger = structlog.get_logger(__name__)

# Meta sometimes answers HTTP 404 `model_not_found` for a model it does serve: the
# server that took the request has no copy of the model at that moment ("model not
# available", in Meta's reading of a 404). Measured on 2026-10-04/05 (m002 D-013): from
# Scaleway's Paris network, a share of identical requests swinging between none and
# about three in four failed so, at random per request and with the same key that
# succeeded from elsewhere — the full chat request included. Every model surface then
# on Scaleway (the in-app coach included, since retired) failed with it. A fresh request
# is placed afresh, so a 404 carrying that code is sent again, here at the transport,
# below openai-python (whose own retries stop at 408/409/429/5xx). Any other 404 passes
# through untouched. A refused attempt costs about a second and no tokens; six of them leave ~1.5% of calls failing at a
# 50% refusal rate, against 50% without. "Placed afresh" holds only for a request
# without a `prompt_cache_key`: the cache key routes a request to the server holding its
# prefix, so a keyed retry asks under a cache key of its own (`_for_attempt`).
META_MODEL_NOT_FOUND_ATTEMPTS = 6
META_MODEL_NOT_FOUND_BACKOFF_S = 0.5


def _error_code(body: bytes) -> str | None:
    """The ``error.code`` of an OpenAI-shaped error body, or None if it has none."""
    try:
        error = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return None
    return error.get("code") if isinstance(error, dict) else None


def _for_attempt(request: httpx.Request, attempt: int) -> httpx.Request:
    """``request`` as attempt ``attempt`` sends it.

    From the second attempt on, a body naming a ``prompt_cache_key`` names
    ``<key>:retry<n>`` instead. Meta routes a cache key to the server that holds its
    prefix, so the same key sent again would go back to the server that just refused it,
    and every attempt would fail together. A cache key of its own per attempt is placed
    afresh, as an unkeyed request is, and it is stable per attempt, so a run's retries
    still share a warm prefix. Any other request is sent again as it was.
    """
    if attempt == 1:
        return request
    try:
        payload = json.loads(request.content)
    except ValueError:
        return request
    key = payload.get("prompt_cache_key") if isinstance(payload, dict) else None
    if not isinstance(key, str) or not key:
        return request
    payload["prompt_cache_key"] = f"{key}:retry{attempt - 1}"
    # httpx declares the new body's length itself once the old one is dropped.
    headers = [(k, v) for k, v in request.headers.multi_items() if k.lower() != "content-length"]
    content = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return httpx.Request(
        request.method, request.url, headers=headers, content=content,
        extensions=request.extensions,
    )


class _RetryModelNotFound(httpx.AsyncBaseTransport):
    """Send a request again when Meta answers 404 ``model_not_found`` (see above).

    Wraps the real transport, so every request a Meta client makes gets the same
    treatment. A keyed request asks under a cache key of its own on each retry
    (:func:`_for_attempt`). The last attempt's answer is returned as it came, unread, so
    an exhausted retry surfaces exactly the error it always did.
    """

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        *,
        attempts: int = META_MODEL_NOT_FOUND_ATTEMPTS,
        backoff_s: float = META_MODEL_NOT_FOUND_BACKOFF_S,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._inner = inner
        self._attempts = attempts
        self._backoff_s = backoff_s
        self._sleep = sleep

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()  # buffer the body, so the request can be sent again
        attempt = 1
        while True:
            response = await self._inner.handle_async_request(_for_attempt(request, attempt))
            if response.status_code != 404 or attempt >= self._attempts:
                return response
            body = await response.aread()
            await response.aclose()
            if _error_code(body) != "model_not_found":
                # Read to decide, so rebuilt for the caller: the body is decoded now.
                headers = [
                    (k, v) for k, v in response.headers.multi_items()
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
                ]
                return httpx.Response(404, headers=headers, content=body, request=request)
            logger.warning(
                "meta answered model_not_found; sending the request again",
                attempt=attempt, attempts=self._attempts,
                request_id=response.headers.get("x-request-id"),
            )
            await self._sleep(self._backoff_s * attempt)
            attempt += 1

    async def aclose(self) -> None:
        await self._inner.aclose()


def _client(model: ModelSpec, **kwargs: Any) -> AsyncOpenAI:
    """The Responses-dialect client for whichever vendor serves ``model``.

    Constructed from the spec rather than from ambient environment, so the host and the
    key can never disagree with the ref the ledger records: one field selects the model,
    and the same field selects where the request goes and what pays for it.

    The key is read here rather than left to the SDK's own resolution because the SDK
    only knows how to look for ``OPENAI_API_KEY`` — pointed at Meta's host with an
    OpenAI key in the environment, it would happily send OpenAI's credential to
    ``api.meta.ai``. Raising by name is also the better failure: ``_assert_model_runtime``
    catches a missing key at boot, and this is the backstop for a path that reached spend
    anyway (a CLI run, a test, a surface the preflight does not cover).
    """
    if model.api_key_env is None:  # pragma: no cover - no such model reaches this driver
        raise RuntimeError(f"{model.ref} has no api_key_env; it cannot be served here")
    api_key = os.environ.get(model.api_key_env)
    if not api_key:
        raise RuntimeError(
            f"{model.ref} is configured but {model.api_key_env} is not set in the "
            "environment (in production, a Secret Manager secret on the container)"
        )
    base_url = model.base_url
    if model.provider == Provider.META:
        if "http_client" not in kwargs:
            kwargs["http_client"] = DefaultAsyncHttpxClient(
                transport=_RetryModelNotFound(httpx.AsyncHTTPTransport())
            )
        # The route, when production sets one: the meta-relay Worker, gated by its key
        # (traen/config.py, m002 D-014). The Meta key still rides in Authorization.
        settings = get_settings()
        if settings.meta_base_url:
            base_url = settings.meta_base_url
        if settings.meta_relay_key:
            headers = dict(kwargs.get("default_headers") or {})
            headers["x-relay-key"] = settings.meta_relay_key
            kwargs["default_headers"] = headers
    return AsyncOpenAI(api_key=api_key, base_url=base_url, **kwargs)


def prompt_cache_key(group: str | None) -> str | None:
    """The routing hint for a request in cache group ``group`` (``StructuredSpec.cache_group``).

    One stable string per use case: Meta's own guidance asks for exactly that ("not
    per-user or per-request values"), and a consumer label already is one. Measured on
    2026-10-04, identical requests a few seconds apart were 0 of 5 cached without it and
    5 of 5 with it. The ``traen:`` prefix keeps it apart from anything else on the account.
    """
    return f"traen:{group}" if group else None


def _usage(raw: Any) -> TokenUsage | None:
    """OpenAI's usage block → traen's DISJOINT buckets.

    OpenAI reports ``input_tokens`` as the TOTAL input, with ``cached_tokens`` and
    ``cache_write_tokens`` as subsets of it. traen's ledger convention (and Anthropic's
    native shape) is disjoint buckets, so the subsets are subtracted out here.

    **The subtraction is an interpretation of the reported shape, and it is the one
    number in this file worth checking against a real invoice.** It is safe to check
    later because ``detail`` keeps the provider's payload verbatim and every priced row
    records its ``pricing_revision`` — a wrong split can be re-derived from stored data
    rather than lost. ``max(0, …)`` guards the arithmetic rather than trusting it.
    """
    if raw is None:
        return None
    in_details = getattr(raw, "input_tokens_details", None)
    out_details = getattr(raw, "output_tokens_details", None)
    total_input = getattr(raw, "input_tokens", None) or 0
    cached = getattr(in_details, "cached_tokens", None) or 0
    written = getattr(in_details, "cache_write_tokens", None) or 0
    return TokenUsage(
        input_tokens=max(0, total_input - cached - written),
        output_tokens=getattr(raw, "output_tokens", None),
        reasoning_tokens=getattr(out_details, "reasoning_tokens", None),
        cache_read_tokens=cached or None,
        cache_write_tokens=written or None,
        detail=raw.model_dump(mode="json") if hasattr(raw, "model_dump") else None,
    )


def _refusal(response: Any) -> str | None:
    """The refusal text, when the model declined on safety grounds.

    A refusal is not an error — the call succeeded and the model said no — so it must
    be distinguishable from a parse that failed for any other reason. OpenAI surfaces
    it as a content part of type ``refusal`` instead of schema-conforming output.
    """
    for item in getattr(response, "output", None) or []:
        for content in getattr(item, "content", None) or []:
            if getattr(content, "type", None) == "refusal":
                return getattr(content, "refusal", "") or "refused"
    return None


class OpenAIStructuredDriver:
    """``client.responses.parse`` — the Responses-API twin of Anthropic's
    ``messages.parse``: hand it a Pydantic class, generation is constrained to its
    schema, and the reply comes back validated on ``output_parsed``."""

    async def parse(self, spec: StructuredSpec, *, client: Any = None) -> StructuredResult:
        # Injected in tests so the whole path is exercised without a key or a token —
        # the same seam the Anthropic driver takes, and the same rule: a client made here is
        # this call's own, closed when the call ends (``AnthropicStructuredDriver.parse``).
        if client is None:
            async with _client(spec.model) as owned:
                return await self.parse(spec, client=owned)

        key = prompt_cache_key(spec.cache_group)
        response = await client.responses.parse(
            model=spec.model.wire_id,
            instructions=spec.system,
            input=spec.prompt,
            text_format=spec.output_format,
            max_output_tokens=spec.max_tokens,
            # traen's Effort maps straight onto reasoning.effort; Effort.NONE ("do not
            # think") is what an extraction wants and what Anthropic renders as
            # `thinking disabled`. One concept, two wire forms.
            reasoning={"effort": spec.effort.value},
            store=False,  # see the module docstring — not a preference
            # Sent only when named: an explicit null is a value neither host documents.
            **({"prompt_cache_key": key} if key else {}),
        )
        # `incomplete` alone cannot say why the reply stopped; the reason is what
        # separates a reasoning budget that ran dry from a content filter.
        status = getattr(response, "status", None)
        reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
        return StructuredResult(
            parsed=getattr(response, "output_parsed", None),
            model=getattr(response, "model", spec.model.wire_id),
            usage=_usage(getattr(response, "usage", None)),
            stop_reason=f"{status}:{reason}" if reason else status,
            truncated=reason == "max_output_tokens",
            refusal=_refusal(response),
        )
