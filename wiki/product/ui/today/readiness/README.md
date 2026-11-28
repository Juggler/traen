---
summary: "The latest HRV, resting heart rate and sleep against the athlete's own range, with no readiness score."
intent: active
built: done
depends_on: [wellness-baselines]
---

# Readiness

Readiness shows the morning's numbers against the athlete's own usual range: the HRV trend, with a phrase
for where it stands (within usual range, baseline building, watching a low trend and so on), the latest
resting heart rate, and the latest night's sleep. A value worth a look carries the word Watch, so a flag
is never colour alone. A reading more than two days old is greyed and dated, and shows no Watch, and the
sentence does not count its flag. One sentence sums up which signals flagged, or that none needs
attention.

Readiness holds its own rule: HRV at concern or alarm, and one night's strong deviation in resting HR or
sleep. It is not the adverse wellness day (two persistent channels). It gives no readiness score, and the
load balance (TSB) stays off it. The baselines are [Data's](../../../data/README.md).

## Open questions

- The summary can advise ("check sleep, symptoms, and session feel"; "recovery deserves attention"). Is
  that within "never a verdict", or should it only name what flagged?

## Works when

- AC-1: WHEN the newest reading is days old THEN it is marked stale and dated with the day it was taken.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_build_readiness_stale_when_old
- AC-2: WHEN no signal flags THEN the sentence says no recovery signal needs attention.
  verified: tests/traen/pages/dashboard/test_readiness.py::test_summary_reports_wellness_only
- AC-3: WHEN the athlete has no wellness readings THEN Today shows no readiness panel.
