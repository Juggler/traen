"""The sanctioned wrapper around every server-side model call — cost accounting.

``tracked_message`` is a **bounded one-shot call** with a schema and no tools (the swim
parse and the shoe pick), and it does not know which vendor is serving. An agent loop is the wrong shape
for this work, and was a real mistake once: it sends ~16k tokens of harness context per
call whatever the tool list says, and structured output spends a *second* turn (the
model answers in prose, then re-expresses it as the object).

``tracked_turn`` is **one turn of a tool loop**: a single Messages API request with tools attached,
for the one caller that needs Claude's own tool use, the data-quiz eval
(``scripts/eval/data_quiz.py``). It is still one request, priced and recorded as one: the caller
drives the loop (runs each tool, sends the results back) and so writes every byte the model reads;
no agent harness rides along. Its ledger writer is injectable (``ledger_writer``), so an eval run on
production's read-only role, which cannot insert a ledger row, collects its events instead.

``tracked_chat`` is **one streamed request of the in-app coach chat** (``traen.chat``, D298), a turn's,
a compaction's or one of the check of its weekly review (``traen.chat.check``): the request the chat
wrote whole, streamed to the caller as it comes, priced and recorded as one row whether it finished,
was stopped mid-stream (what it had read and written by then) or failed.

**No vendor SDK is imported here.** The drivers under ``traen/llm/drivers/`` own that,
and the harness (``check_llm_accounting_chokepoint``) fails any other module that
imports one — so a future consumer cannot reach a provider directly and spend outside
the ledger.

Spend lands in ``llm_cost_events``, one row per call, so cost is queryable along all five
dimensions (time, consumer, provider, model, athlete) with plain ``GROUP BY``s.

The consumer label is ``"<surface>:<variant>"`` (``"swim:parse"``) — validated eagerly (a
bad label is a programmer error any test catches), while the ledger write itself is
best-effort in its own transaction: accounting must never cost an athlete their result.
"""

from __future__ import annotations

import re
import secrets
from typing import Any, NamedTuple

import anyio
import structlog
from pydantic import BaseModel, Field

from traen.db.cost_models import LLMCostEvent
from traen.llm.events import TokenUsage
from traen.llm.pricing import price_request
from traen.timezone import utc_stamp

logger = structlog.get_logger(__name__)

_CONSUMER_RE = re.compile(r"^[a-z][a-z0-9-]*:[a-z][a-z0-9-]*$")

# How long the ledger write may hold a finished result before we give up on it.
# Generous for a healthy database, decisively short of "forever" for a sick one.
LEDGER_WRITE_TIMEOUT_S = 5.0

# Where a row's `cost_usd` came from: priced from its tokens by a rate card, or unknown when
# no card covers the model. No transport traen calls reports money, so every row written now
# is one of these two; older rows, of the in-app agents deleted on 2026-10-29, may read
# "provider": their Agent SDK reported USD. A USD figure whose origin is ambiguous is one
# nobody can trust.
COST_COMPUTED = "computed"
COST_UNKNOWN = "unknown"


class CostEvent(BaseModel):
    """One bounded call's spend, normalized from whichever provider served it."""

    consumer: str = Field(pattern=_CONSUMER_RE.pattern)
    provider: str
    model: str  # the wire id that served, as the provider names it
    cost_usd: float | None = None
    cost_source: str = COST_UNKNOWN
    pricing_revision: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    detail: dict | None = None


def _priced(
    provider: str,
    model: str,
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
) -> tuple[float | None, str, str | None]:
    """Settle (cost, source, pricing_revision) for one request's usage.

    The tokens are priced only when a rate card covers the model; otherwise the row
    says ``unknown`` rather than carrying a plausible-looking guess. The tokens are
    stored either way, so an unpriced row is re-pricable the day a card exists for it.
    A price tier is a per-request threshold, and a bounded call is one request, so its
    usage is priced as it stands.
    """
    computed = price_request(
        f"{provider}:{model}",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
    )
    if computed is None:
        return None, COST_UNKNOWN, None
    return computed.cost_usd, COST_COMPUTED, computed.pricing_revision


def record_cost_events(*, subject: str, events: list[CostEvent]) -> None:
    """Insert ledger rows for ``subject``'s athlete (resolved fail-closed).

    Enters the athlete scope itself so RLS stamps/checks ``athlete_id`` — callers
    only ever hand over the subject they already hold.
    """
    if not events:
        return
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import resolve_athlete_id

    athlete_id = resolve_athlete_id(subject)
    now = utc_stamp()
    with use_athlete(athlete_id), open_session() as s:
        for e in events:
            s.add(
                LLMCostEvent(
                    id="ce_" + secrets.token_hex(5),
                    occurred_at=now,
                    consumer=e.consumer,
                    provider=e.provider,
                    model=e.model,
                    cost_usd=e.cost_usd,
                    cost_source=e.cost_source,
                    pricing_revision=e.pricing_revision,
                    input_tokens=e.input_tokens,
                    output_tokens=e.output_tokens,
                    reasoning_tokens=e.reasoning_tokens,
                    cache_read_tokens=e.cache_read_tokens,
                    cache_write_tokens=e.cache_write_tokens,
                    detail=e.detail,
                )
            )


def cost_events_from_usage(
    *, consumer: str, provider: str, model: str, usage: TokenUsage | None
) -> list[CostEvent]:
    """One bounded call's normalized usage → a ledger event.

    No provider reports money on this transport, so cost is computed from the rate
    card when one covers the model and left NULL (``cost_source="unknown"``) when none
    does. That null is the honest answer, not a gap: the tokens are stored, the buckets
    are disjoint by construction (see ``traen.llm.events``), and the raw provider
    payload rides in ``detail`` — so the row can be priced later without being
    re-measured.
    """
    if usage is None:
        return []
    cost, source, revision = _priced(
        provider,
        model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
    )
    return [
        CostEvent(
            consumer=consumer,
            provider=provider,
            model=model,
            cost_usd=cost,
            cost_source=source,
            pricing_revision=revision,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            detail=usage.detail,
        )
    ]


async def tracked_message(
    *,
    consumer: str,
    subject: str,
    model_ref: str,
    effort: str,
    system: str,
    prompt: str,
    output_format,
    max_tokens: int,
    client=None,
    ledger_writer=None,
):
    """The accounted bounded call: one request, a schema, no agent harness.

    ``model_ref`` is provider-qualified (``"anthropic:claude-sonnet-5"``); this
    resolves it and drives whichever driver serves it. Both providers do the same
    thing natively — hand the SDK a Pydantic class, generation is constrained to its
    schema, a validated instance comes back — so the caller reads
    ``result.parsed`` and never sees a difference, or any JSON to extract.

    ``client`` is injected in tests so the whole path is exercised without a key or a
    token; ``ledger_writer`` replaces :func:`record_cost_events`, as for ``tracked_turn``. The
    ledger write is best-effort in its own transaction: accounting must never cost an athlete
    their result.
    """
    if not _CONSUMER_RE.fullmatch(consumer):
        raise ValueError(f"consumer must look like '<surface>:<variant>', got {consumer!r}")

    from traen.llm.drivers import StructuredSpec, get_structured_driver
    from traen.llm.models import Effort, resolve_structured

    spec_model = resolve_structured(model_ref, effort, max_tokens)
    driver = get_structured_driver(spec_model.provider)
    result = await driver.parse(
        StructuredSpec(
            model=spec_model,
            effort=Effort(effort),
            system=system,
            prompt=prompt,
            output_format=output_format,
            max_tokens=max_tokens,
            # Calls that share a consumer share their system prompt.
            cache_group=consumer,
        ),
        client=client,
    )
    await _account(consumer=consumer, subject=subject, spec_model=spec_model, result=result,
                   ledger_writer=ledger_writer)
    return result


async def _account(*, consumer: str, subject: str, spec_model, result, ledger_writer) -> None:
    """Price one request's usage and record it, best-effort: the shared tail of both verbs.

    ``ledger_writer`` takes ``(subject=..., events=...)``; None is :func:`record_cost_events`, read
    when the call is made (so a test's monkeypatch of the module's writer reaches it).
    """
    # Price and record under the model we ASKED for, not the one the response echoes.
    #
    # This used to pass `result.model` — the provider's own echo — on the reasoning that
    # it names what actually served. The failure mode was invisible while every echo
    # either matched a card or matched none: an unrecognised id priced to
    # `cost_source="unknown"`, which is a visible gap. Meta broke that. Its two Muse
    # tiers are ONE model behind two data licences, and `muse-spark-1.3` is a strict
    # prefix of `muse-spark-1.3-contributor` — so a contributor request whose response
    # echoes the base id (an ordinary provider normalisation) selects the STANDARD card
    # and prices 19.7x high, stamped `computed` as though it were authoritative.
    #
    # The requested ref is also the more correct billing identity: the tier we asked for
    # is the tier we are invoiced under, whatever the response calls itself.
    if result.model and result.model != spec_model.wire_id:
        logger.warning(
            "llm_model_echo_differs",
            requested=spec_model.ref,
            echoed=result.model,
            consumer=consumer,
            note="priced under the requested ref; the provider may have substituted a model",
        )
    writer = ledger_writer or record_cost_events
    try:
        events = cost_events_from_usage(
            consumer=consumer,
            provider=spec_model.provider,
            model=spec_model.wire_id,
            usage=result.usage,
        )
        # Bounded, and cancellable without waiting on the thread. `try/except`
        # alone does not make a ledger write best-effort: an unreachable or
        # lock-contended Postgres does not raise, it BLOCKS, and the athlete's
        # finished result would sit behind it indefinitely. `abandon_on_cancel`
        # lets the timeout actually return rather than joining a stuck thread.
        with anyio.move_on_after(LEDGER_WRITE_TIMEOUT_S) as scope:
            await anyio.to_thread.run_sync(
                lambda: writer(subject=subject, events=events),
                abandon_on_cancel=True,
            )
        if scope.cancelled_caught:
            logger.warning(
                "llm cost accounting timed out; result returned unaccounted",
                consumer=consumer,
                timeout_s=LEDGER_WRITE_TIMEOUT_S,
            )
    except Exception:
        logger.exception("llm cost accounting failed", consumer=consumer)


async def tracked_turn(
    *,
    consumer: str,
    subject: str,
    model_ref: str,
    effort: str,
    system: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
    client=None,
    ledger_writer=None,
):
    """The accounted turn: one Messages API request with tools, the next step of a loop the caller
    drives. Returns the driver's ``TurnResult`` (the content blocks as the API sent them).

    ``model_ref`` and ``effort`` are checked as the bounded call's are (``resolve_structured``: the
    registry's efforts and the non-streaming ``max_tokens`` ceiling), before anything is spent. A
    provider without a turn driver is refused (``get_turn_driver``). ``client`` is injected in tests;
    ``ledger_writer`` replaces :func:`record_cost_events` (an eval that collects its events rather
    than writing them). The ledger write is best-effort, as for ``tracked_message``.
    """
    if not _CONSUMER_RE.fullmatch(consumer):
        raise ValueError(f"consumer must look like '<surface>:<variant>', got {consumer!r}")

    from traen.llm.drivers import TurnSpec, get_turn_driver
    from traen.llm.models import Effort, resolve_structured

    spec_model = resolve_structured(model_ref, effort, max_tokens)
    driver = get_turn_driver(spec_model.provider)
    result = await driver.turn(
        TurnSpec(
            model=spec_model,
            effort=Effort(effort),
            system=system,
            messages=messages,
            tools=tools,
            max_tokens=max_tokens,
            cache_group=consumer,
        ),
        client=client,
    )
    await _account(consumer=consumer, subject=subject, spec_model=spec_model, result=result,
                   ledger_writer=ledger_writer)
    return result


async def tracked_chat(
    *,
    consumer: str,
    subject: str,
    model_ref: str,
    effort: str,
    request: dict,
    betas: tuple[str, ...] = (),
    on_event,
    stop,
    client=None,
    ledger_writer=None,
):
    """The accounted chat request: ONE streamed Messages API request the coach chat wrote whole
    (``traen.chat.request``, ``traen.chat.check.check_request``). Returns the driver's ``ChatResult``;
    raises ``ChatCallFailed`` when the request did not finish.

    ``model_ref`` and ``effort`` are checked against the registry before anything is spent; the output
    ceiling is not, since the request streams (``ANTHROPIC_NONSTREAMING_MAX_TOKENS`` binds a bounded call
    only). ``on_event`` is awaited with each event the driver hands over; ``stop`` is an ``asyncio.Event``
    the caller sets to end the stream. ``client`` is injected in tests; ``ledger_writer`` as for
    ``tracked_turn``. A request that fails after the provider reported usage is recorded with that usage
    before ``ChatCallFailed`` is raised.
    """
    if not _CONSUMER_RE.fullmatch(consumer):
        raise ValueError(f"consumer must look like '<surface>:<variant>', got {consumer!r}")

    from traen.llm.drivers import ChatSpec, get_chat_driver
    from traen.llm.models import Effort, EffortNotSupportedError, resolve

    spec_model = resolve(model_ref)
    if Effort(effort) not in spec_model.structured_efforts:
        raise EffortNotSupportedError(f"{model_ref} does not take effort {effort!r}")
    from traen.llm.drivers import ChatCallFailed

    driver = get_chat_driver(spec_model.provider)
    try:
        result = await driver.stream(
            ChatSpec(model=spec_model, betas=tuple(betas), request=request), on_event=on_event, stop=stop,
            client=client,
        )
    except ChatCallFailed as exc:
        # A request that failed mid-stream was billed for what it had read: counted, then raised.
        if exc.usage is not None:
            await _account(consumer=consumer, subject=subject, spec_model=spec_model,
                           result=_Unfinished(usage=exc.usage, model=None), ledger_writer=ledger_writer)
        raise
    await _account(consumer=consumer, subject=subject, spec_model=spec_model, result=result,
                   ledger_writer=ledger_writer)
    return result


class _Unfinished(NamedTuple):
    """What ``_account`` reads of a request that failed mid-stream: its usage so far."""

    usage: Any
    model: str | None
