---
summary: Run, ride and swim as segments, repeats and blocks, at most one measure per work bout.
intent: active
built: done
---

# Endurance sessions

A run, ride or swim has a workout type from its sport's list (easy, long, threshold, sweet spot, CSS
threshold, test and more), a difficulty from 1 to 10, and a structure: a list of steps. A segment is one step
with an intent (warm-up, work, recovery, cool-down or technique), an activity from its sport's list and a
measure: a time, a distance, or open. A repeat holds a count and its children, typically a work step and its
recovery. A block groups segments and repeats into one multi-part set. A swim writes its rests as rest
segments. A work bout's target, if it has one, is a single authored measure of its intensity
([intensity targets](../intensity-targets/README.md)). A test names its test protocol. A session also
carries a watch flag and an indoor-trainer flag, but nothing sends a session anywhere (WORKLOG D39).

## Open questions

- Two durability test protocols can be prescribed, but nothing reads their result. Keep them, retire them, or
  give them a reader?
- The watch and indoor-trainer flags are kept, and the app only notes a session not meant for the watch.
  Keep them, give them an export, or remove them?

## Works when

- AC-1: WHEN a session is a test THEN it names its protocol, and a session that is not a test names none;
  either fault refuses the write.
- AC-2: WHEN a repeat is written THEN its count is a field and each rep and recovery is its own step.
