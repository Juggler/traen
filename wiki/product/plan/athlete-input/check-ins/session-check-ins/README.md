---
summary: A check-in asked only on the days the plan holds a given session, such as each long run.
intent: active
built: done
depends_on: [check-in-window]
---

# Session check-ins

A check-in can be asked only on the days the plan holds a session of one sport, or one sport and workout
type, such as each long run. The plan as it stands decides: a session moved before its day moves the
question, a removed one un-asks it, past days stay. A sport or type the plan cannot hold is refused.

Each asked day before today is answered, missing (session done, no answer) or not done (session not done,
no answer); the read lists the two apart, with the next asked day. A session done off its planned day
follows its activity. An older one-off is asked on no day, and the read says so. Today, the read, the push
and the plan's measures share this one rule.

## Works when

- AC-1: WHEN a check-in is asked on long-run days THEN only those days are asked, and each past one is
  answered, missing or not done.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_a_session_check_in_is_asked_on_its_planned_days_and_each_past_one_has_its_state, tests/traen/interactions/test_checkin_schedule.py::test_list_interactions_says_how_it_is_asked_and_parts_missing_from_not_done
- AC-2: WHEN a long run is run a day off its plan THEN Today asks that day, and its answer counts.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_a_session_check_in_is_asked_on_its_planned_days_and_each_past_one_has_its_state, tests/traen/interactions/test_checkin_schedule.py::test_today_follows_a_session_run_off_its_planned_day
- AC-3: WHEN the session moves or is removed before its day THEN the question follows it.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_a_moved_session_moves_the_question_and_a_removed_one_unasks_the_day
- AC-4: WHEN a sport or workout type the plan cannot hold is named, or an asked check-in's days are changed
  THEN it is refused.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_a_session_the_plan_cannot_hold_is_refused, tests/traen/interactions/test_checkin_schedule.py::test_the_days_of_a_check_in_already_asked_are_not_rewritten
- AC-5: WHEN Today, the read and the plan's measure read one check-in THEN they agree on its days.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_today_the_missing_days_and_the_plan_measure_read_one_rule, checkin-schedule
- AC-6: WHEN a question is an older one-off THEN it is asked on no day, and the read says so.
  verified: tests/traen/interactions/test_checkin_schedule.py::test_an_older_one_off_is_asked_on_no_day_and_says_so
