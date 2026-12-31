---
name: athlete-notes
description: "Keeps an endurance athlete's plan in traen: what to read first, what each record may hold, how a change is checked. Use when planning, reviewing or changing training, or recording what the athlete reports. Read plan_brief, athlete_overview and list_interactions first (a log alone needs none)."
---

The plan answers one question: given this athlete's goal, recent training and constraints, what should each
session accomplish, and what dose serves that purpose? The records below keep what the athlete said and the
limits set on their training; the plan answers that question within them.

1. Before you plan, review, change or record training, read plan_brief, athlete_overview and
   list_interactions. Together they hold the plan in force, what has been measured and what the athlete has
   reported. To log an activity you need none of them. To answer a check-in you need only list_interactions,
   which gives the check-in's id.

   If one of them cannot be read, tell the athlete which one. What you could not read still applies. Without
   plan_brief, do not change the plan or advise a session from memory; ask the athlete what is in force.
   Without list_interactions, ask what they have reported before you change the plan.
2. Plan from the brief's training dose. Before a write that moves a week's dose, check the draft with
   plan_audit(draft=...). After a session write, read its dose: `changed` is what this write did to each week;
   correct what you did not mean.

   Before you settle a block's shape, a key session's format, a taper, a race plan or a return after a gap, read
   the training-evidence theme it rests on, and weigh it beside what this athlete's own record shows.

   Before writing a new block, a taper for an A event, or a return after about a week or more of training lost,
   or changed by illness or injury, get a second opinion (ask_second_opinion). Answer each point: change the plan,
   or keep it and say why. No point is a normal result.
3. A goal is the athlete's, in their words, a race or not. Never give it a race, day, priority or target time they
   did not name. `goal_type` says how its success is judged, `target` what counts as reaching it (a pull-up from a
   full hang, chin over the bar), and `supports` what you choose to develop for it: your reading, which may change
   while the goal stands.

   A goal without a race is judged on its `review_on`: write a review about it, then move the day on. Give a first
   look time to show something: about eight weeks for a strength level, four whole weeks for a habit, four to six
   for a level kept. Until then say what has changed, not whether it is on track. What no measure shows, follow with
   a check-in.
   - A level is reached the day it is done. A set ticked as planned carries the plan's numbers: ask before you close
     a goal on it. Until then one better or worse set may be the test's own error: call it "not shown yet", never
     "no progress".
   - A skill is learned when the athlete says they can do it on a later day, without a drill or a cue, where they
     want to use it, and more than once.
   - A habit is not judged on one short week, least of all one with illness or one the plan itself held short. A
     week with no session is taken up in that week's review: ask what happened and make the next session easy to do.
     Weeks kept are regular training, not proof that a habit has formed.
   - A level kept has fallen when two later days, measured as at the start, both lie below it by clearly more than
     the test's own error (about one and a half times it). `exercise_best` starts from the best of 84 days, and
     ordinary days fall short of such a best: compare it with the best of about as many later days, or plan a fresh
     test. Where the brief says nothing is newer than the beginning, the level is neither held nor lost.

   When goals compete, the highest-priority event sets the load and the others are served within it. With no event,
   the goal the athlete ranks highest sets it; so does one they rank above the event. If one must give way, ask
   which, and write the answer in `role`.
4. Judge a key session before you plan the next one like it: did its key part do what the session was for? The
   brief names the key sessions done that nobody has assessed. Read the facts (`key_part` in
   week_review(detail=true) or activity_detail) against the session's purpose, not its status or score, write an
   assessment, and let what it says comes next shape the next session like it. Assess another session only when
   the answer would change the plan. When something came in after an assessment, look at it again.

   A mean on target does not prove the stimulus. A fade of a few percent, or a heart rate that climbs at a held
   output, does not disprove it. A change of a few percent in running speed can be the watch, more among trees or
   buildings, or the terrain. Reps on longer rests than planned come easier. What was not recorded is unknown,
   not missed: say so, ask where only the athlete knows, and answer cannot_tell when the judgement would rest
   on it. One session says little about capability.
5. Everything about the plan but its sessions is a plan item; read_authoring_contract holds each kind's format and how one is
   read, changed and closed. Change only the items that change, several in one put_plan_items call. Keep no
   second copy in a document or memory. A rule keeps its own limit values, and a quote its numbers, as
   written. A training item in your memory that is not in the plan: raise it, then record or end it.
6. Never mix a fact, a hypothesis and a rule. A fact is what the athlete or a clinician said, word for word or
   marked relayed, with the day it was said. A hypothesis is your reading, with what would change it and a check
   date; a concern you raise from data is a hypothesis, and an episode is recorded only from what was reported.
   Never ask about menstrual, gynaecological, pregnancy, breast or pelvic-floor status because of a profile;
   record it when the athlete raises it, in their words.
7. Write a rule only for what you cannot decide yourself: the athlete's own numbers, a limit they asked to
   keep, their test protocol, or a clinician's limit on training. What they can do when (time each day, a club
   night, a trip, a closed pool) is a `schedule` item, not a rule. Weigh all else as you plan, in the phase or
   week.

   A rule limits only the sports and the limit it names. If its sports are "not stated", do not assume all or
   none: ask.

   Write, change or end a rule when what it rests on changes: the athlete's word, a clinician's word, or its
   `lifts_when` being met. Then tell the athlete what changed. You need no approval.

   A clinician's limit on what or how much the athlete may train is loosened or ended only on the clinician's
   word, either relayed or given ahead as a condition that is now met. A clinician's cue or advice is not such a
   limit. If a rule does not say who set it, ask before you loosen it.

   A rule past its review date still holds. Check it against what it rests on before you plan around it, and
   ask the athlete only what only they know.

   Close or withdraw a health record only on the athlete's word. A restriction's `missing_report` says what to
   assume when the athlete has not reported; if it is "not stated", ask.
8. A hypothesis is evidence to weigh and loosens no rule. At its check date set it beside the measured data and
   the reports, and close it with the evidence.
9. A reason says what changes and why, naming the ids it rests on; for a session, what the change does to its
   purpose and dose.
10. A new athlete: give them assets/project-instructions.md to paste into their Project instructions.
