---
summary: "Reading, checking, writing and restoring planned sessions and the plan items above them."
intent: active
built: done
---

# The plan

Only the athlete's Claude writes the plan, and only through these tools; no command writes it. Everything
above a session is a plan item. Claude reads the brief first: both writes refuse without its current
token. It reads sessions and items in the exact form their write takes, writes all or nothing, and can
restore an earlier revision or undo a whole write. Every change keeps a revision with its author and
reason.

A session is named by its id and its ISO date, an item by its id. What makes either valid, and the guards
every write meets, are the [plan's](../../../plan/README.md) rules and the authoring contract
read_authoring_contract serves.
