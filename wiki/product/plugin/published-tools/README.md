---
summary: The 32 tools every conversation carries, grouped by what they serve.
intent: active
built: done
---

# Published tools

The published tools are all the athlete's Claude can call: 32 tools, listed in one fixed order with the
opening reads first, the brief before the rest. Each page here says what its tool is for, what it returns and when Claude should call
it. The tool's own description in the code is its published definition and stays canonical; a page
summarises it and does not copy it.

A tool passes on numbers and rules that belong elsewhere: the measured numbers to Data, the plan's rules
to the plan. A tool joins this set from the unpublished ones, alone and within the definition budget,
when a real conversation needs it.

## Open questions

- A tool page states what the tool returns and when to call it; the rule behind it lives in Data or Plan
  (put_sessions' guards in Plan, test_review's gates in Data). Is that the split?
- Push is caused by create_check_in, put_sessions, put_plan_items and plan_revert, but described in UI. Say it there only?
