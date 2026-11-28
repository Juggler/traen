---
summary: Every fixed number in a structured field, never in prose, so the app shows exact sets.
intent: active
built: done
---

# Session format

Every fixed quantitative fact in a session lives in a structured field, never only in a description: a rep
count, a rep's distance or time, the prescribed rest, the prescribed intensity and a fuelling dose. A
description holds short qualitative cues ("relaxed turnover", "cap the last rep if heart rate drifts").
Warm-up, technique and recovery parts may still summarise their drills in prose.

The app then shows exact set tables without parsing text, and the plan checks and the matching read the
same numbers. A write that breaks the format is refused, naming the fault
and its repair ([session faults](../../plan-writes/session-faults/README.md)). The athlete's Claude reads the
whole format from one contract the plugin serves; the reads return sessions in that format.

## Open questions

- The format's rules are here and the contract served to the athlete's Claude is a Plugin page. Is that the
  right split?
