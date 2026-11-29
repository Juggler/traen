"""The registry and the rate cards — selection that fails early, prices that stay honest."""

from __future__ import annotations

import pytest

from traen.llm import pricing
from traen.llm.models import (
    ANTHROPIC_NONSTREAMING_MAX_TOKENS,
    REGISTRY,
    Effort,
    EffortNotSupportedError,
    MaxTokensNotSupportedError,
    Provider,
    UnknownModelError,
    resolve,
    resolve_structured,
)


def test_refs_must_be_provider_qualified():
    """No bare-id fallback. A bare id resolved through a default provider is the same
    two-sources-of-truth bug the qualified ref exists to remove, and the repo's own
    rule is that there are no compatibility shims."""
    with pytest.raises(UnknownModelError) as exc:
        resolve("claude-opus-5")
    assert "not provider-qualified" in str(exc.value)
    assert "anthropic:claude-opus-5" in str(exc.value)  # the message carries the fix


def test_unknown_model_lists_what_is_registered():
    with pytest.raises(UnknownModelError) as exc:
        resolve("openai:gpt-does-not-exist")
    assert "anthropic:claude-opus-5" in str(exc.value)


def test_wire_id_is_the_bare_name():
    spec = resolve("openai:gpt-5.6-sol")
    assert spec.provider == Provider.OPENAI
    assert spec.wire_id == "gpt-5.6-sol"  # what actually goes on the wire
    assert spec.ref == "openai:gpt-5.6-sol"  # what config and the trace carry


def test_structured_anthropic_accepts_only_none():
    """The Anthropic structured driver renders exactly one thing (thinking disabled).
    The set and the driver move together — widening this means teaching the driver a
    thinking budget first."""
    assert resolve_structured("anthropic:claude-sonnet-5", "none").wire_id == "claude-sonnet-5"
    with pytest.raises(EffortNotSupportedError) as exc:
        resolve_structured("anthropic:claude-sonnet-5", "high")
    assert "structured transport" in str(exc.value)


def test_structured_openai_accepts_every_rung_it_is_known_to_serve():
    """Every rung OpenAI documents — enumerated, not `for effort in Effort`.

    It WAS the latter, back when `Effort` was exactly OpenAI's ladder. Meta's `minimal`
    broke that equivalence, and the loop form would have silently asserted OpenAI serves
    a rung nobody verified on gpt-5.6. The enumeration is the point: a rung added for
    one vendor must be claimed for another deliberately.
    """
    for effort in (Effort.NONE, Effort.LOW, Effort.MEDIUM, Effort.HIGH, Effort.XHIGH, Effort.MAX):
        assert resolve_structured("openai:gpt-5.6-luna", effort.value)
    with pytest.raises(EffortNotSupportedError):
        resolve_structured("openai:gpt-5.6-luna", "minimal")


def test_unknown_effort_is_rejected_by_name():
    with pytest.raises(EffortNotSupportedError) as exc:
        resolve_structured("anthropic:claude-opus-5", "turbo")
    assert "turbo" in str(exc.value)


def test_meta_structured_refuses_max_because_muse_has_no_such_rung():
    """`max` is not a rung Muse Spark serves — it is not "expensive", it does not exist.

    This is the check that turns `swim_parse_effort="max"` on a Meta ref into a
    settings-construction failure instead of an HTTP 400 after the athlete logged a swim.
    """
    for ref in ("meta:muse-spark-1.3", "meta:muse-spark-1.3-contributor"):
        with pytest.raises(EffortNotSupportedError) as exc:
            resolve_structured(ref, "max")
        assert "xhigh" in str(exc.value)  # the message names what IS available
        assert resolve_structured(ref, "xhigh").ref == ref


def test_every_registered_ref_matches_its_provider_and_wire_id():
    for ref, spec in REGISTRY.items():
        assert ref == f"{spec.provider}:{spec.wire_id}"


# ── pricing ──────────────────────────────────────────────────────────────────


def test_price_is_none_when_no_card_covers_the_model():
    """A model with no card prices to None — a visible gap, never a guessed number.

    This used to be demonstrated with `anthropic:claude-sonnet-5`, back when Anthropic
    had no cards at all. It has one now (read from the pricing page), so the example
    moved to a ref that genuinely has no card. The rule under test is unchanged and is
    the reason the cards are dated and stamped: an unpriced row stays re-pricable,
    a wrongly-priced one does not announce itself.
    """
    assert pricing.price_request(
        "anthropic:claude-model-with-no-card", input_tokens=1000, output_tokens=100
    ) is None


def test_standard_tier_prices_each_bucket_at_its_own_rate():
    # 100k of each bucket → 200k total input, comfortably under the 272k tier boundary.
    priced = pricing.price_request(
        "openai:gpt-5.6-terra",
        input_tokens=100_000,
        output_tokens=100_000,
        cache_read_tokens=50_000,
        cache_write_tokens=50_000,
    )
    expected = (100_000 * 2.00 + 100_000 * 12.00 + 50_000 * 0.20 + 50_000 * 2.50) / 1e6
    assert priced.cost_usd == pytest.approx(expected)
    assert priced.pricing_revision == pricing.OPENAI_REVISION


def test_the_tier_threshold_counts_every_input_bucket():
    """A cache read and a cache write are both tokens the model was handed. Counting
    only the uncached share would let a long cached prefix — a long prompt or a long tool
    list — slip under the boundary and bill at the wrong tier."""
    card = pricing.CARDS["openai:gpt-5.6-terra"]
    assert card.tier_for(271_999).min_input_tokens == 0
    assert card.tier_for(272_000).min_input_tokens == 272_000
    # 200k uncached alone is standard tier; the same request with 100k of cache reads
    # crosses the boundary and reprices the whole thing.
    standard = pricing.price_request("openai:gpt-5.6-terra", input_tokens=200_000, output_tokens=0)
    crossed = pricing.price_request(
        "openai:gpt-5.6-terra", input_tokens=200_000, output_tokens=0, cache_write_tokens=100_000
    )
    assert standard.cost_usd == pytest.approx(200_000 * 2.00 / 1e6)
    assert crossed.cost_usd == pytest.approx((200_000 * 4.00 + 100_000 * 5.00) / 1e6)


def test_the_high_input_tier_reprices_the_WHOLE_request():
    """Above 272k input tokens GPT-5.6 charges 2x input and 1.5x output for the full
    request — retroactively, not marginally. A flat four-number price cannot express
    that, which is why the card is a list of tiers."""
    under = pricing.price_request(
        "openai:gpt-5.6-terra", input_tokens=272_000 - 1, output_tokens=1_000
    )
    over = pricing.price_request("openai:gpt-5.6-terra", input_tokens=272_000, output_tokens=1_000)
    assert over.cost_usd > under.cost_usd * 1.9  # the whole request repriced, not the excess
    # 272_000 * 4.00/1M + 1_000 * 18.00/1M
    assert over.cost_usd == pytest.approx(272_000 * 4.00 / 1e6 + 1_000 * 18.00 / 1e6)


def test_missing_buckets_are_treated_as_zero_not_as_an_error():
    priced = pricing.price_request("openai:gpt-5.6-sol", input_tokens=None, output_tokens=1_000)
    assert priced.cost_usd == pytest.approx(1_000 * 30.00 / 1e6)


def test_every_card_covers_a_registered_model():
    for ref in pricing.CARDS:
        assert ref in REGISTRY, f"rate card for an unregistered model: {ref}"


#: Each row is (model, one production run's disjoint buckets, the USD the provider itself reported
#: for it): the checks that justify the August Anthropic cards, runs of the in-app agents (deleted
#: 2026-10-29) as their consumer labels named them.
ANTHROPIC_PROVENANCE: tuple[tuple[str, int, int, int, int, float], ...] = (
    # model, uncached, cache_read, cache_write, output, provider-reported USD
    ("anthropic:claude-opus-5", 17, 462_208, 66_298, 13_309, 0.9783),  # routine:daily
    ("anthropic:claude-opus-5", 42, 2_273_275, 184_588, 67_797, 3.9854),  # routine:weekly
    ("anthropic:claude-haiku-4-5-20251001", 4_436, 0, 0, 18, 0.0045),  # chat:chat
)


def test_anthropic_cards_reproduce_the_providers_own_reported_cost():
    """The Anthropic rates are justified by re-deriving real invoices, not by a doc read.

    Each row is one production run's disjoint buckets plus the `total_cost_usd` the Agent
    SDK reported for it. If a rate is edited and these stop matching, the card no longer
    describes what Anthropic actually bills — which is the whole failure mode the
    revision-stamped card design exists to prevent.
    """
    for ref, uncached, cache_read, cache_write, output, reported in ANTHROPIC_PROVENANCE:
        priced = pricing.price_request(
            ref,
            input_tokens=uncached,
            output_tokens=output,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )
        assert priced is not None, f"no card for {ref}"
        # 1e-4 because the reported figures are themselves rounded to four decimals.
        assert priced.cost_usd == pytest.approx(reported, abs=1e-4), ref


def test_anthropic_cache_rates_are_derived_from_input_not_typed_separately():
    """0.1x read / 1.25x write is Anthropic's published structure, so encode it once."""
    for ref, card in pricing.CARDS.items():
        if not ref.startswith("anthropic:"):
            continue
        tier = card.tiers[0]
        # Sonnet 5.5's cache hits are priced at 0.05x (E-A71); every other card is 0.1x.
        read = 0.05 if ref == "anthropic:claude-sonnet-5-5" else 0.1
        assert tier.cached_input == pytest.approx(tier.input * read), ref
        assert tier.cache_write == pytest.approx(tier.input * 1.25), ref


def test_anthropic_has_no_long_context_tier():
    """Anthropic serves its 1M window at standard rates — a second tier would misprice.

    The GPT-5.6 cards carry a >272k tier; conflating the two providers' shapes is the
    mistake this pins down.
    """
    for ref, card in pricing.CARDS.items():
        if ref.startswith("anthropic:"):
            assert len(card.tiers) == 1, f"{ref} grew a tier Anthropic does not charge"
            assert card.tiers[0].min_input_tokens == 0


# ── Meta / Muse Spark ────────────────────────────────────────────────────────


def test_meta_models_carry_their_own_host_and_key():
    """The ref selects the model AND where the request goes AND what pays for it.

    Three facts in one field is the whole reason Meta needed no new driver: the
    Responses driver reads the host and the credential off the spec, so it cannot send
    an OpenAI key to Meta's host or vice versa.
    """
    for ref in ("meta:muse-spark-1.3", "meta:muse-spark-1.3-contributor"):
        spec = resolve(ref)
        assert spec.provider == Provider.META
        assert spec.base_url == "https://api.meta.ai/v1"
        assert spec.api_key_env == "MODEL_API_KEY"

    # And the two originals are untouched by the field's arrival.
    assert resolve("openai:gpt-5.6-sol").base_url is None
    assert resolve("openai:gpt-5.6-sol").api_key_env == "OPENAI_API_KEY"
    # Anthropic resolves auth from four possible variables, so it names none of them.
    assert resolve("anthropic:claude-opus-5").api_key_env is None


def test_meta_structured_refuses_none():
    """An explicit `none` override fails at boot instead of returning a provider 400."""
    with pytest.raises(EffortNotSupportedError):
        resolve_structured("meta:muse-spark-1.3", "none")
    assert resolve_structured("meta:muse-spark-1.3", "minimal").wire_id == "muse-spark-1.3"


def test_minimal_is_claimed_for_meta_alone():
    """A rung added for one vendor must not widen anyone else's accepted set."""
    for ref, spec in REGISTRY.items():
        accepts_minimal = Effort.MINIMAL in spec.structured_efforts
        assert accepts_minimal == (spec.provider == Provider.META), ref


def test_muse_tiers_differ_only_in_price():
    """Contributor is the same model behind a training licence, not a smaller model.

    If these ever diverge in capability the registry is lying about what the tier is,
    and the reader most likely to be misled is the one choosing a tier for a surface
    that carries another person's health data.
    """
    std = resolve("meta:muse-spark-1.3")
    contrib = resolve("meta:muse-spark-1.3-contributor")
    assert std.structured_efforts == contrib.structured_efforts
    assert std.base_url == contrib.base_url

    std_tier = pricing.CARDS[std.ref].tiers[0]
    contrib_tier = pricing.CARDS[contrib.ref].tiers[0]
    assert contrib_tier.input < std_tier.input
    assert contrib_tier.cached_input < std_tier.cached_input
    assert contrib_tier.output < std_tier.output


def test_meta_has_no_cache_write_premium_and_no_long_context_tier():
    """Both are departures from the GPT-5.6 card shape, and both are load-bearing.

    Meta's caching is automatic with no separate write charge, so a written token was
    billed once as ordinary input — `cache_write == input`, not zero (zero would claim
    the tokens were free). And Meta documents no >N-token surcharge, so a second tier
    here would invent one; if that assumption is ever corrected, `pricing_revision` on
    every stored row is what makes the correction re-derivable.
    """
    for ref, card in pricing.CARDS.items():
        if not ref.startswith("meta:"):
            continue
        assert len(card.tiers) == 1, f"{ref} grew a tier Meta does not document"
        tier = card.tiers[0]
        assert tier.min_input_tokens == 0
        assert tier.cache_write == pytest.approx(tier.input), ref


def test_muse_contributor_prices_a_real_weekly_profile():
    """The routine profile that justified the whole evaluation, priced end to end.

    Buckets are one production weekly run measured on 2026-08-31 (4.8M cache reads,
    ~740k uncached, ~2k output), which cost $6.16 on gpt-5.6-sol. Pinning the repriced
    figure keeps the decision auditable: if a rate here is ever mistyped, the number
    that moves is the one the tier choice was made on.
    """
    priced = pricing.price_request(
        "meta:muse-spark-1.3-contributor",
        input_tokens=740_000,
        output_tokens=2_000,
        cache_read_tokens=4_800_000,
    )
    assert priced is not None
    # 0.74*0.10 + 4.8*0.002 + 0.002*0.20
    assert priced.cost_usd == pytest.approx(0.0840, abs=1e-4)
    assert priced.pricing_revision == pricing.META_REVISION

    standard = pricing.price_request(
        "meta:muse-spark-1.3",
        input_tokens=740_000,
        output_tokens=2_000,
        cache_read_tokens=4_800_000,
    )
    assert standard is not None
    # 0.74*1.25 + 4.8*0.15 + 0.002*4.25
    assert standard.cost_usd == pytest.approx(1.6535, abs=1e-4)


# ── Claude Haiku 5.5 (WP45's shoe pick) ──────────────────────────────────────


def test_haiku_5_5_is_registered_for_a_bounded_call_with_thinking_off():
    spec = resolve_structured("anthropic:claude-haiku-5-5", "none")
    assert (spec.provider, spec.wire_id) == (Provider.ANTHROPIC, "claude-haiku-5-5")


def test_haiku_5_5_is_carded_at_its_published_price_under_its_own_revision():
    """0.10 / 0.50 USD per million tokens, read from the pricing page on 2026-11-16 (E-A46). The card carries
    its own revision: the August cards were verified against invoices, this one against the page only."""
    card = pricing.CARDS["anthropic:claude-haiku-5-5"]
    assert card.revision == pricing.ANTHROPIC_HAIKU_5_5_REVISION != pricing.ANTHROPIC_REVISION
    assert card.effective_from == "2026-11-16"
    assert (card.tiers[0].input, card.tiers[0].output) == (0.10, 0.50)
    for ref, other in pricing.CARDS.items():
        if ref.startswith("anthropic:") and ref not in (
            "anthropic:claude-haiku-5-5", "anthropic:claude-sonnet-5-5", "anthropic:claude-sonnet-5",
        ):
            assert other.revision == pricing.ANTHROPIC_REVISION, ref
    priced = pricing.price_request("anthropic:claude-haiku-5-5", input_tokens=900, output_tokens=60)
    assert priced.cost_usd == pytest.approx((900 * 0.10 + 60 * 0.50) / 1e6)
    assert priced.pricing_revision == pricing.ANTHROPIC_HAIKU_5_5_REVISION


# ── the 5.5 models with thinking (WP46 tuning round 3; E-A68, E-A71) ─────────


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_haiku_5_5_also_takes_adaptive_thinking_at_each_effort(effort):
    assert resolve_structured("anthropic:claude-haiku-5-5", effort).wire_id == "claude-haiku-5-5"


def test_sonnet_5_5_takes_adaptive_thinking_and_refuses_thinking_off():
    """E-A68: thinking ``disabled`` returns a 400 on Sonnet 5.5, so ``none`` is refused here, at settings
    construction, rather than at the first call."""
    for effort in ("low", "medium", "high", "xhigh", "max"):
        assert resolve_structured("anthropic:claude-sonnet-5-5", effort).wire_id == "claude-sonnet-5-5"
    with pytest.raises(EffortNotSupportedError):
        resolve_structured("anthropic:claude-sonnet-5-5", "none")
    with pytest.raises(EffortNotSupportedError):
        resolve_structured("anthropic:claude-haiku-5-5", "minimal")


def test_the_older_anthropic_models_still_take_thinking_off_only():
    for ref in ("anthropic:claude-opus-5", "anthropic:claude-sonnet-5", "anthropic:claude-haiku-4-5-20251001"):
        assert REGISTRY[ref].structured_efforts == frozenset({Effort.NONE}), ref


def test_sonnet_5_5_is_carded_at_its_published_price_with_cache_hits_at_a_twentieth():
    """E-A71, read 2026-11-17: 2 / 10 USD per million tokens, a cache read at 0.10 (0.05x)."""
    card = pricing.CARDS["anthropic:claude-sonnet-5-5"]
    tier = card.tiers[0]
    assert (tier.input, tier.output, tier.cached_input) == (2.00, 10.00, pytest.approx(0.10))
    assert card.revision == pricing.ANTHROPIC_5_5_REVISION
    priced = pricing.price_request("anthropic:claude-sonnet-5-5", input_tokens=200, output_tokens=300,
                                   cache_read_tokens=3000)
    assert priced.cost_usd == pytest.approx((200 * 2.00 + 300 * 10.00 + 3000 * 0.10) / 1e6)


def test_sonnet_5_is_carded_at_its_standard_price_not_the_increase_that_never_came():
    """Issue 829: the pricing page (read 2026-11-21) makes Sonnet 5's launch price of 2 / 10 USD per million
    tokens its standard one; the 3 / 15 the August card held was a scheduled increase that did not occur."""
    card = pricing.CARDS["anthropic:claude-sonnet-5"]
    tier = card.tiers[0]
    assert (tier.input, tier.output) == (2.00, 10.00)
    assert (tier.cached_input, tier.cache_write) == (pytest.approx(0.20), pytest.approx(2.50))
    assert card.revision == pricing.ANTHROPIC_SONNET_5_REVISION != pricing.ANTHROPIC_REVISION
    assert "anthropic:claude-sonnet-5" not in {row[0] for row in ANTHROPIC_PROVENANCE}
    priced = pricing.price_request("anthropic:claude-sonnet-5", input_tokens=1000, output_tokens=500)
    assert priced.cost_usd == pytest.approx((1000 * 2.00 + 500 * 10.00) / 1e6)


def test_the_anthropic_ceiling_is_the_sdks_own_non_streaming_bound():
    """The driver does not stream, and the SDK refuses a non-streaming call whose ``max_tokens`` implies more
    than ten minutes before any request leaves: the bound the registry carries is that one, to the token."""
    from anthropic import Anthropic

    client = Anthropic(api_key="test-key")
    client._calculate_nonstreaming_timeout(ANTHROPIC_NONSTREAMING_MAX_TOKENS, None)  # accepted
    with pytest.raises(ValueError, match="Streaming is required"):
        client._calculate_nonstreaming_timeout(ANTHROPIC_NONSTREAMING_MAX_TOKENS + 1, None)


def test_an_anthropic_ceiling_past_that_bound_is_refused_and_a_meta_one_is_not():
    """Muse Spark's 128 000 ceiling, kept on an Anthropic ref, failed every call in the SDK as a transport
    failure; the resolver refuses it by name instead. Meta's dialect has no such bound."""
    for ref, effort in (("anthropic:claude-haiku-5-5", "high"), ("anthropic:claude-sonnet-5-5", "high")):
        assert resolve_structured(ref, effort, ANTHROPIC_NONSTREAMING_MAX_TOKENS).ref == ref
        with pytest.raises(MaxTokensNotSupportedError, match="at most max_tokens 21333"):
            resolve_structured(ref, effort, 128_000)
    assert resolve_structured("meta:muse-spark-1.3-contributor", "xhigh", 128_000).max_tokens_limit is None
