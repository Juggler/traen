---
summary: "The segment map of one activity, reps aligned to the plan, each with its target."
intent: active
built: done
---

# session_structure

The map every other session read addresses. With a plan, the reps are aligned to its work steps: the
warm-up, each rep and the rest after it, the cool-down, and any effort the plan did not prescribe; a list
names the planned reps not done. Without a plan, or where the plan could not be compared, the detected
efforts and recoveries stand in. The whole session as one steady effort is a segment whenever reps were
not aligned. A pool swim uses its lengths or laps.

Each segment has its start and end in seconds, the prescribed target resolved on that day's anchors, and
the rep's outcome. A step with no target, or a day with no usable anchor, says so: no target is given
rather than a wrong one. session_stats reads the segments.
