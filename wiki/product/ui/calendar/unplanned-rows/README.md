---
summary: "Activities no session claims, and standing commitments such as commutes, shown as what they are."
intent: active
built: done
depends_on: [standing-commitments, session-matching, commitment-matching]
---

# Unplanned and commitment rows

Training the plan did not prescribe still happened, and its load is real, so it shows on its day. An
activity that matched no planned session is a row that says Done and Unplanned under its title, with its
time, and it opens its activity. An activity that is an occurrence of a standing commitment, such as a commute leg, says
Standing instead, so it never reads as extra training.

A standing commitment the athlete expects on a day (declared by the athlete, not prescribed by the plan)
is a quiet row tagged Standing, with how many and how long ("2 × 25 min"). It has no status and no page
of its own, and it cannot be edited here. Which activity matched which session is
[Data's](../../../data/README.md); the commitments are [the plan's](../../../plan/README.md).

## Open questions

- Boundary: these rows show Data's matching and the plan's standing commitments and decide neither.
  Is that the split the owner wants?

## Works when

- AC-1: WHEN an activity matched no planned session THEN it shows on its day as Unplanned and Done.
- AC-2: WHEN an activity is a commute leg of a standing commitment THEN it is tagged Standing, not
  Unplanned.
