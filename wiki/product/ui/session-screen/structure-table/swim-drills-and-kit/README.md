---
summary: "A swim drill reads as the drill, with its focus; a set's kit shows as chips on it."
intent: active
built: done
depends_on: [structured-authoring]
---

# Swim drills and kit

In the structure table a swim drill is titled by the drill itself, marked as a drill, with its count
and its focus under it ("Catch-up", "2 × 50 m", "Focus: …"). The kit a step or a whole set needs
(fins, snorkel, paddles, pull buoy, kickboard) is a row of chips on it, not fine print, and the
session's Gear line lists it all. Both come from the plan's own fields, never from a name or a
description (WORKLOG D190); a drill written before them reads as it did.

## Works when

- AC-1: WHEN a swim step names its drill THEN the drill is the step's title, with its focus under it.
  verified: tests/traen/pages/dashboard/test_swim_drills_and_kit.py::test_each_drill_is_titled_by_its_drill_and_its_set_carries_the_kit
- AC-2: WHEN a swim step or set names its kit THEN the session's Gear line lists it.
  verified: tests/traen/pages/dashboard/test_swim_drills_and_kit.py::test_the_sessions_gear_includes_a_sets_own_kit
- AC-3: WHEN a rotating drill set is written as the contract says THEN it passes the write gates, timed by its send-offs.
  verified: tests/traen/pages/dashboard/test_swim_drills_and_kit.py::test_the_contracts_drill_block_passes_the_write_gates, tests/traen/pages/dashboard/test_swim_drills_and_kit.py::test_the_contracts_drill_block_is_a_valid_swim_timed_by_its_send_offs
