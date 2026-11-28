"""The LLM cost ledger — one append-only row per bounded model call.

Every server-side model spend (the swim parse and the shoe pick; older rows hold the
deleted coach chat's and routines') lands here via ``traen/llm/accounting.py`` — the one
sanctioned wrapper around a model call (harness-enforced). The five query dimensions are
plain indexed columns: time (``occurred_at``), consumer (``"swim:parse"``), provider,
model, and athlete (RLS, like every athlete-owned table). Token counts ride along so cost
can be recomputed if the pricing table lags a new model.
"""

from __future__ import annotations

from sqlalchemy import Float, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSONB
from traen.db.identity import AthleteScopedMixin


class LLMCostEvent(AthleteScopedMixin, Base):
    """One bounded call's spend."""

    __tablename__ = "llm_cost_events"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # ce_<hex>
    occurred_at: Mapped[str] = mapped_column(Text, nullable=False, index=True)  # ISO-8601 UTC
    # "<surface>:<variant>" — derived from enums the call sites already validate
    # (e.g. "swim:parse"), never a hand-maintained registry.
    consumer: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    # Who served it — the fifth query dimension. Without this, "what did OpenAI cost
    # us in July" is a LIKE over model strings.
    provider: Mapped[str] = mapped_column(Text, nullable=False, index=True, server_default="anthropic")
    # The bare wire id traen ASKED FOR (e.g. "claude-opus-5" / "gpt-5.6-sol" /
    # "muse-spark-1.3-contributor"), which is also the billing identity: the tier we
    # requested is the tier we are invoiced under, and it is what selects the rate card.
    #
    # This column's comment used to say the opposite — "what actually served … NOT the
    # configured ref" — and the bounded path honoured it by recording the model id the
    # RESPONSE echoed. That was harmless only while a mismatched echo could match no
    # card at all, which prices to `cost_source="unknown"`: a visible gap. Meta ended
    # that. Its two Muse tiers are one model behind two data licences whose ids are
    # prefixes of one another and whose rates differ 12.5x/21.25x/75x, so an ordinary
    # provider normalisation made a contributor request select the STANDARD card and
    # bill 19.7x high, stamped "computed" as though it were authoritative. A confident
    # wrong number is the one outcome this whole ledger is designed to avoid.
    #
    # A genuine substitution is still not lost: `accounting` logs
    # `structured_model_echo_differs` with both ids when the echo disagrees.
    model: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Where cost_usd came from: "computed" (we priced tokens through
    # traen/llm/pricing.py) or "unknown" (no rate card). Older rows may hold
    # "provider" (the deleted agent loop's SDK reported money). A USD figure whose
    # origin is ambiguous is one nobody can trust.
    cost_source: Mapped[str] = mapped_column(Text, nullable=False, server_default="unknown")
    # Which rate table produced a "computed" cost. Without it a recomputation later
    # cannot reproduce the number — and the tiered/dated cards exist precisely so it
    # can be corrected without losing the tokens it priced.
    pricing_revision: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Token buckets are DISJOINT: input_tokens is UNCACHED input only, cache reads and
    # writes are their own buckets. That is Anthropic's native shape; OpenAI reports
    # cached tokens as a SUBSET of input, so its driver subtracts before recording.
    # Getting this wrong does not raise — it silently misprices every row.
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Billed within output_tokens by both providers; columned separately because
    # OpenAI reports it and Anthropic folds it in, and the two are only comparable
    # when the split is visible.
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The deleted agent loop's SDK session id, on older rows. Nothing writes or reads
    # it now (``accounting.CostEvent`` has no session id).
    session_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The provider's raw usage payload (``TokenUsage.detail``) — preserves any field
    # not columned above.
    detail: Mapped[dict | None] = mapped_column(NullableJSONB, nullable=True)
