---
summary: What every published tool keeps, whichever tool it is.
intent: active
built: done
---

# Tool rules

Every tool, read or write, keeps the same rules: its definition fits a budget, it tells Claude whether it
changes anything, it acts as the signed-in athlete, and its result states the numbers without judging the
athlete. A tool computes nothing of its own; it passes on what Data and the plan hold.

A tool's definition is its whole description and its schema, written for the athlete's Claude: what it
returns, when to use it and what to call next. It names only published tools. What a tool publishes is
what it enforces: the schema Claude reads is the one that checks each call before it runs. How a tool is
registered and classified is in [architecture](../../../architecture.md).

## Works when

- AC-1: WHEN a call carries an argument the tool does not declare THEN it is refused, named, and nothing is
  written.
  verified: tests/traen/app/test_tool_contract.py::test_an_undeclared_argument_is_refused_rather_than_ignored
- AC-2: WHEN a definition, the contract or the skill names a tool THEN that tool is published.
  verified: prompt-tool-refs
- AC-3: WHEN a tool is called THEN one record keeps the tool, how the call ended, how long it took and who
  called, never its arguments, its result or the client's own text.
  verified: tests/traen/app/test_call_recorder.py::test_a_row_holds_no_argument_and_no_result_text
- AC-4: WHEN a call names no traen tool THEN it leaves no record.
  verified: tests/traen/app/test_call_recorder.py::test_through_mcp_an_unknown_tool_records_nothing
- AC-5: WHEN the record cannot be written THEN the call answers exactly as it would have.
  verified: tests/traen/app/test_call_recorder.py::test_a_failed_insert_changes_nothing_the_tool_returns_and_logs_type_and_sqlstate_only
