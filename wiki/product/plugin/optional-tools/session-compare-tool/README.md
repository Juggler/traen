---
summary: "Unpublished; segment against segment, in one session or across two."
intent: proposed
built: partial
---

# session_compare

Compares two segments, in one session or across two: each side's statistics as session_stats gives them,
its target and its anchors that day, and the differences between the sides. It adds heart rate at
matched power, over the moments within 5 % of the first side's mean power.

It names any anchor that moved between the two days, so a comparison across sessions is never silent
about a changed threshold.

## Open questions

- Publish it, as one of the four deeper session reads? It would let Claude compare a first rep with a last,
  or this week's session with last month's.
