"""The Responses-dialect structured driver — OpenAI's Responses API, and the client its
calls are made with.

This file and ``anthropic.py`` are the only places the repo may import a vendor SDK. This
one binds ``openai`` and nothing else: the client (:func:`_client`: the key, read by the
name the model's spec gives), the usage conversion (:func:`_usage`) and the cache key
(:func:`prompt_cache_key`). No configured model names OpenAI today (the key is kept on
the owner's word, WORKLOG D24); Meta's models rode this dialect too until they left
(D279).

**The defaults here are wrong for us, so none of them are left alone.** ``store`` is
documented as "automatically enabled when not specified" on the Responses API. traen
carries athlete health data; left alone, the first OpenAI call quietly makes a second
copy of it outside our Postgres. So ``store=False`` is set on every request — an
invariant, not a preference.

**Every request names its cache group** (:func:`prompt_cache_key`), so calls that share
a prompt prefix are routed to where it is cached.
"""

from __future__ import annotations

import os
from typing import Any

from openai import AsyncOpenAI

from traen.llm.drivers import StructuredResult, StructuredSpec
from traen.llm.events import TokenUsage
from traen.llm.models import ModelSpec


def _client(model: ModelSpec, **kwargs: Any) -> AsyncOpenAI:
    """The Responses-dialect client for ``model``, its key read by the name the spec gives.

    Raising by name is the better failure than the SDK's own: ``_assert_model_runtime``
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
    return AsyncOpenAI(api_key=api_key, **kwargs)


def prompt_cache_key(group: str | None) -> str | None:
    """The routing hint for a request in cache group ``group`` (``StructuredSpec.cache_group``).

    One stable string per use case, which a consumer label already is. The ``traen:``
    prefix keeps it apart from anything else on the account.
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
