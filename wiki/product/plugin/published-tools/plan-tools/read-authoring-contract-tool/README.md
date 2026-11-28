---
summary: "The one document the tools serve: how to write a session or plan item the write accepts first time."
intent: active
built: done
depends_on: [structured-authoring]
---

# read_authoring_contract

Returns the Structured Authoring Contract: the session format put_sessions takes, each plan item kind's
format put_plan_items takes, the draft plan_audit reads, and the strength-set format log_activity takes.
Claude reads it before its first write of either. Its central rule: every fixed number in a session lives in a
structured field, never in a description, so the app shows exact set tables without parsing text.

It is the only document the plugin's server serves, and it is product: the tool returns the contract's
text unchanged, its examples parse, its complete session examples pass the write's submission guards,
and it names only published tools. The rules it states belong to the plan.

## Works when

- AC-1: WHEN the contract is read THEN Claude gets the contract's text unchanged.
  verified: tests/traen/app/test_authoring_contract.py::test_the_tool_serves_the_contract_and_says_what_it_carries
- AC-2: WHEN the contract is released THEN every example parses and each complete session example
  validates for its sport and passes the write's submission guards.
  verified: authoring-contract-examples
