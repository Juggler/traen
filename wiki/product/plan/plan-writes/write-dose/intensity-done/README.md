---
summary: "The dose names the time in zone done in the last 28 days, per sport, and the thresholds that zoned it."
intent: active
built: done
depends_on: [intensity-domains]
---

# Intensity done

Once per answer, the dose's state gives each sport's minutes in the low, mid and high domains over the
last 28 days, each activity on one basis: its load's, else power on a ride with power, else heart rate,
never the two summed. Minutes known only from an average heart rate are counted apart, and minutes with
no zone as unzoned. Each threshold that zoned minutes is named: by name alone when it is the one
[the thresholds line](../dose-anchors/README.md) gives today, else with its value, date and age; minutes
zoned on a threshold no longer selected for their day are counted and said so. It is time in zone, not
the sessions' goal, so it stands beside the planned intensity and is never added to it, and it opens by
saying heart rate lags short reps. The brief prints it too. WORKLOG D224.

## Works when

- AC-1: WHEN zone minutes are read THEN Z1-Z2 count low, Z3-Z4 mid and the higher zones high, through
  the one domain table, a declared zone set included.
  verified: tests/traen/analytics/test_intensity_done.py::test_run_hr_zones_fold_into_their_domains_by_the_one_table, tests/traen/analytics/test_intensity_done.py::test_power_z4_is_mid_and_z5_is_high, tests/traen/analytics/test_intensity_done.py::test_a_declared_zone_set_with_moved_bounds_keeps_its_domains
- AC-2: WHEN an activity has only a summary THEN its heart-rate minutes count apart, never in a domain.
  verified: tests/traen/analytics/test_intensity_done.py::test_a_summary_s_average_hr_minutes_are_counted_apart
- AC-3: WHEN a ride has heart rate and power THEN only its one basis counts.
  verified: tests/traen/analytics/test_intensity_done.py::test_a_ride_s_hr_and_power_are_never_summed, tests/traen/analytics/test_intensity_done.py::test_the_primary_basis_is_the_query_tools_rule
- AC-4: WHEN the threshold changed inside the 28 days THEN both are named, each with its date and age.
  verified: tests/traen/analytics/test_intensity_done.py::test_an_ftp_change_inside_the_window_names_both_anchors
- AC-5: WHEN minutes were zoned on a threshold no longer selected for their day THEN they are counted and
  said, never named on another threshold.
  verified: tests/traen/analytics/test_intensity_done.py::test_minutes_whose_day_no_longer_holds_their_anchor_are_counted_and_said, tests/traen/analytics/test_intensity_done.py::test_a_ride_before_its_ftp_was_dated_counts_on_an_anchor_no_longer_selected
- AC-6: WHEN the line is printed THEN it says that heart rate lags short reps, and follows the 28 days
  done against planned in the write's answer and the brief.
  verified: tests/traen/analytics/test_intensity_done.py::test_the_line_says_where_it_is_read_that_hr_lags_short_reps, tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote, tests/traen/plan_items/test_brief_dose.py::test_the_dose_and_block_parts_come_second_and_third_and_are_never_cut
