"""The model registry — which provider serves a ref, and what it can be asked for.

Every configured model in traen is a **provider-qualified ref**: ``"anthropic:claude-opus-5"``,
``"openai:gpt-5.6-sol"``. There is deliberately no bare-id fallback. A single
``provider`` setting alongside a bare model id would be a second source of truth that
can disagree with the id, and a bare id that resolves through a default provider is the
same bug wearing a hat — so the provider lives *in* the ref, and one field per surface
selects both.

This module is the **capability matrix**: it answers "who serves this" and "can this
model be asked for that effort", and nothing else. Prices live in ``pricing.py`` (they
change on a different clock and carry their own revision stamp); how a call is actually
made lives in ``drivers/``.

**Efforts are per model.** ``Effort.NONE`` means "do not think", which a bounded
extraction wants (see ``accounting.tracked_message``) and which Sonnet 5.5 rejects; a set
per model is what lets a bad pairing fail at settings construction instead of after
tokens are spent.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Provider(StrEnum):
    """The vendors traen can drive — who bills you and whose credentials you present: which
    key, which rate card, which ledger rows. Each has its own driver in ``drivers/``.

    The ledger (``llm_cost_events.provider``) also holds ``"meta"`` on rows from before
    2026-11-29, when the swim parse ran on Meta's Muse Spark (WORKLOG D199, D279); Meta's
    driver and models left once nothing called them.
    """

    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class Effort(StrEnum):
    """traen's reasoning-depth vocabulary — the ONE sanctioned lever for thinking depth.

    The UNION of what the two vendors offer, which is not what either of them
    accepts — the per-model sets below are what a configured pair is checked against.
    Anthropic accepts ``low``..``max``; OpenAI's ``reasoning.effort`` the
    same plus ``none``.

    ``NONE`` is rendered as ``thinking={"type": "disabled"}`` on Anthropic's Messages
    API and ``reasoning={"effort": "none"}`` on OpenAI's Responses API — one traen
    concept, two wire forms, so an extraction costs the same shape on either.
    """

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


# What OpenAI's bounded transport accepts. Written out rather than `frozenset(Effort)`
# so that adding a rung for one vendor cannot silently widen another's accepted set.
_OPENAI_STRUCTURED_EFFORTS = frozenset(
    {Effort.NONE, Effort.LOW, Effort.MEDIUM, Effort.HIGH, Effort.XHIGH, Effort.MAX}
)


class ModelSpec(BaseModel):
    """One selectable model: who serves it, what to put on the wire, what it accepts."""

    model_config = ConfigDict(frozen=True)

    ref: str  # "openai:gpt-5.6-sol" — what config carries and the ledger records
    wire_id: str  # "gpt-5.6-sol" — what the provider's API is actually sent
    provider: Provider
    # What `effort` this model may be asked for on the bounded transport.
    structured_efforts: frozenset[Effort] = frozenset({Effort.NONE})
    # The environment variable holding this vendor's key. `None` means the SDK resolves
    # auth itself — Anthropic's does, and from more than one variable (API key, OAuth
    # token, Bedrock, Vertex), which is why this cannot be a required single name.
    api_key_env: str | None = None
    # The largest `max_tokens` the bounded transport can send this model, or `None` for no
    # bound short of the model's own. See `ANTHROPIC_NONSTREAMING_MAX_TOKENS`.
    max_tokens_limit: int | None = None


#: The efforts adaptive thinking takes on the Messages API (``output_config.effort``), which
#: ``drivers/anthropic.py`` renders as ``thinking={"type": "adaptive"}`` with that effort.
_ANTHROPIC_THINKING_EFFORTS = frozenset({Effort.LOW, Effort.MEDIUM, Effort.HIGH, Effort.XHIGH, Effort.MAX})


#: The largest ``max_tokens`` a NON-streaming Messages call may carry: the Anthropic SDK refuses one whose
#: ceiling implies more than ten minutes (``3600 s * max_tokens / 128 000 > 600 s``, its
#: ``_calculate_nonstreaming_timeout``) with a ``ValueError`` before any request leaves, and
#: ``drivers/anthropic.py`` does not stream. So a 128 000 ceiling (Meta's Muse Spark took one) failed every
#: Anthropic call as a transport failure; settings construction refuses it instead.
ANTHROPIC_NONSTREAMING_MAX_TOKENS = 21_333


def _anthropic(wire_id: str, efforts: frozenset[Effort] = frozenset({Effort.NONE})) -> ModelSpec:
    """An Anthropic model.

    ``structured_efforts`` is ``{NONE}`` (``thinking`` disabled) unless a model is known to take more: the
    Messages-API driver renders ``NONE`` as the disable and every other rung as adaptive thinking at that
    effort. Which a model accepts is a measured fact per model (E-A68), written at its registration below —
    the set and the driver move together.
    """
    return ModelSpec(
        ref=f"{Provider.ANTHROPIC}:{wire_id}",
        wire_id=wire_id,
        provider=Provider.ANTHROPIC,
        structured_efforts=efforts,
        max_tokens_limit=ANTHROPIC_NONSTREAMING_MAX_TOKENS,
    )


def _openai(wire_id: str) -> ModelSpec:
    """An OpenAI model. Structured calls ride ``reasoning.effort``, so every rung works."""
    return ModelSpec(
        ref=f"{Provider.OPENAI}:{wire_id}",
        wire_id=wire_id,
        provider=Provider.OPENAI,
        structured_efforts=_OPENAI_STRUCTURED_EFFORTS,
        api_key_env="OPENAI_API_KEY",
    )


# The registry. Adding a model here is the whole cost of making it selectable — but a
# model without a rate card in `pricing.py` will record `cost_source="unknown"` on any
# transport that does not report USD itself, which is a deliberate, visible gap rather
# than a guessed number (see pricing.py's module docstring).
_SPECS: tuple[ModelSpec, ...] = (
    _anthropic("claude-opus-5"),
    _anthropic("claude-sonnet-5"),
    _anthropic("claude-haiku-4-5-20251001"),
    # The classification tier (E-A46): the shoe pick's default, with adaptive thinking at effort `high` (E-A77). It
    # also takes thinking off (E-A68: "Thinking off at `high` effort or below" on Haiku 5.5).
    _anthropic("claude-haiku-5-5", frozenset({Effort.NONE}) | _ANTHROPIC_THINKING_EFFORTS),
    # The shoe pick's thinking arm (WP46 tuning round 3). Thinking `disabled` returns a 400 on Sonnet 5.5
    # (E-A68), so thinking off is refused at settings construction.
    _anthropic("claude-sonnet-5-5", _ANTHROPIC_THINKING_EFFORTS),
    # The in-app coach chat (D298), streamed (``traen.chat``), so the non-streaming ``max_tokens`` bound above
    # binds only a bounded call on it. Thinking cannot be turned off on either, and the default effort is
    # `medium`, so the chat names its effort on every request (`high`, the owner's choice of 2026-12-19). Opus 5.6
    # runs it from the owner's word of 2026-12-22 (D300); Opus 5.5 stays for the epochs that froze it.
    _anthropic("claude-opus-5-5", _ANTHROPIC_THINKING_EFFORTS),
    _anthropic("claude-opus-5-6", _ANTHROPIC_THINKING_EFFORTS),
    _openai("gpt-5.6-sol"),
    _openai("gpt-5.6-terra"),
    _openai("gpt-5.6-luna"),
)

REGISTRY: dict[str, ModelSpec] = {spec.ref: spec for spec in _SPECS}


class UnknownModelError(ValueError):
    """A configured ref names no registered model."""


class EffortNotSupportedError(ValueError):
    """A configured (model, effort) pair cannot be served on that transport."""


class MaxTokensNotSupportedError(ValueError):
    """A configured output ceiling is more than the transport can send that model."""


def resolve(ref: str) -> ModelSpec:
    """Resolve a provider-qualified ref to its spec.

    Raises rather than falling back. A typo in a model ref should be a startup failure
    (``TraenSettings`` resolves every configured ref at construction), never a silent
    reroute to some default — the whole point of per-surface selection is that the
    operator's choice is the one that runs.
    """
    spec = REGISTRY.get(ref)
    if spec is None:
        if ":" not in ref:
            # Name the concrete ref(s) that serve this wire id when we know them — the
            # commonest cause of this error is an old bare id in a .env, and the fix is
            # a prefix the registry can supply rather than one the reader must guess.
            matches = sorted(s.ref for s in REGISTRY.values() if s.wire_id == ref)
            suggestion = (
                f"write {' or '.join(repr(m) for m in matches)}"
                if matches
                else f"write '<provider>:{ref}' (one of: {', '.join(p.value for p in Provider)})"
            )
            raise UnknownModelError(f"model ref {ref!r} is not provider-qualified — {suggestion}")
        raise UnknownModelError(
            f"unknown model ref {ref!r}; registered: {', '.join(sorted(REGISTRY))}"
        )
    return spec


def resolve_structured(ref: str, effort: str, max_tokens: int | None = None) -> ModelSpec:
    """Resolve a ref for a BOUNDED one-shot call (the swim parse, the shoe pick) and check the
    effort and, when given, the output ceiling (``ModelSpec.max_tokens_limit``)."""
    spec = resolve(ref)
    if max_tokens is not None and spec.max_tokens_limit is not None and max_tokens > spec.max_tokens_limit:
        raise MaxTokensNotSupportedError(
            f"{spec.ref} takes at most max_tokens {spec.max_tokens_limit} on the structured transport "
            f"(configured: {max_tokens})"
        )
    try:
        parsed = Effort(effort)
    except ValueError as exc:
        raise EffortNotSupportedError(
            f"effort {effort!r} is not one of {', '.join(e.value for e in Effort)}"
        ) from exc
    allowed = spec.structured_efforts
    if parsed not in allowed:
        raise EffortNotSupportedError(
            f"{spec.ref} cannot serve effort {parsed.value!r} on the structured transport "
            f"(accepts: {', '.join(sorted(e.value for e in allowed))})"
        )
    return spec
