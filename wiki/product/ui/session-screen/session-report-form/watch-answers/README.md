---
summary: "The effort and feel the athlete rated on the watch fill the record; only what the watch left out is asked."
intent: active
built: done
depends_on: [session-report-form]
---

# Filled in from the watch

What the athlete already rated on the watch is not asked again (WORKLOG D213). The watch's effort and feel
show as the record's marked answers, each row saying it is from the watch, and only what the watch left out
is asked: a run is usually rated on the watch, a ride or a swim rarely. Picking another answer makes it the
athlete's own, which counts over the watch's for every reader, their Claude's included, and the row then
says what the watch said. Tapped again, the athlete's answer clears and the watch's counts once more.

## Works when

- AC-1: WHEN the watch rated the session's effort and feel THEN the record shows them as its answers and asks neither.
  verified: tests/traen/app/test_rest_session_report.py::test_the_watchs_effort_and_feel_come_with_the_record_on_its_scales, tests/traen/e2e/test_screen_floor.py::test_the_activity_page_meets_the_floor
- AC-2: WHEN the athlete picks an answer other than the watch's THEN theirs counts and the watch's stays beside it.
  verified: tests/traen/app/test_rest_session_report.py::test_the_athletes_own_answer_wins_and_the_watchs_stays_beside_it
- AC-3: WHEN the watch rated only one of the two, or neither THEN the record asks only what is missing.
  verified: tests/traen/app/test_rest_session_report.py::test_a_watch_that_gave_one_answer_hands_over_that_one, tests/traen/app/test_rest_session_report.py::test_no_watch_answers_means_the_card_asks
