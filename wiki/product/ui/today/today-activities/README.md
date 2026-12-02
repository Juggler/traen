---
summary: "The latest activities, each opening its Activity screen, with a way to the full list."
intent: active
built: done
depends_on: [activity-screen]
---

# Recent activities

Today lists the five most recent activities, today's among them, planned or not, so the latest training is
always a tap away. Each row shows the sport, the title (on up to two lines), the date, and the duration and
distance on the right, and opens its [Activity screen](../../activity-screen/README.md). See all opens
[the activity list](../../activity-list/README.md) at its top, and Back returns to Today where it was left.

## Works when

- AC-1: WHEN an activity matched no planned session THEN it is still listed here.
- AC-2: WHEN the athlete opens See all from part-way down Today THEN the list opens at its top, and Back
  returns Today to where it was.
  verified: tests/traen/e2e/test_today_screen.py::test_see_all_opens_the_activity_list_at_its_top_and_back_returns_to_where_today_was
