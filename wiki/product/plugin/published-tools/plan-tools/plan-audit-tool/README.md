---
summary: "Audits the planned weeks, or a draft, against the athlete's history."
intent: active
built: done
depends_on: [plan-audit]
---

# plan_audit

Claude runs this on the weeks it plans, before writing them. For the ISO weeks holding a date range (at
most four), or the weeks a draft touches, it returns per sport the planned volume against last week and
the 28-day average, the longest run against the last 30 days, each session's prescription, the hard
sessions and the recovery counts. Each section says what it counts.

A draft, sessions as put_sessions would leave them, is audited without writing anything. Flags and
warnings are advisory; only the submission blockers name content put_sessions would refuse. What the
audit checks belongs to the plan.

## Works when

- AC-1: WHEN a draft is audited THEN it is read as put_sessions would leave the plan, and nothing is
  written.
  verified: tests/traen/app/test_plan_audit_dated.py::test_a_draft_is_audited_as_put_sessions_would_leave_it_and_nothing_is_written
- AC-2: WHEN the range spans more than four ISO weeks THEN the call is refused, naming the limit.
  verified: tests/traen/app/test_plan_audit_dated.py::test_more_than_four_iso_weeks_is_refused_naming_the_limit
