"""traen's own vocabulary for what a model call reports back: its token usage.

**The buckets in :class:`TokenUsage` are DISJOINT, and that is a decision, not a
description.** ``input_tokens`` counts *uncached* input only; cache reads and cache
writes are their own buckets that do not overlap it. Anthropic reports usage in exactly
this shape and ``llm_cost_events`` already stores it, so this is the incumbent
convention rather than a new one. OpenAI reports differently — ``input_tokens`` there
is the TOTAL, with cached and cache-write as subsets — so its driver subtracts before
constructing this object. Getting that wrong does not raise; it silently misprices
every row, which is why each driver also stores the provider's raw usage in ``detail``:
a re-pricing can always go back to what the provider actually said.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class TokenUsage(BaseModel):
    """One request's (or one run's) token counts, in traen's disjoint-bucket convention."""

    model_config = ConfigDict(frozen=True)

    input_tokens: int | None = None  # UNCACHED input only
    output_tokens: int | None = None  # includes reasoning tokens (both providers bill them here)
    reasoning_tokens: int | None = None  # the reasoning share of output, when the provider splits it
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    # The provider's own numbers: one request's usage payload verbatim. The escape hatch that
    # makes every normalisation above reversible — including the bucket arithmetic.
    detail: dict | None = None


