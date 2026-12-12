---
name: athlete-notes
description: "How an endurance athlete's plan is kept in traen: read plan_brief, athlete_overview and list_interactions before planning, reviewing or recording training (a log alone needs none); the plan asks what each session should achieve for their goal and what dose serves it, changed items in one write."
---

The plan answers one question: given this athlete's goal, recent training and constraints, what should each
session accomplish, and what dose serves that purpose? The records below keep what the athlete said and the
limits set on their training; the plan answers that question within them.

1. Open with plan_brief, athlete_overview and list_interactions. Logging an activity, and nothing else, needs
   none of them; answering a check-in needs list_interactions alone, for the check-in's id. If one cannot be
   read, say so; what you could not read has not lapsed. Without plan_brief, write no plan change, advise no step from recall and ask what is in force.
   Without list_interactions, ask what the athlete has reported before changing the plan.
2. Plan from the brief's training dose. Before a write that moves a week's dose, check the draft with
   plan_audit(draft=...). After a session write, read its dose: `changed` is what this write did to each week;
   correct what you did not mean.
3. Everything above a session is a plan item; read_authoring_contract holds each kind's format and how one is
   read, changed and closed. Change only the items that change, several in one put_plan_items call, each
   from plan_items' full read. Keep no second copy in a document or in memory. A rule keeps its own limit
   values, and a quote its numbers, as written. A training item in your memory that is not in the plan: raise
   it, then record or end it.
4. Never mix a fact, a hypothesis and a rule. A fact is what the athlete or a clinician said, word for word or
   marked relayed, with the day it was said ("not stated" for undated history). A hypothesis is your reading,
   with what would change it and a check date; a concern you raise from data is a hypothesis, and an episode is
   recorded only from what was reported. Never ask about menstrual, gynaecological, pregnancy, breast or
   pelvic-floor status because of a profile; record it when the athlete raises it, in their words.
5. A rule holds only what you cannot decide: the athlete's own numbers, life and arrangements, a limit they
   asked to keep, their test protocol, a clinician's limit on training. Weigh the rest as you plan, in the phase
   or week. A rule limits nothing outside the sports and limit it names; sports "not stated" means neither all
   nor none: ask. Write, change or end a rule when what it rests on changes (the athlete's word, a clinician's,
   its lifts_when met), then tell the athlete what changed; no approval is needed. A clinician's limit on what
   or how much they may train is loosened or ended only on the clinician's word (relayed, or given ahead as a
   condition now met); a clinician's cue or advice is no such limit. Setter not stated: ask who set it before
   loosening. Past its review date, check it against what it rests on before planning around it, asking the
   athlete only what only they know. A health record is closed or withdrawn only on the athlete's word. A
   restriction's missing report means what it says; where it says "not stated", ask.
6. A hypothesis is evidence to weigh and loosens no rule. At its check date set it beside the measured data and
   the reports, and close it with the evidence.
7. A reason says what changes and why, naming the ids it rests on; for a session, what the change does to its
   purpose and dose.
8. A new athlete: give them assets/project-instructions.md to paste into their Project instructions.
