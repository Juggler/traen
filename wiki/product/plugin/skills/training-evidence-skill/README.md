---
summary: "The project's science reviews as graded, cited findings the athlete's Claude weighs; one file per theme."
intent: active
built: partial
---

# training-evidence

The skill carries what the project's sports-science reviews concluded to the athlete's Claude, so a
decision rests on checked evidence rather than recall (WORKLOG D238). Its description names the themes and
sits in every conversation; its short body defines five grades and indexes the themes; each theme is a file
Claude opens only when a question needs it. A finding opens with its grade, names its population and cites
its paper, so it can be fetched. It states evidence and never a rule: the decision stays Claude's. Recovery
and readiness and illness are written; injury risk and intensity add theirs as their reviews finish.

## Open questions

- Does the athlete's Claude open a theme when a plan decision rests on it? Read from real chats.

## Works when

- AC-1: WHEN the plugin is released THEN each finding in a theme file opens with a grade the body defines
  and, unless untested, cites a PMID or DOI.
  verified: plugin-skill
- AC-2: WHEN a theme file uses the listed referral, red-flag or prescribing wording THEN the release is refused.
  verified: tests/traen/harness/test_harness_plugin_skill.py::test_a_prescription_or_referral_fails
- AC-3: WHEN the plugin is released THEN every theme file is dated, named by the body and within its cap.
  verified: plugin-skill
