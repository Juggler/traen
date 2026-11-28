"""Rate cards — the only place a price appears, and the reason a null is honest.

The ledger once left ``cost_usd`` null on the grounds that "a price table hardcoded
here would go stale silently, which is worse than a null we can compute from". That is
right, and this module is what makes computing from it possible
without inheriting the failure mode: **every card carries a ``revision``, the ledger
records which revision priced a row, and only prices actually verified on a date are
encoded.** A model with no card records ``cost_source="unknown"`` — a visible gap
rather than a guessed number.

**A model does not have one price.** GPT-5.6 charges 2x input and 1.5x output for the
*full request* once it exceeds 272 000 input tokens — a per-request threshold applied
retroactively to the whole request, not marginally. So a card is a list of tiers keyed
on the request's input size, and cost is computed **per request**, never from a run's
aggregate token count: a run totalling 300 k input across four requests crossed no
threshold, and a flat multiplication would say it did.

**Token-bucket convention: the buckets are DISJOINT.** ``input_tokens`` counts
*uncached* input only; cache reads and cache writes are their own buckets. That is
Anthropic's native shape and what ``llm_cost_events`` already stores. OpenAI reports
``cached_tokens`` as a *subset* of ``input_tokens``, so its driver must subtract before
handing usage here — getting that wrong does not raise, it just misprices every row.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

OPENAI_REVISION = "openai-2026-08-10"

# Anthropic's cards were withheld until the prices could be verified on a date. They now
# are, and by a stronger method than reading a page: each card below **reproduces the
# provider's own reported `total_cost_usd`** on real production ledger rows to four
# decimal places (the provenance rows in tests/traen/llm/test_models_and_pricing.py). A card
# that re-derives the invoice is not a guess about the invoice.
#
# They price the bounded `messages.parse` calls, which report tokens only.
ANTHROPIC_REVISION = "anthropic-2026-08-11"

# Claude Haiku 5.5 (WP45's shoe pick), a card of its own: 0.10 / 0.50 USD per million tokens read from the
# pricing page on 2026-11-16 (`wiki/agent-patterns.md` E-A46), NOT reproduced from an invoice as the cards above
# were — no Haiku 5.5 run had been billed when it was written. Its two cache rates are the 0.1x / 1.25x multiples
# derived as for every Anthropic card, not read. The page quotes the rate "up to 100k input"; a shoe-pick request
# is about 1k tokens, and no rate above that line is encoded (an Anthropic card is single-tier).
ANTHROPIC_HAIKU_5_5_REVISION = "anthropic-2026-11-16"

# Claude Sonnet 5.5 (the shoe pick's thinking arm, WP46 tuning round 3): 2 / 10 USD per million tokens and a cache
# read at 0.10, "priced at 0.05x", read from the pricing page on 2026-11-17 (E-A71), not from an invoice. The
# cache write is the 1.25x multiple of every Anthropic card, derived, not read.
ANTHROPIC_5_5_REVISION = "anthropic-2026-11-17"

# Claude Sonnet 5, re-carded at 2 / 10 USD per million tokens (cache read 0.20, the 0.1x multiple; a 5-minute
# write 2.50, the 1.25x one), read from platform.claude.com/docs/en/about-claude/pricing on 2026-11-21. Its
# footnote: the 2 / 10 announced at launch as introductory pricing through 2026-08-31 is now the standard price,
# and the increase to 3 / 15 scheduled for 2026-09-01 did not occur. The August card priced it at 3 / 15, the rate
# the Agent SDK's own `total_cost_usd` was computed at (its provenance row reproduced that figure, which is the
# SDK's estimate, not Anthropic's invoice, and is out), so it priced Sonnet 5 1.5x high (issue 829). Page-read, as
# the two 5.5 cards are; rows the August card priced keep its revision and can be re-priced.
ANTHROPIC_SONNET_5_REVISION = "anthropic-2026-11-21"


class RateTier(BaseModel):
    """USD per 1M tokens, for requests whose total input is at least ``min_input_tokens``."""

    model_config = ConfigDict(frozen=True)

    min_input_tokens: int = 0
    input: float = Field(ge=0)  # uncached input
    cached_input: float = Field(ge=0)  # cache reads
    cache_write: float = Field(ge=0)  # cache writes (a premium on both providers)
    output: float = Field(ge=0)  # includes reasoning tokens — both providers bill them as output


class RateCard(BaseModel):
    """One model's rates as of one date, stamped so a row can be re-priced later."""

    model_config = ConfigDict(frozen=True)

    model_ref: str
    revision: str
    effective_from: str  # ISO date the rates were read from the provider's own docs
    tiers: tuple[RateTier, ...]

    def tier_for(self, total_input_tokens: int) -> RateTier:
        """The tier a request of this input size is billed at (highest matching floor)."""
        best = self.tiers[0]
        for tier in self.tiers:
            if total_input_tokens >= tier.min_input_tokens and tier.min_input_tokens >= best.min_input_tokens:
                best = tier
        return best


# GPT-5.6, read from developers.openai.com/api/docs/pricing on 2026-08-10.
#
# The >272k tier is "2x input and 1.5x output for the full request". The docs do not
# state separate cached-input / cache-write rates for that tier, so this card applies
# the input multiplier (2x) to both. **That is an assumption, not a quoted rate** — it
# is recorded here rather than hidden because `pricing_revision` on every ledger row is
# precisely what lets it be corrected later without losing the tokens it priced.
_HIGH_INPUT_FLOOR = 272_000


def _gpt56(wire_id: str, *, inp: float, cached: float, write: float, out: float) -> RateCard:
    return RateCard(
        model_ref=f"openai:{wire_id}",
        revision=OPENAI_REVISION,
        effective_from="2026-08-10",
        tiers=(
            RateTier(min_input_tokens=0, input=inp, cached_input=cached, cache_write=write, output=out),
            RateTier(
                min_input_tokens=_HIGH_INPUT_FLOOR,
                input=inp * 2,
                cached_input=cached * 2,
                cache_write=write * 2,
                output=out * 1.5,
            ),
        ),
    )


# Anthropic, 2026-08-11. Only `input` and `output` are quoted per model; the two cache
# rates are fixed multiples of input — 0.1x for a read, 1.25x for a write — so they are
# derived rather than retyped, which is how a transcription error gets designed out.
#
# **The 1.25x write premium is the 5-minute TTL.** A 1-hour cache write bills at 2x, so a
# caller that starts passing `ttl="1h"` needs a second tier here, not a silent misprice.
#
# There is no long-context tier: Anthropic serves its 1M window at standard rates, which
# is the substantive difference from the GPT-5.6 cards above and the reason this helper
# takes no floor.
def _anthropic(
    wire_id: str, *, inp: float, out: float, revision: str = ANTHROPIC_REVISION, effective_from: str = "2026-08-11",
    cache_read: float = 0.1,
) -> RateCard:
    return RateCard(
        model_ref=f"anthropic:{wire_id}",
        revision=revision,
        effective_from=effective_from,
        tiers=(
            RateTier(
                min_input_tokens=0,
                input=inp,
                cached_input=inp * cache_read,
                cache_write=inp * 1.25,
                output=out,
            ),
        ),
    )


# Meta, read from developer.meta.com and OpenRouter's Muse Spark pages on 2026-09-03.
#
# Two things make this card shape differ from both of the above, and both are recorded
# because getting either wrong misprices silently rather than loudly:
#
# 1. **No cache-write premium.** Meta's caching is fully automatic — no `cache_control`,
#    no breakpoints, no separate write bucket, and nothing in the docs charges for
#    populating a prefix. So `cache_write` is set to the INPUT rate: a written token was
#    billed once, as ordinary input. It is not zero — zero would say the tokens were
#    free — and traen's disjoint-bucket convention needs a rate for a bucket the driver
#    can still populate if Meta ever reports one.
#
# 2. **No long-context tier.** GPT-5.6 doubles input above 272k; Anthropic serves its 1M
#    window flat. Meta documents no threshold either way, so this card is single-tier —
#    an ASSUMPTION, and the one most likely to be wrong on a provider whose window is
#    1,048,576 tokens. It is recorded here rather than hidden because `pricing_revision`
#    on every row is what lets it be corrected later without losing the tokens it priced.
META_REVISION = "meta-2026-09-03"


def _muse(wire_id: str, *, inp: float, cached: float, out: float) -> RateCard:
    return RateCard(
        model_ref=f"meta:{wire_id}",
        revision=META_REVISION,
        effective_from="2026-09-03",
        tiers=(
            RateTier(
                min_input_tokens=0, input=inp, cached_input=cached, cache_write=inp, output=out
            ),
        ),
    )


CARDS: dict[str, RateCard] = {
    card.model_ref: card
    for card in (
        _gpt56("gpt-5.6-sol", inp=5.00, cached=0.50, write=6.25, out=30.00),
        _gpt56("gpt-5.6-terra", inp=2.00, cached=0.20, write=2.50, out=12.00),
        _gpt56("gpt-5.6-luna", inp=0.20, cached=0.02, write=0.25, out=1.20),
        _anthropic("claude-opus-5", inp=5.00, out=25.00),
        _anthropic("claude-sonnet-5", inp=2.00, out=10.00,
                   revision=ANTHROPIC_SONNET_5_REVISION, effective_from="2026-11-21"),
        _anthropic("claude-haiku-4-5-20251001", inp=1.00, out=5.00),
        _anthropic("claude-haiku-5-5", inp=0.10, out=0.50,
                   revision=ANTHROPIC_HAIKU_5_5_REVISION, effective_from="2026-11-16"),
        _anthropic("claude-sonnet-5-5", inp=2.00, out=10.00, cache_read=0.05,
                   revision=ANTHROPIC_5_5_REVISION, effective_from="2026-11-17"),
        # The tiers differ ONLY in price — same model, same window, same ladder. The
        # ~15x gap between them is the price of the training licence, nothing else.
        _muse("muse-spark-1.3", inp=1.25, cached=0.15, out=4.25),
        _muse("muse-spark-1.3-contributor", inp=0.10, cached=0.002, out=0.20),
    )
}

_PER_MILLION = 1_000_000


class PricedRequest(BaseModel):
    """What one request cost, and which card said so."""

    model_config = ConfigDict(frozen=True)

    cost_usd: float
    pricing_revision: str


def price_request(
    model_ref: str,
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
) -> PricedRequest | None:
    """Price ONE request's disjoint token buckets. ``None`` when no card covers the model.

    Callers must pass a single request's usage, not a run's aggregate — the tier
    threshold is per request (see the module docstring). A run is priced by summing the
    results of pricing each of its requests.
    """
    card = CARDS.get(model_ref)
    if card is None:
        return None
    uncached = input_tokens or 0
    cached = cache_read_tokens or 0
    written = cache_write_tokens or 0
    produced = output_tokens or 0
    # The threshold is on the REQUEST's input size, so every input bucket counts: a
    # cache read and a cache write are both tokens the model was handed. Counting only
    # the uncached share would let a long cached prefix slip under the boundary and be
    # billed at the wrong tier.
    tier = card.tier_for(uncached + cached + written)
    total = (
        uncached * tier.input
        + cached * tier.cached_input
        + written * tier.cache_write
        + produced * tier.output
    ) / _PER_MILLION
    return PricedRequest(cost_usd=round(total, 6), pricing_revision=card.revision)
