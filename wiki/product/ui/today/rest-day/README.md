---
summary: "A designed quiet day: what the day and the week hold, and the next session."
intent: active
built: done
---

# Rest day

A day with no session to do still answers "what next". In the hero's place a card gives the date and
says what the day holds: in a week with sessions, a rest day (nothing planned today, or only short daily
work); in a week the plan has given a role but no sessions yet, "Nothing planned today"; in a week with
neither, "Nothing planned this week" and the day the plan picks up. Below it stands the next planned
session, with Open next session as the primary action. The card keeps the hero's frame and a rest photo.

Today stays on the present week, never a later one. With no stored week and no week's role at all, the
frame says "No plan yet", and the check-ins still show.

## Works when

- AC-1: WHEN today holds no session but a later day does THEN Today shows that next session with a way
  to open it.
- AC-2: WHEN no week is planned THEN Today says no plan yet and still shows the check-ins.
- AC-3: WHEN the present week has no stored row THEN Today shows that week, what was recorded in it, and the next session.
  verified: tests/traen/pages/dashboard/test_today_startup.py::test_the_present_week_without_a_row_and_no_later_session_is_a_valid_today_payload, tests/traen/pages/dashboard/test_today_startup.py::test_a_rowless_present_week_still_shows_what_was_recorded_in_it
- AC-4: WHEN the week has a role and no sessions THEN Today says nothing planned today, else nothing this week.
  verified: web-tests
