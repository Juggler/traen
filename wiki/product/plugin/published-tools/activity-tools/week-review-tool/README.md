---
summary: "A week planned against done, with each session's status; detail adds the deltas."
intent: active
built: done
depends_on: [session-status, execution-flags]
---

# week_review

Claude starts here for a week: this week by default, any ISO week, or the last complete one. It returns
each day's activities by key, each planned session once with its id, date, status and adherence, the
week's totals with how the load was scored, wellness flags, efficiency with the [easy runs' HR at
pace](../../../../data/transformers/efficiency/easy-run-hr-at-pace/README.md), and 28 days'
execution flags. [Each sport's row](week-sports/README.md) holds its planned minutes and load beside
what was done.

With detail, it lays what was done over each planned session: the status refined to partial or
modified, the deltas, zones, sets, the prediction, heart rate against what was expected, and the
athlete's report, with the week's planned-against-done roll-up. Statuses are read on the athlete's
calendar, so today and the days ahead are never missed. activity_detail reads one session.

## Works when

- AC-1: WHEN a week is reviewed THEN each planned session appears once, with its status, and today and
  later are never counted missed.
  verified: tests/traen/app/test_week_review_tool.py::test_each_planned_session_is_listed_once_by_its_durable_id_with_its_status
