---
summary: "Reads run freely, a write that replaces asks first, and only sync_now is marked as reaching outside traen."
intent: active
built: done
---

# Behaviour hints

Each published tool tells Claude what a call does, so Claude knows when to ask the athlete first. A read
changes nothing and is safe to repeat; it runs without asking. A write is marked destructive unless it
only adds (an activity, a threshold candidate, a check-in, a sync), so a new one asks until shown
to only add. Replacing what is there is destructive even when the history can restore it: put_sessions,
put_plan_items, plan_revert, record_session_report, update_check_in and answer_check_in.

A write is marked safe to repeat only when a repeat with the same input leaves things as the first call
did. Only sync_now is marked as reaching outside traen, to the athlete's Garmin; a write's push
to the athlete's phone is not counted. The athlete can still allow or hold any tool in Claude.

## Works when

- AC-1: WHEN a tool only reads THEN its hints say read-only, not destructive and safe to repeat.
  verified: tests/traen/app/test_tool_seam.py::test_every_published_and_optional_tool_carries_its_reviewed_hints
- AC-2: WHEN put_sessions, put_plan_items, plan_revert, record_session_report, update_check_in or answer_check_in is
  listed THEN its hints mark it destructive.
  verified: tests/traen/app/test_tool_seam.py::test_every_published_and_optional_tool_carries_its_reviewed_hints
- AC-3: WHEN the tools are listed THEN sync_now alone is marked as reaching outside traen.
  verified: tests/traen/app/test_tool_seam.py::test_every_published_and_optional_tool_carries_its_reviewed_hints
