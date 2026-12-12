# Agenda

The principal's living plan: which threads are open, which questions researchers set aside, which directions
were abandoned and why, and what the next session should do first. Updated at the end of every session
(the `research` skill, step 6).

## Open threads

Each session's threads are ordered by consequence for an athlete's training and the cost of the next test (1-4 from
the pilot, 5-7 from the session on the tools and the memory system); "Next session" says which comes first.

1. **The run load gap and run duration** (`2026-12-11-load-model-assumptions`, its review). traen tells the coach
   that a run's HR-load to pace-load ratio outside 0.8-1.25 is a signal to corroborate (fitness, fatigue, illness,
   heat, hills). The review found the ratio rising with run duration (post hoc, p 0.006 on held-out runs), and all
   11 out-of-band readings sat below the band. If duration and the athlete's own offset explain them, the coach is
   asked to corroborate the formulas' shapes. Next test: preregister the duration slope and the band's hit rate after
   adjusting for duration and the athlete's ratio, on runs after this session (a new protocol test resets anchors).
2. **HR at pace against the EF trend, powered** (`2026-12-11-hr-output-signals`, its review). A power analysis
   first; an equivalence bound on the out-of-sample HR-speed slope against the slope the EF ratio implies, with the
   output gap named as the moderator; rides like for like (HR - b·NP against NP/HR); a summariser that reads the
   interval from `secs`. Data: the owner's runs after this session, or OpenData's other athletes once allowed. This
   is the first pass at the owner's example question on estimating changes in aerobic efficiency.
3. **Overnight readings: a second year, and what they change** (`2026-12-11-decision-information`, its review).
   Run the frozen `confirm.py` on 2027 with paired-sensor heart rate and the panel's both-sided lines; a preregistered
   pooled test of resting HR and sleep on unseen data; and the review's observation that the athlete trained less
   often after a flagged morning than the log explains (-12 points, -22 to -2): do the lines change training, and
   would the skipped sessions have gone badly?
4. **What the run readings can detect** (`2026-12-11-hr-output-signals`, pre-specified secondaries, not reviewed as
   a claim). The HR-at-pace figure's noise band at typical run counts (about ±5 bpm in 2026) and the run EF trend's
   ±5 % band (2.3 noise SDs, a true 3 % change read outside it about one time in six): if they hold, traen shows a
   number whose usual movement is noise, which deserves a reviewed answer before any design change.
5. **The brief's index cut on the real store** (`2026-12-11-memory-handoff`, its review). On synthetic two-year
   histories through traen's own code, expired items (past week items, ended phases, ended fact windows) stay
   listed, bring the index's all-or-nothing cut forward and then leave standing facts only counted, while the cut
   leaves a median 29-57 % of the brief unused; reading expired items as history delays the cut, it does not remove
   it. Whether the owner's store is near its cut decides whether this matters now: count its open items by kind,
   status and age on the read-only role (structure only; the lab does not read the store's text), which places the
   real store on the replay's grid. A further test sweeps the ended-window rate, counts the loss side (expired lines
   hidden) and, under a cap, asks whether a printed line changes a decision.
6. **The HRV word's false-word share** (`2026-12-11-shown-numbers-noise`, its review and `science-review.md`).
   Preregister the review's own test (the word computed from two disjoint sets of nights, and the false-word share of
   a signal-plus-noise model matched to it) on nights after this session: at or above 0.5 the "about half noise"
   reading survives; clearly below 0.4 it is refuted. Replicate in the same run the persistence the HRV and
   resting-HR 3-night means showed. Needs months of new nights; another athlete needs data the lab lacks.
7. **The dose labels, tested** (`2026-12-11-opening-reads`, its review). The frozen quiz decides only after an
   amendment (a `prereg-amendment-1.md`, as the review lists it): re-key or drop a16, equalise option lengths, add each label's natural
   misreading as a distractor, replace c16, freeze the prompt, the framing and how "not stated" scores, state how the
   controls were drawn, power it for repeated answers. Then the owner's cap (a few USD). The frozen items are outside
   git, in the claude.ai project's files (`research-lab-private/2026-12-11-opening-reads/`). Defining the five labels
   costs a few characters each, so the owner may prefer the change without the test (below).

## Handed to the owner

Candidate changes to traen from the session on the tools and the memory system. None is lab work: each goes through
the normal process (his decision, a WORKLOG row, the sport-science reviewer, the tiers in `AGENTS.md`).

- **The HRV word with its noise** (`science-review.md`, option a): a calibrated 95 % interval of the 7-day mean
  against its reference printed beside the word; the tests it needs are listed there. Its groundwork landed with
  D273: the 0.5 is sourced (E-S252), the noise-alone rate recorded (E-S253) and the skill's "about 19 %" corrected.
- **A rule in a tool result:** done (D273, `hrv_method` states the method only). The `wellness` definition's "a
  candidate needs a second signal" and the result's `corroboration_required` sit in the same tension with E-S183.
- **Sleep's 7-day word** compares a 7-day mean with a 28-night median, which tilts the word toward the side the
  nights skew to; compare like with like.
- **The order of the overnight readings:** nothing supports printing HRV first (E-S215 favours nocturnal HR).
- **Five dose labels** defined where the coach reads them: `mid`, `no review`, `1 of 28d planned`, a week's
  `intensity:`, and `onset` (now only in `session_context`'s result).
- **The brief's index** (expired items as history, a graded or recency-filled cut): only once thread 5's count shows
  the real store near its cut.

## Questions set aside

Each investigation's log says more.

From the session on the tools and the memory system (2026-12-11):

- The brief never prints reviews' lessons or closed hypotheses' outcomes (code reading): what they would cost is
  measurable, what they are worth needs a model as subject.
- If-then plans held in the store, a one-word state at the top of the brief, and read-back by the receiving
  conversation (I-PASS's contingency, illness severity and synthesis): each needs the store's text or a model as
  subject.
- The share and position of the never-cut rules part (priming): 52-57 % of the fixtures' peak-day brief, but the
  fixture has the store's shape before D259; needs the live store's shape (structure only).
- Whether skipping `athlete_overview` before a write costs anything; why `plan_items` and `put_plan_items` repeat
  in one visit (up to 10 and 6; the record holds no arguments); whether a write's answer should be checked against
  the rules in force (a model as subject).
- A week's run-load noise from two load bases disagreeing on one run (after thread 1); session RPE's retest noise
  (too sparse); time in zone's sensitivity to its anchor's error (needs per-second streams); CTL, ATL and TSB
  differences against the load model's error.

From the pilot (2026-12-11):

- Decoupling's pacing artefact (the ratio moves with output changes between halves): only 40 runs and 30 rides
  with a figure; better on many public athletes' streams.
- A positive control for the efficiency readings (runs after a break of 14 days or more): cheap once a reading is
  chosen.
- A wrist-sensor gate on the EF trend: wrist runs carried 2.5-3× the strap runs' noise in exploration; too few in
  2026 to test.
- Decoupling's test-retest reliability, and criterion validity against performance markers: no reliable criterion
  in these data.
- Whether CTL tracks performance: performance markers are sparse and selection-biased (the latent-state lens).
- The forecast's calibration beyond runs: the snapshot holds planned minutes, not planned loads.
- The swim flat rate (50 an hour), and unrecorded days read as rest: no second instrument, no ground truth.
- The ride load step when rides moved from HR on a provisional LTHR to power: needs resting HR and HRmax inputs the
  snapshot lacks.
- Whether the readings anticipate disruptions or illness: too few events, confounded by travel.
- Whether readiness during a hard block changes its fitness response (HRV-guided dosing): the most consequential
  of the decision questions, far beyond one athlete's power for an interaction.
- What predicts a missed planned session (about 50, too few); when a threshold retest is worth its hard day; RPE as
  the primary outcome (about 100 runs a year, too few to bound a negative).

## Abandoned directions

- Widening the HRV band to the 7-day mean's noise (`2026-12-11-shown-numbers-noise`, `science-review.md`, option b):
  the trials set the smallest worthwhile change on daily values, not on a 7-day mean's noise, so its premise is
  wrong; it would miss real drops (a whole-week fall of one spread read low on 0.53 of days against 0.87 now) and
  move gates (the concern streaks, Today's lines, the headroom veto). Only as an unusual-change threshold with no
  trial behind it, its miss rates shown to the owner.
- A ratio of word rates (NOR) as the share of a word that is noise (`2026-12-11-shown-numbers-noise`, its review):
  it ran above the false-word share in 80-100 % of simulated years; measure the false-word share.
- Counting label strings as undefined meanings (`2026-12-11-opening-reads`, its review): count meanings, in every
  text the coach reads, with a second rater.
- Adjusting EF and HR at pace for temperature and duration (`2026-12-11-hr-output-signals`, exploration): they
  explained under 1 % of the differences between runs at most 14 days apart, as `traen/analytics/efficiency.py`
  already assumes.

## Next session

1. **The cheapest decisive read first:** thread 5's count of the owner's open plan items by kind, status and age, on
   a session that reaches production's read-only role (structure only). It decides whether the memory thread
   matters now.
2. **Data before questions.** Two of the pilot's three investigations ended unable to decide on one athlete's
   held-out year. Ask the owner to allow the OSF host (GoldenCheetah OpenData's full set, thousands of athletes) or
   to run a session on his PC, then take thread 2 across athletes.
3. Thread 1 once enough runs have accrued since 2026-12-11 for the power its prereg states; thread 6 once months of
   new nights have.
4. Ask the owner for a model-spend cap if he wants threads 5 or 7 tested on a model; without one, both stop at
   their premise.
5. Every prereg states its power (the template's "Power"), and a brief states only data facts the principal checked.
   A quiz's design is checked for cues that decide it without reading (option length, a key the text contradicts)
   before it is frozen.
6. A lab fix before the next freeze: `register` pins the scripts a prereg names (their sha256 in the ledger), not
   only the prereg; two of this session's three preregs named code the ledger could not show as it was at the freeze.
