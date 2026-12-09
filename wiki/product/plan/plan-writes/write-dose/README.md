---
summary: A session write answers first with the training dose of every week it named, as facts.
intent: active
built: done
depends_on: [plan-audit]
---

# Write dose

A session write answers first with [what it changed](write-changed/README.md), then, once, the 28 days done
against planned, [the time in zone done](intensity-done/README.md), [the thresholds](dose-anchors/README.md),
the reviews' deviations, [the latest readings](latest-readings/README.md), the next goal and the phase, then
each week it named a session in, as stored after it, also when nothing changed: per sport the planned minutes
and load with what it rests on, beside last week done and the 28-day average, each with planned minus it, and
the 30-day longest, dated; the intensity minutes; the hard and quality sessions; [each day](dose-days/README.md);
[the warnings](dose-warnings/README.md). Projected figures are labelled. No verdict or ratio; the run's longest
reads as a percentage over or under the 30-day longest, by minutes and by distance. Four weeks at most.
WORKLOG D198, D201, D223, D224, D229 to D232.

## Works when

- AC-1: WHEN a write lands THEN its answer starts with the dose of the weeks it named.
  verified: tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote
- AC-2: WHEN a write changes nothing THEN it still answers with the dose and sends no message.
  verified: tests/traen/app/test_put_sessions_dose.py::test_an_unchanged_write_answers_with_the_dose_and_cuts_nothing
- AC-3: WHEN the dose cannot be read THEN the write stands and the answer says so in one line.
  verified: tests/traen/app/test_put_sessions_dose.py::test_a_dose_read_that_raises_leaves_the_write_standing_with_one_line
- AC-4: WHEN a week is after today THEN its longest and average read projected, the done longest dated beside them.
  verified: tests/traen/test_dose_render.py::test_a_week_after_today_labels_its_longest_projected_and_dates_the_executed_longest
- AC-5: WHEN a write names more than four weeks THEN the first four are shown and the rest named.
  verified: tests/traen/app/test_put_sessions_dose.py::test_more_than_four_weeks_shows_the_first_four_and_names_the_rest
- AC-6: WHEN the dose is rendered THEN it holds no ratio against the 28-day average or last week, and the run's
  longest reads "N % over" or "N % under", never a signed number.
  verified: audit-no-acwr, tests/traen/test_honest_estimates.py::test_the_session_writes_dose_renderer_shows_no_ratio_against_a_baseline, tests/traen/test_dose_render.py::test_the_word_comes_from_the_comparison_and_the_number_has_no_sign
