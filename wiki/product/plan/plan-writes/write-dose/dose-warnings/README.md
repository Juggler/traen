---
summary: "Each dose week names the plan check's warnings on it by code, with the dates of the sessions they name."
intent: active
built: done
depends_on: [plan-audit]
---

# Dose warnings

Each week in a session write's answer ends with the plan check's warnings on it: each code once, with the
dates of the sessions its warnings name, or none. Information notes are left out, the messages stay in the
plan check, and the brief leaves the line out. WORKLOG D231.

## Works when

- AC-1: WHEN the week holds warnings THEN each code is named once with its sessions' dates.
  verified: tests/traen/test_dose_render.py::test_audit_flags_name_each_warning_code_once_with_its_sessions_dates
- AC-2: WHEN only information flags or none are raised THEN the line reads none.
  verified: tests/traen/test_dose_render.py::test_audit_flags_leave_an_info_out_and_say_none_when_nothing_warns
- AC-3: WHEN a write lands THEN the line is last in its week, and the brief does not print it.
  verified: tests/traen/app/test_put_sessions_dose.py::test_the_answer_opens_with_the_dose_of_the_week_it_wrote, tests/traen/plan_items/test_brief_dose.py::test_the_dose_and_block_parts_come_second_and_third_and_are_never_cut
- AC-4: WHEN the plan check answers THEN its flags leave the sessions' dates out.
  verified: tests/traen/test_dose_render.py::test_the_fields_the_dose_reads_stay_out_of_plan_audits_answer
