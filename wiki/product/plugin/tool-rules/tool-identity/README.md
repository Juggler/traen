---
summary: "Every call runs as the signed-in athlete, under every gate any writer meets."
intent: active
built: done
---

# Acting as the athlete

A tool call runs as the athlete its token names, resolved again on every call. No tool takes an athlete
as an input: the call sees and changes only that athlete's data, scoped by the database itself. A call
with no signed-in athlete is refused.

A write through the plugin is authored as the plugin, so its history says where it came from; but a
threshold declaration is stamped as made at the command line (open on declare_threshold). It holds the
athlete's full authority, by the owner's decision, but no more than any writer: the same validation, the
same guard on past and done sessions, and the same refusal of a stale revision bind it as bind the app.
There is no override a tool can pass.

## Works when

- AC-1: WHEN two athletes call the same tool THEN each sees only their own data.
  verified: tests/traen/app/test_tool_seam.py::test_tools_are_isolated_per_subject
- AC-2: WHEN a call carries no signed-in athlete THEN it is refused.
  verified: tests/traen/app/test_tool_seam.py::test_no_subject_is_refused
- AC-3: WHEN a call runs through the plugin THEN the author and source a tool writes with name the plugin.
  verified: tests/traen/app/test_mcp_surface.py::test_a_call_through_mcp_writes_as_mcp, mcp-surface
