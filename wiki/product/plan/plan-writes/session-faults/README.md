---
summary: A write that breaks the session format is refused, naming the fault and its repair.
intent: active
built: done
depends_on: [structured-authoring]
---

# Session faults

Each session a write sends is checked before anything lands, and a fault refuses the whole write, named with
its repair. The faults: a session that does not fit its sport's shape or lists; a day that is not a date; a
rep scheme, a prescribed rest or a joined set in a work step's prose; a quantified fuelling dose
in prose; a faulty intensity target; strength minutes outside their band; a test without its protocol, or a
protocol on a session that is not a test; an authored effective intensity; a new or changed key-session link,
which may only stay as stored. Only the sessions sent are judged: a fault on record blocks no other write,
and a session sent again meets today's rules. An open step with no time, or a coaching code in a title, is
shown by the audit and never refuses.

## Works when

- AC-1: WHEN a work step's description holds a rep scheme with its rest THEN the write is refused, naming the
  fault, and nothing lands.
  verified: tests/traen/app/test_put_sessions.py::test_one_faulty_session_refuses_the_whole_call
- AC-2: WHEN a stored session breaks a rule THEN it blocks no write that does not send it, and sending it
  again is refused.
  verified: tests/traen/app/test_put_sessions.py::test_only_the_submitted_sessions_are_validated
- AC-3: WHEN a new session sets a key-session link THEN the write is refused.
  verified: tests/traen/app/test_put_sessions.py::test_the_gates_hold_on_every_submitted_session
- AC-4: WHEN a session's day is a weekday name THEN the write is refused.
  verified: tests/traen/app/test_put_sessions.py::test_a_weekday_is_not_a_date
- AC-5: WHEN a session has an open step with no time THEN the audit lists it as a warning, never as a
  blocker.
  verified: tests/traen/app/test_plan_audit_dated.py::test_the_session_checks_split_into_what_put_sessions_refuses_and_what_it_does_not
- AC-6: WHEN a rep scheme is in a step with no intent, a work step's open instruction, or the description of a
  session of only a warm-up and a cool-down THEN it is refused.
  verified: tests/traen/plan/test_validation.py::TestStructureInProse::test_fail_a_leaf_with_no_intent_is_read_as_work, tests/traen/plan/test_validation.py::TestStructureInProse::test_fail_a_work_leafs_open_instruction_is_read_like_its_description, tests/traen/plan/test_validation.py::TestStructureInProse::test_fail_the_session_description_when_no_step_could_carry_the_set
