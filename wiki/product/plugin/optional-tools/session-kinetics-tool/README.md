---
summary: "Unpublished; how one channel moved inside one segment, and a rest's heart-rate recovery."
intent: proposed
built: partial
---

# session_kinetics

For one segment and one channel it returns the start and end, the tail's mean and slope, the rise and the
time to 50, 63, 90 and 95 % of it, the onset and the overshoot, and on request an exponential fit.

Except on a rest, it says whether the channel reached a plateau: the tail's slope is within 0.5 % of its
mean per minute. The rule is printed with the answer; it is an engineering threshold, never a word about
the athlete. On a rest's heart rate it adds the recovery: the drop at 30, 60 and 120 seconds, the lowest
point, and the rest's length against the plan.

## Open questions

- Publish it, as one of the four deeper session reads? It would let Claude read how heart rate rose and
  recovered rep by rep.
