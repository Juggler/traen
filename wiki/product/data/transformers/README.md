---
summary: Reads what kind of session it was.
intent: active
built: done
---

# Transformers

The transformers turn an activity's recording and summary into what traen says about it: its work
periods, its type, its laps, its bests, its title and its efficiency. Each reads the activity against the
athlete's thresholds and zones as they stood on the activity's own day.

Each says what it read from: a label names the reader that gave it, a best says where it fell, a number
names its basis. They describe the session and never judge the athlete. Everything they write is derived,
so it can be rebuilt from the stored activity at any time; what the athlete said is kept with the activity,
never only in what is derived. The rules are in [transform](../../../data-pipeline.md#transform).
