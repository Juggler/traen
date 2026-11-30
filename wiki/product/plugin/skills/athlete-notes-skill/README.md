---
summary: "How the plan is kept in traen; loads whenever training is planned or reviewed."
intent: active
built: done
depends_on: [memory]
---

# athlete-notes

The skill teaches the athlete's Claude to keep the plan in traen. Its description names the three opening
reads, plan_brief, athlete_overview and list_interactions, and makes it load whenever Claude plans
or reviews the athlete's training; a log or a check-in answer alone needs none (WORKLOG D203). Its body
opens with the question the plan answers: what each session should accomplish for the athlete's goal, and what dose serves it (WORKLOG
D202). Then it says where the dose is read, how a record is kept, and what to do when a read fails. It
carries no safety text (WORKLOG D120). For a new athlete it hands over the Project block.

Its folder keeps the name athlete-notes, which is the installed path. It reaches each athlete when their
Claude syncs the plugin.

## Open questions

- Its delivery in claude.ai has not yet been seen. Is it done before the owner's hand test passes?
- The skill's delivery and the Project block are here; the records' shape is in the plan's memory. Is
  that the split?

## Works when

- AC-1: WHEN the plugin is released THEN the skill's frontmatter is only its name and description, the
  description within 300 characters and the body within 7,500.
  verified: plugin-skill
- AC-2: WHEN the plugin is released THEN the skill's description, body and block name the three opening reads.
  verified: tests/traen/harness/test_harness_plugin_skill.py::test_the_description_the_body_and_the_block_name_the_three_opening_reads
