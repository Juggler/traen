---
summary: A day reads adverse only when two independent wellness channels stay off the athlete's range together.
intent: active
built: done
depends_on: [wellness-baselines]
---

# Adverse wellness day

Three channels count: HRV's 7-day trend, resting heart rate, and sleep, where sleep duration and the sleep
score are one channel. Stress and Body Battery are never a channel: the watch computes them from the same heart
signals. A channel is off only when it persists: HRV's trend in its concern or alarm state, or a 7-day mean
beyond the band in the adverse direction (resting heart rate high, sleep low).

A day is adverse when at least two channels are off on it. One bad night on any channel marked most days
adverse, and either rule alone still shut the gates most months; together they hold noise to 1–3 % of days
(m007 F-1). A threshold or floor change brings a before-and-after rate on seeded noise. An adverse day
withholds the headroom [execution flag](../../matching/execution-flags/README.md); Today's
[Overnight panel](../../../ui/today/readiness/README.md) marks it.

## Open questions

- Should Garmin's sleep score carry the sleep channel at all, beside sleep duration (bug hunt OD-9)?

## Works when

- AC-1: WHEN bad nights fall on every channel but none persists THEN no day is adverse.
  verified: tests/traen/analytics/test_wellness_adverse_days.py::test_bad_nights_on_every_channel_are_noise_and_the_headroom_gate_opens
- AC-2: WHEN two channels stay off together THEN those days are adverse and headroom is withheld.
  verified: tests/traen/analytics/test_wellness_adverse_days.py::test_two_channels_persistently_off_are_adverse_days_and_withhold_headroom
- AC-3: WHEN one channel alone stays off, or sleep duration and sleep score together THEN no day is adverse.
  verified: tests/traen/analytics/test_execution_flags.py::test_one_channel_however_persistent_is_not_an_adverse_day
