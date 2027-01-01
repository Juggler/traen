"""The chat's requests, written whole: a turn's next request and a compaction request.

**The prefix.** The render order is tools, system, messages. The tools and the system prompt are the epoch's,
frozen, the system block carrying a 1-hour cache breakpoint; then the epoch's summary block, first, as an
assistant message of its own, and the latest messages before it in words only (``kept``, the epoch's too); then
every stored message of the epoch, verbatim, oldest first; and a top-level
``cache_control`` (automatic caching, 1 hour) puts the last breakpoint on the newest block. Nothing volatile sits
above the newest message (the clock line is a message), so two consecutive requests are byte-identical up to the
older one's end (``tests/traen/chat/test_request.py``) and each reads the cache the last wrote.

**The settings.** Adaptive thinking (the chat's Opus models cannot turn it off) at the epoch's effort, its
progress notes shown (``display: "updates"``), and a thinking block that fails the history check dropped rather
than refused (``block_binding``): the history is append-only, so a drop marks a bug or a planned change of prompt,
never a normal turn. Server-side fallback on a refusal (``fallbacks: "default"``). A request the API refuses outright
(a 400) is sent again once in :data:`PLAIN` form, without those three, and the chat stays plain for the rest of
the process (``traen.chat.runtime``): a beta that went away must not stop the coach.

**Compaction** (``compaction: {"type": "summarize", "instructions": ...}``, beta ``compact-2026-09-04``) carries
exactly the messages it summarizes, under the conversation's own system prompt, tools and thinking: its reply is
one ``compaction`` block, adopted by the next epoch (``traen.chat.compaction``).
"""

from __future__ import annotations

from typing import Any

from traen.chat.prompt import SUMMARY_INSTRUCTIONS
from traen.db.coach_chat_models import CoachEpoch, CoachMessage

CACHE = {"type": "ephemeral", "ttl": "1h"}
COMPACT_BETA = "compact-2026-09-04"
FULL_BETAS = (COMPACT_BETA, "thinking-display-updates-2026-08-18", "server-side-fallback-2026-07-01",
              "thinking-binding-controls-2026-08-01")
PLAIN_BETAS = (COMPACT_BETA,)
FULL, PLAIN = "full", "plain"
#: Room for a summary (and the thinking before it).
COMPACT_MAX_TOKENS = 32_000


def wire_messages(epoch: CoachEpoch, rows: list[CoachMessage]) -> list[dict[str, Any]]:
    """The epoch's summary block and the messages it keeps word for word (when it has them), then each stored message as
    it was sent."""
    messages: list[dict[str, Any]] = []
    if epoch.summary:
        messages.append({"role": "assistant", "content": [epoch.summary]})
    if epoch.kept:
        messages.append({"role": "user", "content": [{"type": "text", "text": epoch.kept}]})
    messages.extend({"role": row.role, "content": row.content} for row in rows)
    return messages


def _thinking(form: str) -> dict[str, Any]:
    if form == PLAIN:
        return {"type": "adaptive"}
    return {"type": "adaptive", "display": "updates", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}


def _base(epoch: CoachEpoch, messages: list[dict[str, Any]], *, max_tokens: int, form: str) -> dict[str, Any]:
    request: dict[str, Any] = {
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": epoch.system_prompt, "cache_control": CACHE}],
        "messages": messages,
        "thinking": _thinking(form),
        "output_config": {"effort": epoch.effort},
        "cache_control": CACHE,
    }
    if epoch.tools:
        request["tools"] = epoch.tools
    return request


def turn_request(epoch: CoachEpoch, rows: list[CoachMessage], *, max_tokens: int,
                 form: str = FULL) -> tuple[dict[str, Any], tuple[str, ...]]:
    """The next request of a turn, and its beta names."""
    request = _base(epoch, wire_messages(epoch, rows), max_tokens=max_tokens, form=form)
    if form == FULL:
        request["fallbacks"] = "default"
    return request, FULL_BETAS if form == FULL else PLAIN_BETAS


def compaction_request(epoch: CoachEpoch, rows: list[CoachMessage], *,
                       form: str = FULL) -> tuple[dict[str, Any], tuple[str, ...]]:
    """A request that summarizes the epoch's summary and ``rows`` (a prefix of its messages)."""
    request = _base(epoch, wire_messages(epoch, rows), max_tokens=COMPACT_MAX_TOKENS, form=form)
    request["compaction"] = {"type": "summarize", "instructions": SUMMARY_INSTRUCTIONS}
    betas = tuple(b for b in (FULL_BETAS if form == FULL else PLAIN_BETAS) if b != "server-side-fallback-2026-07-01")
    return request, betas


def context_tokens(usage: dict[str, Any] | None) -> int:
    """How large a request's context was, from its stored usage: everything it read and wrote."""
    if not usage:
        return 0
    return sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_tokens", "cache_write_tokens",
                                                "output_tokens"))
