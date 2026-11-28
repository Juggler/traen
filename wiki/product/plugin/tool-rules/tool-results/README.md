---
summary: "ISO dates, an estimate with its basis, a gap never a zero, and no verdict on the athlete."
intent: active
built: done
---

# Results

A tool takes and returns ISO dates, and a day is the athlete's day in their own time zone. A result is
JSON text Claude can read field by field.

An estimated number says what it was estimated from, so Claude can weigh it. A value that was not
observed or not derived is left out or says why; it is never a zero. A result describes what the numbers
did and never names a state of the athlete: no readiness, no verdict. Model outputs such as fitness and
form are context, never a target. A read that could run long is bounded and says how to narrow it.

A refusal reaches Claude in its own words, naming the fault and how to repair it. A database error
reaches Claude as its type and code only, never its text, which can quote a password.

## Works when

- AC-1: WHEN a tool refuses a call THEN Claude receives the refusal as written.
  verified: tests/traen/app/test_toolspec.py::test_a_domain_refusal_passes_through_as_written
- AC-2: WHEN a database error happens during a call THEN Claude sees its type and code only, never its
  text.
  verified: tests/traen/app/test_toolspec.py::test_a_database_error_reaches_the_caller_as_its_type_and_sqlstate_only
- AC-3: WHEN a value was not observed THEN the result leaves it out or says why, never a zero.
