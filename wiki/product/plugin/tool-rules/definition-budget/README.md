---
summary: "All published definitions within 40,000 characters (target 30,000), each tool and text within its cap."
intent: active
built: done
---

# Definition budget

Every published definition sits in every conversation the athlete's Claude holds, and nothing at runtime
says the budget is spent. So the published set is measured in characters: each
tool's description plus its schema, summed over all published tools. The total stays within 40,000
characters and aims for 30,000.

Each tool has its own cap, 1,000 characters unless the tool is allowed a larger one. A
description is one paragraph of at most 400 characters; a parameter's description at most 100. A
definition carries no history, issue number or rationale. An unpublished tool is held to its own cap too,
so it can be published by moving it alone. A total over the cap is cut by shorter text or by unpublishing
a tool.
The skill's text has its own caps, outside this budget.

## Works when

- AC-1: WHEN the published definitions total more than 40,000 characters THEN the release is refused.
  verified: mcp-tool-budget
- AC-2: WHEN a tool, a description or a parameter's description is over its cap THEN the release is
  refused.
  verified: mcp-tool-budget
