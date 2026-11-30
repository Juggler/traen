---
summary: "The text the athlete pastes into their Project instructions, so each chat starts from the plan."
intent: active
built: done
depends_on: [memory]
---

# Project block

The skill hands the athlete a short block to paste into their Claude Project's instructions. Every
conversation in that Project then uses plan_brief, athlete_overview and list_interactions before planning,
reviewing or recording; a log alone needs none of them, a check-in answer only list_interactions (D203). If one cannot be read, Claude tells the athlete, treats nothing in it as lapsed,
and asks before planning without it. The block carries no safety text and no link to a document.

## Open questions

- The block does nothing until each athlete pastes it, and a release cannot change one already pasted. Is
  it done before then?
