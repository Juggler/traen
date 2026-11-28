---
summary: An undone session goes back to its place in its week, or to the week's end when another took it.
intent: active
built: done
depends_on: [past-done-guard]
---

# Places after an undo

A session the undo brings back to a week, because the write removed it or moved it to another week, goes
back to the place it had there before the write, and two sessions on one day keep their order. A place
is no part of an activity's link, so a return beside a done session moves nothing it reads. When another
session has taken that place since, it joins the end of its week instead, and the undo's answer says so
for that session. A session that stayed in its week keeps its place.

## Works when

- AC-1: WHEN a session removed from mid-week is brought back THEN it is at its place again.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_session_removed_from_mid_week_comes_back_at_its_place
- AC-2: WHEN a session moved to another week is brought back THEN it is at its old place in its week.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_session_moved_to_another_week_comes_back_at_its_place
- AC-3: WHEN two sessions share a day THEN the undo keeps their order.
  verified: tests/traen/app/test_plan_undo_write.py::test_two_sessions_on_one_day_keep_their_order
- AC-4: WHEN its place is taken THEN it joins the week's end and the answer says so.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_return_whose_place_another_session_took_since_goes_to_the_end_of_its_week
- AC-5: WHEN it returns to a place before a done session THEN it is at its place again and the done
  session stays done.
  verified: tests/traen/app/test_plan_undo_write.py::test_a_return_before_a_done_session_comes_back_at_its_place
