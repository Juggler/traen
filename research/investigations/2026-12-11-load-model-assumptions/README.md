---
id: 2026-12-11-load-model-assumptions
question: Is traen's load_score one scale across the measured instruments it sums (HR TRIMP against run pace and ride power)?
lens: assumption-audit
topic: load
status: finding
data: athlete,public
started: 2026-12-11
---

# Is traen's load one scale across the instruments it sums?

**Review** (`review.md`, added by the principal): unsupported as written; it survives with reservations restated as
the frozen rule reads it. The held-out median reproduces exactly and holds across block lengths, sensors, flags and
months, with no leakage. But the frozen rule calls an interval of 0.888-0.978 "undecided at 10 %", not "survives":
what the data earn is the preregistered H2, the HR load about 7 % (2-11 %) below the pace load on this athlete's easy
outdoor runs under one anchor test. The reviewer's own test found the ratio rising with run duration (post hoc,
+0.11 per log-hour on held-out runs, p 0.006; 0.883 on the shortest third against about 0.965 on the rest), so it is
not one conversion factor, and 17 of the 77 runs were scored on grade-adjusted speed. Rides stay undecided; the
recomputed HR load matched GoldenCheetah's own in exploration only. Scores V2 O1 E2 S2 R2 F3.

**Why it matters.** Every load number the coach reads (a week's load, CTL, ATL, TSB, the forecast's planned load,
monotony, strain) adds up `load_score` from whichever instrument scored each session: power, run pace, heart rate,
an RPE ladder or a flat rate. traen normalises each so one hour at threshold = 100 and sums them as one unit. If
two measured instruments put the same session on different scales, a change of instrument (a power meter, a new
threshold pace, an LTHR from a test instead of a model) moves CTL with no change in training, and the run "gap"
readings the coach is given are partly the formulas' own shapes. This athlete's load changed instrument twice for
runs and rides in the last 20 months, and about a third of the last 90 days' load rests on flat or planned rates.

**What was tested.** Of nine assumptions listed in `log.md`, this one: on the same sessions, does the HR load equal
the output load? Two preregistered tests (`prereg.md`): the owner's runs, where traen stores both its pace load and
its HR load (explored on April-August 2026, confirmed on September-December); and the public cyclist's rides,
recomputed with traen's formulas from the streams (explored on 2005-2011, confirmed on 2012-2015).

**What was found.**
- Runs (empirical observation, confirmed): the HR load is a median 0.935 of the pace load on held-out runs (95 %
  interval 0.888-0.978), per-run spread about 12 %. The assumption survives for this athlete's runs at about the
  pace instrument's own 10 % error (`finding.md`).
- Rides (undecided): in exploration the HR / power ratio fell with ride variability and rose with duration, as
  practitioners expect; the held-out rides were too alike to test it, and neither effect replicated. The per-ride
  disagreement stayed wide in both windows (robust SD about 0.4 in log units), descriptive only.
- Descriptive: the run gap band is centred on 1 while this athlete's ratio sits near 0.93, so all 11 out-of-band
  readings in 77 runs were "internal below external".

**Open.** The step in ride load per hour when this athlete's rides moved from HR (on a provisional LTHR) to power;
whether interval runs, where average-speed rTSS under-reads the work, break the run agreement; and whether the gap
band should centre on the athlete's own ratio. See `log.md`, "Not done, and why".

Files: `log.md` (the record), `prereg.md` (frozen), `gc_loads.py` (both loads from the public streams),
`confirm_gc.py`, `confirm_runs.py` (the two confirmatory analyses), `finding.md`.
