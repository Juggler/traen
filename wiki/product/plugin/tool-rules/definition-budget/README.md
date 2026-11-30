---
summary: "All published definitions within 40,000 characters (target 30,000), each tool and text within its cap."
intent: active
built: done
---

# Definition budget

Every published definition can sit in every conversation the athlete's Claude holds, and nothing at
runtime says the budget is spent. So the published set is measured in characters: each tool's description
plus its schema, summed. The total stays within 40,000, aiming for 30,000.

Each tool has its own cap, 1,000 characters unless the tool is allowed a larger one. A
description is one paragraph of at most 400 characters; a parameter's description at most 100. A
definition carries no history or rationale. An unpublished tool is held to its cap too, so it can be
published alone. A total over the cap is cut by shorter text or by unpublishing
a tool. An optional parameter defaulting to nothing is published as its plain type (WORKLOG D203).
The skill's text has its own caps, outside this budget.

## Works when

- AC-1: WHEN the published definitions total more than 40,000 characters THEN the release is refused.
  verified: mcp-tool-budget
- AC-2: WHEN a tool, a description or a parameter's description is over its cap THEN the release is
  refused.
  verified: mcp-tool-budget
- AC-3: WHEN an optional top-level parameter defaults to None THEN it is published without its null branch,
  and an explicit null is still accepted.
  verified: tests/traen/app/test_toolspec.py::test_an_optional_top_level_null_is_published_as_omission
