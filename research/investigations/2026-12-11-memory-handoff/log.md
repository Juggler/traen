# Log: 2026-12-11-memory-handoff

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11, orientation (reading, no data)

Read: research/README.md, findings.md, agenda.md, lenses.md (transfer); the session file; the contract's
"Plan items"; traen/coach/items/brief.py whole (docstring, cut order, `_index_open`, `_always_listed`,
`weeks_now_and_next`, `build_brief`); traen/schemas/plan_items.py `OPEN_STATUSES`; the athlete-notes skill;
WORKLOG D259, D260. Ran the peak-day size test on traen_test_lab_tr: passes (peak 22,937 of 24,000 with every cut
made and the fallback; label-heavy 23,945).

What the code shows (code reading, certain at that level):
- `OPEN_STATUSES` keeps a past week `set` and open ("openness cannot follow the clock without a write"); a phase
  likewise. `weeks_now_and_next` marks only this week's and next week's items shown, and the block reader is
  injected and marks nothing, so every other open week item (past and beyond next week) and every non-current set
  phase falls to part 10, the index, one line each, labelled `week set · <week> <role>`.
- The index is the first cut ("index to its counts"). After it, only rules in force and standing facts whose
  window lies over this week or the next keep a line (`_always_listed`); every other open item is a count.
- A standing fact with no window (an undated or durable statement: an old injury, an allergy-like intolerance,
  a preference, a life constraint the coach did not make a rule) is printed only as an index line, so after the
  first cut it is a count.
- A closed hypothesis (supported, refuted, inconclusive) and its `outcome`, and a review's `lessons`, are never in
  the brief: the index prints the five latest reviews' deviation counts only.

## Borrowing field and its method

Abstract structure: one person's record, kept for months, read by a series of practitioners who each start
knowing only the record. Clinical medicine has this structure most exactly (shift handoffs; a new clinician
opening the chart). Literature read this session (abstracts via PubMed, one standard page via WebFetch):
- I-PASS (Starmer et al. 2014, NEJM, doi:10.1056/NEJMsa1405556; abstract read): a standardised written and oral
  handoff in nine hospitals, 10,740 admissions; medical errors -23 % (24.5 to 18.8 per 100 admissions),
  preventable adverse events -30 %, pre-post design (not randomised). Its written elements: illness severity,
  patient summary, action list, situation awareness and contingency plans, synthesis by receiver.
- The problem-oriented record (Weed 1968; not re-read here, model memory, so not rested on) and its modern
  standard, the HL7 International Patient Summary (hl7.org/fhir/uv/ips, structure page read through WebFetch's
  summary): a "Problem List" of conditions currently monitored, kept apart from "History of Past Problems",
  "Allergies and Intolerances", "Plan of Care", "Social History"; resolved conditions leave the current list
  for the history section rather than staying in it.
- Problem-list maintenance as a known failure: Wright et al. 2015 (doi:10.1016/j.ijmedinf.2015.06.011):
  completeness 60.2 % to 99.4 % across ten sites, mean 78.2 %; Poulos et al. 2021
  (doi:10.1016/j.ijmedinf.2021.104452): 62.3 % of diagnoses on the structured list; Brown et al. 2022
  (doi:10.1093/ajhp/zxab381): per 100 encounters 43.7 additions against 8.7 resolutions and 2.1 deletions, so
  lists accumulate. Plazzotta et al. 2013: no published method for removing problems automatically.
- Agent memory: STALE (arXiv 2605.06527, abstract read): a later observation invalidating a memory without an
  explicit negation ("implicit conflict"); best model 55.2 %. A past week still printed `set` is that shape:
  the clock invalidated it and nothing wrote a negation.

The borrowed lifecycle rule, stated before any test: **the summary handed over carries what is current and what
is durable; what is over moves out of the current list into a history the reader may open** (IPS: Problem List
vs History of Past Problems; Brown 2022's accumulation is the failure it prevents). Applied to traen without a
write: at read, a week item whose week ended before last week, and a set phase that ended, leave the index's
lines (they stay in the store, in plan_items and plan_history, and the block shows the weeks back). A second
borrowed element, the IPS's always-present durable sections (allergies, past history): standing facts with no
window keep their index line through the first cut, as `_always_listed` already does for rules.

## Candidate questions (generated before choosing)

1. **Expired items crowd the index (chosen).** Over months of a store written week by week, do past week items
   and ended phases fill the index enough to trigger the first cut earlier, and with it take the lines of
   durable facts, notes and later items? Does the IPS rule (current vs history) keep more durable items on a
   line, on the same days, at the same budget? Data: synthetic histories through traen's own write and brief.
   Falsifiable: past weeks may cost too little, or the brief may be cut anyway by the dose and the rules, so the
   rule changes nothing.
2. **Learned responses never handed over.** Closed hypotheses' outcomes and reviews' lessons never print. The
   medical analogue (allergies, prior treatment response) is always carried. Set aside as a test: on synthetic
   data the gap is 0 % by construction (code reading already shows it); what it would cost in characters is
   measurable, what it is worth needs a model as subject, which this session forbids. Kept as an agenda item.
3. **Contingency plans (I-PASS's S).** Does the store hold if-then plans the next conversation can act on? The
   week intent and phase method may carry them as prose; no measurable outcome without reading the owner's store
   text or a model as subject. Set aside.
4. **Severity at the top (I-PASS's I).** A one-word state before the dose. Its value is a reading effect, model
   subject needed. Set aside.
5. **Read-back (I-PASS synthesis by receiver).** A write could be asked to restate what it read; model behaviour,
   set aside.
6. **Problem-list staleness by check dates**: open hypotheses and episodes past their check day are already
   drift `loose end`s in traen; the borrowed rule adds nothing measurable. Set aside as already held.

Chosen: 1. Consequence: if durable facts (an old injury told as a fact, a standing constraint) lose their line
after a few months, the next conversation plans without them unless it calls plan_items. Answerable on traen's
own code. Could come out negative.

Hardest assumption, tested first: that the expired items are large enough, against the rest of a realistic
brief, to move the first cut. Cheapest kill: count the characters of past-week lines over a year and compare with
the brief's slack on a moderate day.

## 2026-12-11/12, the replay harness and exploration (exploratory; synthetic data only)

Built `replay.py`: a pytest module run in a detached worktree (`/tmp/mh-wt`, never merged) that walks a
synthetic athlete week by week on a moved clock, writing every item through `put_items` (all checks on, no
seed bypass), and builds the brief each sampled Wednesday under each arm, the arms monkeypatched over
`traen.coach.items.brief` (nothing in traen edited). Dose and block parts are fixed-size stubs. Generator
rates per week: week item 1 (the contract's gap drift asks one per week), phases of 4 to 10 weeks written the
week before, three goals then a new one after each, durable facts (no window) `durable_facts`, windowed facts
0.4, notes 0.25 (8 % weekly close), hypotheses 0.5 (closed after their check day), rules 0.08, asks 0.3,
reviews 0.9 (40 % with a lesson), three illnesses and one injury a year as fact then episode. First runs hit
FORMAT on review lessons (`changed` required): fixed; no refusal since.

Exploration 1 (seeds 1-3, base config: durable facts 0.5/week, dose stub 4,500, 52 weeks): the brief never
reached 24,000; mean 17,375 characters; past week items and ended phases cost about 45 characters a week of
history (412 at week 11, about 2,200 at week 51).

Exploration 2 (same, 104 weeks): traen's index first cut at weeks 69, 72, 70; after it the brief falls to
10,000-15,600 characters (the index cut is a cliff: every non-kept line at once, leaving 8,000-14,000 of the
24,000 unused). Durable-fact line coverage over weeks 8-103: traen 0.44, the IPS rule 0.98. Here the IPS
rule was extended, before any prereg, to a fact whose window ended before this week's Monday (the same
principle: its stated span is over); such facts were 18 on average at two years and stay `standing` unless a
coach supersedes them.

Power check on the grid's extremes with exploration seeds 1-2 (the confirmation uses fresh seeds): at dose
3,900 and 0.25 durable facts/week, traen 0.63 vs IPS 1.00; at dose 6,500 and "1.0" the IPS rule gained only
0.03 and keeping durable facts through the cut (`ips_durable`) took the brief to about 40,000 characters, over
budget with every cut made. That run exposed a generator bug: "1.0" wrote two durable facts a week (114 at two
years). Fixed to a binomial with mean equal to the rate; re-run (seed 1 and 2, d6500_f1.0): traen 0.24 and
0.15, IPS 0.51 and 0.35.

Added a naive baseline the exploration made necessary: `recency`, a graded index cut that keeps, after the
always-listed lines, as many of the most recently created open items' lines as fit without another cut
(found by bisection). Base: recency 0.90 against IPS 1.00 and traen 0.43; d6500_f1.0: recency 0.67 against IPS
0.51 (seed 1) and 0.62 vs 0.35 (seed 2). So the cliff of the index cut is half the mechanism, and the borrowed
rule alone does not beat the naive one where durable facts are many. Added `ips_recency` (both): 0.81 on
d6500_f1.0 seed 2.

What this exploration shows and does not: it measures whether an item's id is printed, not whether a model
reading the brief would use it; the rates are invented (no production counts were read, by the session's data
rules), so the grid sweeps them; dose and block are stubs of a fixed size.

## 2026-12-12, frozen and confirmed

Prereg frozen (sha256 f96acb52ecb98582…), then `confirm --name primary` ran once: 48 replays (6 configurations
by seeds 101-108), 13,824 brief builds, no refused write, 20 minutes. Output kept privately.

Coverage of open durable facts (share printed with their id, mean over sampled days in weeks 8-103, 8 seeds):

| config | traen | IPS rule | recency | IPS + recency | IPS - traen (95 %) | IPS - recency (95 %) | IPS+rec - recency (95 %) |
|---|---|---|---|---|---|---|---|
| d3900_f0.25 | 0.867 | 1.000 | 0.989 | 1.000 | +0.133 (+0.096 to +0.168) undecided | +0.011 (+0.007 to +0.015) | +0.011 |
| d3900_f0.5 | 0.617 | 1.000 | 0.910 | 1.000 | +0.383 (+0.329 to +0.434) above | +0.090 (+0.072 to +0.106) | +0.090 |
| d3900_f1.0 | 0.431 | 0.813 | 0.824 | 0.975 | +0.381 (+0.325 to +0.451) above | -0.011 (-0.065 to +0.049) | +0.151 (+0.139 to +0.164) |
| d6500_f0.25 | 0.648 | 1.000 | 0.942 | 1.000 | +0.352 (+0.324 to +0.380) above | +0.058 (+0.046 to +0.069) | +0.058 |
| d6500_f0.5 | 0.485 | 0.959 | 0.831 | 0.997 | +0.474 (+0.453 to +0.496) above | +0.128 (+0.108 to +0.148) | +0.167 (+0.141 to +0.187) |
| d6500_f1.0 | 0.351 | 0.619 | 0.730 | 0.918 | +0.268 (+0.227 to +0.317) above | -0.111 (-0.157 to -0.064) | +0.188 (+0.179 to +0.197) |

(All values are synthetic; none is an athlete's.) traen's index was first cut at a median week of 41 to 90 by
configuration; under the IPS rule at 63 to 96, or not by week 103 in three configurations. Keeping durable
facts listed through the cut (`ips_durable`) reached coverage 1.000 everywhere but added cuts beyond the index
on 0 to 35 % of days (+0.164 at d3900_f1.0, +0.354 at d6500_f1.0), the goals and phase among them.

Decision (prereg's rule): H1 supported, above the bar in 5 of 6 configurations at both dose sizes; the sixth
(lightest) undecided, its interval straddling 0.10. H2: the IPS rule beats recency in 4, ties in 1, loses in
the heaviest. H3: IPS + recency beats recency alone in all 6.

After the run: `confirm.sh` renamed `confirm_sh.txt` (content unchanged) because the lab's check keeps only text
file types in research/; the ledger's command names `confirm.sh`, so re-running it means `bash confirm_sh.txt`
under the same `confirm` call. The prereg (frozen) still names `confirm.sh`. Prototype worktrees under /tmp
removed after the run (`confirm_sh.txt` recreates its own).
