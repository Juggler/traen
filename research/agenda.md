# Agenda

The principal's living plan: which threads are open, which questions researchers set aside, which directions
were abandoned and why, and what the next session should do first. Updated at the end of every session
(the `research` skill, step 6).

## Open threads

Ordered by consequence for an athlete's training and the cost of the next test.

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

## Questions set aside

From the pilot (2026-12-11); each investigation's log says more.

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

- Adjusting EF and HR at pace for temperature and duration (`2026-12-11-hr-output-signals`, exploration): they
  explained under 1 % of the differences between runs at most 14 days apart, as `traen/analytics/efficiency.py`
  already assumes.

## Next session

1. **Data before questions.** Two of the pilot's three investigations ended unable to decide on one athlete's
   held-out year. Ask the owner to allow the OSF host (GoldenCheetah OpenData's full set, thousands of athletes) or
   to run a session on his PC, then take thread 2 across athletes.
2. Thread 1 once enough runs have accrued since 2026-12-11 for the power its prereg states.
3. Every prereg states its power (the template's "Power"), and a brief states only data facts the principal checked.
