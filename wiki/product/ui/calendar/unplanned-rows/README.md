---
summary: "Activities no session claims, and standing commitments such as commutes, shown as what they are."
intent: active
built: done
depends_on: [standing-commitments, session-matching, commitment-matching]
---

# Unplanned and commitment rows

Training the plan did not prescribe still happened, and its load is real, so it shows on its day. An
activity that matched no planned session is a row with its time and distance under its title, ending on a
done mark and Unplanned, and it opens its activity. An activity that is an occurrence of a standing commitment, such as a commute leg, says
Standing instead, so it never reads as extra training.

A standing commitment the athlete expects on a day (declared by the athlete, not prescribed by the plan)
is a quiet row ending on Standing, with its time and how many and how long ("2 × 25 min"). It has no status and no page
of its own, and it cannot be edited here. Which activity matched which session is
[Data's](../../../data/README.md); the commitments are [the plan's](../../../plan/README.md).

## Open questions

- Boundary: these rows show Data's matching and the plan's standing commitments and decide neither.
  Is that the split the owner wants?

## Works when

- AC-1: WHEN an activity matched no planned session THEN it shows on its day as Unplanned, with the done mark.
- AC-2: WHEN an activity is a commute leg of a standing commitment THEN it says Standing, not
  Unplanned.
