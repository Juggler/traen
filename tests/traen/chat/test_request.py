"""The chat's requests, written whole (``traen.chat.request``): two consecutive requests of one epoch are
byte-identical up to the older one's end, so each reads the cache the last wrote; nothing volatile sits above the
newest message; the summary comes first; the plain form drops the three betas it can live without.
"""

from __future__ import annotations

import json

from traen.chat.request import (
    CACHE,
    FULL,
    PLAIN,
    compaction_request,
    context_tokens,
    turn_request,
)
from traen.db.coach_chat_models import CoachEpoch, CoachMessage

EPOCH = CoachEpoch(model="anthropic:claude-opus-5-5", effort="high", system_prompt="You coach.",
                   tools=[{"name": "plan_brief", "description": "d", "input_schema": {"type": "object"}}],
                   release="r1", summary=None, first_seq=1)


def _rows() -> list[CoachMessage]:
    content = [
        ("user", "athlete", [{"type": "text", "text": "How was my week?"}]),
        ("system", "clock", "Now: Saturday 2026-12-19, 09:00 (UTC). This is the athlete's first message here."),
        ("assistant", "reply", [{"type": "thinking", "thinking": "", "signature": "s"},
                                {"type": "tool_use", "id": "t1", "name": "plan_brief", "input": {}}]),
        ("user", "results", [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}]),
        ("assistant", "reply", [{"type": "text", "text": "A good week."}]),
        ("user", "athlete", [{"type": "text", "text": "Tomorrow?"}]),
        ("system", "clock", "Now: Saturday 2026-12-19, 16:00 (UTC). Previous message: today 09:00, 7 h ago."),
    ]
    return [CoachMessage(seq=i + 1, role=role, kind=kind, content=c) for i, (role, kind, c) in enumerate(content)]


def _bytes(request: dict) -> str:
    return json.dumps(request, sort_keys=False)


def test_each_request_extends_the_one_before_byte_for_byte():
    rows = _rows()
    earlier, _ = turn_request(EPOCH, rows[:4], max_tokens=64_000)
    later, _ = turn_request(EPOCH, rows, max_tokens=64_000)
    for key in ("system", "tools", "thinking", "output_config", "cache_control", "fallbacks"):
        assert _bytes(earlier[key]) == _bytes(later[key]), key
    assert _bytes(later["messages"][:4]) == _bytes(earlier["messages"])
    assert "cache_control" not in json.dumps(later["messages"])  # the last breakpoint is the top-level one
    assert later["system"][0]["cache_control"] == CACHE and later["cache_control"] == CACHE


def test_the_summary_comes_first_as_an_assistant_message():
    epoch = CoachEpoch(**{c: getattr(EPOCH, c) for c in ("model", "effort", "system_prompt", "tools", "release")},
                       summary={"type": "compaction", "content": "Earlier: a spring marathon."}, first_seq=6)
    request, _ = turn_request(epoch, _rows()[5:], max_tokens=64_000)
    assert request["messages"][0] == {"role": "assistant", "content": [
        {"type": "compaction", "content": "Earlier: a spring marathon."}]}
    assert [m["role"] for m in request["messages"][1:]] == ["user", "system"]


def test_the_plain_form_and_the_compaction_request():
    plain, betas = turn_request(EPOCH, _rows(), max_tokens=64_000, form=PLAIN)
    assert betas == ("compact-2026-09-04",) and plain["thinking"] == {"type": "adaptive"} and "fallbacks" not in plain
    summarize, betas = compaction_request(EPOCH, _rows()[:5], form=FULL)
    assert summarize["compaction"]["type"] == "summarize" and "fallbacks" not in summarize
    assert "server-side-fallback-2026-07-01" not in betas and "compact-2026-09-04" in betas
    assert "tool_choice" not in summarize and "stop_sequences" not in summarize


def test_the_context_size_counts_every_token_the_request_read_and_wrote():
    usage = {"input_tokens": 10, "cache_read_tokens": 300_000, "cache_write_tokens": 5_000, "output_tokens": 900}
    assert context_tokens(usage) == 305_910 and context_tokens(None) == 0
