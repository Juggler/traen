---
summary: Flags a doubtful reading beside its value; a correction is a separate, undoable layer.
intent: active
built: done
---

# Sensor problems

Whether a number that is present is a real reading is said beside the value, never inside it. A flagged
reading is still shown and still used, and no device gets an error score.

Heart rate says where it came from: the wrist, a paired sensor, or unknown. A list of sessions says when
it mixes sensors, since that matters most when sessions are compared. A heart rate that stays low while
power or running speed shows the athlete working is flagged as a dropout; with no second signal, nothing
is claimed either way. A run's heart-rate drift carries a caveat when its climbing falls late, since
terrain rather than fatigue may explain it. Running dynamics say how continuous their record is, and
never name a fault in how the athlete moves.

## Works when

- AC-1: WHEN heart rate stays low for a sustained stretch while power shows the athlete working THEN it
  is flagged as a dropout.
  verified: tests/traen/analytics/test_validity.py::test_sustained_low_hr_at_working_power_is_a_dropout
- AC-2: WHEN heart rate is low while the athlete is not working THEN no dropout is flagged.
  verified: tests/traen/analytics/test_validity.py::test_low_hr_while_NOT_working_is_not_a_dropout
- AC-3: WHEN no second signal can check the heart rate THEN nothing is claimed about a dropout.
  verified: tests/traen/analytics/test_validity.py::test_no_second_signal_means_SILENCE_not_a_clean_bill
- AC-4: WHEN a run's climbing falls in its second half THEN its drift carries a caveat that terrain, not
  fatigue, may explain it.
  verified: tests/traen/analytics/test_validity.py::test_late_climb_warns_against_reading_fatigue
