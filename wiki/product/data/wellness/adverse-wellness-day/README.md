---
summary: Retired in recovery-readiness PR 1; any one channel persistently adverse now withholds headroom.
intent: dropped
built: none
depends_on: [wellness-baselines]
---

# Adverse wellness day

A day used to read adverse when two of three channels (HRV's 7-day trend, resting heart rate, sleep) were off
the athlete's range together; it withheld the headroom flag and marked Today's figures Off range. Measured on
one athlete's year, it fired as often on shuffled weeks as on the real ones, and on all but one of its days it
counted one overnight recording twice: HRV and resting heart rate (E-S180). WORKLOG D234 retired it. The
headroom [execution flag](../../matching/execution-flags/README.md) is now withheld by any one channel
persistently adverse in its 28 days, and Today's [Overnight panel](../../../ui/today/readiness/README.md)
marks no figure (E-S183).

## Works when

- AC-1: WHEN bad nights fall on every channel but none persists THEN no flag is read and headroom stays open.
  verified: tests/traen/analytics/test_wellness_persistent_channels.py::test_bad_nights_on_every_channel_are_noise_and_the_headroom_gate_opens
- AC-2: WHEN one channel alone stays off THEN headroom is withheld; no count of channels is read.
  verified: tests/traen/analytics/test_wellness_persistent_channels.py::test_one_channel_persistently_off_withholds_headroom, tests/traen/analytics/test_execution_flags.py::test_any_one_channel_persistently_adverse_withholds_headroom
