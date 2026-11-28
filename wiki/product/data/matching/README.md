---
summary: Links each activity to the planned session it carried out, and judges how it went.
intent: active
built: done
depends_on: [plan]
---

# Matching

Matching puts the plan beside what was done. It links an activity to the planned session it carried out,
picks one activity when two claim a session, gives each session its status, compares a structured session rep
by rep, and reads a month of sessions for patterns.

Two rules hold across it. A link is sport-strict and a false link is worse than none: a wrong link takes a
session's record away from the activity that earned it. And a judgement is made on read from what is stored,
so a changed rule or an edited plan reaches every past week without rewriting history. The rules are in
[the data pipeline](../../../data-pipeline.md#matching-activities-to-sessions).

## Open questions

- Session status, interval adherence and the execution flags compare the plan with what was done. Should they
  follow the forecast and the plan audit to Plan?
- Scoring the expected response and the prediction record against an activity is a comparison like matching.
  Does it belong here or with the plan that writes them?
