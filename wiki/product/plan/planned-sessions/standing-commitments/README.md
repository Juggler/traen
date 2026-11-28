---
summary: Recurring activity, like a commute, declared outside the plan; expected, never authored.
intent: active
built: done
---

# Standing commitments

A standing commitment is recurring activity whose shape is decided outside training: a bike commute, a dog
walk, a weekly club ride, a physical job. The plan accounts for it and may neither author nor change it. It is
kept once, as a rule: its sport, the weekdays and times per day, dated skips with a reason, a first and an
optional last day, what one occurrence is expected to cost (minutes, distance, zone, load), and whether it
uses training time. Its occurrences are expanded when read, never written into a week. An occurrence has no
status: a day working from home is not a missed session. A commitment is declared and expected, never
planned. It is ended, never deleted. Today the operator declares one by command; neither the athlete nor
their Claude can.

## Open questions

- Who should declare a commitment: the operator only, the athlete in the app, or their Claude?
- The rule is here, recognising a recording as an occurrence is in Data, and its rows are in the UI. Is that
  the right split?

## Works when

- AC-1: WHEN the audit sets planned volume beside the last 28 days THEN occurrences count on the planned side,
  shown apart from authored sessions.
  verified: tests/traen/app/test_plan_audit_dated.py::test_the_commute_stays_on_the_ramps_side_of_the_comparison
- AC-2: WHEN rest days, hard sessions or the long run are counted THEN occurrences are not.
- AC-3: WHEN a commitment ends THEN it is kept and still expands for the days it covered.
  verified: tests/traen/test_commitment_store.py::test_an_ended_commitment_still_expands_for_the_window_it_covered
- AC-4: WHEN a skip or an availability window that closes its sport covers a day THEN no occurrence falls on
  it.
