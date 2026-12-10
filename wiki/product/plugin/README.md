---
summary: What the athlete's Claude touches, its tools and its skills.
intent: active
built: done
depends_on: [data, plan]
---

# Plugin

The plugin is how the athlete's own Claude works with traen. Its tools read the athlete's training,
write the plan, log an activity, declare a threshold and hold check-ins with the athlete. Each call
runs as that athlete and passes the same gates as every other writer. One skill teaches Claude how the
plan is kept in traen, another carries the project's science reviews as graded evidence, and a contract
served beside the tools says how a session or item is written.

The plugin computes nothing of its own: its numbers come from Data, the plan it writes belongs to the
plan, and what the athlete sees of the same things is the UI.
