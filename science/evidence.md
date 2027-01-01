# Evidence

The checked claims traen's rules rest on. The rules for this file and the source library are in
[`README.md`](README.md).

```
### E-S01: <short claim>
- **Claim:** <exact, with numbers and units>
- **Source:** [<author year>](sources/<note>.md), …; or "none"
- **Strength:** meta-analysis | consensus | study (population) | method definition | practitioner | none
- **Checked:** <date>, by <agent>, for <WP or decision>
- **Used in:** <file (symbol) or rule>; **Status:** current | superseded by E-…
```

## Claims

### E-S01: Swim TSS cubes a pace IF taken over moving time, rests excluded
- **Claim:** sTSS = IF³ × hours × 100, IF = swim speed / threshold swim speed, speed and hours over swimming
  time, rest excluded; worked example 1600 m in 23:10 at 69 vs 75 m/min → IF 0.92, sTSS 30.1.
- **Source:** [Fitzgerald & McGregor 2011](sources/fitzgerald-2011-swim-tss.md)
- **Strength:** method definition
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP12 (replayed pre review)
- **Used in:** `traen/transformers/swim_report.py` (`SWIM_LOAD_EXPONENT`), as the parse gate's pace-weighted
  reading measure and the swim label gates' (`summary_pace_reading`, `swim_pace_weighted_reading`) only, rest charged at `REST_SPEED_RATIO` (about 2.7/h) where the source charges 0; no longer
  a swim's load (E-S107); **Status:** current as the method's definition

### E-S02: Friel's session RPE table gives TSS per hour directly
- **Claim:** a session rated on a 1–10 RPE scale scores a fixed TSS per hour (RPE 4 = 50, RPE 6 ≈ 70 in the worked
  example), for sessions without a device, swimming included, with no sport-specific exponent. The full table is an
  image and was not read as text.
- **Source:** [Friel 2009](sources/friel-2009-estimating-tss.md)
- **Strength:** practitioner
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP12 (replayed pre review)
- **Used in:** `traen/rpe.py` (`SESSION_RPE_TABLE`, `manual_session_if`); the swim cube departed from the source
  (RPE 5, read as 2, stored 16.4/h where the table gives about 30); F6 revised it (finish list R2 item 2 and its
  post-review): an RPE scores Friel's TSS/h on every sport (`transformers/manual.py::_rpe_load`); on a swim the
  forecast's reading is the CSS fraction whose cube gives that TSS (`rpe.py::rated_bout_load`);
  `traen/rpe.py::rated_bout_load` (session terms IF squared, the bout term on the sport's own exponent),
  `estimator._span_reading`; **Status:** superseded by E-S108

### E-S03: The flat swim IF of 0.72 has no source
- **Claim:** `DURATION_FALLBACK_TSS_PER_HOUR[SWIM]` = 0.72³ × 100 = 37.3/h rests on an assumed IF of 0.72
  ("steady aerobic swimming"). No published basis was found. It is a prior, not a lower bound: a continuous swim
  slower than 0.72 of CSS scores below it on the exact model (E-S01).
- **Source:** none (repo comment, `traen/transformers/swim_report.py`, `_DEFAULT_SPEED_RATIO`)
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP12 (replayed pre review)
- **Used in:** nothing since the flat swim load; **Status:** superseded by E-S107

### E-S04: Carbohydrate intake during exercise scales with duration; 60 and 150 min are the consensus edges
- **Claim:** below about 60 min, in-exercise carbohydrate is not performance-determining (mouth rinse or small amounts
  suffice); 1-2.5 h: 30-60 g/h; beyond about 2.5 h: up to about 90 g/h of multiple transportable carbohydrates, for
  trained athletes, with rehearsal. No consensus tier starts at 6 h: the 360 min edge between HIGH and VERY_HIGH has no
  source (a product boundary; it changes only the label, since the plan gate treats HIGH and VERY_HIGH alike).
- **Source:** [Thomas, Erdman & Burke 2016](sources/thomas-2016-acsm-nutrition-athletic-performance.md),
  [Jeukendrup 2014](sources/jeukendrup-2014-carbohydrate-during-exercise.md)
- **Strength:** consensus
- **Checked:** 2026-11-10, by sport-science-reviewer, for Cleanup 2 decision 3 (abstracts and secondary quotations
  only); post review of WP30 the same day: Jeukendrup 2014 in full text except Fig. 1, Thomas 2016 as its abstract,
  which has no g/h, so the 30-60 g/h tier rests on secondary quotations of Thomas 2016
- **Used in:** `traen/schemas/fuelling.py` (`FUELLING_BANDS`, moved from `race_demands/config.py` in WP30),
  `traen/interactions/session_report.py` (`build_fuelling`); the plan advisory (`FUELLING_UNDECLARED`, read by
  no one after WP29 step 6, left in plan-store package 5, D168); the 360 min edge is unsourced; **Status:** current

### E-S05: The critical-power model is valid for exhaustion in about 2-15 min only
- **Claim:** the hyperbolic CP / CS model misrepresents efforts shorter than about 2 min or longer than about 15 min;
  a good fit inside 2-15 min does not prove the relationship hyperbolic. Trials outside 120-900 s should not enter a
  CP / CS fit.
- **Source:** [Drake, Finke & Ferguson 2024](sources/drake-2024-power-laws-vs-critical-power.md)
- **Strength:** study (modelling analysis of published data)
- **Checked:** 2026-11-10, by sport-science-reviewer, Cleanup 2 decision 1; WP30 post review re-read the abstract on
  PMC: both quotations are in it, data cover cycling, running, rowing; body not read. Sentence 3 is the reviewer's
  inference, not the source's.
- **Used in:** `traen/analytics/threshold_state/config.py` (`BATTERY_REVIEW_RULES`: `trial_duration_bounds_s=(2 * 60,
  15 * 60)` for `cp_multi_trial` and `cs_multi_trial`, cited on `BatteryReviewRule.trial_duration_bounds_s`), read
  by `battery_review.py` (`review_battery`), which the published
  `test_review` and `declare_threshold` reach; the citation moved there from `capability/config.py` in WP30;
  **Status:** current

### E-S06: Recreational marathoners run about 85 % of CS, faster runners closer to it
- **Claim:** 84.8 ± 13.6 % of CS on average. About 93.0 % for 150-min finishers and 78.9 % for 360-min finishers, i.e. 7-21 % below CS over 2.5-6 h. CS comes from Strava best efforts over 400-5000 m. The study has no data for 30-150 min, so it does not show where the removed "3-5 %" (E-S17) stops holding.
- **Source:** [Smyth & Muniz-Pumares 2020](sources/smyth-2020-critical-speed-marathon.md)
- **Strength:** study (recreational marathoners, Strava training data)
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 D2 (full text, automated extraction)
- **Used in:** removed (the CS / threshold pace note in `measurement.py` left with the cross-anchor consistency flags that printed it, read by nothing, 2026-11-29); **Status:** current

### E-S07: A single long run more than 10 % above the 30-day longest raises the overuse-injury rate
- **Claim:** vs sessions <= 10 % above the longest run of the previous 30 days: small spike HRR 1.64, moderate 1.52,
  large (> 100 %) 2.28 (distance-based); the week-to-week ratio showed no relationship. The category edges
  1.1 / 1.3 / 2.0 are the source's (full text, PMC12421110); minutes-for-distance is the repo's. 95 % CIs: small
  1.31-2.05, moderate 1.16-2.00, large 1.50-3.48. Edges inclusive: >10 to ≤30 %, >30 to ≤100 %, >100 %. The
  moderate spike is not shown riskier than the small one. The source measured recorded distance; traen's flag
  compares on one basis both sides and names it (`LONG_RUN_SPIKE_BASIS`: minutes, or the farthest planned run's
  estimated distance against the recorded distance, E-S210), the other printed beside it.
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md)
- **Strength:** study (cohort, 5,205 Garmin runners, 588,071 sessions)
- **Checked:** 2026-11-10, by sport-science-reviewer, for Cleanup 2 decision 6 (abstract and secondary summaries);
  2026-11-13, for WP29 step 6 (full text via PMC, automated extraction: the 1.1 / 1.3 / 2.0 edges are the source's);
  2026-11-16, finish-list R1 (abstract via Europe PMC); 2026-12-09, coaching precision C1 (post): the exposure
  re-read at PMC (distance; the 30 days preceding the current running day; sessions under 15 min apart merged; HRRs
  as above); 2026-12-11, injury and durability item 3 (post): the rate in absolute terms is E-S230.
- **Used in:** `traen/analytics/audit/constants.py` (`LONG_RUN_SPIKE_SMALL`, `LONG_RUN_SPIKE_SEVERE`,
  `LONG_RUN_SPIKE_BASIS`), `ramp.py` (`_long_run_spike`: one warning tier from >10 to ≤100 %, the message naming the
  basis it compared on, `by minutes` (the repo's proxy, not supported by the source) or `by distance`, and the other
  beside it, WORKLOG D229; `_FRANDSEN`: what the source measured; `spike_percent`, the rounding it and the session
  write's `run_spike` print, by minutes and by distance, `traen/coach/dose.py`, with no tier word; the run spike before
  and after in the write's `changed`, `_spike_change`, by minutes, WORKLOG D201); `traen/analytics/spike_agreement.py`
  (`traen db spike-agreement`: the edge each reading fires at); **Status:** current

### E-S08: The rpe_delta band of 0.75 has no source
- **Claim:** a median rpe_delta of ≥ +0.75 or ≤ −0.75 over the trend window reads as a directional signal. It is a product heuristic, untuned.
  Nearest figure: RPE at fixed running speeds rose +0.7 to +2.1 only in overreached triathletes (Le Meur 2017,
  abstract): a direction, not a band.
- **Source:** none (`traen/analytics/efficiency.py`, the comment on `RPE_DELTA_BAND`); nearest figure
  [Le Meur 2017](sources/le-meur-2017-rpe-overreaching-triathletes.md)
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 C1 (Cleanup 2 decision 4); 2026-12-10, by
  sport-science-reviewer, for recovery-readiness (pre; Le Meur 2017 via the review's digest, abstract)
- **Used in:** `traen/analytics/efficiency.py` (`RPE_DELTA_BAND`, read by `weekly_efficiency_from_rows`);
  `traen/analytics/execution_flags.py` (`flags_from_rows`); **Status:** current

### E-S09: A 5-min TT after 150 min of moderate cycling falls about 9 % in well-trained cyclists
- **Claim:** 333 +/- 75 W fresh vs 302 +/- 63 W after 150 min of moderate cycling (n = 13); the drop correlated with
  VT1 durability (rs 0.719). No test-retest reliability is reported.
- **Source:** [Hamilton et al. 2024](sources/hamilton-2024-durability-vt1.md)
- **Strength:** study
- **Checked:** 2026-11-10, by sport-science-reviewer, WP30 post review (search snippet only)
- **Used in:** removed (`durability_5min_after_150min` left `traen/plan/test_protocols.py` in WP42: no reader since WP30); **Status:** current

### E-S10: CP and LT2 markers correlate but disagree individually by ±22 to ±52 W
- **Claim:** in 17 male recreational cyclists, four LT2 markers vs CP: r = 0.81-0.98. Bias and 95 % LoA: Dmax-exp −20.4 ± 22.3 W, Dmax-pol +0.5 ± 51.9 W, OBLA (4 mmol/L) +5.8 ± 50.4 W, LTΔ1 −8.7 ± 36.5 W. Not interchangeable. CP came from 1-, 5- and 20-min trials in one session.
- **Source:** [Valenzuela et al. 2021](sources/valenzuela-2021-cp-lactate-markers.md)
- **Strength:** study (n = 17 male recreational cyclists)
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.3 (full text incl. Table 2, automated extraction)
- **Used in:** `traen/analytics/threshold_state/README.md` §9; **Status:** current

### E-S11: CP sits about 7 W above FTP, LoA −19 to +33 W
- **Claim:** bias 7 ± 13 W, 95 % LoA −19 to +33 W, r = 0.969, typical error of the estimate 13 W (5.6 %). The authors say the two "generally should not be used interchangeably".
- **Source:** [Karsten et al. 2021](sources/karsten-2021-cp-vs-ftp.md)
- **Strength:** study (n = 17 trained cyclists and triathletes)
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.4 (abstract and results, automated extraction)
- **Used in:** `traen/analytics/threshold_state/README.md` §9; **Status:** current

### E-S12: A maximal ~5 km run's mean HR is not above HR at OBLA (provisional LTHR factor 1.0)
- **Claim:** in 44 competitive runners and triathletes, 5000-m time-trial mean HR was 179 ± 10 bpm against HR at OBLA of 181 ± 10 bpm (ratio about 0.99, the repo's arithmetic). Both sit at about 93 % of HRmax. This supports no downward factor on a hard ~20-min HR.
- **Source:** [Quittmann et al. 2023](sources/quittmann-2023-lamax-5000m.md)
- **Strength:** study (n = 44 competitive runners and triathletes)
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.15 (Table 3, automated extraction)
- **Used in:** `traen/analytics/threshold_state/config.py` (`PROVISIONAL_LTHR_FACTOR = 1.0`), README §4; **Status:** current

### E-S13: The provisional LTHR recipe's other numbers have not been read at source
- **Claim:**
  - From Vobejda 2023 as cited: HR over min 10-30 of 173 bpm at the 30-min constant-power threshold vs 167 at MLSS (+3.5 %), and 169 at 45 min. Only the direction was seen: HR at MLSS differed significantly from the 30-min threshold and not from the 45-min threshold (22 recreational cyclists). The table values were not visible.
  - About 5 bpm HR typical error at LT2 (Sheoran 2024, not read; Sempere-Ruiz 2024, now read at source: E-S135 gives 5.33 bpm at OBLA and 5.78 bpm at VT2).
  - A heat or dehydration shift (Travers 2021, cited as 6-16 bpm). Corrected in WP47 (E-S64): Travers 2021, now
    read at source, supports the DEHYDRATION half only, with its own range and time course (no difference at
    20 min, about +10-17 bpm at 100-180 min); it reports no heat-against-temperate comparison, and the 6-16 figure
    is not in it. The heat half stays unread at source.
  - 8 bpm MDC (Shushan 2023). Corrected 2026-12-23: the paper is PMID 36964427 and gives a 95 % MDC of 4.4 points of
    %HRmax, about 8 bpm (E-S264; team sports). E-S135 gives about 15 bpm in untrained adults.
  - LT2 HR at 83-94 % of HRmax (hence the 0.82 floor).
- **Source:** [Vobejda et al. 2023](sources/vobejda-2023-constant-power-threshold.md) (direction only); the others are cited in code, not read
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.15
- **Used in:** `traen/analytics/threshold_state/config.py` (the `PROVISIONAL_LTHR_*` constants; the 0.82 floor is
  `PROVISIONAL_LTHR_LOW_FRACTION_OF_PEAK`), README §4; **Status:** current

### E-S14: The README's construct statements have no source read
- **Claim:**
  - There are two boundaries (LT1, LT2 family). LT2 methods are not interchangeable, and MLSS is a separate construct.
  - MLSS in a 3-min / 50 W cycling protocol falls nearer 3 mmol/L than 4.
  - Running threshold pace may sit slightly below CS and above MLSS.
  - Continuous swimming at CS can exceed MLSS lactate, and 200/400 m models overestimate.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.1, E3.2, E3.6, E3.7
- **Used in:** `traen/analytics/threshold_state/README.md` §9 (prose; no constant); **Status:** current

### E-S15: The README's heart-rate, vendor and detraining statements have no source read
- **Claim:**
  - Age-predicted HRmax (Fox, Tanaka) misestimates measured HRmax.
  - At 80 % HRmax, 57 % of runners were in the moderate domain and 43 % in the heavy domain (an unnamed "2025 study"; no code constant uses it, by a grep over `traen/`).
  - Running and cycling LTHR differ in one athlete.
  - Watch LT-HR estimates have an MAE of about 9-11 bpm.
  - Endurance performance drops after about 2 weeks of cessation (Mujika & Padilla 2000 named, not read).
  - Lactate-threshold measures can deteriorate over weeks.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.8-E3.12
- **Used in:** README §9; the sport-split LTHR anchors and `vendor_estimate`'s tier (`config.py`, `SOURCE_TIER`) rest on them; **Status:** current

### E-S16: Staleness bands, disagreement bands and lower-boundary proxies are engineering choices
- **Claim:**
  - Staleness: FTP / CP / pace / CS / CSS fresh ≤ 42 d, aging ≤ 98 d, stale ≤ 168 d. LT1 56/112/182 d (superseded by E-S245: LT1 shares the upper anchors' 42/98/168 d since WORKLOG D252). LTHR 182/365 d. HRmax 180/365 d.
  - Disagreement: mild < 2 %, moderate 2-5 %, major > 5 %; heart rate 3 and 5 bpm.
  - Lower-boundary proxies, used when no individual LT1-family anchor exists: 0.75 × FTP, 0.78 × threshold speed, 0.81 × LTHR (bike), 0.85 × LTHR (run), 0.85 × CSS. These are not physiological estimates.
  - LT1 moves with the aerobic base and slower than threshold (superseded by E-S245), and LTHR is stable within a person even as power and pace move (the LTHR half now rests on E-S133 and E-S134).
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 E3.13, E3.14, E3.16; proxies corrected to the product's 2026-11-13 (WP36: the 0.80 run figure was a removed module's copy)
- **Used in:** `traen/analytics/threshold_state/config.py` (`STALENESS_BANDS`, `DISAGREEMENT_BANDS_PERCENT`,
  `DISAGREEMENT_BANDS_BPM`); `traen/transformers/threshold_resolver.py` (the `_LOWER_PROXY_FRACTION_*` constants); **Status:** current; its LT1 clause superseded by E-S245

### E-S17: "Race pace beyond ~30 min falls 3-5 % below CS" is doctrine with no source
- **Claim:** sustainable race pace for efforts beyond ~30 min is 3-5 % below CS. No source was found. E-S06 shows it does not hold for recreational marathons.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 D2
- **Used in:** removed; **Status:** current

### E-S18: Ramp-test FTP = 0.75 × best 1-min power is a training-platform convention
- **Claim:** TrainerRoad scores FTP as 75 % of the highest 1-min power of a ramp test. No validation study was found. The repo's "last completed 1-min stage" is a variant of it, not the platform's wording.
- **Source:** [TrainerRoad 2026](sources/trainerroad-2026-ramp-test.md)
- **Strength:** practitioner
- **Checked:** 2026-11-10, by sport-science-reviewer, for WP27 D7
- **Used in:** `traen/analytics/threshold_state/config.py` (`PROTOCOL_REVIEW_REFUSALS["ftp_ramp"]`); **Status:** current

### E-S19: The CSS plausibility band (2:02 per 100 m, `100 / 122` m/s, to 2.2 m/s) is a guard, not physiology
- **Claim:** the floor, 2:02 per 100 m (`100 / 122` ≈ 0.8197 m/s), is a typo or unit guard for a declared CSS and a lap-timing guard for a reviewed css_400_200; the ceiling is 2.2 m/s. The floor sits at or below 0.7 / 0.85 to stay consistent with the LT1 swim floor and the 0.85 × CSS lower-boundary proxy (E-S16, `threshold_resolver._LOWER_PROXY_FRACTION_SWIM`). No source was found on the distribution of CSS in adult age-group triathletes or swimmers. One band serves the declaration and the CSS test review.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-12, by sport-science-reviewer, for WP29 step 2 (floor decided by the owner, D70)
- **Used in:** `traen/analytics/threshold_state/bands.py` (`PLAUSIBLE_BAND[AnchorId.CSS]`, `css_band_paces`), read by
  `declare.py` (`normalize_declared_value`) and `css_review.py` (`review_css`); **Status:** current

### E-S20: A week-over-week volume rule (the 10 % rule) does not predict running injury
- **Claim:** in 5,205 Garmin runners, the week-to-week distance ratio showed no association with overuse injury
  (adjusted HRR small 0.97, moderate 0.88, large 0.91, all p ≥ 0.11), while a single session more than 10 % above the
  30-day longest did (E-S07). A 13-week graded programme built on the 10 % rule did not lower injuries in novice runners
  against an 8-week one (20.8 % vs 20.3 %, p = .90). traen's check uses total planned minutes over all sports, which
  neither source studied. See also E-S194 (no significant overall difference above 30 %, a non-significant signal for
  distance-related injuries, exploratory).
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md), [Buist et al. 2008](sources/buist-2008-graded-training-novice-runners.md)
- **Strength:** study (cohort, 5,205 runners); RCT (novice runners)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP29 step 6 (Frandsen full text via PMC, automated extraction;
  Buist from search snippets, sample size 532 or 352 unresolved); 2026-11-29, for item 1b ("Used in" only); 2026-12-09,
  for coaching precision L2 (pre and post; "Used in" only)
- **Used in:** no tool prints a week-over-week ratio: `training_forecast`'s `ramp_pct`, `training_load`'s
  `load_change_pct` and the plan audit's `wow_ratio` were removed on 2026-12-09 (WORKLOG D227), and `audit-no-acwr`
  fails one coming back (`RATIO_FIELD`); the whole-plan `VOLUME_RAMP_TOO_STEEP`
  advisory, read by no one after WP29 step 6, left in plan-store package 5 (D168); the session write's dose, which shows
  the previous week beside the planned one and planned minus it in whole minutes (`vs_prev_week_min`), never a ratio or
  a threshold (`traen/coach/dose.py`, WORKLOG D198, D201); **Status:** current

### E-S21: A taper cuts volume by about 41-60 % over about 2 weeks, keeping intensity and frequency
- **Claim:** pooled over 27 studies of runners, swimmers and cyclists, the largest performance effect came from a
  2-week taper (ES 0.59 ± 0.33), volume reduced exponentially by 41-60 % (ES 0.72 ± 0.36), intensity and frequency
  unchanged. A 2023 meta-analysis of 14 endurance studies (174 people) agrees on the cut (41-60 %, SMD −0.77, −1.23 to
  −0.30) and on holding intensity (−0.55 held; 0.25, −0.67 to 1.17 lowered), and found gains at 7 days or less, 8-14 and
  15-21 days, none at 22 or more. Subgroups are small; size of cut (P 0.32), intensity (P 0.10) and frequency (P 0.42)
  did not differ significantly between groups.
- **Source:** [Bosquet et al. 2007](sources/bosquet-2007-tapering-meta-analysis.md),
  [Wang 2023](sources/wang-2023-tapering-endurance-meta-analysis.md)
- **Strength:** two meta-analyses
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP29 step 6 (abstract via search); 2026-12-30, by
  sport-science-reviewer, the training-evidence themes (Wang 2023, full text)
- **Used in:** nothing since plan-store package 5 (`check_taper_direction`, `TAPER_VOLUME_INCREASE`, read by no one
  after WP29 step 6, left with the whole-plan checks, D168); **Status:** current

### E-S22: Autonomic recovery takes at least 48 h after high-intensity aerobic work
- **Claim:** full cardiac parasympathetic recovery after one aerobic session takes up to 24 h (low intensity), 24-48 h
  (threshold) and at least 48 h (high intensity); duration matters less than intensity. This supports spacing hard
  sessions, not the run+run "tissue rule", which has no source.
- **Source:** [Stanley, Peake & Buchheit 2013](sources/stanley-2013-parasympathetic-reactivation.md)
- **Strength:** review (aerobic exercise; little strength data)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP29 step 6 (abstract via search); 2026-11-29, for item 1b
  ("Used in" only, the source not re-read)
- **Used in:** `plan_audit`'s spacing section serves the hard-session dates (`CONSECUTIVE_HARD_SESSIONS`, read by no one
  after WP29 step 6, left in plan-store package 5, D168); `traen/analytics/threshold_state/retest.py`
  (`MIN_SEPARATION_DAYS`, 48 h, and `same_administration`, the selector's same-administration predicate); the session
  write's `changed`, which names each hard session added, removed, moved or retyped, dated with its workout type
  (`traen/coach/dose.py::_class_changes`, WORKLOG D201), and the hard sessions' fewest days apart, seam included
  (calendar days, so Tuesday to Wednesday is 1), one definition in the spacing section
  (`traen/analytics/audit/spacing.py`, `SpacingSection.min_hard_gap_days`), printed before and after in `changed`'s
  week line (`dose._week_change`). The
  training days in a row printed beside them are a count this entry does not support (E-S208); **Status:** current

### E-S23: The pain-monitoring model allows continued loading when symptoms stay within limits and settle
- **Claim:** in 38 patients with Achilles tendinopathy, continued tendon-loading activity (running, jumping) under a
  pain-monitoring model (pain up to 5/10 during activity; reported in summaries as settled by the next morning and not
  rising week to week) gave outcomes no different from 6 weeks of active rest. Progression is judged by the symptom
  response, so a missing next-morning report leaves the next step undecided. The morning and week-to-week rules were
  not read at source.
- **Source:** [Silbernagel et al. 2007](sources/silbernagel-2007-pain-monitoring-model.md)
- **Strength:** study (RCT, n = 38, Achilles tendinopathy)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review (summary from a search)
- **Used in:** `traen/analytics/plan_measures.py` (check-in answers are printed as written, no average); the floor and
  the rule left with plugin 3.0.0 (WORKLOG D120); **Status:** current

### E-S24: Injury risk is tissue-specific: load from any activity counts toward the structure at risk
- **Claim:** an injury follows a load error together with a structure's reduced capacity. Cumulative load and tissue
  damage are related non-linearly (a 10 % rise in stress or strain is cited as halving the cycles to failure), so a
  restriction that protects a tissue must cover every activity that loads it, not one sport.
- **Source:** [Napier & Willy 2021](sources/napier-2021-running-injuries-state-of-art.md),
  [Kalkhoven et al. 2021](sources/kalkhoven-2021-training-load-injury-pathways.md)
- **Strength:** practitioner (narrative commentary; the review read as abstract and secondary summary)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review
- **Used in:** none as a rule since plugin 3.0.0 (the floor and the rule left, WORKLOG D120); the reason rehab keeps its
  own row though its day counts as rest (E-S207); **Status:** current

### E-S25: Return to running after a tibial bone stress injury is criteria-based, graduated and shared, with no timelines
- **Claim:** 50 sources (39 reviews or commentaries), level IV evidence. Before running: bony tenderness resolved,
  pain-free walking, imaging for high-risk sites, strength or functional tests, contributing factors identified. Then
  walk-run, distance before speed and intensity, symptom-guided. Decisions are "shared between clinicians, coaches
  and the athlete". No timelines in weeks.
- **Source:** [George, Sheerin & Reid 2024](sources/george-2024-return-to-running-tibial-bsi.md)
- **Strength:** study (scoping review, level IV evidence)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review (abstract and repository page)
- **Used in:** none as the basis of a sole decider; the clinician exception is the owner's record rule (E-S116); the
  floor's and the block's lines left with plugin 3.0.0 (WORKLOG D120); **Status:** current

### E-S26: No source gives a planner's action for a missing self-report
- **Claim:** missing monitoring data cannot be ignored or read as a value without bias (only 34 % of 108 studies
  reported missing training-load data; multiple imputation is recommended for research). No source was found on
  holding, or not holding, a training progression when an athlete's self-report is missing. "Unknown is not zero" as
  a gate default is a product heuristic, as are its scope (the affected tissue's sessions) and its limit (two missed
  decisions).
- **Source:** [Bache-Mathiesen et al. 2021](sources/bache-mathiesen-2021-missing-data-training-load.md) (research
  statistics only)
- **Strength:** none (for the action)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review (summary from a search)
- **Used in:** `traen/chat/prompt.py`, `docs/mcp/authoring-contract.md`,
  `plugins/traen/skills/athlete-notes/SKILL.md` (point 7) and the rule's `missing_report`, "not stated"
  with no default (`traen/schemas/plan_items.py`); `traen/coach/items/brief.py` (`check_in_lines`: a day with no
  answer is left out, never filled; E-S222); a rule's setter and an athlete's equipment that nobody stated (E-S344,
  E-S346); the floor left with plugin 3.0.0 (WORKLOG D120); **Status:** current

### E-S27: Cardiac, illness and energy-availability red flags call for medical evaluation and cover all training
- **Claim:** exertional syncope, chest pain or tightness and palpitations call for prompt medical evaluation (ESC 2020
  sports cardiology, via secondary summaries). REDs is a physician-led diagnosis from screening indicators (IOC 2023).
  A whole-body illness's restriction covers all sports, since substituting a sport keeps the systemic load (the repo's
  retired safety text, `b5ff3d60:docs/mcp/coaching-identity.md`, which cites no source for that sentence). The floor
  goes further, in the safe direction: stop at once and seek urgent care, palpitations included (a product choice).
- **Source:** [Pelliccia et al. 2020](sources/pelliccia-2020-esc-sports-cardiology.md),
  [Mountjoy et al. 2023](sources/mountjoy-2023-ioc-reds.md)
- **Strength:** consensus (both read as summaries; the cross-sport sentence has no source)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review; the urgent line, for the WP35 Project-block
  pre review
- **Used in:** `traen/interactions/athlete_input.py` (`HEALTH_PHRASES`, the words `list_interactions` points at) and
  `traen/interactions/health_words.py`; the floor and the block's lines left with plugin 3.0.0 (WORKLOG D120);
  **Status:** current

### E-S28: No source sets a review interval for a training restriction
- **Claim:** no source was found for how often an injury-driven restriction or a load-ramp cap should be reviewed.
  The reviewer's heuristic ties the date to an event (a clinician visit, a re-test, the block's end) and caps it at
  one block (about 4 weeks), not encoded beyond a one-block restriction's date.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 pre review
- **Used in:** `traen/chat/prompt.py`, `plugins/traen/skills/athlete-notes/SKILL.md` (point 7: past its
  review date a rule still holds and is checked against what it rests on) and a rule's `review_on`, which may say "not stated". An athlete's own
  limit has no review day (E-S344); **Status:** current

### E-S29: The 1 % smallest worthwhile change that holds a same-protocol repeat is cited for cycling power only
- **Claim:** `promote_candidate` is withheld (`hold_anchor`) when a same-protocol repeat moves the anchor by less
  than 1 % (`SMALLEST_WORTHWHILE_CHANGE`). For FTP and CP the code cites Paton & Hopkins (2001, 2006) as applied
  by Karsten et al. 2021 and Valenzuela et al. 2021, for cycling time-trial power. For threshold pace, critical
  speed, CSS and the LT1 anchors the same 1 % is an engineering placeholder that the code labels as such. Since
  WP36 the gate decides the flag only: zones, targets and load follow the selected value. The cited sources were
  not read for this entry.
- **Source:** none read (cited in code: Paton & Hopkins 2001, 2006; Karsten et al. 2021; Valenzuela et al. 2021)
- **Strength:** none
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP36 post review
- **Used in:** `traen/analytics/threshold_state/measurement.py` (`SMALLEST_WORTHWHILE_CHANGE`), `actions.py` (`_held`); **Status:** current

### E-S30: No source sets the order in which a planner reads an athlete's reports, data and plan
- **Claim:** reading the athlete's own reports (`list_interactions`) before any advice in every training conversation
  is a product heuristic. It follows from E-S27 (a whole-body signal covers all training) and from the floor's rule
  never to infer illness from data, not from a study of read order.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-13, by sport-science-reviewer, for the WP35 Project-block pre review
- **Used in:** `traen/chat/prompt.py`, `plugins/traen/skills/athlete-notes/SKILL.md` (point 1) and its Project block: the three opening reads.
  Since plugin 3.0.0 the order rests on no floor (WORKLOG D120); **Status:** current

### E-S31: Acute respiratory illness in athletes is graded clinically when it presents, and the return is staged
- **Claim:** the IOC consensus grades an acute respiratory infection's severity by clinical assessment when it first
  presents, and treats the return as a staged process. Read as a search summary only; the fever and "neck check"
  rules were not found and are not claimed. Severity is graded "by expert opinion", with "no validated tools"; the
  return is judged session by session.
- **Source:** [Schwellnus et al. 2022](sources/schwellnus-2022-ioc-acute-respiratory-illness.md)
- **Strength:** consensus (expert opinion)
- **Checked:** 2026-11-13, by sport-science-reviewer, for the WP35 Project-block pre review; read in full text
  (author postprint) by the 2026-12-10 recovery-readiness science review, not re-read here
- **Used in:** nothing since the `symptom-purity` check left with the return-stage vocabulary (code-quality round 2);
  the floor left with plugin 3.0.0 (WORKLOG D120); **Status:** current, re-read before relying on it

### E-S32: Pregnancy bleeding stops exercise; postpartum return is symptom-based, modification before cessation
- **Claim:** vaginal bleeding in pregnancy is a listed reason to stop exercising and consult a provider; unexplained
  persistent bleeding is an absolute contraindication (Mottola 2018). Postpartum return is individualised, gradual and
  symptom-based (Davenport 2025). Citations carried from the retired text; not read at source.
- **Source:** none yet (Mottola 2018, BJSM 52(21):1339-1346; Davenport 2025, BJSM 59(8), DOI
  10.1136/bjsports-2025-109785, pages to confirm)
- **Strength:** consensus (citation check only)
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 post review (search summary)
- **Used in:** none since plugin 3.0.0 (the floor and the rule left, WORKLOG D120);
  **Status:** current, re-read before relying on it

### E-S33: The floor's fever and gastrointestinal stops have no checked source
- **Claim:** "do not train through a fever" and "vomiting, diarrhoea, a moderate-to-severe cough or breathing
  difficulty keep training off" come from the retired coaching text, which cites nothing; E-S31 does not cover them.
  Conservative product rules.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-13, by sport-science-reviewer, for WP35 post review
- **Used in:** none since plugin 3.0.0 (the floor and the rule left, WORKLOG D120);
  **Status:** current

### E-S34: Banister's TRIMP weighting differs by sex
- **Claim:** the per-second weight is 0.64·x·e^(1.92x) for men and 0.86·x·e^(1.67x) for women, x the
  heart-rate-reserve fraction, HRR = (HRex − HRrest) / (HRmax − HRrest). Shaw et al. 2020 state it as TRIMP = D ×
  HRR × A × e^(B×HRR), A 0.64 / 0.86 and B 1.92 / 1.67 for men / women; Morton 1990 is still unread, and no
  published worked value was read.
- **Source:** [Shaw et al. 2020](sources/shaw-2020-srpe-ballet.md) (full text); cited in code: Morton, Fitz-Clarke &
  Banister 1990 (not read)
- **Strength:** method definition (secondary)
- **Checked:** 2026-11-15, by sport-science-reviewer, for the product wiki Data B post review; 2026-11-16, finish-list
  R2 F41c (Shaw 2020 full text)
- **Used in:** the HR load, `traen/transformers/garmin.py` (`TRIMP_WEIGHTING`), pinned by
  `tests/traen/transformers/test_hr_load_model.py::test_the_weight_at_half_the_reserve_is_the_published_one`;
  **Status:** current

### E-S35: ACWR lacks causal support and is statistically flawed
- **Claim:** the acute:chronic workload ratio lacks causal support and is statistically flawed. "Lacks causal support"
  is read at source (Impellizzeri 2020). "Statistically flawed" is read at source in Impellizzeri 2021 (E-S193):
  dividing the acute load by a fixed or a random chronic load reproduces the ratio's odds ratio, and the ratio predicts
  no better than an intercept-only model.
- **Source:** [Impellizzeri 2020](sources/impellizzeri-2020-training-load-pitfalls.md) (the IJSPP 2020 paper, seen as a search summary only); [Impellizzeri 2021](sources/impellizzeri-2021-chronic-workloads-acwr.md) (full text)
- **Strength:** practitioner commentary; study (methodological reanalysis, football) for "statistically flawed"
- **Checked:** 2026-11-16, by sport-science-reviewer, for the product wiki truth-check review; 2026-11-29, for item 1b
  ("statistically flawed" at source, E-S193)
- **Used in:** `traen/analytics/audit/constants.py` (the comment under "Ramp": no planned-week : 28-day ratio), the
  `audit-no-acwr` guard, which reads the session write's dose renderer too and fails a division by or of a 28-day or
  previous-week figure there (`traen/coach/dose.py`, WORKLOG D198, D201), and fails the ratio under any of its names
  (`RATIO_NAMES`), or a CTL or an ATL divided, in the code behind `training_load` and `training_forecast`, which printed
  an `acwr` until 2026-12-09 (WORKLOG D227); **Status:** current

### E-S36: Efficiency factor is compared only across similar submaximal aerobic sessions
- **Claim:** EF (normalised power or normalised graded speed ÷ average heart rate) tracks aerobic fitness only
  when compared across similar submaximal aerobic workouts; runs use grade-adjusted speed.
- **Source:** [Friel 2014](sources/friel-2014-efficiency-factor-running.md)
- **Strength:** method definition
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP40 F37 (re-read at source)
- **Used in:** `traen/analytics/efficiency.py` (followed); `traen/pages/dashboard/performance.py` (followed:
  the Stats Efficiency card counts `steady_aerobic_session` only, on `trend_efficiency_factor`, WP40); **Status:** current

### E-S37: traen's 1–10 effort scale is Foster's modified CR-10 without its 0, not Borg CR10
- **Claim:** traen's scale runs from 1 "very, very easy" to 10 "maximal"; Foster's modified CR-10 starts at 0,
  "rest". Borg's 0 anchor ("nothing at all") comes from the repo comment only, not from a source read.
- **Source:** [Haddad 2017](sources/haddad-2017-session-rpe.md)
- **Strength:** method definition (secondary)
- **Checked:** 2026-11-15, by sport-science-reviewer, for the product wiki Data A post review
- **Used in:** `traen/schemas/session_report.py`; **Status:** current

### E-S38: A swim watch counts lengths well but mistimes the laps beside a rest
- **Claim:** Garmin Swim recorded 99.5 % of 15,000 m; laps at the start and end of an interval were off by
  −13.4 % to +33.5 %; mid-interval laps showed no bias.
- **Source:** [Mooney 2017](sources/mooney-2017-swim-monitors.md)
- **Strength:** study (10 national-level youth swimmers)
- **Checked:** 2026-11-15, by sport-science-reviewer, for the product wiki Data A post review
- **Used in:** `traen/transformers/bout_detector.py`, `traen/schemas/swim_report.py`; **Status:** current

### E-S39: Lab MLSS speed sits about 7 % below critical speed in well-trained male runners
- **Claim:** CS 16.4 vs MLSS 15.2 km/h (MLSS ≈ 93 % of CS); VO2 stable ~0.5 km/h below CS, rising to VO2max ~0.4 km/h above it. MLSS, not operational threshold pace.
- **Source:** [Nixon et al. 2021](sources/nixon-2021-cs-vs-mlss-runners.md)
- **Strength:** study (10 well-trained male distance runners)
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R1 F79 (abstract via Europe PMC, summariser)
- **Used in:** removed (the CS / threshold pace note in `measurement.py` left with the cross-anchor consistency flags that printed it, read by nothing, 2026-11-29); **Status:** current

### E-S40: A session RPE observes the session done; it outranks a planned estimate
- **Claim:** session RPE tracks HR-based internal load (e.g. swimming Banister r 0.55-0.92; cycling Lucia r 0.75;
  master endurance intervals Edwards r 0.82-0.86), rated after the session. It validates Foster's RPE × minutes,
  not Friel's TSS/h conversion (E-S02), which traen uses. The precedence (RPE above the plan's estimate, the latest
  RPE winning) is the repo's.
- **Source:** [Haddad et al. 2017](sources/haddad-2017-session-rpe.md)
- **Strength:** review (Table 2 and abstract via a summariser)
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R1 F36a/F42/F67
- **Used in:** `traen/sync/manual.py` (`mirror_report_into_manual_raw`, the order of authority;
  `materialize_completion`); `traen/transformers/manual.py` (`estimate_manual_load`); `record_session_report`'s
  definition; not applied to a swim's load (E-S107); **Status:** current

### E-S41: No general time-off rule after a viral illness
- **Claim:** "Viral diseases have different individual progressions…"; "it is not suitable to give general
  recommendations on a time off from training for athletes". The authors' statement in a case report, not a finding.
- **Source:** [Hottenrott et al. 2021](sources/hottenrott-2021-hrv-viral-infection-case.md)
- **Strength:** case report (n = 1)
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R1 F31 (full text via summariser; both abstract
  sentences verified)
- **Used in:** nothing since the `symptom-purity` check left with the return-stage vocabulary (code-quality round 2);
  **Status:** current

### E-S42: Swim Smooth puts easy swimming at CSS +8-10 s/100 m and steady at CSS +6
- **Claim:** easy efforts CSS +8-10 s/100 m, steady CSS +6, hard zone work at CSS pace; offsets, not fractions; no other
  label given in the text (table image unread). At CSS 1:40 easy is 0.91-0.93 of CSS speed, so 0.667 has no support.
- **Source:** [Swim Smooth 2025](sources/swimsmooth-2025-understanding-training-zones.md)
- **Strength:** practitioner
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R2 (C4)
- **Used in:** `traen/transformers/swim_report.py` (`_LABEL_SPEED_RATIO`: the direction, and hard at CSS through
  E-S162); **Status:** current

### E-S43: Swimming just below CSS is heavy-domain work, not low intensity
- **Claim:** MLSS speed 88.3 ± 2.9 % vs CSS 92.7 ± 2.6 % of maximal aerobic speed (about 0.95 of CSS; 8 well-trained
  swimmers, r = 0.87); swimming 5 % below CS characterises the heavy domain (9 male competitive swimmers, E-S249).
  The CSS there came from four trials to exhaustion (95-110 % of MAS), not a 400 and a 200; bias ± 95 % limits of
  agreement against MLSS speed 0.07 ± 0.13 m/s.
- **Source:** [Dekerle 2005](sources/dekerle-2005-css-not-mlss.md),
  [Dekerle 2010](sources/dekerle-2010-cs-swimming-domains.md)
- **Strength:** study (small samples, trained swimmers)
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R2 (F40); 2026-12-10, by the build agent, for
  the sport-science-reviewer's post review of D256: the Dekerle 2005 abstract re-read (Europe PMC, PMID 16195984)
- **Used in:** `traen/zone_defaults.py` (`SWIM_PACE_DEFAULTS`: Tempo 0.90-0.95 of CSS, read mid in
  `traen/intensity_domains.py`, Threshold 0.95-1.02, WORKLOG D256); `traen/transformers/interval_detector.py`
  (`_LOW_ZONE_UPPER`: swim Endurance stays work); **Status:** current, re-read before relying on it

### E-S44: The CSS 400's length-sum check tolerates only rounding
- **Claim:** lap timer minus active lengths over 0.5 s × (lengths + 1) is unswum time (whole-second rounding) when
  every length is on record;
  admits about r/(T400 − T200) CSS error (4.1 % at CSS 1:40 in a 25 m pool). Engineering heuristic.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-16, by sport-science-reviewer, for finish-list R2 (F13)
- **Used in:** `traen/analytics/threshold_state/css_review.py` (`_rest_flags`); **Status:** current

### E-S45: Advanced footwear lowers the oxygen cost of running at slow and fast speeds alike
- **Claim:** advanced footwear used 5.4 ml O₂/kg/km less than a traditional trainer at 7.5–12 km/h (about 2.5 %,
  PMC12913831), with no speed dependence. A 2025 meta-analysis (about −2.75 %) was seen only as a search summary and is not relied on.
- **Source:** [Bolliger 2026](sources/bolliger-2026-aft-slow-speeds.md) (abstract)
- **Strength:** RCT crossover (n 14)
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/shoes/rules.py` (why the `test` row keeps the last test's shoe); **Status:** current

### E-S46: Using more than one pair of shoes goes with lower injury risk; the cause is unknown
- **Claim:** adjusted HR 0.614 (0.389–0.969), 264 recreational runners over 22 weeks. Observational, and the
  mechanism is unknown.
- **Source:** [Malisoux 2015](sources/malisoux-2015-parallel-shoes.md) (abstract)
- **Strength:** cohort
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** nothing (kept out of the rules, the tie rule included, and out of the model's guide); **Status:** current

### E-S47: A softer new shoe lowered injury risk in lighter runners only
- **Claim:** hard shoe vs soft shoe: hazard ratio 1.52 (1.07–2.16) overall; lighter runners 1.80 (1.09–2.98);
  heavier runners 1.23 (0.75–2.03). New shoes only.
- **Source:** [Malisoux 2020](sources/malisoux-2020-cushioning-body-mass.md) (search summary)
- **Strength:** RCT (n 848)
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/shoes/rules.py` (`warning_sentence` says nothing of cushioning); **Status:** current

### E-S48: No shoe type is shown to prevent running injuries
- **Claim:** across shoe-type comparisons, most evidence shows no injury reduction; prescribing shoes by foot posture
  probably makes little or no difference.
- **Source:** [Relph 2022](sources/relph-2022-cochrane-running-shoes.md) (search summary)
- **Strength:** systematic review
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/shoes/rules.py` (the run-to-shoe table is labelled convention); **Status:** current

### E-S49: Heel cushioning falls with distance and runners do not feel it
- **Claim:** heel midsole cushioning (pressure, force, durometer hardness) changed significantly from 0 to 640 km;
  runners reported no loss. No injury outcome.
- **Source:** [Cornwall 2017](sources/cornwall-2017-heel-cushioning-mileage.md) (abstract)
- **Strength:** cohort (n 15)
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/shoes/store.py` (a distance counter, not an injury claim); **Status:** current

### E-S50: One PEBA plated shoe lost its economy edge after 450 km
- **Claim:** PEBA 14.87 → 15.21 W/kg (ES 0.54); EVA 15.15 → 15.13 W/kg (no change); at 13 km/h in 22 trained men.
- **Source:** [Rodrigo-Carranza 2024](sources/rodrigo-carranza-2024-peba-eva-worn.md) (abstract)
- **Strength:** lab crossover
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/db/shoe_models.py` (`Shoe.warn_at_km` has no default); **Status:** current

### E-S51: No source sets a shoe lifetime or links shoe distance to injury
- **Claim:** the 300–500 mile rule traces to a 1985 machine test (Cook et al., Am J Sports Med 13:248, seen as a
  snippet only); no injury link was found.
- **Source:** none read
- **Strength:** none
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/db/shoe_models.py` (`Shoe.warn_at_km` has no default for any type); **Status:** current

### E-S52: The link between carbon plates and navicular stress injury is opinion on five cases
- **Claim:** five navicular bone stress injuries in competitive runners; no cause shown; the authors advise a
  gradual transition.
- **Source:** [Tenforde 2023](sources/tenforde-2023-cfp-bone-stress.md) (abstract)
- **Strength:** opinion, case series
- **Checked:** 2026-11-16, by sport-science-reviewer, for WP45 pre
- **Used in:** `traen/shoes/rules.py` (kept out of every sentence the athlete sees); **Status:** current

### E-S60: A chest strap can read high at the start of exercise on dry skin or with static; vendors advise wetting and a warm-up
- **Claim:** HR from a chest strap may be too high, low or irregular at the start of a session while the skin is dry,
  and with static from a fluttering synthetic shirt in low humidity. Fixes: wet the electrodes or use gel, wear a
  cotton or tight shirt, warm up 5-10 min. Users report readings far above effort for the first kilometre. There is
  no peer-reviewed prevalence, duration or size.
- **Source:** [Polar FAQ](sources/polar-nd-unusual-hr-readings-h9-h10.md),
  [Garmin manual](sources/garmin-nd-erratic-hr-tips.md),
  [DC Rainmaker 2012](sources/dcrainmaker-2012-strap-spikes.md)
- **Strength:** practitioner
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/analytics/validity/hr.py` (the paired-sensor sentence), `traen/hr_quality/detector.py` (the
  start plateau); **Status:** current

### E-S61: A chest strap agrees closely with ECG under controlled conditions
- **Claim:** Polar H7 Lin's rc 0.996 against ECG across treadmill, bike and elliptical (50 adults), with wrist devices
  0.67-0.92. Polar H10 RR signal quality 99.6 % overall and 99.4 % at high intensity against 94.6 % and 89.8 % for a
  Holter (10 adults). Neither reports start-of-session behaviour.
- **Source:** [Gillinov 2017](sources/gillinov-2017-wearable-hr-accuracy.md) (summary),
  [Gilgen-Ammann 2019](sources/gilgen-ammann-2019-h10-rr-quality.md) (abstract)
- **Strength:** study (healthy adults; lab)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/analytics/validity/hr.py` (the paired-sensor sentence); **Status:** current

### E-S62: Wrist optical HR error is about 30 % larger in activity and can lock onto repetitive motion
- **Claim:** consumer devices MAE 7.2 +/- 5.4 bpm at rest and 10.2 +/- 7.5 in activity; error shifts positive in
  activity in 5 of 6 devices; no overall skin-tone effect. Signal crossover locks onto the periodic motion (the
  mechanism comes from prior literature; cadence was not measured).
- **Source:** [Bent 2020](sources/bent-2020-optical-hr-inaccuracy.md)
- **Strength:** study (53 adults, 6 devices, ECG reference)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews (full text)
- **Used in:** `traen/analytics/validity/hr.py` (the wrist-optical sentence, consistent); `traen/analytics/hr_at_pace.py`
  (a run on the wrist sensor left out, E-S219); **Status:** current

### E-S63: HR follows a running-speed step with a time constant of about 58 s and a gain of about 24 bpm per m/s
- **Claim:** first-order model on +/-0.25 m/s treadmill steps: tau = 57.6 +/- 23.6 s (95 % CI 50.9-64.3), gain
  24.2 +/- 8.3 bpm/(m/s). No difference between moderate (40-59 % HRR) and vigorous (60-89 % HRR) intensity. The
  gain is higher for up steps (30.2) than down steps (23.6).
- **Source:** [Hunt 2015](sources/hunt-2015-hr-dynamics-treadmill.md)
- **Strength:** study (24 healthy men, treadmill)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews (full text)
- **Used in:** `traen/hr_quality/config.py` (`ONSET_SKIP_S`, `STEP_BPM`), `traen/hr_quality/detector.py`; its use
  in the dropped estimate (`TAU_S`, the lag and the start ramp) left with the corrections (WORKLOG D197);
  **Status:** current

### E-S64: Dehydration raises exercise HR late, not early
- **Claim:** at 33 degrees C and 55 % VO2peak in trained cyclists, HR with about 3 % dehydration equalled
  euhydrated HR at 20 min and exceeded it by about 10-17 bpm at 100-180 min. The authors state +14 +/- 9 bpm at
  180 min post-acclimation. It reports no heat-against-temperate comparison, so it does not support the heat half
  of E-S13's cited "6-16 bpm", and the 6-16 figure is not found in it.
- **Source:** [Travers 2021](sources/travers-2021-heat-acclimation-dehydration.md)
- **Strength:** study (7 trained men)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews (full text, first 100k characters)
- **Used in:** `traen/hr_quality/detector.py` (why a later reference is the right expectation); E-S13's third
  bullet; the dropped estimate's `ESTIMATE_MAX_REFERENCE_GAP_S` left with the corrections (WORKLOG D197);
  **Status:** current

### E-S65: Cardiovascular drift starts after about 10-20 min of prolonged exercise
- **Claim:** HR rises progressively, and stroke volume falls, from about 10-20 min of constant-load exercise. HR rose
  10 % from minute 20 to 120 without fluid and 5 % with full replacement (Hamilton 1991, the group's study; E-S225).
- **Source:** [Coyle & Gonzalez-Alonso 2001](sources/coyle-2001-cardiovascular-drift.md) (abstract)
- **Strength:** review
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/hr_quality/detector.py`; the dropped estimate's expected high bias left with the corrections
  (WORKLOG D197); each side's median minutes beside the easy runs' HR at pace and the EF trend (E-S219);
  **Status:** current

### E-S67: Paroxysmal HR spikes on chest-strap recordings can be arrhythmias and must not be dismissed as artifact
- **Claim:** across 57,282 sessions of 251 endurance athletes, readings above an individual HRmax occurred in 1.0 %
  of sessions. Paroxysmal spikes occurred in 0.27 % of sessions and 23.9 % of athletes, and in 71.4 % (10/14) of
  athletes with documented arrhythmia against 21.1 % (50/237) without. In sessions with power, 26.5 % of spikes had
  no discernible power change. A separate case series found 10 athletes whose arrhythmias were first detected by
  wearables, mostly chest straps.
- **Source:** [Buyck 2026](sources/buyck-2026-chest-strap-hr-peaks.md) (abstract),
  [Klopotowski 2026](sources/klopotowski-2026-wearable-arrhythmia-athletes.md) (summary of the abstract)
- **Strength:** study (observational; no simultaneous ECG)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/hr_quality/detector.py` (a sudden rise is a finding, never read as a sensor fault),
  `traen/analytics/threshold_state/README.md` §9 (no HRmax flag from a recording); **Status:** current

### E-S70: No published rule detects a falsely high sub-max HR stretch from 1 Hz HR and output
- **Claim:** detecting such a stretch by its residual against the athlete's own HR-output relationship, or by a step
  without an output step, is a product heuristic. Its constants must be measured on the athlete archive (as
  `validity/dropout.py` did) and validated against athlete-labelled sessions. Nugent 2026 (preprint) found a
  moving-average residual threshold best on simulated spikes.
- **Source:** none for the rule; [Nugent 2026](sources/nugent-2026-cyclists-cardiac-conundrum.md) (abstract) for
  spike detection
- **Strength:** none
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/hr_quality/detector.py`, `traen/hr_quality/config.py` (every **[A]** quantity);
  **Status:** current

### E-S71: The 80 % HR coverage floor does not cover a present-but-wrong HR stretch
- **Claim:** `MIN_HR_COVERAGE` models lost seconds. A falsely high stretch has full coverage. On an illustrative easy
  run whose opening stretch read high, the normalised TRIMP rose by about 30 %, decoupling changed sign,
  efficiency fell well outside its stable band, and minutes at threshold appeared that never happened. This is
  arithmetic on E-S34, on made-up anchors.
- **Source:** none (the repo's arithmetic)
- **Strength:** none
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews (reworded without the case's numbers)
- **Used in:** `traen/transformers/garmin.py` (`MIN_HR_COVERAGE`'s scope); the correction layer that counted
  measured and estimated seconds under the floor was dropped (WORKLOG D197); **Status:** current

### E-S72: A validated optical armband agrees with a chest strap within about +/-20 bpm
- **Claim:** Polar OH1 against a Polar H10 chest strap (not ECG): bias -1 bpm, r 0.95, limits of agreement -20 to
  +19 bpm. Fitbit Charge 3: about -46 to +33 bpm. MAPE under 5 % for both, across rest to sprint exercise.
- **Source:** [Muggeridge 2021](sources/muggeridge-2021-oh1-charge3-validation.md) (search summary of the abstract)
- **Strength:** study (20 healthy adults)
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 pre reviews
- **Used in:** `traen/schemas/validity.py` (module docstring), `traen/analytics/validity/hr.py` (the paired-sensor
  sentence); **Status:** current

### E-S73: No published method validates replacing a stretch of exercise HR with an output-based estimate
- **Claim:** filling a stretch of measured exercise HR from the same recording's HR-output relationship (first-order
  lag, tau about 58 s, E-S63) is a product heuristic. Its error and bias are unknown until measured by a holdout on
  clean recordings. The bias is expected to be high for an early stretch filled from a later reference (drift,
  E-S65).
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-17, by sport-science-reviewer, for the WP47 v2 pre review
- **Used in:** nothing since the estimate, its holdout and `traen corrections` were dropped (WORKLOG D197); a
  correction brought back would rest on it again; **Status:** current

### E-S74: A brief safety reminder in instructions cut harmful clinical choices in open-weight models
- **Claim:** across 20 open-weight LLMs and four-option clinical choices, harmful selections fell from 16.6% to 10.1%,
  lower in 19 of 20 models. No Claude model was tested, and the reminder wording was not read.
- **Source:** [Omar et al. 2026](sources/omar-2026-unsafe-clinical-instructions.md)
- **Strength:** study (multiple choice, proof of concept)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the safety-floor removal pre review
- **Used in:** the decision record only; **Status:** current

### E-S75: Measured triage failure in frontier models depends on the evaluation format
- **Claim:** pooled emergency under-triage across six frontier models (Claude Sonnet 4.6 and Opus 4.6 among them) was
  16.7% in the exact format, 50.0% in free text and 20.8% as a forced letter. Every free-text miss was a same-day
  referral. The 51.6% product figure (Ramaswamy 2026) was not read at source.
- **Source:** [Fraile Navarro 2026](sources/fraile-navarro-2026-triage-format.md) (preprint);
  [Ramaswamy 2026](sources/ramaswamy-2026-chatgpt-health-triage.md) (news summaries)
- **Strength:** study (preprint, vignettes)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the safety-floor removal pre review
- **Used in:** the decision record; **Status:** current

### E-S76: Model knowledge does not carry over to users' outcomes
- **Claim:** models alone named the relevant condition in 94.9% of cases and the right disposition in 56.3%. Users of
  the same models got the disposition right in under 44.2% of cases, no better than controls (GPT-4o, Llama 3,
  Command R+).
- **Source:** [Bean et al. 2026](sources/bean-2026-llm-clinical-knowledge-users.md) (summaries)
- **Strength:** RCT (1,298 participants, summary read)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the safety-floor removal pre review
- **Used in:** the decision record; **Status:** current

### E-S77: No source tests health-and-safety text in a training planner's instructions
- **Claim:** no study was found that measures red-flag instructions in a coaching or planning assistant, or a model's
  handling of a health report met during a planning task. Removing the floor rests on the owner's judgement.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-18, by sport-science-reviewer, for the safety-floor removal pre review
- **Used in:** the decision record; **Status:** current

### E-S78: A plan needs an agreed framework and checkpoints, with detail driven by emerging information; no validated planning rules exist
- **Claim:** "a broad planning framework should be outlined and starting points, checkpoints, and endpoints agreed";
  further detail is driven by "emerging time-sensitive 'information'"; "we have no empirically validated rules". No
  planning horizon is given.
- **Source:** [Kiely 2018](sources/kiely-2018-periodization-inconvenient-truth.md)
- **Strength:** practitioner (narrative review, no data)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review (first 100,000 of 103,889
  characters)
- **Used in:** design §3 "detail falls with distance"; **Status:** current

### E-S79: Rule-based individualised adjustment improved 10 km more than a predefined plan in recreational runners; treadmill speed did not differ
- **Claim:** adjusted twice a week on nocturnal HRV (4-week mean ±0.5 SD), perceived recovery and an HR-speed index, by
  a predefined rule set (+5 % volume or +1 HIT session; −25 %): 10 km −6.2 ± 2.8 % vs −2.9 ± 2.4 %, between groups
  P = 0.002, ES 1.23; maximal treadmill speed +4.0 ± 1.9 % vs +3.0 ± 2.4 %, P = 0.322, ES 0.46 (−0.27 to 1.18). n = 30
  analysed of 40 recruited, 15 weeks. Mean weekly hours and HIT sessions did not differ. 55 % of decisions kept the load,
  35 % raised it and 10 % cut it, so the trial tests the whole rule, not easing by signs. The adjusted arm had no set
  easy week before the tests; the authors offer that as why only the 10 km, run later in the test week, differed.
- **Source:** [Nuuttila 2022](sources/nuuttila-2022-individualized-endurance-training.md)
- **Strength:** study (matched-pair randomised, recreational runners)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review (full text via summariser);
  2026-12-30, by sport-science-reviewer, the training-evidence themes (full text at PMC)
- **Used in:** design §6 row 2; the named-measure list; **Status:** current

### E-S80: HRV-guided training is not significantly better for endurance performance at group level
- **Claim:** endurance performance SMD 0.20 (−0.09 to 0.48), k = 5, p = 0.18; maximal aerobic capacity 0.20 (−0.07 to
  0.47), k = 8; VO2max 0.13 (−0.12 to 0.39), k = 9; healthy adults aged 22–39.
- **Source:** [Manresa-Rocamora 2021](sources/manresa-rocamora-2021-hrv-guided-meta.md)
- **Strength:** meta-analysis
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review (full text, first 100,000
  characters)
- **Used in:** design §6 row 2; **Status:** current

### E-S81: A coaching platform plans by A to C priority, Friel's periods, rest-week cycles and one weekly target
- **Claim:** A = most important, C = training race with no peak; Transition 1–6, Preparation 3–4, Base 8–12, Build
  6–8, Peak 1–2, Race 1–3 weeks; a rest week after 3 (or 2, for inexperienced or over-40 athletes) build weeks; a
  weekly target as hours, average TSS or goal CTL; "Minimize planning further out" because schedules change. No test
  week.
- **Source:** [TrainingPeaks 2026](sources/trainingpeaks-2026-annual-training-plan.md)
- **Strength:** practitioner
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review (web page, summariser)
- **Used in:** goal priority, phases, the week hours range; **Status:** current

### E-S82: The plan store's week roles, gate, hypothesis, episode and rule vocabularies have no source
- **Claim:** step, repeat, unload and hold, the gate statuses (the kind retired 2026-12-11, WORKLOG D260), the
  hypothesis outcomes, the rule classes and the three types of an athlete's own entry (limit, preference, equipment;
  E-S344) are product vocabularies. Only taper (E-S21) and a practitioner rest week (E-S81) have support.
  No endurance-specific deload source was found (Bell 2023 covers strength and physique, read as an abstract
  paraphrase).
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review
- **Used in:** the plan items' formats (`traen/schemas/plan_items.py`) and the contract's "Plan items" part; **Status:** current

### E-S83: Return to sport is a continuum, and evidence for return decisions is scarce
- **Claim:** return to sport is a continuum alongside recovery and rehabilitation, and research evidence for return
  decisions is scarce. The rungs return to participation, return to sport and return to performance are cited in
  `traen/schemas/return_to_load.py` (`ReturnStage`) but were not read at source.
- **Source:** [Ardern 2016](sources/ardern-2016-return-to-sport-consensus.md)
- **Strength:** consensus (search summary only)
- **Checked:** 2026-11-18, by sport-science-reviewer, for the plan-store design pre review
- **Used in:** the planned episode; the unused `ReturnStage` was deleted (code-quality round 2); **Status:** current, re-read
  before relying on it

### E-S84: A weekly mean of ln rMSSD tracks training adaptation better than single days; at least 3 valid days a week
- **Claim:** standardised Ln rMSSD changes and their correlation with performance plateau after 3 and 4 days of
  averaging within a week (trained triathletes, functional overreaching); practitioners should use at least 3 valid,
  randomly selected readings per week. Plews 2013 recommends averaging techniques over single-day values in elite
  endurance athletes. traen's HRV trend requires 5 of 7 nights (stricter, J).
- **Source:** [Plews 2014](sources/plews-2014-hrv-compliance.md), [Plews 2013](sources/plews-2013-hrv-elite-endurance.md)
- **Strength:** study (trained triathletes); narrative review
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2 measure printers (abstracts via Europe PMC)
- **Used in:** `traen/analytics/wellness_view.py` (the `HRV_TREND_*` and `HRV_REFERENCE_*` constants but
  `HRV_REFERENCE_BAND_SIGMA`, which is E-S252's; `_compute_hrv_endpoint`, `HrvTrendSignal`); the HRV 7-day printer;
  the dose's `latest` HRV (`traen/analytics/latest_readings.py`, WORKLOG D232); **Status:** current

### E-S85: First-morning body mass varies by about 0.5 kg (CV 0.66 %) day to day; 3 days estimate it
- **Claim:** 65 active men, 4-15 consecutive days, sweat losses replaced: daily variation 0.51 ± 0.20 kg, CV
  0.66 ± 0.24 %, unrelated to body mass; 3 days gave a variability estimate similar to 6 or 9. Day-to-day losses above
  1 % may indicate dehydration (Cheuvront & Sawka 2006, practitioner).
- **Source:** [Cheuvront 2004](sources/cheuvront-2004-daily-body-mass-variability.md), [Cheuvront 2006](sources/cheuvront-2006-sse97-hydration-assessment.md)
- **Strength:** study (active men, heat); practitioner
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2 (abstract via Europe PMC; SSE page via summariser)
- **Used in:** the body-weight and W/kg printers (7-day measured mean, n printed); `wellness_view.py`
  (`SPREAD_FLOORS[WEIGHT]` 0.5 kg, now sourced for its size); **Status:** current

### E-S86: Garmin does not disclose how its 7-day HRV average is computed
- **Claim:** Garmin's manual describes the HRV status as the seven-day average against a baseline range, set after
  about three weeks of sleep data; it does not state whether the mean is arithmetic, logarithmic or weighted, nor how
  the baseline is set.
- **Source:** [Garmin HRV status manual](sources/garmin-hrv-status-manual.md)
- **Strength:** practitioner (vendor documentation)
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2
- **Used in:** `HRV_7DAY_AVG` kept off the measure list and off the dose's `latest`
  (`traen/analytics/latest_readings.py`, `READ_METRICS`, WORKLOG D232); **Status:** current

### E-S87: Efficiency factor comparisons need the same course, terrain, weather and effort
- **Claim:** EF (normalised graded speed ÷ average HR) gauges aerobic fitness on submaximal aerobic runs; "the
  workouts you're comparing should be similar", meaning about the same course and terrain, weather and effort; a
  standard test runs a standard duration (e.g. 30 min) on a standard course, HR 28-32 bpm below LTHR. Caffeine, stress
  and altitude also move HR. traen's steady filter matches effort band and duration, not course, terrain or weather.
- **Source:** [Friel 2014](sources/friel-2014-efficiency-factor-running.md)
- **Strength:** method definition (practitioner)
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2 (web page, summariser, quotes extracted)
- **Used in:** the EF printer (narrowed to "steady aerobic sessions", no "comparable"); extends E-S36; **Status:** current

### E-S88: No source sizes EF noise; the EF trend's stable band is one athlete's measured noise
- **Claim:** `_EF_STABLE_BAND` labels a week's EF median higher, stable or lower (improving, stable or declining
  before WORKLOG D235) against its 8-week baseline; no source sizes EF noise, and the ±2 % it held had none (the code's
  own guess at route, heat and drift noise). On the athlete's snapshot (repo measurement; outdoor sessions of 30 min or
  more in the Z2 window, unflagged, since 2025-11-01: 24 runs, 40 rides), the robust CV was 3.6 % (runs) and 4.4 %
  (rides); a median of 3 against one of 10 drawn at random from the same pool passed ±2 % by draw alone in 48 % (runs)
  and 65 % (rides) of 20,000 draws, its 95th percentile |ratio − 1| 4.9 % and 8.3 % (3 against 6: 5.4 %, 8.8 %; 4
  against 12: 4.3 %, 6.9 %). So the band is ±5 % for a run and ±8 % for a ride (WORKLOG D235): a heuristic on one
  athlete, the pool not split by season or fitness. On 2026's 50 ISO weeks the trend's words of change went from 9
  (the run 1 lower; rides 5 higher, 3 lower) to none: the 1 run week and 11 ride weeks with three sessions a side all
  read stable (at most 7.5 %).
- **Source:** none for EF noise; repo measurement
- **Strength:** repo measurement (one athlete)
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2; 2026-12-10, on recovery-readiness
  PR 2's diff (post, should 3: the band from the measured noise), measured by its build
- **Used in:** `traen/analytics/efficiency.py` (`_EF_STABLE_BAND_RUN`, `_EF_STABLE_BAND_BIKE`, read by
  `weekly_efficiency_from_rows`); the trend label is not printed by measure printers; **Status:** current

### E-S89: No source sets which body mass a power-to-mass ratio uses
- **Claim:** searches found no guidance on when body mass for W/kg should be measured; the printer's choice (the
  measured 7-day mean ending on the threshold's source date) is J, resting on E-S85 for its noise.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2
- **Used in:** the W/kg printer; the Profile's FTP W/kg (`profile.py`, `_w_per_kg`); **Status:** current

### E-S90: The race-result time definition is the repo's, the federation rules were not read
- **Claim:** a race result is the organiser's published time when stated, else the watch's timer time in seconds;
  moving time is not a race result. World Athletics TR19 and World Triathlon competition rules (§2.11, transitions)
  were not reached.
- **Source:** none read
- **Strength:** none
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2
- **Used in:** the race-time printer (the season model's `race_result.py` left in plan-store package 5); **Status:** current, re-read before relying

### E-S91: No source defines a done-of-planned training measure
- **Claim:** planned minutes, minutes done in matched sessions, unplanned minutes and session counts are printed side
  by side per sport; no ratio. The split is the repo's (J).
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2
- **Used in:** the done-of-planned printer (`traen/analytics/plan_measures.py`: `print_done_of_planned`,
  `done_of_planned_between`, over `execution.build_week_execution_report`); **Status:** current

### E-S92: The longest-session reference is sourced for running over 30 days only
- **Claim:** E-S07's 30-day longest-run reference is distance-based running; the same window for cycling and
  swimming, and the 90-day window, have no source (J); the 90-day window is gone (WORKLOG D243).
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md) (running only)
- **Strength:** study (running); none (other sports)
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2
- **Used in:** `traen/analytics/audit/baselines.py` (`compute_baselines`; `SportBaselines.longest_minutes_30d`,
  `longest_executed_day_30d`, and `distance_30d` for the run alone, `DISTANCE_SPORTS`, WORKLOG
  D229); the longest-session printer; `put_sessions`' docstring and its dose (`traen/coach/dose.py`: percentages, by
  minutes and by distance, for the run only); **Status:** current

### E-S93: The pain-monitoring model's time-course rules remain unread at source
- **Claim:** the 2007 RCT's abstract (38 patients, Achilles tendinopathy, continued loading under a pain-monitoring
  model, no difference from active rest at 12 months: VISA-A-S 57 to 85 vs 57 to 91) does not state the
  next-morning or week-to-week rules; a stamp of check-in answers keeps the span the item names, since progression
  is judged on the response over time.
- **Source:** [Silbernagel et al. 2007](sources/silbernagel-2007-pain-monitoring-model.md)
- **Strength:** study (RCT, n = 38)
- **Checked:** 2026-11-19, by sport-science-reviewer, for plan-store package 2 (abstract via Europe PMC)
- **Used in:** the check-in answer stamp; **Status:** current, full text still unread

### E-S94: The flat strength (30/h) and other (15/h) duration loads have no source; planned matches executed by decision
- **Claim:** a strength session with no stated load and no RPE scores 30 TSS/h, and an "other" session 15 TSS/h,
  on every path: recorded, logged, ticked and planned. No published basis was found for either number. 30/h equals
  the RPE 2 row of Friel's table as encoded (`rpe.py`, a row not read at source, E-S02); 15/h is below that table's
  lowest row (RPE 1 = 20/h). The one practitioner example found values an RPE 5 strength session at 50 TSS
  (Schultz 2022), which does not support 40/h over 30/h. Planned equals executed for consistency: a planned
  estimate the recording can never reach shows every session as under-done and makes a tick score differently
  from a recording. A plan row's load equal to round(minutes/60×40, 1), set on a row written before 2026-11-21 10:14 UTC (its
  revision history), is read as the pre-829 frozen default.
- **Source:** none for the constants; [Schultz 2022](sources/schultz-2022-strength-training-tss.md) as context
- **Strength:** none (heuristic, kept because a recording carries no strength intensity and sets are deliberately
  unscored)
- **Checked:** 2026-11-21, by sport-science-reviewer, for issue #829 (pre and post review); 2026-11-25, M5 post
  review
- **Used in:** `traen/tss.py` (`DURATION_FALLBACK_TSS_PER_HOUR[STRENGTH|OTHER]`, read by `traen/transformers/garmin.py`),
  `traen/plan/prescriptions/strength.py::resolve_strength_tss`, `traen/analytics/forecast/estimator.py::_coarse_session_tss`,
  `traen/transformers/manual.py::DEFAULT_TSS_PER_HOUR`, `traen/plan/prescriptions/strength.py::executed_strength_tss`,
  `is_legacy_frozen_tss`; `traen/sync/manual.py::refreeze_strength_plan_loads`; **Status:** current

### E-S95: Fitness-fatigue model parameters are poorly identifiable; the fatigue term adds little prediction
- **Claim:** in a Bayesian test of Banister's fitness-fatigue model on two independent data sets, the model was
  ill-conditioned, its fitness and fatigue parameters poorly identifiable, and adding the fatigue parameters did not
  meaningfully improve cross-validated prediction. CTL, ATL and TSB are therefore printed as descriptions of recent
  load under `estimate_labels`' wording, never named "fitness", "fatigue" or "form". The data sets are national elite
  short-track speed skaters (n = 7 over 10 weeks and n = 14 over 13 weeks). Adding the fatigue term did not improve
  cross-validated RMSE (2019: +0.001, p = 0.57; 2016: −8.8 × 10⁻⁵, p = 0.41). The paper does not evaluate CTL, ATL or
  TSB, and its athletes are sprinters, not endurance athletes.
- **Source:** [Marchal et al. 2025](sources/marchal-2025-fitness-fatigue-statistical-flaws.md)
- **Strength:** study (Bayesian modelling, two data sets; full text)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 measure printers (load_model);
  2026-12-05, full text (PMC11779798) through an automated reader
- **Used in:** `traen/analytics/estimate_labels.py` (its module docstring, which already cites it); the load-model printer; **Status:** current

### E-S96: traen's TSB is the same day's CTL − ATL; TrainingPeaks' Form is the previous day's
- **Claim:** traen computes TSB as the day's rounded CTL minus ATL, that day's load included (`load_point`).
  TrainingPeaks' help page, as summarised by a search, defines Form as yesterday's CTL minus yesterday's ATL, so the
  two differ by one day's load response. The help page itself returned 403 and was not read.
- **Source:** [TrainingPeaks, Form (TSB)](sources/trainingpeaks-nd-form-tsb.md)
- **Strength:** practitioner (vendor help page; search summary only)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (load_model)
- **Used in:** `traen/analytics/load.py` (`load_point`); the load-model printer's TSB label; **Status:** current; narrowed by E-S197
  before relying

### E-S97: A CTL seeded from zero needs months of history; after 126 days the seed still weighs about 5 %
- **Claim:** under the PMC recurrence (alpha = 1/42), a seed's weight after n days is (41/42)^n: 0.36 after 42 days,
  0.13 after 84, 0.048 after 126. A CTL computed from a fetch that starts inside the athlete's history reads low by
  that share of the true seed. The printer fetches the whole history, as `get_load_history` does.
- **Source:** none (arithmetic on the method's own definition, `traen/analytics/load.py`, `ema_alpha`)
- **Strength:** method definition
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (load_model)
- **Used in:** `traen/analytics/load.py` (`get_load_history`'s whole-history fetch); the load-model printer; **Status:** current

### E-S98: Resting HR and HRV are read as averages of several days; HRV is the more sensitive of the two in morning recordings
- **Claim:** HR measures relate to running performance only when at least 3-4 days are averaged; Table 1 gives
  resting HR a typical error of about 10 %, a signal-to-noise ratio of 0.7 and a smallest worthwhile change of
  about −2 %; a vagal HRV index showed a signal-to-noise ratio of 3 against 1.3 for supine resting HR (Schmitt, as
  cited). The paper's measures are 5-min morning recordings, not a watch's daily figure. A wearable's daily RHR
  varied by SD 3.03 bpm, with CV higher below 60 bpm (Quer 2020, via the review's digest). The athlete's Garmin
  RHR, a 24-h minimum, varied by CV 4.4 % (repo): low noise, not validity (E-S214).
- **Source:** [Buchheit 2014](sources/buchheit-2014-hr-monitoring-rome.md),
  [Quer 2020](sources/quer-2020-wearable-resting-hr-variability.md); E-S214
- **Strength:** narrative review (technology report)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (resting_hr; summariser, first 100,000
  of 218,000 characters; Table 1 and the Schmitt passage re-read at source 2026-11-21 (PMC3936188, first 100,000 of
  ~201,600 characters): resting HR TE ~10 %, SNR 0.7, SWC ~−2 %; vagal HRV TE ~12 % (Ln rMSSD), SNR 0.8, SWC ~+3 %;
  Schmitt: 3 vs 1.3); 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; Quer 2020 via the review's
  digest)
- **Used in:** the resting-HR printer (7-day mean against an earlier 28-day reference, no z); the dose's `latest`
  resting HR (a 7-day mean of at least 5 nights scored on the 28 nights before its seven, with the view's level
  word: `traen/analytics/latest_readings.py`, WORKLOG D232, D234); **Status:** current; narrowed by E-S215

### E-S99: Elite endurance race times vary within an athlete by about 0.6-1.4 %
- **Claim:** within-athlete variability of competitive performance: sprint and endurance event times CV about
  0.6-1.4 %; skiers 1.1-1.8 % (Spencer 2014, as summarised). Whole-minute rounding (up to ±30 s) is about 2.5 % of a
  20-min race and 0.2 % of a 3.5 h marathon, so a self-reported minute total cannot show a change in a short race.
  The printer's rule rests on the self-report's unknown clock and rounding, not on this alone.
- **Source:** [Malcata & Hopkins 2014](sources/malcata-2014-competitive-performance-variability.md)
- **Strength:** systematic review (elite athletes; abstract via a search summary)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (race_time, manual race)
- **Used in:** the race-time printer ("no measured time" for a self-report); `traen/sync/manual.py` (`ManualLogResult.duration_minutes`);
  **Status:** current, full text unread

### E-S100: No source defines a weekly-volume measure; volume is printed per sport with no change ratio
- **Claim:** weekly volume is printed as per-sport timer minutes, distance, load with its basis mix and session
  count, commitments split out, a running week marked "through <day>"; no week-over-week ratio, since a
  week-over-week rule does not predict running injury (E-S20). The construct is the repo's (J).
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (week_volume)
- **Used in:** the week-volume printer (`traen/analytics/plan_measures.py`: `print_week_volume`, with
  `completion.commitment_shaped_activity_ids`); the session write's dose, planned load by basis and no cross-sport
  total (`estimator.load_basis`, `SportRamp.planned_load_by_basis`, `traen/coach/dose.py`); `week_review`'s planned
  load per sport (`traen/coach/week_sports.py`, WORKLOG D232); **Status:** current

### E-S101: A training best effort is not a maximal test; the 84-day window has no source
- **Claim:** `get_duration_curve` returns the best value at fixed durations (bike 5 s to 60 min) and distances (run
  400 m to 10 km) from any session, maximal or not, with sensor artefacts and athlete-flagged recordings left out;
  run efforts are GPS-integrated, not grade-adjusted. The printer's fixed 84-day window counting the write day is J.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (best_effort)
- **Used in:** `traen/analytics/duration_curve.py` (`_BIKE_DURATIONS`, `_RUN_DISTANCES`, `_duration_curve`); the
  best-effort printer (`plan_measures.BEST_EFFORT_DAYS`); **Status:** current

### E-S102: A watch's timer time excludes pauses; elapsed time includes them (not read at source)
- **Claim:** the FIT profile's `total_timer_time` excludes pauses and `total_elapsed_time` includes them, as a
  vendor FIT description and developer forum posts state (one forum post reverses them); Garmin Connect's
  `duration` is read as timer time, `elapsedDuration` as elapsed (repo fixtures: 2700 vs 2760 s). Garmin's
  durations cookbook page was not reached.
- **Source:** none read at source
- **Strength:** none
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (race_time)
- **Used in:** `traen/transformers/garmin.py` (`GarminTransformer.normalize`: `duration_seconds`, `elapsed_seconds`); the race-time printer's watch lines; **Status:** superseded by E-S105

### E-S103: Garmin's daily resting HR is reported as the lowest 30-minute average in 24 hours (forum, unverified)
- **Claim:** Garmin users quote the device manual: daily resting HR is the lowest 30-minute average HR in a 24-hour
  period, sleep included; one Garmin reply says some older devices used a one-minute low. Not the 5-min morning
  recording the HR-monitoring literature uses (E-S98), so the printer names the source as Garmin's own method.
- **Source:** [Garmin forums, resting HR](sources/garmin-forum-nd-resting-hr.md)
- **Strength:** practitioner (user forum quoting vendor text; search summary only)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 (resting_hr)
- **Used in:** the resting-HR printer's source label; `traen/analytics/wellness_view.py` (`observed_resting_hr`); **Status:**
  superseded by E-S214

### E-S104: The W/kg fallback's 365-day search for the nearest weight reading has no source
- **Claim:** when the week ending on a threshold's source date holds no weight reading, the W/kg printer prints no
  ratio and shows the nearest observed reading, searched over 365 days; the reading prints its own date, so the
  window bounds only what is shown, never a computed value. No source sets how far a body-mass reading may sit
  from a power test (E-S89). The constant is J.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 PR 4 (post review)
- **Used in:** `traen/analytics/plan_measures.py` (`NEAREST_WEIGHT_DAYS`, `print_w_per_kg`); WORKLOG D135;
  **Status:** current

### E-S105: A FIT file's timer time excludes pauses and its elapsed time includes them (vendor description, read at source)
- **Claim:** Suunto's FIT description, read at source, defines lap `total_timer_time` as "Duration of lap excluding
  pauses" and lap `total_elapsed_time` as "Duration of lap including pauses"; for the session, a pause is "removed
  from total duration" for timer time and "included to the elapsed time". Garmin Connect's `duration` and
  `elapsedDuration` are read as these two (repo fixtures: 2700 vs 2760 s). Garmin's own FIT profile was not read;
  its decoding cookbook defines neither field. Supersedes E-S102 for the definitions.
- **Source:** [Suunto, FIT file description](sources/suunto-nd-fit-description.md)
- **Strength:** practitioner (vendor format documentation)
- **Checked:** 2026-11-21, by sport-science-reviewer, for plan-store package 2 PR 4 (race_time labels)
- **Used in:** `traen/analytics/plan_measures.py` (`TIMER_LABEL`, `ELAPSED_LABEL`, `print_race_time`);
  `traen/transformers/garmin.py` (`GarminTransformer.normalize`: `duration_seconds`, `elapsed_seconds`); the swim load's clock (`traen/swim_load.py`); **Status:** current

### E-S106: Recalled injury history loses detail; no source dates an undated statement
- **Claim:** over 12 months almost 80 % of 70 footballers recalled injury number and region, 61 % also every diagnosis. The abstract reports no date accuracy; "not stated" is traen's record rule.
- **Source:** [Gabbe 2003](sources/gabbe-2003-self-reported-injury-history.md)
- **Strength:** cohort (abstract only); none for the rule
- **Checked:** 2026-11-22, by sport-science-reviewer, P4 pre review
- **Used in:** `FactFormat.said_on`, `EpisodeFormat.closed_on`, `checks.closing_dated`, `brief._stated`; **Status:** current

### E-S107: Every swim loads 50 TSS per elapsed hour, a named heuristic
- **Claim:** swim load = elapsed hours × 50: whole session clock, pauses included, every swim and path, races too.
  A chosen point among rough readings: RPE 4 "somewhat hard" = 50/h (E-S108, an inferred scale bridge); 60 per
  active hour gives 50 at 17 % off and 45 at 25 % (E-S109); a census of the CSS-scored swims agrees (supporting
  only). The one off-share census had only 4 pool swims with a credible moving time: it points lower and is too
  small to move the constant; revisit when more exist. Plausible mean 40-60. Against the pace model it reads
  technique up to about 2x high and races about 40 % low. The load is no intensity: a label that needs one reads
  pace or bands, never this number and never duration alone for a swim with a known pace. Imported minutes may be
  pool or swim time.
- **Source:** [Friel 2009](sources/friel-2009-estimating-tss.md), [Schell 2016](sources/schell-2016-planning-with-tss.md)
- **Strength:** none for the constant (heuristic from practitioner sources)
- **Checked:** 2026-11-22, by sport-science-reviewer, for the owner's flat swim load (pre and post review)
- **Used in:** `traen/swim_load.py` (WORKLOG D146); **Status:** current; supersedes E-S03

### E-S108: Friel's RPE table, read at source
- **Claim:** RPE 1-10 = 20, 30, 40, 50, 60, 70, 80, 100, 120, 140 TSS/h; RPE 4 = low HR zone 2. A workout over an
  hour cannot average 100/h. Duration is the stopwatch length of the workout; moving or elapsed is not stated. The
  table has no verbal anchors and no sport-specific exponent; "somewhat hard" = 4 is Foster's CR10 wording, bridged by inference.
- **Source:** [Friel 2009](sources/friel-2009-estimating-tss.md), [Wallace 2008](sources/wallace-2008-session-rpe-swimmers.md)
- **Strength:** practitioner
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load (article and table image)
- **Used in:** `traen/rpe.py` (`SESSION_RPE_TABLE`), E-S107; **Status:** current; supersedes E-S02

### E-S109: TrainingPeaks' swim rule of thumb is 60 TSS per active hour
- **Claim:** 1 TSS per active swim minute for easy to moderate work (bike about 50/h, run about 65/h), rated least
  accurate by its author. Per elapsed hour = 60 × (1 − off share): 55, 50, 45 at 8, 17, 25 %.
- **Source:** [Schell 2016](sources/schell-2016-planning-with-tss.md)
- **Strength:** practitioner
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load (full text; conversion is arithmetic)
- **Used in:** E-S107; **Status:** current

### E-S110: Session-RPE load counts whole-session time; pauses at full rate are not validated
- **Claim:** sRPE multiplies a global rating by session minutes, pauses included, and tracks swim HR load
  (r 0.55-0.94). Counting pauses is also its stated weakness. No study read shows that a paused swim minute costs
  what a swum minute costs. At one relative speed sRPE changes with volume and rep length.
- **Source:** [Wallace 2008](sources/wallace-2008-session-rpe-swimmers.md),
  [Wallace 2009](sources/wallace-2009-srpe-swimming-validity.md),
  [Cejuela 2011](sources/cejuela-2011-triathlon-load.md), [Barroso 2015](sources/barroso-2015-srpe-swim-sets.md)
- **Strength:** study (small swimmer samples); practitioner for the pause rule
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load (2009 and 2015: abstracts only)
- **Used in:** E-S107's elapsed clock; **Status:** current

### E-S111: No validated swim discount exists for a combined TSS
- **Claim:** swim training showed no transfer to or from bike and run in 4 elite triathletes; that concerns fitness,
  not fatigue. ECO's sport factors (run 1, swim 0.75, bike 0.5) are unvalidated and apply to zone points, not TSS.
  Swim load enters the combined curve undiscounted, so combined CTL is not land fitness.
- **Source:** [Millet 2002](sources/millet-2002-transfer-triathletes.md), [Cejuela 2011](sources/cejuela-2011-triathlon-load.md)
- **Strength:** study (n = 4, abstract); practitioner (proposed scale)
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load
- **Used in:** E-S107; **Status:** current

### E-S112: Published triathlete TSS does not calibrate a swim pool hour
- **Claim:** 95 age-groupers averaged about 54-56 TSS/h over all sports, with no swim split. A pilot of 10 reports
  swim 128 TSS in 1.3 h (98/h), inconsistent with its own IF 0.85 and with the clock undefined. In 9 recreational
  triathletes swimming held more sRPE ≤ 4 time than bike or run.
- **Source:** [Wells 2026](sources/wells-2026-age-group-triathlon-load.md),
  [Procida 2024](sources/procida-2024-triathlon-coaches-load.md),
  [Falk Neto 2021](sources/falk-neto-2021-recreational-triathletes.md)
- **Strength:** study (descriptive)
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load
- **Used in:** E-S107 (context); **Status:** current

### E-S113: Swimming HRmax sits below running HRmax
- **Claim:** 6.7 ± 5.3 bpm lower in front crawl than running in 12 elite swimmers, so land HR anchors read swims low.
- **Source:** [Olstad 2019](sources/olstad-2019-swim-hrmax.md)
- **Strength:** study (n = 12, abstract only)
- **Checked:** 2026-11-22, by sport-science-reviewer, for flat swim load
- **Used in:** why HR does not calibrate E-S107; **Status:** current

### E-S114: The plan store's hold band (within 10 %) has no source
- **Claim:** `hold` means a planned week load within 10 % of the week before's. It is traen's word for a direction, read by no code, and no progression limit; E-S20's 10 % rule neither supports it nor applies. Today's roles are step, hold, unload, taper and off (E-S82 names the older words). A heuristic, kept because no source defines a "same" week.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-22, by sport-science-reviewer, P4 post review
- **Used in:** `docs/mcp/authoring-contract.md` ("Plan items", week); **Status:** current

### E-S115: Recall against medical records was low in one military cohort
- **Claim:** 101 male special-operations personnel recalled 12.0 % of 374 recorded injuries matched on location, year and type (20.6 % on location and year). Overall no difference between injuries up to and over 4 years old (P = 0.206); for non-fracture injuries recent ones were recalled better (P = 0.033). Some self-reports held only a year, so days were not matched.
- **Source:** [Lovalekar 2017](sources/lovalekar-2017-recall-of-musculoskeletal-injuries.md)
- **Strength:** study (cross-sectional; full text)
- **Checked:** 2026-11-22, by sport-science-reviewer, P4 post review
- **Used in:** `FactFormat.said_on`, `EpisodeFormat.closed_on` (history is kept as undated, never reconstructed); **Status:** current

### E-S116: Neither cited source makes the clinician the sole decider
- **Claim:** the return-to-running review and the return-to-sport consensus describe shared (E-S25) or ideally collaborative (Ardern) decisions. That a clinician's training limit is loosened only on the clinician's word is traen's record rule (the owner, WORKLOG D155), not a finding.
- **Source:** [George, Sheerin & Reid 2024](sources/george-2024-return-to-running-tibial-bsi.md), [Ardern 2016](sources/ardern-2016-return-to-sport-consensus.md)
- **Strength:** none for the rule (both sources read as abstract or summary)
- **Checked:** 2026-11-22, by sport-science-reviewer, P4 post review
- **Used in:** `traen/chat/prompt.py`, `plugins/traen/skills/athlete-notes/SKILL.md` (point 7); **Status:** current

### E-S117: Aerobic decoupling is defined on one steady aerobic effort
- **Claim:** Pa:HR / Pw:HR compares the first half of a steady effort with the second, for long aerobic sessions (2-4 h at the aerobic threshold on the bike, 1-2 h running); under 5 % reads as strong aerobic endurance at that intensity, over 10 % as an effort likely above the aerobic threshold. The source does not cover intervals or stop-and-go sessions, so a figure read across a recovery is outside the method.
- **Source:** [Friel 2008](sources/friel-2008-aerobic-decoupling.md)
- **Strength:** method definition (practitioner)
- **Checked:** 2026-11-23, by sport-science-reviewer, H3 pre review (page read through a summariser)
- **Used in:** `traen/transformers/garmin.py::_aerobic_decoupling` (decoupling only on `continuous`, which `traen/transformers/bout_detector.py` gives one long effort, or a session `_steady` finds with 90 % of its moving time within 13 % of its median level, easier ends left out; one that steps up through its paces is `continuous` too, and `DECOUPLING_MAX_CHANGE` decides whether it gets a figure); the 5 % band no longer labels a session or raises a flag (D239, E-S224); **Status:** current

### E-S118: The 10 % rest fraction is traen's measurement on runs, not a published cut-off
- **Claim:** on 50 labelled runs every multi-bout interval session had at least 12.3 % recovery over work; on synthetic run probes (threshold speed 4.0 m/s), steady runs with one to three stops of 40 s to 3 min had at most 5 %, measured 2026-09-02 and not re-measured since. The plateau of every value from 3 % to 12 % scoring the same (40/50) measured the label composite's gate (retired W4d); the live reader `_ridden_between` rests on the separation alone. No bike session and no stop over 3 min was measured, and no published source sets a rest-to-work ratio that separates reps from stops. Hence two bouts are reps on it only across a ridden or run recovery.
- **Source:** none (internal measurement, recorded beside `traen/transformers/bout_detector.py::STRUCTURED_MIN_REST_FRACTION`; it moved there from `intent_knn.py`'s docstring when the k-NN labeller left, W4d, 2026-11-29)
- **Strength:** none (heuristic, measured)
- **Checked:** 2026-11-23, by sport-science-reviewer, H3 pre review
- **Used in:** the measurement behind `traen/transformers/rep_finder.py` (`least_recovery`, 8 %, between the 5 % and the 12.3 % measured here); the 10 % line itself and its `STRUCTURED_MIN_REST_FRACTION` left with the old detector (D306); **Status:** the cut-off superseded by E-S258, the measurement current

### E-S119: Friel's HR zone 2 is the aerobic zone; the lap rule's HR work line sits at its floor, its pace and power lines at Z3
- **Claim:** Friel's run HR zones: Z1 < 85 %, Z2 85-89 %, Z3 90-94 %, Z4 95-99 %, Z5a 100-102 % of LTHR; bike: Z1 < 81 %, Z2 81-89 %, Z3 90-93 %. traen's lap rule calls a lap work when its zone's upper bound is above 0.85 of LTHR (HR Z2 and up), but above 0.89 of threshold speed (pace Z3) and 0.76 of FTP (power Z3). No source sets "HR Z2 = work". The session parts (a title's pressed laps) draw the HR line at 0.90 of LTHR (every HR set traen holds is one of LTHR fractions); the stored lap labels keep the lap rule (its review is apart). The zone names are from memory of Friel's books, unread.
- **Source:** [Friel nd](sources/friel-nd-quick-guide-zones.md)
- **Strength:** method definition (the zone numbers); none (the work line)
- **Checked:** 2026-11-23, by sport-science-reviewer, for the auto-lap titles pre review
- **Used in:** `traen/transformers/session_parts.py` (`_PART_HR_LOW_UPPER`); `traen/transformers/interval_detector.py` (`_LOW_ZONE_UPPER`, unchanged); **Status:** current

### E-S120: An interval session is repeated work bouts, short (< 45 s) to long (2-4 min) or sprint-type, with recovery between them
- **Claim:** HIT is "repeated short-to-long bouts of rather high-intensity exercise interspersed with recovery periods" (Part I); Part II gives bouts of < 45 s to 2-4 min, or very short sprints. A single continuous step is not an interval session; a 20 s stride is a work bout by duration.
- **Source:** [Buchheit & Laursen 2013](sources/buchheit-2013-hit-programming-puzzle.md) (abstract and search summary)
- **Strength:** review
- **Checked:** 2026-11-23, by sport-science-reviewer, for the auto-lap titles pre review
- **Used in:** `traen/transformers/session_parts.py` (`parts_from_watch_steps`: a lone active step claims no work; one active step beside a recovery or rest step is work, a judgement beyond "repeated": the athlete set a recovery, so a bout); **Status:** current, full text unread

### E-S121: Strides are prescribed by time or by distance; Daniels gives 15-20 s with 45-60 s rest
- **Claim:** Daniels' Running Formula (4th ed., p. 150) describes strides as 15-20 s of light, quick running, not dashes, with 45-60 s between; other coaches prescribe 80-100 m. Neither unit is canonical, so the title writes reps in the unit they agree in more closely (a tie: distance when it is a multiple of 50 m).
- **Source:** [Daniels via VDOT O2](sources/daniels-nd-strides-vdoto2.md) (secondhand quote)
- **Strength:** practitioner
- **Checked:** 2026-11-23, by sport-science-reviewer, for the auto-lap titles pre review
- **Used in:** `traen/transformers/title_generator.py` (`_should_use_distance`); **Status:** current, source unread at origin

### E-S122: FIT workout steps carry an intensity of active, rest, warmup, cooldown, recovery, interval or other; "other" has no training meaning
- **Claim:** the FIT intensity enum is active 0, rest 1, warmup 2, cooldown 3, recovery 4, interval 5, other 6 (FIT staff, developer forum); devices show them as Warm Up, Go, Recover, Cool Down, Rest, Other. Nothing defines "other" as work.
- **Source:** [Garmin FIT forum 2020](sources/garmin-forum-workout-step-intensity.md)
- **Strength:** practitioner (vendor staff answer)
- **Checked:** 2026-11-23, by sport-science-reviewer, for the auto-lap titles pre review
- **Used in:** `traen/transformers/session_parts.py` (`_STEP_LABEL`); **Status:** current

### E-S123: Auto-laps mark distance or time, not effort; a session with no recorded structure claims none
- **Claim:** no source treats an auto-lap boundary as an effort boundary. With no steps and no non-final pressed lap, traen's title claims no work or recovery (steady); a fartlek reads steady in the title and stays visible in the interval analysis. HR drift from about 10-20 min (E-S65) and HR lag (E-S63) make per-lap HR zones on such laps unreliable.
- **Source:** none
- **Strength:** none (judgement)
- **Checked:** 2026-11-23, by sport-science-reviewer, for the auto-lap titles pre review
- **Used in:** `traen/transformers/session_parts.py` (`session_parts`); **Status:** current

### E-S124: The pain-monitoring model rates pain with activity and the following day, recorded in a daily diary
- **Claim:** in the 2020 clinical concepts review of conservative Achilles tendinopathy care, the athlete records pain "in the morning and with activity" in a daily diary. Activities are classed by pain "during activity" (light 1-2, medium 2-3, high 4-5 of 10) and "after activity (immediately or next day)" (1-2, 3-4, 5-6), with recovery between activities of 0, 2 and 3 days. Symptoms are evaluated "after training, especially the following day", before training is increased. A check-in tied to the loading session (during or after) and a morning one (next-day response) match that structure. The model's figure (the exact next-morning and week-to-week rules) was not read: it is an image.
- **Source:** [Silbernagel, Hanlon & Sprague 2020](sources/silbernagel-2020-achilles-conservative-management.md)
- **Strength:** practitioner (narrative clinical review by the model's author; one tendinopathy)
- **Checked:** 2026-11-23, by sport-science-reviewer, for the check-in schedule pre review (full text, figure unread)
- **Used in:** `traen/interactions/schedule.py` (session check-ins); **Status:** current; narrows E-S93

### E-S125: Symptom monitoring reads exposure first; daily asking raises burden
- **Claim:** the OSTRC-O2/H2 questionnaires ask about participation first. Under gatekeeper logic "could not participate" is its own answer (severity 100), distinct from no answer, so symptom data are read against exposure. Daily monitoring "will also increase the demand on the athletes, and response rates and accuracy may decline over time"; missing data is listed first among the challenges of longitudinal analysis. A session check-in therefore reports a planned session that was not done apart from a done session with no answer.
- **Source:** [Clarsen et al. 2020](sources/clarsen-2020-ostrc-update.md)
- **Strength:** consensus (expert panel update of a validated instrument; weekly elite-sport registries)
- **Checked:** 2026-11-23, by sport-science-reviewer, for the check-in schedule pre review (full text); 2026-12-12,
  by sport-science-reviewer, D263 post review (source note re-used, not re-read)
- **Used in:** `traen/interactions/schedule.py` (`missing` vs `not_done`; whether and on which day a session was done
  is the completion rule's, `traen/plan/completion.py` `completions_between`, the week summary's rule followed within
  `OFF_DAY_REACH` (E-S251), read by `_done_on` for `schedule` and `asked_today`, WORKLOG D263), `list_interactions`
  (`not_done_days`); **Status:** current

### E-S126: Self-reported body weight tends to read low
- **Claim:** across populations, self-reports understate weight and overstate height against measurement (sizes: E-S348). A declared weight is labelled as declared and is never the measured mean.
- **Source:** [Connor Gorber 2007](sources/connor-gorber-2007-self-report-vs-measured.md)
- **Strength:** systematic review (read through secondary summaries only)
- **Checked:** 2026-11-23, by sport-science-reviewer, plan-store P5 pre review
- **Used in:** the carried `weight_kg` fact; the W/kg fallback label; a typed weight's own label (`traen/pages/dashboard/profile.py`, `body_rows`; `traen/coach/items/profile_edit.py`); **Status:** current, re-read before relying on its size

### E-S127: A carried profile value is dated by the revision that first stored it, never by the row's last write
- **Claim:** no source dates a value carried from an older record. The earliest stored revision holding the value is a record of when it was written; the row's `updated_at` is not; otherwise "not stated". This is traen's record rule, following E-S106 and E-S115.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-23, by sport-science-reviewer, plan-store P5 pre review
- **Used in:** the one-shot carry-over (D166, removed after its one run); `FactFormat.said_on`; the day the brief gives an athlete's own entry, its first revision with the present words (`traen/plan/profile_own.py`, `written`); **Status:** current

### E-S128: Coggan's power levels carry CR10 ratings; L2 is "all day"
- **Claim:** L1 <2, L2 2-3 (56-75 % of threshold power, "All day"), L3 3-4, L4 4-5 (held as 10-30 min blocks), L5 6-7, L6 >7; 5-6 has no row.
- **Source:** [Coggan, TrainingPeaks](sources/coggan-nd-power-training-levels.md)
- **Strength:** method definition
- **Checked:** 2026-11-23, by sport-science-reviewer, for easy-run class (pre review)
- **Used in:** `traen/rpe.py` (`BOUT_RPE_TABLE`, `ALL_DAY_LEVEL`); **Status:** current; narrowed by E-S247 (a rating of 6 reads L4 in `bout_level`)

### E-S129: An authored RPE range reads at its midpoint, a heuristic
- **Claim:** the midpoint equals the containing Coggan level for 2-3, 3-4, 4-5 and 6-7. Against the earlier reading of a range's top, a range whose top sits on or above the next level's lower bound now reads one level lower: 1-2 (L2 to L1), 2-3 (L3 to L2), 2-4 and 3-4 (L4 to L3), 4-6 and 5-6 (L5 to L4; 5-6 is Coggan's gap, where laboratory data put the second threshold at CR10 5-6.5). A midpoint on a shared bound reads the higher level (2-4 reads 3, L3). No source defines what a prescribed range means.
- **Source:** E-S128; none for the rule
- **Strength:** none (heuristic)
- **Checked:** 2026-11-23, by sport-science-reviewer, for easy-run class (pre review)
- **Used in:** `traen.rpe.authored_rpe`; **Status:** current

### E-S130: Friel's session table under-reads running at the easy end; an all-day floor holds it
- **Claim:** Friel's RPE 2-3 (30-40/h) read as a fraction of run speed is 0.55-0.63, against about 65/h (0.81) for easy running (E-S109). Friel's RPE 4 is low zone 2 (E-S108), so his scale sits about one point below Coggan's at the easy end. So a rating at Coggan's L2 or below reads the bout table at every length (L2 is held "all day", E-S128), and a harder rating's duration reading never falls below the L2 reading (run 0.83 of threshold speed, bike 0.65 of FTP, swim 0.875 of CSS on the defaults since WORKLOG D256): long RPE 2-3 runs forecast 69/h (were 30-40), long RPE 2-3 rides 42/h (were 30-40). The floor's level is a heuristic. Known limit: on a run the floor binds for every rating from 2 to about 5.9 beyond about 30 min (0.83 of threshold speed), so a long run's load cannot tell RPE 2 from 5.9 (69/h both; RPE 6 reads 70, 7 reads 80), because Friel's power-derived table under-reads running across the scale (E-S109: run about 65/h against bike 50/h at the same easy effort). On a swim it binds from 2 to about 5.7 (RPE 3 from about 21 min, RPE 4 to 5.7 from about 26 min), reading 0.875 of CSS; on a 60 min swim the floor binds from RPE 2 to about 5.7, all at 0.875 of CSS (`test_an_hour_rated_bout_reads_the_all_day_floor_where_friel_reads_lower`; before D256 the floor was 0.90 and bound to about 6.3). A swim's load is the flat rate and is not affected. A run-specific mapping is the open follow-up.
- **Source:** [Schell 2016](sources/schell-2016-planning-with-tss.md), [Friel 2009](sources/friel-2009-estimating-tss.md), E-S128
- **Strength:** practitioner; none for the constant
- **Checked:** 2026-11-23, by sport-science-reviewer, for easy-run class (pre review)
- **Used in:** `traen/rpe.py` (`all_day_fraction`, `rated_bout_load`); **Status:** current

### E-S131: A recorded step's duration is whole seconds with ±1 s at each end; a rep within 2 s of its plan is on target
- **Claim:** a rep's duration is on target within the wider of ±10 % and ±2 s of its planned time, the planned side rounded to whole seconds. The 2 s comes from recording precision (a step or lap is whole timer seconds and either end may sit a second off; the segment map's `LAP_MATCH_TOLERANCE_S` is the same 2 s), not from a training source; the 10 % has no source either.
- **Source:** none
- **Strength:** none (measurement heuristic)
- **Checked:** 2026-11-25, by sport-science-reviewer, M2 post review
- **Used in:** `traen/analytics/adherence.py` (`DURATION_TOLERANCE_PCT`, `DURATION_TOLERANCE_MIN_S`),
  `traen/analytics/key_part.py` (`_Rep.lasts`, `_Rep.shorter`); **Status:** current

### E-S132: A low-intensity work step leading or trailing a plan's repeats is its warm-up or cool-down, not a rep
- **Claim:** in a plan with a repeat, each work step outside every repeat before the first repeated work step that is low intensity reads as the warm-up, and each after the last as the cool-down; the walk stops at the first work step that is neither. Low intensity is read off the step: a zone's domain, a percent's band in the athlete's zone set (else the defaults), else the midpoint of its RPE below 3. A counting convention resting on E-S120 (an interval session is the repeated bouts) and E-S121 (strides are short bouts); no source defines how to count the run that holds the strides.
- **Source:** none directly; E-S119, E-S120, E-S121
- **Strength:** none (convention)
- **Checked:** 2026-11-25, by sport-science-reviewer, M2 post review
- **Used in:** `traen/analytics/adherence.py` (`prescribes_low_intensity`, `rep_plan`, `comparator_plan`); `traen/analytics/session_analysis/` (`signature.py`, `subject.py`, `segments.py`); **Status:** current

### E-S133: Heart rate at the lactate and ventilatory thresholds stays stable across a season while power at them rises
- **Claim:** in 13 elite cyclists followed across a season, power output at the lactate and ventilatory thresholds rose while heart rate at those thresholds stayed stable. A same-protocol LTHR that moves by a few bpm while power moves is the expected pattern, not a disagreement between tests.
- **Source:** [Lucía et al. 2000](sources/lucia-2000-hr-performance-elite-cyclists.md)
- **Strength:** study (13 elite cyclists; abstract)
- **Checked:** 2026-11-25, by sport-science-reviewer, for the M1 selection change (WORKLOG D174)
- **Used in:** `traen/analytics/threshold_state/selector.py` (`_disagreement_against`, `_a_change`; `_confirmed_since` went with WORKLOG D251); E-S16's LTHR line; E-S246, E-S248; **Status:** current

### E-S134: Heart rate at the lactate thresholds varies little between 18 and 35 °C; at the breathing thresholds the studies disagree
- **Claim:** in 16 trained participants tested at 18 °C and 35 °C, heart rate at the lactate and ventilatory thresholds had a coefficient of variation of 1.4-2.9 % between conditions. In 11 physically active men (18 against 36 °C, 40 % relative humidity) heart rate at the lactate thresholds did not differ, but at the respiratory thresholds it was 10 ± 8 bpm higher in the heat (Bourgois 2023). The first brackets the low end of traen's 2.5 % LTHR placeholder error.
- **Source:** [Maunder et al. 2021](sources/maunder-2021-threshold-hr-heat.md),
  [Bourgois 2023](sources/bourgois-2023-heat-exercise-thresholds.md)
- **Strength:** two studies (16 trained, 11 active men; abstracts)
- **Checked:** 2026-11-25, by sport-science-reviewer, for the M1 selection change (WORKLOG D174); 2026-12-30, by
  sport-science-reviewer, the training-evidence themes (Bourgois 2023)
- **Used in:** `traen/analytics/threshold_state/measurement.py` (the LTHR entries of `PROTOCOL_TYPICAL_ERROR`); E-S16's LTHR line; **Status:** current

### E-S135: Heart-rate typical error at the second threshold is about 5-6 bpm (3.3-3.5 %), MDC about 15 bpm
- **Claim:** in 15 untrained adults tested twice, the typical error of heart rate was 5.33 bpm (3.3 %) at OBLA and 5.78 bpm (3.5 %) at VT2, with a minimal detectable change of about 15 bpm. It brackets the high end of traen's 2.5 % LTHR placeholder error.
- **Source:** [Sempere-Ruiz et al. 2024](sources/sempere-ruiz-2024-dfa-a1-thresholds-reliability.md)
- **Strength:** study (15 untrained adults; full text, Table 3)
- **Checked:** 2026-11-25, by sport-science-reviewer, for the M1 selection change (WORKLOG D174)
- **Used in:** `traen/analytics/threshold_state/measurement.py` (the LTHR entries of `PROTOCOL_TYPICAL_ERROR`); E-S13's "about 5 bpm" line; **Status:** current

### E-S136: Foster's monotony and strain are weekly descriptors with no validated general risk threshold
- **Claim:** monotony = a week's mean daily load ÷ its SD; strain = weekly load × monotony, on session-RPE load. In
  25 experienced athletes, many illnesses followed individually identified thresholds, mostly of strain. There is
  no population cut-off. No reviewed source validates either measure as an injury predictor. Applying them to
  `load_score`, the population SD (`pstdev`) and strain on the unrounded monotony, rounded only where shown, are
  traen's choices. Contrary direction: higher monotony was protective in elite skiers (OR 0.87; Svendsen 2016,
  abstract via the digest).
- **Source:** [Foster 1998](sources/foster-1998-monitoring-overtraining.md),
  [Drew & Finch 2016](sources/drew-2016-load-injury-review.md),
  [Impellizzeri 2020](sources/impellizzeri-2020-training-load-pitfalls.md),
  [Haddad et al. 2017](sources/haddad-2017-session-rpe-review.md),
  [Svendsen 2016](sources/svendsen-2016-illness-risk-skiers.md)
- **Strength:** study (small, observational); review (load in general)
- **Checked:** 2026-11-26, by sport-science-reviewer, for the load-wording review (abstracts via Europe PMC;
  WORKLOG D176); 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (S7 pre and post;
  Haddad 2017 text read for the definitions); 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre;
  Svendsen 2016 via the review's digest, abstract)
- **Used in:** `traen/analytics/monotony.py` (`monotony_strain`, the one shared function), `traen/analytics/load.py`
  (the monotony and strain definitions), `traen/analytics/audit/recovery.py` (planned monotony and strain),
  `traen/analytics/overview/prepare.py` (`period_totals`) and `traen/analytics/overview/sections_training.py`
  (`weekly`: ended weeks only); strain from the unrounded monotony; rounding is for display only; **Status:**
  current

### E-S137: A projected spike reference applies E-S07 to the plan, on the assumption it is done as written
- **Claim:** for a future week, the 30-day reference is the executed runs through today plus the authored planned runs
  after it. traen's extension, unsourced, labelled projected; the executed 28-day average as of today stands beside the
  projected one (WORKLOG D243) and the 52-week rank stays on executed history. By distance the same: a planned run's estimate (E-S210) is the reference when farther than the
  recorded runs, the recorded longest printed beside it, and the info that the check depends on a planned run names
  the basis it read.
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md) (executed sessions only)
- **Strength:** none (extension)
- **Checked:** 2026-11-26, by sport-science-reviewer, for the projected baseline (WORKLOG D175); 2026-11-29, for item 1b
  (post); 2026-12-11, injury and durability item 3 (post)
- **Used in:** `traen/analytics/audit/baselines.py` (`_projected`, `previous_week`), `traen/analytics/audit/ramp.py`
  (`_long_run_spike`, `_depends_on_planned`: `by minutes` or `by distance`), `traen/analytics/audit/dated.py`
  (`planned_exposures`, a run's estimated km), `traen/coach/dose.py` (projected and done labelled apart: the table's
  `avg_week_min_28d`, its difference beside it, WORKLOG D232, `run_spike` by minutes and by distance
  (`_distance_spike`, WORKLOG D229), and `changed`'s run spike on each side whose reference is projected,
  `_spike_change`, WORKLOG D201); **Status:** current

### E-S138: A swim send-off is the start-to-start clock of one repetition (definition)
- **Claim:** "N × D on T" means each repetition starts T after the previous one, so one round's clock is
  T: the swim and the wall rest the clock leaves. A planned swim's minutes count it whole, the clock E-S107's
  flat rate is charged on (elapsed time, pauses included). Transition time between sets is not counted
  unless a rest step is written, so planned minutes err low. With per-rep times and a stated rest, each rep's
  clock is its time plus the rest, so there is no single send-off. Without a pace anchor the clock has no
  swim/rest split: the stored minutes count it whole; the zone readers leave it untimed (E-S256).
- **Source:** the format's definition; no source read. A definition, not evidence.
- **Strength:** definition
- **Checked:** 2026-11-27, by sport-science-reviewer, for send-off timing (WORKLOG D178, pre: REVISE, the
  wall rest read as a rest step when CSS is usable)
- **Used in:** `traen/transformers/plan_flattener.py` (`send_off_shares`),
  `traen/analytics/forecast/estimator.py` (`bout_duration_hours`, `send_off_rest_hours`),
  `traen/analytics/swim_report_gate.py` (`normalised_timing`), `traen/analytics/audit/distribution.py`
  (`_timed`), `traen/analytics/prescription/analysis.py` (`_resolved`); **Status:** current

### E-S139: A 20-min cycling time trial's test-retest error is about 1.3-2.9 %, a bar of about 3.6-8.0 %
- **Claim:** 20-min time-trial mean power: typical error 4.6 W at about 343 W (1.3 %, ICC 0.99) in 8 well-trained
  male cyclists (MacInnis 2019); CV 2.9 % (ICC 0.97) in 25 trained cyclists retested 7 days apart after the
  protocol's 45-min warm-up, following a familiarisation test (Klitzke Borszcz 2020). Over 101 studies, the CV of
  mean power in constant-power ergometer tests of 1 min to 3 h is 0.9-2.0 % in athletes, about 1.3x that in
  non-athletes, with no clear-cut effect of the time between trials; the first pair of trials is 1.3x noisier
  (Hopkins 2001). On traen's formula (x 1.96 x sqrt 2) that is a bar of 3.6-8.0 %. The `ftp_20min` x FTP
  placeholder (5 %, bar 13.9 %) sits above every figure. These are laboratory figures, so a field test's error is at
  least this large.
- **Source:** [MacInnis 2019](sources/macinnis-2019-tt-reliability.md),
  [Klitzke Borszcz 2020](sources/klitzke-borszcz-2020-ftp-reliability.md),
  [Hopkins 2001](sources/hopkins-2001-reliability-power-tests.md)
- **Strength:** meta-analysis (abstract); two studies (trained cyclists; abstracts)
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 16 (S1, pre review)
- **Used in:** `traen/analytics/threshold_state/selector.py` (why a placeholder error claims no measurement:
  `_same_protocol_note`; the confirmation, `_within_reach`, went with WORKLOG D251); the candidate for
  `PROTOCOL_TYPICAL_ERROR[("ftp_20min", FTP)]` in `measurement.py`; **Status:** current

### E-S140: FTP can rise more than 5 % within three weeks of training
- **Claim:** in 55 trained cyclists (FTP 258 +/- 52 W), with 3 weeks of home training and power uploaded remotely,
  FTP rose 5.5 % in the sleep-low group (n = 28) against 1.2 % in the controls (n = 27). A same-protocol pair weeks
  apart that differs by more than the test's error is a plausible change in the athlete, not by itself a
  disagreement between tests.
- **Source:** [Bennett 2021](sources/bennett-2021-sleep-low-ftp.md)
- **Strength:** study (55 trained cyclists; abstract)
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 16 (S1, pre review)
- **Used in:** `traen/analytics/threshold_state/selector.py` (`_a_change`: an earlier result beside a protocol test is
  a change, WORKLOG D251); E-S246; **Status:** current

### E-S141: The 1.10 x best stored test high-outlier ratio is an engineering heuristic
- **Claim:** a derived protocol reading more than 10 % above the highest stored lab or protocol test for its anchor
  is `POSSIBLE_HIGH_OUTLIER`, demoted to provisional with `reject_candidate`. A reviewed test that far above is
  flagged to the reviewer. No source sets the 10 %, and E-S140 shows 5 % gains in 3 weeks. The cap reads stored
  tests dated on or before the day being read.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 (S5, pre review)
- **Used in:** `traen/analytics/threshold_state/config.py` (`HIGH_OUTLIER_RATIO`), `candidates.py` (`_candidate_on`,
  `_stored_protocol_caps`), `output_review.py`, `css_review.py`, `battery_review.py`; **Status:** current

### E-S142: Below threshold, an HR fraction of threshold sits above the output fraction of the same effort
- **Claim:** Coggan's levels, power % of threshold against HR %: L1 <55/<68, L2 56-75/69-83, L3 76-90/84-94,
  L4 91-105/95-105. Friel's run HR Z2 is 85-89 % LTHR against a pace Z2 of 114-129 % of threshold pace (0.78-0.88
  of threshold speed). So below threshold an avg-HR/LTHR ratio reads about 8-14 points above the output IF. Read
  on Friel's IF-keyed table (E-S108), it leans every RPE delta toward headroom. An expected RPE is derived only
  from a ratio known to be output over threshold; a ratio of unknown basis gets none (BH-43).
- **Source:** [Coggan nd](sources/coggan-nd-power-training-levels.md), [Friel nd](sources/friel-nd-quick-guide-zones.md),
  E-S108
- **Strength:** method definition (practitioner tables; the HR column is "approximate")
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 T4 (pre)
- **Used in:** `traen/analytics/efficiency.py` (`session_efficiency`, `intensity_ratio_basis`); **Status:** current;
  narrowed by E-S161 (average power over FTP gets none)

### E-S143: An interval plan reads done-steady only on an output detector's continuous verdict
- **Claim:** rule 6b needs four things: the stored detector ran on power or speed; it called the recording one
  continuous effort; the plan has >=3 work reps, each with a stated target above low intensity (E-S132's reading),
  on a run a threshold-pace target (E-S163), since raw speed cannot see a hill rep, and on a ride any stated
  target, since power reads effort on any gradient; and a recovery between each rep and the next (E-S120; the last
  rep may run straight into the cool-down). Not on heart rate: with tau ~ 58 +/- 24 s (E-S63), a first-order model
  has HR crossing a work line 15 points under the rep's HR only after 0.92 tau (53-74 s), before the detector's 30
  s gap even starts. So reps with recoveries under about 85-105 s merge. This is a model calculation, unmeasured.
  Not swims (no interval analysis is stored), not a summary row's placeholder structure. The 3-rep floor is the
  repo's.
- **Source:** none directly; E-S63, E-S120, E-S132, E-S163
- **Strength:** none (inference)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 T1 (pre) and post review
- **Used in:** `traen/analytics/execution.py` (`_classify_completed`, rule 6b; `_reps_done_as_one_effort`,
  `_detector_sees`, `_recovery_shows`: the planned recovery is one the detector would show, D306);
  **Status:** current; narrowed by E-S182 (rule 0 precedes it: only a session outside 80-120 % of the estimate's minutes and of its load reaches this rule)

### E-S144: HRR60 is the HR fall within 60 s after exercise; CV about 25 %
- **Claim:** HRR60s is "HR recovery within 60 s following exercise", CV ~25 % (HRRtau ~35 %), SWC ~+7 %, beats
  averaged over a few seconds. Reading it inside an interval rest is traen's extension. An instant reads the
  rest's own bin containing it, and at the rest's end its last bin (half a bin early, about 0.6-0.8 bpm less drop
  at 5 s bins). An instant up to 2 s past a rest's recorded end (`REST_END_GRACE_S`) still reads its last bin, the
  read then up to half a bin plus 2 s early; the 2 s is recording precision (E-S131). It never reads the next
  rep's first bin, where phase I's vagal-withdrawal HR rise has begun.
- **Source:** [Buchheit 2014](sources/buchheit-2014-hr-monitoring-rome.md),
  [Fontolliet 2021](sources/fontolliet-2021-vagal-blockade-hr-onset.md), E-S131
- **Strength:** review (definition, reliability); lab study (phase I, 9 men)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 T5 (pre)
- **Used in:** `traen/analytics/session_analysis/recovery.py` (`HRR_AFTER_S`, `REST_END_GRACE_S`,
  `build_recovery`), `stats.py` (`value_at`); **Status:** current

### E-S145: The swim labels "hard" and "race" read at CSS pace; no source orders them
- **Claim:** Swim Smooth puts hard zone work at CSS pace (E-S42), and traen's parse prompt reads "threshold, CSS
  effort, hard repeats" at CSS x 1.0. No source read defines a report's "race". For a triathlete it is a race's
  sustained pace, at or slower than CSS, not a max effort. So race and hard share one rank, and the effort-order
  check asks only across ranks. The table's 1.02/1.05 split was unsourced; E-S162 ties them at CSS.
- **Source:** [Swim Smooth 2025](sources/swimsmooth-2025-understanding-training-zones.md); none for "race"
- **Strength:** practitioner (hard); none (race)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 T7 (pre)
- **Used in:** `traen/transformers/swim_report.py` (`EFFORT_RANK`, `_LABEL_SPEED_RATIO`), read by
  `traen/analytics/swim_report_gate.py` (monotone check) and `traen/analytics/swim_fill.py` (`_effort`,
  `MAX_EFFORT`); **Status:** current

### E-S146: The status ladder compares a recording with a plan span of the same extent
- **Claim:** rule 3 judges minutes against the estimate less each WU/CD step's estimated minutes (its time, or
  its distance timed as the estimator times it) when a step between them is untimed, never the timed steps alone
  (for 6x800 m r90 s, only the 9 min of recoveries). Rule 4 judges a planned distance only when every step that
  covers ground states one, because the recorded distance includes every recorded step. A rest in place covers
  none, and is read off the step itself: a `rest` step (as a swim writes its rests), or a recovery in the style
  `standing`, `full_stop` or `wall_rest`. An estimated distance is never added (D40). A convention. Known limits:
  a recovery written by time that covers ground (a jog, an easy swim) takes rule 4 away, so a session done faster
  than its estimate is judged on minutes (2.4 km in 40 of 55 min with easy-swim recoveries reads partial); a
  warm-up or cool-down the estimator cannot time (no speed anchor, an open step) takes nothing off and stays
  inside the judged minutes. An end targeted on heart rate is timed at its HR fraction of the speed anchor
  (`bout_duration_hours`), which reads it short below threshold (E-S142), so less comes off and the judged
  minutes err long.
- **Source:** none (E-S91, WORKLOG D40)
- **Strength:** none (convention)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 T2 (pre) and post review
- **Used in:** `traen/analytics/execution.py` (`_judged_minutes`, `_step_minutes`, `_whole_distance_m`,
  `_rests_in_place`, `_classify_completed`);
  **Status:** current; narrowed by E-S182 (rule 0 precedes it: only a session outside 80-120 % of the estimate's minutes and of its load reaches this rule)

### E-S147: An unplanned previous week has no planned figures; its commitments alone are not read as last week
- **Claim:** when the week before the audited one holds no stored session, the ramp's total and every sport's prev_week_minutes and authored/commitment splits are None (BH-87, per sport). The previous week is descriptive context only, a number beside the planned week: the week-to-week ratio showed no association with injury (E-S20), so the audit's `wow_ratio` was removed on 2026-12-09 (WORKLOG D227), and the single-session spike (E-S07) reads executed history and is unaffected. An empty stored week cannot be told from a planned rest week; the 28-day executed baseline carries what was done. The construct is the repo's.
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md) (via E-S20)
- **Strength:** none (construct), resting on E-S20
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (B-1); 2026-12-09, for coaching precision L2 (pre and post; "Used in" only)
- **Used in:** `traen/analytics/audit/ramp.py` (`build_ramp_section`, `prev_planned`), `traen/analytics/audit/spacing.py` (`seam_considered`); **Status:** current

### E-S148: The open-bottom zone rule and its two edges are heuristics
- **Claim:** a zone with lower bound 0 is read over a band as wide as the next zone up, ending at its own upper bound (defaults: bike power 0.45, bike HR 0.765, run HR 0.825, run pace 0.73, swim Recovery 0.80 of the anchor). The band never starts below 0. With no bounded zone above, the zone keeps its own band (its midpoint, which the rule's premise rejects). Neither edge is reached on any served table, since all are built from `zone_defaults`. The planned-bout resolver and the RPE table apply one function.
- **Source:** none (owner's decision OD-10, bug hunt BH-03)
- **Strength:** none
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (H-5; enumeration of all ranges on the five default tables)
- **Used in:** `traen/intensity_resolver.py` (`open_bottom_bounds`, `open_bottom_band`), `traen/rpe.py` (`_representative`), `traen/analytics/audit/distribution.py` (`_zone_fraction`); **Status:** current

### E-S149: The audit's 15 % fallback budget has no source
- **Claim:** above 15 % of a week's (or a session's) endurance minutes resolved by the RPE or open fallback, or not resolvable, the distribution section's confidence is "low" and the prescription analysis does not check the session's workout_type. No source sets the 15 %.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (B-9, moved unchanged)
- **Used in:** `traen/analytics/audit/constants.py` (`FALLBACK_BUDGET`), `audit/distribution.py`, `prescription/analysis.py`, `prediction/tables.py`; the session write's dose, which prints the fallback minutes as a count (`traen/coach/dose.py`); **Status:** current

### E-S150: Strength volume load is reps × external load; the session summary counts the planned sets
- **Claim:** volume load = Σ reps × external load over done sets counted in reps, in kg or lb, all in one unit (none on a mix), extras included. This is McBride 2009's VL, one of several volume methods that give substantially different values across protocols. A set done each side counts its reps twice (traen's choice). The top set is the heaviest, more reps breaking a tie. The session summary's logged, exact and as-prescribed counts are over the planned sets; an exercise's logged count includes its extras.
- **Source:** [McBride et al. 2009](sources/mcbride-2009-resistance-volume-methods.md)
- **Strength:** method definition (VL); none (each-side doubling)
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (B-6, B-10; abstract-level summary only)
- **Used in:** `traen/analytics/strength_execution.py` (`counted_sets`, `volume_load`, `top_set`, `build_strength_execution`); **Status:** superseded by E-S297 (which sets count), full text unread

### E-S151: The swim fill never states more metres than the athlete's total
- **Claim:** open parts share the metres a stated total leaves, in whole pool lengths, weighted few 4 / some 8 / many 16 (no word = some). Every rep takes at least one length, and the parts above one length a rep give back what that floor costs, smallest remainder first, so the filled sets never pass the total (fill version 3). A total the shares cannot meet is left short and the gate asks (`TOTAL_DISTANCE_UNMET`). The table and the share rule are traen's heuristics.
- **Source:** none
- **Strength:** none
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 21 (B-2; property check of 5,086 synthetic reports, 0 overruns)
- **Used in:** `traen/analytics/swim_fill.py` (`_share_lengths`, `FILL_VERSION`); **Status:** current

### E-S152: A pair's percentage and its detectable-change bar are taken on the earlier result (a convention)
- **Claim:** traen expresses the gap between two threshold results as a percentage of the earlier one, and judges it
  on the 2 % / 5 % bands and on the minimum detectable change of the earlier value, as `interpret_change` does for a
  promotion. This follows the practice of reporting change as a percentage of the first trial (Hopkins 2001's percent
  change in the mean between trials). An error stated as a CV is symmetric only on a log scale, so this judges a rise
  slightly more strictly than an equal-ratio fall: 250 to 280 W is +12.0 %, 280 to 250 W is -10.7 %. Every anchor
  value is higher-is-harder, so the stricter side is the rise.
- **Source:** [Hopkins 2001](sources/hopkins-2001-reliability-power-tests.md) (the convention, abstract only); the bands
  have no source (E-S16)
- **Strength:** method convention
- **Checked:** 2026-11-28, by sport-science-reviewer, for code-quality round 2 item 16 (post review of `_reference`)
- **Used in:** `traen/analytics/threshold_state/selector.py` (`_reference`, `_fraction`, `_mdc`, `_band_level`;
  `_within_reach` went with WORKLOG D251), `measurement.py` (`interpret_change`); **Status:** current

### E-S153: A summary-only session's label is its average's zone in the one table; recovery only by the gate; no anchor, no label
- **Claim:** a run or ride with no stream reads its average HR's zone (Friel: run Z1 < 85, Z2 85-89, Z3 90-94, Z4
  95-99, Z5a 100-102 % of LTHR; bike Z1 < 81, Z2 81-89, Z3 90-93) through DOMAIN_TABLE: Z1-Z2 endurance, Z3 tempo,
  Z4-Z5a threshold, Z5b-c vo2max. Below the lower boundary (0.85 / 0.81 × LTHR, E-S16) it is easy. Recovery comes
  only from the volume gate (≤ 60 min, measured load ≤ 40, < 5 min above the lower boundary; the whole duration
  counts above it when the average does). With no HR zone and a gate reading of None or the duration fallback, the
  label is unclassified. HR is the instrument because whole-session NP/FTP is not on the zone scale (Coggan:
  endurance rides IF 0.75-0.85). An average is coarse (warm-up included, intervals averaged), so confidence stays
  0.35.
- **Source:** [Friel nd](sources/friel-nd-quick-guide-zones.md), [Coggan 2016](sources/coggan-2016-normalized-power-intensity-factor.md),
  E-S16, E-S107, E-S119
- **Strength:** method definition (zones); none (averaging, gate)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** `traen/transformers/domain_classifier.py::classify_summary_average`,
  `traen/transformers/garmin.py::_summary_label`, `traen/analytics/intensity_done.py::tally` (a `partial`-tier
  activity's HR minutes, its whole duration in its average's zone, counted apart as `by average HR only`, never in
  low, mid or high); **Status:** current

### E-S154: A k-NN vote is counted over the labels it stores
- **Claim:** a stored label's confidence is its folded vote share (long_endurance into endurance before the vote);
  folding after the argmax understated confidence, let secondary equal primary and can change the winner. Folded,
  the endurance family is 274 of 1022 run references (27 %) against at most 155 (15 %) for any other label, so the
  labelled set is re-measured on every change.
- **Source:** none (arithmetic on the classifier's definition)
- **Strength:** method definition
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** removed (`intent_knn.py::knn_classify` left with the k-NN labeller, W4d, 2026-11-29); **Status:** current

### E-S155: A lap is a warm-up or cool-down only beside a work lap
- **Claim:** a low first or last lap is warm-up or cool-down only when some lap of the activity is work (above the
  low line, E-S119); with no work lap there are no warm-up, cool-down or recovery laps. This is the lap-side twin of
  E-S132. The zone-free median split needs its own spread rule.
- **Source:** none directly; E-S119, E-S132
- **Strength:** none (convention)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** `traen/transformers/interval_detector.py::classify_splits`; **Status:** current

### E-S156: A session label never reads the duration fallback
- **Claim:** the fallback (rate × duration, basis DURATION) carries no intensity, so the volume gate reads None in
  its place, as it does for a swim without a CSS. The fallback is applied before the label on both paths, so their
  order cannot change it. The summary path used to read the fallback, which made the gate's load ≤ 40 a duration cap
  (a run at 46 min at 51.8/h, a ride at 57 min at 42.25/h). The k-NN needs no rule here. Its load feature (30) is 0
  in all 1022 run, 1092 bike and 951 swim references (normalisation mean 0, std 1). So a query's load only scales
  every cosine alike and moves no label, confidence or runner-up. A load-based reason to withhold its label would
  need references that carry load.
- **Source:** none; E-S94, E-S107
- **Strength:** none (rule); arithmetic for the k-NN
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre; the k-NN clause corrected in the
  post review)
- **Used in:** `traen/transformers/garmin.py` (`_load_unmeasured`, `_volume_gate_reading`, `_session_label`,
  `_summary_label`); the k-NN clause (its load feature 30) left with the k-NN labeller, read by nothing (W4d,
  2026-11-29); **Status:** current

### E-S157: A FIT lap or length spans start_time to start_time + total_elapsed_time; its timestamp bounds nothing
- **Claim:** a summary message's timestamp is when it was written and "should not be used to determine the start or
  end time"; end = start_time + total_elapsed_time (pauses included). Laps are sequential and non-overlapping. So a
  lap with no start_time starts at the previous lap's start plus its elapsed time, the first at the session's
  start_time, else unknown.
- **Source:** [Garmin 2023](sources/garmin-2023-fit-summary-message-timing.md),
  [Garmin nd](sources/garmin-nd-fit-activity-file.md), [Suunto nd](sources/suunto-nd-fit-description.md)
- **Strength:** method definition (file format)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** `traen/transformers/fit_parser.py` (lap and length `start`, `_chain_starts`); **Status:** current

### E-S158: Heart rate differs between exercise modes; a sport's HR zones do not carry to another
- **Claim:** in cycling and running, heart rate "is different between the two activities both for maximal and
  submaximal intensities" and VO2max is "specific to the exercise modality". An activity of a sport with no zone
  surface of its own (walking, hiking, rowing, hand cycling, …) is zoned against none. Extending this to modes the
  review did not study is inference.
- **Source:** [Millet, Vleck & Bentley 2009](sources/millet-2009-cycling-running-differences.md)
- **Strength:** review (abstract only)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** the one zone-set selector `traen/transformers/zones.py::zone_set_for` (read by
  `interval_detector.classify_splits`, `garmin._band_zones`, `garmin._sport_zone_tables`); **Status:** current

### E-S160: Decoupling is the first-half EF less the second-half EF over the first-half EF, on runs and rides
- **Claim:** decoupling = (EF1 − EF2)/EF1 × 100, EF = NP / avg HR (ride), NGS / avg HR (run), on a fully aerobic
  steady effort. The cost ratio EF1/EF2 − 1 reads 5.26 at Friel's 5.00 and 11.1 at 10. traen's inputs depart from
  Friel's: raw speed and mean power per half.
- **Source:** [Friel 2011](sources/friel-2011-efficiency-factor-decoupling.md), E-S117
- **Strength:** method definition (practitioner)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** `traen/transformers/garmin.py::_aerobic_decoupling`, `traen/analytics/efficiency.py::decoupling_pct`
  (a run's older cost-ratio figure converted); `traen/transformers/garmin.py::decoupling_tail` (a tail whose output
  falls while HR holds stays: that is the decoupling, D239); **Status:** current

### E-S161: Coggan's IF is NP over FTP; an expected RPE reads only a ratio stored as NP or speed
- **Claim:** "IF is simply the ratio of the normalized power ... to your threshold power" (Coggan); Friel's RPE
  table (E-S108) is read through it, IF = √(TSS/h ÷ 100). Average power is not that IF. On the same samples
  AP ≤ NP, so AP/FTP reads it low: at VI 1.10, 0.70 against 0.77 reads RPE 3.9 against 4.9, beyond
  RPE_DELTA_BAND (0.75). Garmin's zero-excluding average can also sit above its NP (three archive rows,
  `garmin._stream_weighted_power`). So an expected RPE reads only a whole-session ratio whose stored basis is
  np/ftp or avg_speed/threshold_speed; never AP, never HR (E-S142). A row stored before the basis existed reads by
  E-S142's work-basis rule until the retransform. A run's raw speed departs from TrainingPeaks' graded-pace IF on
  hills (open).
- **Source:** [Coggan 2016](sources/coggan-2016-normalized-power-intensity-factor.md),
  [McGregor 2008](sources/mcgregor-2008-rtss-explained.md), E-S108, E-S142
- **Strength:** method definition; arithmetic for the delta
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre) and item 29d post review
- **Used in:** `traen/transformers/garmin.py::_whole_session_intensity_ratio` (writes
  `session_intent.intensity_ratio_basis`; `domain_classifier.RATIO_BASIS_*`), `traen/analytics/efficiency.py`
  (`intensity_ratio_basis`, `_IF_BASES`, `session_efficiency`); **Status:** narrowed by E-S168: an expected RPE
  reads np/ftp alone, a run has none

### E-S162: Threshold, hard and race read at CSS; the swim effort ranks follow the fallback table's speeds
- **Claim:** Swim Smooth's hard work is at CSS (E-S42), and the parse prompt times "threshold, CSS effort, hard
  repeats" at CSS pace × 1.0; no source defines "race" (E-S145). So race = hard = threshold = 1.0 of CSS speed. The
  ranks are the table's dense speed order: recovery < easy < moderate < threshold = hard = race < sprint. This
  extends E-S145 (threshold joins the tie); easy 0.667 and the 0.72 default stay unsupported (E-S42, E-S03).
- **Source:** [Swim Smooth 2025](sources/swimsmooth-2025-understanding-training-zones.md); none for "race"
- **Strength:** practitioner (hard); none (race)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 29b (pre)
- **Used in:** `traen/transformers/swim_report.py::_LABEL_SPEED_RATIO`, the shared effort rank (gate, fill);
  **Status:** current

### E-S163: Raw running speed under-reads effort uphill
- **Claim:** Minetti's 5th-order fit of the energy cost of running per metre (Cr = 155.4i⁵ − 30.4i⁴ − 43.3i³ +
  46.3i² + 19.5i + 3.6 J/kg/m, R² 0.999; measured level value 3.40 ± 0.24, independent of speed) gives 4.69 at
  +5 % and 5.97 at +10 %, against 3.6 on the level. At the same metabolic power a hill rep therefore runs at about
  0.77 and 0.60 of level speed, below the tempo line (0.88 of threshold speed), and at +5 % or steeper below the
  lower boundary (0.78). The same fit gives 4.23 at +3 % (0.85 of level speed) and about 4.09 at +2.4 % (0.88). A
  speed detector cannot see hill reps, so the absence of detected bouts is evidence only against reps prescribed on
  pace.
- **Source:** [Minetti 2002](sources/minetti-2002-energy-cost-slopes.md)
- **Strength:** lab study (10 elite male mountain runners, treadmill)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 2 item 18 post review (the speed ratios computed
  by the reviewer from the fit); 2026-12-11, for D239 post review (the tempo line named, the +2.4 % and +3 % values
  computed from the same fit)
- **Used in:** `traen/analytics/execution.py` (`_reps_done_as_one_effort`, `_detector_sees`),
  `traen/transformers/rep_finder.py` (`level_speed`: a run's reps are found on the level speed of equal cost, D306;
  the pace shown stays the pace run); **Status:** current

### E-S167: A run speed ratio is an IF; Friel's table reads an easy run about two to three points high
- **Claim:** rTSS reads NGP over threshold pace, and running's energy cost per metre is speed-independent on the
  level (E-S163). So a run speed ratio is an IF, and only an average departs from NGP. A session at or below VT1 is
  rated session RPE ≤ 4 (Seiler & Kjerland 2006, secondhand). Friel's table reads a run at 0.76 as 4.8 and at 0.83
  as 5.9, because a run's endurance zones sit higher (0.78-0.88) than a ride's (0.55-0.75) (E-S130).
- **Source:** [McGregor 2008](sources/mcgregor-2008-rtss-explained.md),
  [Stöggl & Sperlich 2015](sources/stoggl-2015-training-intensity-distribution.md), E-S130, E-S163
- **Strength:** method definition; review (the zone-1 cap, secondhand)
- **Checked:** 2026-11-28, by sport-science-reviewer, round 3 D (pre and post)
- **Used in:** why a run has no expected RPE (E-S168); **Status:** current

### E-S168: No sourced mapping turns a run speed ratio into session RPE; a run has no expected RPE
- **Claim:** Two readings were measured on the real-data copy's continuous rated runs, from one athlete. Friel's
  table read directly put the median delta below −RPE_DELTA_BAND. A power-equivalent mapping (run
  0.68/0.78/0.88/0.94/1.03/1.11 → bike 0.35/0.55/0.75/0.90/1.05/1.20) put zone 1 above +RPE_DELTA_BAND: 20 of 23
  zone-1 runs mapped at or below Friel's RPE-1 row (IF 0.447), on a scale with no 0 (E-S37). Neither reading has a
  source, so an expected RPE reads only np/ftp. A run raises neither overreach nor headroom, and its
  anchor_stale_low reads overshoot alone. A run mapping comes back only with a source, or with a per-athlete
  calibration the owner approves.
- **Source:** none; E-S37, E-S108, E-S142, E-S148, E-S167
- **Strength:** none (measured heuristic, rejected)
- **Checked:** 2026-11-28, by sport-science-reviewer, round 3 D (pre, re-verdict, post)
- **Used in:** `traen/analytics/efficiency.py` (`_IF_BASES`), `traen/analytics/execution_flags.py`
  (`flags_from_rows`); **Status:** current; narrows E-S161

### E-S173: Rows of one administration that agree within 1 % share its best quality
- **Claim:** Within one administration (same protocol, fewer than `MIN_SEPARATION_DAYS` apart, D187), the rows
  rank by protocol quality first (HIGH > ACCEPTABLE > UNKNOWN > POOR), then as before, when every row sits within
  1.0 % of the device-verified row (the extraction, else a reviewed declaration) and no row carries an outlier
  flag. Why the lift is earned: a self-report's ACCEPTABLE is the athlete's attested protocol and intent, and the
  extraction's UNKNOWN is verified execution, so agreeing rows hold both. Nothing is lifted when a row sits
  further off (a note names both values), when no row is device-verified, or when any row carries an outlier
  flag (a declaration stores none, so a lift would undo E-S141's hold). An earlier administration is
  represented the same way. 1 % is below E-S139's 1.3-2.9 %.
- **Source:** none; E-S139, E-S141
- **Strength:** none (heuristic)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 C (pre and post)
- **Used in:** `traen/analytics/threshold_state/selector.py` (`SAME_ADMINISTRATION_AGREEMENT`, `_ranked_by_quality`,
  `_administration_note`, `select_authoritative`, `_disagreement_against`); **Status:** current

### E-S174: A change is said in the unit its bar is said in; an HR anchor's in whole bpm
- **Claim:** HR error at threshold is 5.33 bpm (3.3 %) and 5.78 bpm (3.5 %), with a detectable change of about
  15 bpm (E-S135), and the bands are in bpm (E-S16). So each change is said against the earlier result
  (E-S152), in the unit its bar is said in: an HR anchor in whole bpm between the shown values, with the
  percentage beside it; a speed anchor in seconds of pace per km or per 100 m, signed as a pace (minus is
  faster), with the pace's own percentage; any other anchor as a percentage. The bars (smallest worthwhile,
  minimum detectable) are said in W, bpm or seconds of pace on the earlier result; to first order, a fraction
  of speed is that fraction of pace. A presentation rule.
- **Source:** E-S135
- **Strength:** none (presentation)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 J (pre and post)
- **Used in:** `traen/analytics/threshold_state/measurement.py` (`change_size`, `_readout`), `actions.py`
  (`_size`, `_bar`, read by `_held`, `_promotion_rationale`, `_worthwhile_but_undetectable`), `formatters.py`
  (`format_change`, `format_pace_change`); **Status:** current

### E-S175: Swim pace is distance over swimming time, rest excluded; on a pool swim that is its moving time
- **Claim:** sTSS takes speed over swimming time, rest excluded (E-S01). Garmin's Swim Time is "not including rest
  time"; its manual does not say what Average Pace is taken over, and users (not Garmin staff) report that it
  matches the moving time on pool swims. A pool swim's pace is its distance over its moving time when
  0 < moving < timer, else over its timer; never elapsed. Load and `duration_minutes` stay as they were (E-S107).
  Checked on pool swims with FIT lengths on the real-data copy: 9 of 9 within 3 % of active-length pace. On open
  water the moving time comes from GPS speed, which drops on every stroke, and is unchecked, so an open-water or
  untyped swim keeps the timer. No per-row field says which clock a pace used. The served text names the clock by
  kind (`SWIM_PACE_BASIS`, D264): rest is left out only where the record separates it (a pool recording's moving
  time, a parsed report's rep times when the athlete stated every rep's time and distance), and a timer keeps it.
  A pace over part of a report would be that part's, stored as the whole swim's, so a report with any metre
  untimed has none.
- **Source:** [Fitzgerald 2011](sources/fitzgerald-2011-swim-tss.md), [Garmin nd](sources/garmin-nd-swim2-data-fields.md),
  [Maker 2021](sources/maker-2021-openwater-gps-accuracy.md)
- **Strength:** method definition; practitioner
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 G(a) (pre and post); 2026-12-12, by
  sport-science-reviewer, D264 post review
- **Used in:** `traen/transformers/swim_report.py` (`recorded_swum_seconds`, read by `summary_pace_reading`;
  `timed_swim`), `traen/transformers/garmin.py` (`POOL_SWIM_TYPE_KEY`, `_swum_seconds`: `normalize`'s swim
  `avg_pace` and the speed bound's clock), `traen/transformers/manual.py` (`_swim_pace`: a parsed report's rep
  times over its distance when every rep's time and distance is stated; else no pace), `traen/analytics/swim_pace.py`
  (`swim_pace_s_per_100m`, `SWIM_PACE_BASIS`: the stored `avg_pace` as the one swim pace served by the overview's
  tables, the training query's `pace_s_per_100m` and its `weighted_pace` rule, and the activity screen's headline,
  WORKLOG D264); **Status:** current

### E-S176: No swim of 400 m or more has averaged above 1.89 m/s
- **Claim:** Men's freestyle world records: 400 m long course 3:39.96 (2025, 1.82 m/s), short course 3:32.25
  (2012, 1.88 m/s); 1500 m long course 14:26.79 (2026, 1.73 m/s), short course 14:06.88 (2021, 1.77 m/s). So a
  recorded swim of 400 m or more above 1.90 m/s over its swum clock is an error. Under 400 m there is no bound: the
  200 m records, 1:42.00 (1.96 m/s) and 1:38.61 (2.03 m/s), exceed it. A guard, as E-S19 is.
- **Source:** [Wikipedia 2026](sources/wikipedia-2026-freestyle-world-records.md)
- **Strength:** practitioner (record lists, secondary)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 G(c) (pre and post)
- **Used in:** `traen/transformers/garmin.py` (`SWIM_MAX_SPEED_MS`, `SWIM_SPEED_BOUND_MIN_M`, `_swim_too_fast`, read
  by `flag` for `unrealistic_speed`; `traen/analytics/sanity.py` points to it); blocking through
  `threshold_state/candidates.py` (`BLOCKING_ANOMALIES`); **Status:** current

### E-S177: HR coverage and the HR load's scaling read the session's longer timer clock
- **Claim:** `MIN_HR_COVERAGE`'s share (bug hunt BH-126) is taken over the session's timer: the longer of the FIT's
  non-pause seconds and the summary's `duration`, timer against timer, never elapsed (E-S105). The stream TRIMP
  is scaled to that same clock, as BH-126's bound assumes. A Garmin Connect trim edits the summary's time and
  stats. With HR on every FIT second, the HR load gives way only when the summary exceeds 1.25 × the FIT; partial
  HR narrows that margin. Above the floor, a short FIT's load is scaled up to the summary's clock: within BH-126's
  bound if the missing part was like the rest, high (the cautious side) if it was easy. Below the floor the
  duration fallback scores a run at 51.8/h (IF 0.72) and a ride at 42.25/h, so a run harder than that reads lower
  on it. A summary shorter than its FIT (a trim) changes nothing, so the trimmed seconds stay in the HR load
  (owner's note: cutting them needs the trimmed span). A `clock_mismatch` flag at a gap above max(5 %, 5 s) was
  proposed and is the owner's call; not built. Measured on the real-data copy: 6 runs move from HR to the
  duration fallback, each with HR on under 80 % of the longer clock and none with clocks within max(5 %, 5 s);
  8 summary-longer rows rescale, one by 24 % (an edited row), seven by under 0.5 %.
- **Source:** [Garmin 2019](sources/garmin-2019-activity-trimming.md); E-S105; bug hunt BH-126 (simulation,
  private archive)
- **Strength:** none (rule); practitioner (the trim)
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 H (pre and post)
- **Used in:** `traen/transformers/garmin.py` (`session_timer_s`, `hr_coverage`, `_compute_hr_load_score`,
  `_layer_summary`, `_stream_load`); the census that listed the rows the longer clock rescales retired after the full-history retransform of 2026-11-30 applied it; **Status:** current

### E-S178: A walking step covers about 1.4 m/s, and a run lap below the walk-run transition is a walk
- **Claim:** a planned walk is estimated at 1.4 m/s. Healthy adults' comfortable walking speed is 1.36-1.43 m/s
  (men) and 1.31-1.39 m/s (women) from 20 to 59 years, 1.24-1.34 at 60-69. Run laps below 1.8 m/s are left out
  of the speed book: the preferred walk-run transition is 2.06 m/s (1.89-2.16 across studies), so slower laps are
  walking, already counted at 1.4 m/s.
- **Source:** [Bohannon & Andrews 2011](sources/bohannon-2011-normal-walking-speed.md),
  [Hreljac 1993](sources/hreljac-1993-gait-transition-speed.md)
- **Strength:** meta-analysis (walk speed); lab study (transition, abstract only)
- **Checked:** 2026-11-28, by sport-science-reviewer, planned-distance estimate (post)
- **Used in:** `traen/analytics/forecast/distance.py` (`WALK_SPEED_MPS`, `_PLAUSIBLE_SPEED`); **Status:** current

### E-S179: A planned run's or ride's distance is its bouts' time at the athlete's own lap speeds; the windows are heuristics
- **Claim:** shown on the screens, and read by the run spike's distance basis, unrounded (E-S210). A run that states
  its distance (`estimated_distance_km`) reads it, as a bout in metres keeps its own. A pace-targeted run bout runs at its fraction of threshold speed (E-S167). An
  FTP-targeted ride bout reads the duration-weighted median speed of laps within ±0.05 (then ±0.10) of its fraction
  of today's FTP, the same absolute watts; ride speed depends on watts, gradient, drag and rolling resistance
  (Martin 1998), on the flat about as P^(1/3), so ±5 % power is about ±1.7 % speed, and with no lap that near each
  lap is scaled by that cube root. One athlete's equal-power Zwift hours spread about ±12 % in distance by route,
  so a ride's estimate is shown to the kilometre. An RPE, HR or untargeted bout compares only its intensity label
  with the laps' labels, since no sourced mapping turns a run RPE into a speed (E-S168); an HR bout's label assumes
  the HR and pace zone systems coincide. Average power counts coasting at 0 W, so outdoor laps read long. The
  windows (90 days, 365 under 30 min, of the athlete's own days), the 10-min rung and the 15 s lap floor are product
  heuristics with no source.
- **Source:** [Martin 1998](sources/martin-1998-road-cycling-power-model.md), E-S167, E-S168
- **Strength:** lab study (power model, abstract only); none for the constants
- **Checked:** 2026-11-28, by sport-science-reviewer, planned-distance estimate (post)
- **Used in:** `traen/analytics/forecast/distance.py` (`estimate_distance_km`, the screens' label;
  `estimate_distance`, the spike's metres, rungs and window, WORKLOG D229); **Status:** current

### E-S180: Illness is common in elite athletes, so an adverse-day share is not a noise rate; traen's two-channel count read no better than shuffled weeks and was retired
- **Claim:** 142 athletes over 40 weeks registered 329 illnesses (about 3.0 per athlete-year, repo arithmetic). At
  any time 36 % had a health problem and 15 % a substantial one. Round 3's per-channel shuffle (about 0-3 %) removed
  the HRV-resting HR coupling and understated the rate. Re-measured 2026-12-10 on one athlete (405 days, 68 whole ISO
  weeks, 20 seeds, channels and references shuffled together by whole week). After 1b and 1c, the two-channel day
  fired on 22 days (5.4 %; 21 of them HRV trend plus resting HR). Shuffled rates: 5.90 % (3.74-9.48) whole year,
  7.98 % within 13-week quarters, 2.08 % with channels apart. The earlier rules gave 20 days (4.9 %) against 6.16 %.
  A whole-week shuffle keeps each week's contents, so it is a week-order null, and about 22 clustered days cannot
  separate signal from noise. The one recorded illness was not an adverse day. The rate was past the 4.5 % trigger,
  so the count was retired (E-S183).
- **Source:** [Clarsen 2014](sources/clarsen-2014-ostrc-health-problems.md); E-S214, E-S215
- **Strength:** cohort (abstract) for the illness rate; none (repo measurement, one athlete) for the shuffle
- **Checked:** 2026-11-28 (round 3 K2); 2026-12-10, by sport-science-reviewer, recovery-readiness PR 1 re-review
- **Used in:** E-S183; `traen/analytics/execution_flags.py` (the headroom gate's docstring, `flags_from_rows`);
  **Status:** current

### E-S181: Every candidate of an anchor ages by the same bands, however it entered
- **Claim:** No source makes a threshold's validity depend on whether it was extracted automatically or declared:
  one 365-day read, with `STALENESS_BANDS` deciding (E-S16). Parked: under D174 a longer read lets an undeclared
  test up to a year old hold a fresh one LOW, so the disagreement rule needs an age limit first.
- **Source:** none; E-S16
- **Strength:** none
- **Checked:** 2026-11-28, by sport-science-reviewer, for round 3 K1 (pre and post)
- **Used in:** none (parked with K1); **Status:** current; the parked note resolved by E-S246 (an earlier result
  is a change, moderate at most, so an old test no longer holds a fresh one LOW; WORKLOG D251)

### E-S182: A run, ride or swim within 80-120 % of its planned minutes or load reads done
- **Claim:** status ladder rule 0 marks a matched run, ride or swim `completed` when either of two ratios is 0.8 to
  1.2 inclusive; either one is enough, and rule 0 runs before rules 2 to 6b. One ratio is recorded minutes over the
  plan's whole estimate. The other is recorded load over the prediction in force, and only when that prediction
  timed the whole plan. The recorded load must be measured or stated (power, HR, pace, RPE, explicit), or be a
  swim's flat-rate load (D146, E-S107, on both sides). The plan's own estimate frozen on a tick, or minutes times a
  flat rate on a run or ride, never counts: neither measures what was done. The band is the owner's, not a
  published measure; no source defines done-of-planned (E-S91). Cost: a session of the planned volume done another
  way (reps run as one effort, a set skipped) reads done, so rules 3 to 6b (E-S143, E-S146) judge only outside the
  band. Status is shown and never feeds load.
- **Source:** none (WORKLOG D192; E-S91)
- **Strength:** none (owner's convention)
- **Checked:** 2026-11-28, by sport-science-reviewer, for D192 (post)
- **Used in:** `traen/analytics/execution.py` (`_DONE_BAND`, `in_done_band`, `COMPARABLE_LOAD_BASES`, `_comparable_load`,
  `_load_may_decide`, `_classify_completed` rule 0, `_session_report`); `traen/analytics/load_calibration.py` (the run
  calibration's pairs: within the band in minutes, on a comparable recorded basis, power, HR or pace alone, E-S211,
  WORKLOG D230); **Status:** current

### E-S183: Today marks no channel; a multi-night reading beyond the band, or one night beyond it, is a factual line
- **Claim:** The Overnight panel prints each channel's night, with these lines: the HRV trend's state; a resting-HR or
  sleep-duration 7-day mean beyond MILD on either side, against the 28 nights before its seven (E-S217); one night of
  resting HR or sleep at strong or beyond in the adverse direction, when that channel has no 7-day line. No row
  carries a mark and no count of channels is read. HRV and resting HR are one overnight recording (r −0.72, repo;
  E-S214, E-S215), so both off is one recording's shift; either with short sleep, two sources. Sleep duration reads
  broken nights long (its overestimate grows on them; E-S216). Share of the 405 real days (2026-12-10 rules): HRV
  concern or alarm 16.3 %, resting HR 7-day high 9.9 %, sleep 7-day low 3.2 % (reproduced by the PR 1 build: 66, 40
  and 13 days; any one of them 96, 23.7 %). A 7-day mean at MILD is about 2.6 standard errors from the median under
  independence; for resting HR that is 2-3.5 bpm or more (E-S98). The HRV 3-day streak comes from overlapping windows.
  The headroom gate withholds on any one channel persistently adverse in its 28 days: a veto, since HRV-guided
  protocols gate on HRV alone (E-S223, E-S80), nocturnal HR alone separated overreaching (E-S215) and no source requires two.
  The window is a heuristic, and so is the coverage it rests on (2 channels whose 7-day reading can be scored: 5 of 7
  nights and the reference's 14, HRV's 21; BH-23). Clean 28-day windows on the snapshot: 65 of the 344 days of 2026 to
  12-10 (18.9 %; each of the 344 windows covered); of those 344 days, the 28-day window held an HRV persistent day on
  208 (60.5 %), a resting-HR one on 157 (45.6 %) and a sleep one on 105 (30.5 %). Independent nights at the generic
  athlete's sizes (ln HRV SD 0.10, resting HR 1.8 bpm, sleep 45 min; shipped bands, floors and HRV streak rule; 40
  seeds of 385 days; reviewer's simulation 2026-12-10, reproduced with traen's own functions): HRV concern 6.9 % of
  days (6.8 % in the simulation, whose streak starts on its first scored day), resting HR 7-day high 2.9 %, sleep
  7-day low 2.4 %, any 11.7 %; clean 28-day windows 26.5 %. About half of 28-day windows (47 %) hold an HRV concern by
  chance alone. No pass mark: withholding is the safe direction. The dose's `latest` prints the last three nights'
  mean beside each 7-day reading (E-S218).
- **Source:** [Bellenger 2016](sources/bellenger-2016-autonomic-hr-training-status.md),
  [Meeusen 2013](sources/meeusen-2013-overtraining-consensus.md); E-S79, E-S98, E-S180, E-S214 to E-S217, E-S221
- **Strength:** meta-analysis and consensus (abstracts); studies for single-channel gating; none (heuristic) for the
  window
- **Checked:** 2026-11-29; 2026-12-02; 2026-12-10, by sport-science-reviewer, recovery-readiness PR 1 re-review
  (the clean-window share measured by the PR 1 build, repo); 2026-12-10, PR 1 review (the noise-only rates, the
  reviewer's simulation reproduced with traen's functions; the shares re-measured with coverage by scored readings)
- **Used in:** `traen/pages/dashboard/readiness.py` (module docstring, `HRV_STATE_COPY`, `_summary`, `_unscored`);
  `traen/analytics/execution_flags.py` (`flags_from_rows`, `wellness_evidence`, `WELLNESS_COVERAGE_CHANNELS`);
  `traen/analytics/week.py` (`week_wellness`: the days a reading could be scored, the coverage); the dose's `latest`
  (`traen/coach/dose.py`, `READINGS_HEAD`, WORKLOG D232, D234); **Status:** current

### E-S184: Resting HRV rises slightly with overreaching and more with improvement in morning recordings; no single marker detects overreaching
- **Claim:** Overreaching (performance decreased): resting RMSSD rose slightly (SMD 0.26, P = 0.01); HF power and SD1
  were trivial (0.04). Improved performance: resting RMSSD rose (0.58). Post-exercise HRV and HR recovery rise in both
  cases, so further measures are needed (24 studies). No overtraining marker meets all criteria for general use.
  Weekly HRV rose in overreached triathletes (Le Meur 2013); overnight wrist HRV fell −0.7 % in overreached
  recreational runners and rose +2.1 % in responders (E-S215): direction varies with recording and population.
- **Source:** [Bellenger 2016](sources/bellenger-2016-autonomic-hr-training-status.md),
  [Meeusen 2013](sources/meeusen-2013-overtraining-consensus.md),
  [Le Meur 2013](sources/le-meur-2013-overreaching-hrv-triathletes.md); E-S215
- **Strength:** meta-analysis; consensus (abstracts only); study (abstract)
- **Checked:** 2026-11-29, by sport-science-reviewer, for review follow-up item 11 (pre); 2026-12-10, by
  sport-science-reviewer, for recovery-readiness (pre; Le Meur 2013 via the review's digest, abstract)
- **Used in:** E-S183; **Status:** current; narrowed by E-S215

### E-S185: An activity is scored on the thresholds from before its day; its own test counts from the next day
- **Claim:** Scoring an activity on athlete-local day D (its load, intensity, zone minutes, stored adherence and its
  session analysis) reads the activity-derived candidates (protocol extraction, the provisional LTHR's pool) only
  from activities started before the local midnight that opens D; the pool's lookback ends at the same instant. A
  stored candidate dated on or before D (a declaration, a reviewed LTHR or CSS) counts, and recency and staleness
  are counted on D. A read of the threshold now, and a forecast of any later day, includes today. This is a
  reproducibility convention: no source says whether a test scores itself. Intervals.icu copies the FTP onto each
  activity, does not rewrite old activities when it changes, and keeps the previous FTP until the athlete accepts
  an eFTP. GoldenCheetah analyses an activity on the zone set dated for it and adopts a model estimate only by the
  athlete's action. TrainingPeaks can apply a detected threshold automatically; the pages read do not say whether
  the detecting workout is re-scored. The cost falls on the test day. TSS = hours x IF^2 x 100 (Friel 2009), so a
  test showing FTP 5 % higher, scored on the old FTP, reads that session's TSS 10.25 % high, and a 5 % drop reads
  it 9.75 % low. HR load moves more: traen's TRIMP normaliser (a·x·e^(b·x), b = 1.92) gives about 3 to 4 % of load
  per 1 % of LTHR at LTHR 165 and resting HR 50. An athlete with no anchor scores a first test day on the
  provisional estimate or the fallback. A declaration dated D still scores D, even one naming that day's
  recording: the stated asymmetry. One exception (D311): the load of a ride with power between two all-out efforts,
  or in the 90 days before the first, reads the later effort too (E-S295); its intensity, zones and label do not.
- **Source:** [Intervals.icu FAQ 2026](sources/intervals-icu-2026-ftp-faq.md),
  [GoldenCheetah nd](sources/goldencheetah-nd-training-zones.md),
  [Johnson 2013](sources/johnson-2013-tp-threshold-notifications.md), [Friel 2009](sources/friel-2009-estimating-tss.md);
  E-S139, E-S173
- **Strength:** none (convention); practitioner precedent; method definition for the cost
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 6 (pre; post 2026-11-29)
- **Used in:** `traen/analytics/threshold_state/horizon.py` (`scoring_horizon`, `ScoringHorizon`); `candidates.py`
  (`evidence_end`, `_window`, `derive_workout_candidates`, `derive_provisional_lthr_candidates`,
  `prime_threshold_reads`); `service.py` (`get_threshold_state` `activity_horizon`); `traen/analytics/zones_view.py`
  (`AsOf`, `build_threshold_dict`, `get_current_training_zones`, `transform_anchors`, `load_anchor_state`,
  `anchor_snapshot`, `day_inputs`); `traen/analytics/prediction/snapshot.py` (`AnchorSnapshot.for_day`, `DayInputs`);
  `traen/coach/write/txn.py` (`AnchorRead.on`, `AnchorRead.prediction`); `traen/coach/audit_read.py`,
  `traen/coach/forecast_read.py`, `traen/pages/dashboard/stats_context.py` and `traen/analytics/audit/dated.py` (a
  read-day session costed on its own set); `traen/app/tools/reads.py` (`week_review`, `benchmarks`);
  `traen/sync/service.py` (`_get_athlete_metrics`, `_get_zone_sets`);
  `traen/sync/plan_match.py`; `traen/sync/manual.py` (`_planned_estimate`); `traen/analytics/swim_css.py`
  (`resolve_css_seconds_per_100m`); `traen/analytics/execution.py` (`own_day_horizons`,
  `_session_execution_reports`); `traen/analytics/session_analysis/subject.py`; `traen/sync/activity_flags.py`;
  `traen/analytics/intensity_done.py` (`intensity_done`, `name_anchors`: each day's zoning anchors read at
  `scoring_horizon(day)` and named with their value, date and band); `traen/analytics/load_calibration.py` and
  `traen/analytics/spike_agreement.py` (each read `scoring_horizon` per run day); **Status:** current

### E-S186: Stored decoupling needs at least 20 min of valid 1 Hz pairs per half
- **Claim:** at least 1,200 valid pairs per half (at least 40 min of paired work). Cardiovascular drift starts after
  10-20 min (E-S65) and HR settles with a time constant of about 58 s (E-S63); House sets a 40-min floor for the
  drift test, after a 10-15 min warm-up; Friel's 1-2 h running and 2-4 h riding, warm-up and cool-down excluded, are
  targets for assessing aerobic endurance, not floors. The floor is a heuristic. The work portion starts no earlier
  than 10 timer minutes into the session (House: a 10-15 min warm-up precedes the measured 40 min), so any figure
  implies at least 50 timer minutes.
- **Source:** [House 2026](sources/house-2026-heart-rate-drift-test.md),
  [Friel 2008](sources/friel-2008-aerobic-decoupling.md), E-S63, E-S65
- **Strength:** practitioner
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 6 (pre)
- **Used in:** `traen/transformers/domain_classifier.py` (`DECOUPLING_MIN_PAIRS_PER_HALF`),
  `traen/transformers/garmin.py` (`DECOUPLING_MIN_WARMUP_S`), `traen/analytics/validity/grade.py` (`_MIN_SAMPLES`,
  derived from it); E-S227 (no automatic cool-down rule: Friel and House exclude it by hand). The overreach leg's
  `_STEADY_MIN_MINUTES` left with that leg (D239); **Status:** current, as the floor of a served figure no reader
  decides on (D239); supersedes the 300-pair floor (5 min per half), which no entry held

### E-S187: One session's HR drift is noisy, so a single figure does not decide
- **Claim:** the change in HR against minutes 14-19 of a prolonged moderate run has an ICC of 0.41-0.58 at 39-89 min
  and 0.73-0.80 at 104-134 min, with a typical error of 1.7-2.4 points, about 40 % of a 5-point cut. Hence the
  overreach leg needs 2 sessions plus corroboration.
- **Source:** [Malinen 2026](sources/malinen-2026-resilience-reliability.md)
- **Strength:** study (26 well-trained runners)
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 6 (pre)
- **Used in:** D239's argument for retiring the drift strain label and the overreach leg, stated once at
  `traen/transformers/domain_classifier.py` (`DECOUPLING_MIN_PAIRS_PER_HALF`; `_compute_strain` and
  `traen/analytics/execution_flags.py` `_MIN_ADVERSE_SESSIONS`, which now counts under-target sessions alone,
  point to it); **Status:** current; the drift leg it sized
  left in D239 (with E-S224, E-S225)

### E-S188: Time in zone and session goal give different intensity distributions, by a factor of about 3 at high intensity
- **Claim:** 570 sessions, 29 elite cross-country skiers. By time in zone: 96.1 % of time in zone 1, and 2.9 % /
  1.1 % in zones 2 / 3. By session goal: 86.6 % of sessions in zone 1, and 11.1 % / 2.4 % in zones 2 / 3.
  The hybrid method: 95.5 % / 3.6 % / 0.8 %. Converting: ×0.9 from time to sessions and ×1.1 back in zone 1;
  ×3.0 and ×0.33 in zones 2 and 3 together. The study used HR, not prescriptions.
- **Source:** [Sylta 2014](sources/sylta-2014-tid-quantification-methods.md)
- **Strength:** study (elite, one camp)
- **Checked:** 2026-11-29, by sport-science-reviewer, for review item 1 (abstract via Europe PMC)
- **Used in:** `traen/coach/dose.py` (`_intensity_text`: minutes per sport by domain; `_hard_text`: the hard and
  quality sessions, dated, each with its workout type; both shown, WORKLOG D198; in `changed`, the domain minutes
  that moved and the hard and quality sessions added, removed, moved or retyped, `_sport_change` and
  `_class_changes`, D201). The sessions are traen's spacing classes, not the source's session goal. The executed side,
  time in zone, stands beside them in the dose's state (`time_in_zone_28d`, E-S206, D224); **Status:** current

### E-S189: Triathlon monitoring combines internal and external load; no single response marker predicts maladaptation
- **Claim:** a combination of external and internal markers is best practice. "No single marker … consistently
  predicts maladaptation or injury". Individual responses come before group responses. Daily well-being reports are
  advised.
- **Source:** [Etxebarria 2019](sources/etxebarria-2019-triathlon-readiness.md)
- **Strength:** practitioner (narrative review)
- **Checked:** 2026-11-29, by sport-science-reviewer, for review item 1 (first 100,000 of 123,886 characters)
- **Used in:** `traen/coach/dose.py` (`read_state`: done against planned over 28 days, the reviews' deviations by
  cause, WORKLOG D198; `latest`: any illness, HRV, resting HR and sleep against the athlete's own band, the last
  session RPEs and the check-in answer day, WORKLOG D232). The internal markers are shown as values, each dated,
  beside the external load, with no verdict; on a single marker see also E-S184; **Status:** current

### E-S190: No validated measure of a triathlon week's specificity to its goal
- **Claim:** Roete 2022 measures specificity for sprint speed skating as time in the race's most representative
  intensity zone, for a race-like duration. No measure for triathlon or mixed endurance was found. A traen goal has
  no structured race demand (title and text only), so the dose shows the goal, the phase, the week's hours and each
  sport's minutes and longest session side by side, with no score.
- **Source:** [Roete 2022](sources/roete-2022-speed-skating-training-specificity.md)
- **Strength:** study (one sport); none (triathlon)
- **Checked:** 2026-11-29, by sport-science-reviewer, for review item 1 (post; web search plus a summary of the
  abstract)
- **Used in:** `traen/coach/dose.py` (`goal_line`, `phase_line`, `week_line` beside each sport's minutes and
  longest; no score, WORKLOG D198); **Status:** current

### E-S191: Every stream-backed session's label is the band reader's; measured on runs only
- **Claim:** on the 50 labelled runs, rebuilt from their lap splits, the band reader alone agrees with the analysts'
  primary label on 44/50 (2026-09-29 and 2026-10-03). The composite with the archetype k-NN agreed on 41/50, a
  difference of 3 runs. The k-NN's references were synthetic (1,022 run, 1,092 bike, 951 swim). No labelled ride or
  swim set exists, so the switch of ride and swim labels to the band reader is unmeasured. The removal rests on that
  measurement and on the owner's decision (W4d, 2026-11-29), not on a published source.
- **Source:** none (internal measurement, `tests/traen/transformers/test_session_intent_labeled_set.py`); E-S156 for
  the reference counts
- **Strength:** none (measured, n = 50 runs)
- **Checked:** 2026-11-29, by sport-science-reviewer, for W4d (post)
- **Used in:** `traen/transformers/garmin.py::_session_label`, `traen/transformers/domain_classifier.py::classify_session`;
  **Status:** current

### E-S192: A rep's target resolves on the anchor set its outcome is scored on, stale and provisional anchors included
- **Claim:** `session_structure` uses one set to resolve each prescribed target, score each rep's outcome and publish
  `anchors`. The set is the session day's stale-inclusive anchors at its scoring horizon (E-S185), the set the sync
  stores adherence on (round 2 item 18). A percent target on an FTP past its staleness band (E-S16; 120 days in the
  test) now resolves where it read `no_anchor`, and so does an `of: lthr_*` target on the provisional LTHR. A zone
  target still needs the targeting pass's zone set, so it reads `no_anchor` on a stale anchor. No source says which
  anchor an analysis target should name; the rule is coherence between a target and the outcome read against it.
  traen calls stale and provisional anchors "reference only", so each such target carries its anchor's status.
- **Source:** none; E-S16, E-S185
- **Strength:** none (convention)
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 6 (post)
- **Used in:** `traen/analytics/session_analysis/subject.py` (`_build`, "Which anchors"), `segments.prescribed_target`,
  `compare._side`, `history._match`; **Status:** current

### E-S193: Additive load differences avoid the ratio's artefacts but predict injury no better
- **Claim:** 34 Serie A footballers, 1,919 weekly sRPE loads, 70 injuries. The ACWR's odds ratio (2.45, 95 % CI
  1.28–4.71) is reproduced by dividing the acute load by a fixed 1,510 AU (1.95, 1.18–3.52) or by random chronic loads
  (mean 1.89, range 1.42–2.70): the ratio rescales the acute load and shrinks its variance. Week-to-week acute-load
  differences and acute-minus-chronic differences, coupled and uncoupled, gave odds ratios of 1.000–1.001 per AU. Some
  were "statistically significant" (p < 0.05), but their Brier scores and c-statistics were comparable to an
  intercept-only model. A per-AU odds ratio depends on the unit, so "no better" rests on the c-statistics and Brier
  scores, not on the odds ratio. Neither the ACWR nor the acute load alone beat the intercept-only model (c 0.574 /
  0.544 vs 0.5). A percentage depends on direction (1000 → 800 is −20 %, 800 → 1000 is +25 %); additive changes are
  linear.
- **Source:** [Impellizzeri 2021](sources/impellizzeri-2021-chronic-workloads-acwr.md)
- **Strength:** study (methodological reanalysis, one football squad)
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 1b (pre: full text by automated extraction; post: re-read
  at source, pdftotext of the iris.univr.it PDF, abstract, Table 2, results, sections 4 and 4.1). This also reads
  E-S35's "statistically flawed" at source.
- **Used in:** the dose's two difference columns, `vs_prev_week_min` and `vs_avg_28d_min`, subtractions in whole minutes
  (`traen/coach/dose.py`, `_sport_row` and `_less`, WORKLOG D201), and the `audit-no-acwr` guard's rule that a division
  by or of a 28-day or previous-week figure, or any division in the difference functions, fails there
  (`scripts/harness/domain_rules.py::_dose_offenders`); **Status:** current

### E-S194: A weekly progression above 30 % was not significantly riskier in novice runners
- **Claim:** an exploratory one-year cohort of 874 novice runners with GPS watches, 202 running-related injuries,
  grouped by weekly progression over 2 weeks (below 10 % or regression, 10–30 %, above 30 %). Injury rates did not
  differ significantly between the groups overall. For distance-related injuries (patellofemoral pain, iliotibial band
  syndrome, patellar tendinopathy and others), above 30 % against below 10 % gave HR 1.59 (0.96–2.66), p = .07. The
  authors still conclude that runners progressing above 30 % "seem to be more vulnerable" to distance-related injuries,
  call for RCTs and suggest staying below 30 %. Running only, novices only.
- **Source:** [Nielsen 2014](sources/nielsen-2014-weekly-progression-novice-runners.md)
- **Strength:** study (exploratory cohort; abstract only)
- **Checked:** 2026-11-29, by sport-science-reviewer, for item 1b (pre: search summary; post: the abstract, on the
  vbn.aau.dk record, through an automated reader)
- **Used in:** none (corroborates E-S20's position that the dose prints no progression threshold); **Status:** current,
  full text unread

### E-S195: Friel's TSB ranges are a coach's experience; no study validates a TSB band
- **Claim:** Friel gives Form (TSB) ranges from coaching experience and cites no study: below −30 "high risk" (red;
  "greatly increases your risk of injury or illness"); −10 to −30 "optimal training" (green; "a very productive and
  healthy range"); −10 to +5 grey (the TrainingPeaks article calls −10 to +10 "transitional", "stagnant" if long);
  +5 to +25 "freshness" (blue); transition above +25 (orange; "training is much too easy"); +15 to +25 on race day for
  an A race. He adds that the ranges "will work for most athletes, but there are many outliers for whom the zones are
  either too high or too low". intervals.icu took the zones from Friel "for absolute TSB" and calls them "more of a
  'rule of thumb' than science" (2021). No peer-reviewed study validating a TSB band for injury, illness, readiness or
  performance was found. Acute-minus-chronic differences predicted injury no better than an intercept-only model
  (E-S193), and the fatigue term added no cross-validated prediction (E-S95). traen's daily load mixes heuristic rates
  (E-S94, E-S107), so its points match Friel's only roughly. traen uses the edges only as display bands: absolute
  points, history only, descriptive words (load against the longer average), never a flag or a verdict, on a
  diverging scale whose ends are CTL's blue and ATL's red, so a bar's colour says which average is higher; no green.
  The far-above red coincides with Friel's high-risk red, so the key's words, not the hue, carry its meaning.
- **Source:** [Friel 2015a](sources/friel-2015-applying-numbers-tsb.md),
  [Friel 2015b](sources/friel-2015-managing-training-tsb.md),
  [intervals.icu 2021](sources/intervals-icu-2021-form-zones-origin.md); E-S95, E-S193
- **Strength:** practitioner (coach's experience; vendor forum)
- **Checked:** 2026-12-05, by sport-science-reviewer, for the TSB bar bands (pre review; both Friel pages and the
  forum thread through an automated reader)
- **Used in:** `traen/analytics/estimate_labels.py` (`TSB_BANDS`, `tsb_band`, `TSB_BANDS_NOTE`), the Stats CTL, ATL
  and TSB chart; **Status:** current

### E-S196: Form as a percentage of CTL is an acute:chronic ratio band
- **Claim:** intervals.icu added form as a percentage of fitness on 2020-05-08, as the default for new athletes. The
  developer "used the absolute numbers e.g. -30 as a percentage (so scaled to 100 CTL/day)". The formula,
  (CTL − ATL) × 100 / CTL, is from a 2022 user guide. Because % form = 100 × (1 − ATL/CTL), the edges −30 / −10 / +5 /
  +25 % are ATL/CTL 1.30 / 1.10 / 0.95 / 0.75: an EWMA ACWR band (E-S35, E-S193). The developer's reason ("more
  applicable to athletes with less than 100 fitness") and the 2022 guide (absolute below about 100, percent above)
  disagree, so neither form has a principled basis. traen keeps absolute points, and the band is a function of the
  plotted value. The current default could not be checked (the app needs a login).
- **Source:** [intervals.icu 2020](sources/intervals-icu-2020-form-percentage.md); E-S35, E-S193; arithmetic
- **Strength:** practitioner (vendor forum), method arithmetic
- **Checked:** 2026-12-05, by sport-science-reviewer, for the TSB bar bands (pre review)
- **Used in:** `traen/analytics/estimate_labels.py` (`tsb_band`: absolute points); **Status:** current

### E-S197: intervals.icu computes form on the same day, as traen does; Friel calls today's CTL − ATL tomorrow's form
- **Claim:** intervals.icu's developer says form uses the same day's CTL and ATL ("it just seemed to be the right way
  to do it", 2022-05-19), and the thread added no previous-day option. Friel's TrainingPeaks article computes form as
  today's CTL minus today's ATL, and "the resulting Form value is for tomorrow—not for today". So traen's TSB on day d
  is TrainingPeaks' Form on day d+1 and intervals.icu's absolute form on day d (intervals.icu's EWMA constants are
  assumed, not checked), and Friel's edges apply to the same series shifted by one day. TrainingPeaks' help page
  returned 403 again on 2026-12-05. This narrows E-S96, now read at source through Friel's article.
- **Source:** [intervals.icu 2022](sources/intervals-icu-2022-form-same-day.md),
  [Friel 2015a](sources/friel-2015-applying-numbers-tsb.md), [TrainingPeaks, Form (TSB)](sources/trainingpeaks-nd-form-tsb.md)
- **Strength:** practitioner
- **Checked:** 2026-12-05, by sport-science-reviewer, for the TSB bar bands (pre review)
- **Used in:** `traen/analytics/load.py` (`load_point`), as context; **Status:** current

### E-S198: A value on a zone bound counts in the zone above; Coggan's power table counts it in the zone below
- **Claim:** traen counts a value on a shared bound in the higher zone, both in `zone_defaults.zone_containing` and in
  time in zone (`transformers/zones.py`). Friel's HR and pace tables agree (run HR Z2 85-89, Z5a 100-102 % of LTHR).
  Coggan's power table does not: L2 56-75, L3 76-90, L4 91-105 and L5 106-120 % of FTP put 75, 90, 105 and 120 % in
  the lower level. So a step at exactly 90 % or 105 % of FTP reads one zone higher in traen (Z4, Z5) than in Coggan's
  table (L3, L4). The rule is kept so that one rule serves every zone table and screen; for power it is a heuristic.
  A change to it moves `zone_containing` and `transformers/zones.py` together, or two screens disagree.
- **Source:** [Coggan, TrainingPeaks](sources/coggan-nd-power-training-levels.md),
  [Friel](sources/friel-nd-quick-guide-zones.md)
- **Strength:** method definition (each table); none for the shared rule
- **Checked:** 2026-12-05, by sport-science-reviewer, for the zone colours (post review; the source notes; Coggan's was
  read through a fetch summary)
- **Used in:** `traen/zone_defaults.py` (`zone_containing`), `traen/pages/dashboard/plan_view.py` (`_zone_rank`),
  `traen/transformers/zones.py`; **Status:** current

### E-S199: An illness is counted by its onset; its severity is time lost to full training, not days with symptoms
- **Claim:** incidence counts new illnesses per period, each by its onset. Severity is time loss: the days from the
  day after onset through the day before the athlete is fully available (Table 10: Monday to the next Monday = 6;
  stopping for mild diarrhoea and training the next day = 0). Burden is days lost per 365 athlete-days. A
  self-reporting athlete records symptoms, mapped to a body system (Table 9). No symptom duration is defined, and an
  athlete may train before an illness has fully resolved, so time loss cannot be read from activities. traen's
  `closed_on`, the last day with symptoms (included), gives days ill, not severity.
- **Source:** [Bahr 2020](sources/bahr-2020-ioc-injury-illness-reporting.md)
- **Strength:** consensus
- **Checked:** 2026-12-09, by sport-science-reviewer, for illness registration (pre review; full text by section)
- **Used in:** `traen/plan/items_read.py` (`illness_spans`, `IllnessSpan.counted`: days from onset through
  `closed_on`); `docs/mcp/authoring-contract.md` (the episode's `closed_on`); **Status:** current

### E-S200: Wellness changes start before the reported onset; in COVID-19 they outlast the symptoms
- **Claim:** wearable studies compare an illness against a pre-illness baseline. LnRMSSD was lower on days -2 and -1
  before a positive test (n = 7, baseline the 30 days before); COVID-positive resting HR returned to baseline after
  79 days on average, sleep after about 24. A repository simulation (Gaussian): 7 ill nights at +2.5 SD in a
  28-night reference move its median +0.41 SD and widen its spread 1.39 times, so a lingering night at +1 SD reads z
  0.45 (normal) instead of 1.08 (mild), and the bias lasts 28 days. traen leaves the days of a recorded illness out
  of the 28-day references (chronic band, the 7-day mean's reference, HRV reference), reaching back up to 56 days
  for 28 days outside it, and keeps them in each night's own reading, the 7-day mean, the acute band and the HRV
  trend. No source tests that rule: it is a heuristic. The persistence figures are COVID-19's. In one febrile URTI
  (Hottenrott 2021, Table 1, period means of daily morning tests), supine HR and RMSSD over the 10 days after the
  illness period were at or beyond the pre-illness means (52.1 vs 55.5 bpm; 31.4 vs 18.0 ms; neither difference
  significant). The rule is unaffected.
- **Source:** [Radin 2021](sources/radin-2021-covid-wearable-recovery.md),
  [Parpa 2025](sources/parpa-2025-hrv-covid-soccer.md),
  [Hottenrott 2021](sources/hottenrott-2021-hrv-viral-infection-case.md); arithmetic
- **Strength:** study (cohort, COVID-19); none for the rule
- **Checked:** 2026-12-09, by sport-science-reviewer, for illness registration (pre review; Radin main text, Parpa
  abstract and part of the methods); 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; Hottenrott
  Table 1 re-read at PMC8446376; PR 1 review: Table 1's periods, the Results' timeline and Figure 2's caption)
- **Used in:** `traen/analytics/wellness_view.py` (`reference_days`, `_chronic_points`, `ILL_REACH_DAYS`,
  `ILL_GAP`, `rolling_7d_ref_ill_nights` and the summary flag's "ill nights left out"); the dose's `latest`, its ill
  days handed to the view as the `wellness` tool hands them (`traen/analytics/latest_readings.py`, `_illnesses`,
  WORKLOG D232; `traen/coach/dose.py`, `ILL_LEFT_OUT`); **Status:** current

### E-S201: Illness confounds overreaching; diagnosing OTS requires excluding infection
- **Claim:** illness, most often an upper respiratory infection, is a confounding factor at the NFOR stage; "The
  definitive diagnosis of OTS always requires the exclusion of… infectious diseases", and Figure 2 lists "Other
  infectious diseases" under its exclusion criteria. traen: an HRV concern whose 7-night trend holds a recorded ill
  day does not confirm overreach; every evidence row inside an illness carries its id; a channel persistently
  adverse inside an illness still withholds headroom (WORKLOG D234).
- **Source:** [Meeusen 2013](sources/meeusen-2013-overtraining-consensus.md)
- **Strength:** consensus (full text, postprint)
- **Checked:** 2026-12-09, by sport-science-reviewer, for illness registration (post review)
- **Used in:** `traen/analytics/execution_flags.py` (`flags_from_rows`, `flag_illness`, `wellness_evidence`);
  **Status:** current

### E-S205: HR at VT1 sits at about 91 % of HR at VT2; Friel's 0.90 × LTHR bound approximates LT1 at group level
- **Claim:** 1,411 endurance-trained runners (treadmill, gas exchange): HR at VT1 85.1 ± 4.6 % and at VT2 93.5 ± 2.5 %
  of HR peak; HR at VT1 90.9 ± 3.7 % of HR at VT2 (about 88.6-92.2 % by sex and level). 21 ultra-endurance
  triathletes: VT1 146 ± 12 and VT2 160 ± 13 bpm cycling, 148 ± 15 and 165 ± 14 running (ratios 0.91 and 0.90, the
  reviewer's arithmetic). A maximal 5-km HR is about HR at OBLA, about 93 % HRmax (E-S12), so LTHR is read as the
  VT2-family bound. Friel's run and bike Z2 end at 0.90 of LTHR and Z5a starts at 1.00, so Z1-Z2 low, Z3-Z4 mid, Z5a
  and up high fits the three-zone model at group level; an individual's VT1 can sit about ±7 points (2 SD) of VT2 HR
  away, so the domains are a population mapping, not the athlete's measured LT1.
- **Source:** [Esteve-Lanao 2026](sources/esteve-lanao-2026-hr-speed-zones-runners.md),
  [Laursen 2005](sources/laursen-2005-ultra-triathlon-hr-thresholds.md); E-S12, E-S119
- **Strength:** study (cross-sectional, 1,411 runners); study (21 triathletes, abstract)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision B1 (pre; post 2026-12-09)
- **Used in:** `traen/intensity_domains.py` (`_FRIEL_SEVEN`), so the dose's `time_in_zone_28d`
  (`traen/analytics/intensity_done.py`); **Status:** current

### E-S206: Executed intensity is time in zone on one basis per activity; it is not the planned domain minutes' method
- **Claim:** `time_in_zone_28d` sums each activity's stored minutes per zone on its one basis (its load's, else power on a
  ride with power zones, else heart rate) through the one domain table, never across bases. HR lags (time constant
  about 58 s, E-S63), so short work reads low; drift raises HR after 10-20 min (E-S65); power is 1-s samples, coasting
  in Z1; time in zone and session goal differ about ×3 in zones 2 and 3 together (E-S188), so the executed minutes stand
  beside the planned domain minutes, never added to them. A summary-only activity's HR minutes (its whole duration in
  its average's zone, E-S153) are counted apart. Each anchor that zoned minutes in the 28 days is named with its value,
  date, staleness band and, when not fresh, its admission (each activity is zoned on its own day's anchor, E-S185,
  E-S192). The construct is the repo's.
- **Source:** none; E-S63, E-S65, E-S153, E-S185, E-S188, E-S192
- **Strength:** none (construct)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision B1 (pre; post 2026-12-09)
- **Used in:** `traen/analytics/intensity_done.py` (the rules), `traen/coach/dose.py` (`time_in_zone_28d`, WORKLOG D224),
  `week_review`'s `time_in_zone` per sport (`traen/coach/week_sports.py`, WORKLOG D232); **Status:** current;
  extended by E-S241 (after about 2 h power at the first threshold falls, so late power minutes read low)

### E-S207: A day holding only rehab or mobility counts as a rest day; a convention, counted apart
- **Claim:** a day whose only authored sessions are strength typed `rehab` or `mobility` counts as a rest day and does
  not extend training days in a row; the rest-day count says how many were rehab only and the day line prints the
  minutes. By type, not duration: a long rehab session counts too. Load unchanged (30/h, E-S94). No source defines a
  rest day by type or duration; low-intensity aerobic work recovers within about 24 h (E-S22, little strength data);
  rehab loads its target tissue and injury risk is tissue-specific (E-S24), so it stays visible: its own `rehab` row
  in the ramp, the dose's sports table and its 28-day table, totals over all rows unchanged.
- **Source:** none; E-S22, E-S24, E-S94, E-S208
- **Strength:** none (convention)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision A2 (pre; post 2026-12-09)
- **Used in:** `traen/analytics/audit/common.py` (`is_rehab`, `row_sport`), `traen/analytics/audit/recovery.py` (rest
  days), `traen/analytics/audit/ramp.py` and `baselines.py` (the rehab row),
  `traen/analytics/plan_measures.py::done_of_planned_between` (`rehab_apart`), the dose's `days`,
  `traen/plan/my_week.py` (`days_outside`: a closed sport closes no rehab); **Status:** current

### E-S208: Fewer than 2 rest days a week went with about 5× overuse-injury odds in one retrospective survey; no source counts consecutive training days
- **Claim:** 446 top-level Finnish endurance athletes (cross-country skiing, swimming, distance running; 15-35 y),
  12-month retrospective postal questionnaire: < 2 rest days a week in season, OR 5.2 (95 % CI 1.89-14.06) for an
  overuse injury; > 700 h a year, OR 2.1 (1.21-3.61). A rest day is not defined in the abstract. No study with
  consecutive training days as its exposure was found. traen's training days in a row (walk back over recorded days,
  forward over authored sessions, cap 90 shown `90+`, one definition of a training day both sides) is a description
  with no threshold. A training day holds a run, ride, swim or strength session that is not rehab (E-S207) and not a
  standing commitment's. No `other` activity makes one, on either side, unless it completed an authored training
  session, which it then counts as (the repo's convention, no source): walks, hikes and yoga, and also rowing,
  elliptical, stair climbing, gym equipment, resort skiing, bouldering, e-bike and hand-cycle rides and a multisport
  file (`garmin.GARMIN_OTHER_TYPE_KEYS`). So a cross-training day, or a race or brick recorded as one multisport file
  and linked to no session, reads as no training day and the count reads low; an authored `other` day is counted on
  the rest-day line (`with an other session`).
- **Source:** [Ristolainen 2014](sources/ristolainen-2014-endurance-overuse-risk-factors.md)
- **Strength:** study (retrospective self-report; abstract only)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision A2/A3 (pre; post 2026-12-09, the journal
  confirmed on Europe PMC)
- **Used in:** `traen/analytics/audit/recovery.py` (`is_training_session`, `is_training_activity`,
  `recorded_training`, `training_days_in_a_row`, `build_recovery_section`'s rest days),
  `traen/analytics/executed_sessions.py::activity_kinds`, `RecoverySection.max_consecutive_training_days`
  (`traen/analytics/audit/models.py`), `traen/coach/dose.py` (`day_lines`, `_week_change`); **Status:** current

### E-S209: Fatigue from one resistance session can impair the next endurance session for hours to days; no session cut-off defines "heavy"
- **Claim:** a narrative review of runners and cyclists: carry-over fatigue from a resistance session (neural
  recruitment, movement efficiency, soreness, glycogen) can lower the quality of a following endurance session for
  several hours to days, depending on the session; the authors adjust order, recovery and intensity rather than drop
  concurrent training. No published session-level threshold for "heavy" or "leg" strength was found, so traen prints
  the athlete's own strength type and minutes (and the authored difficulty), not a class.
- **Source:** [Doma 2017](sources/doma-2017-resistance-impairs-endurance.md)
- **Strength:** review (abstract and press summary only)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision A1 (pre; post 2026-12-09)
- **Used in:** the dose's `days` (`traen/coach/dose.py::_session_words`: strength by workout type, minutes and
  difficulty); **Status:** current, full text unread

### E-S210: Frandsen's spike is recorded distance over the 30 days before each running day; a planned distance is an estimate whose agreement is measured
- **Claim:** Frandsen 2025 defines the spike by distance only (GPS and/or accelerometry), against the longest session
  of the 30 days preceding the current running day; sessions under 15 min apart merged (traen merges none); no
  duration sensitivity analysis in the main text (supplements S4-S8 not read). traen's planned side is
  `forecast/distance.py`'s estimate (E-S179) of the week's farthest planned run, compared unrounded with the longest
  recorded distance (as stored) and shown to the tenth; its method is printed (its stated distance or its own
  metres, a pace target's speed, the laps of its intensity label, or with no threshold speed the median of all
  laps) over the speed book's 90 days (365 when they hold under 30 min). With no estimate for the week's longest
  run by minutes, or no distance on the reference side, the flag compares minutes and says why. The flag stays on
  minutes until `traen db spike-agreement` shows, on the athlete's runs planned and done in a year and on the same
  runs, the estimated-distance spike (b) agreeing with the recorded-distance spike (c) at least as often as the
  minutes spike (a) and missing no more of (c)'s spikes (`quiet_fire`), each at 1.10 against the 30 days before the
  run's day. Measured 2026-12-09 on production (read-only role), 2026: 70 runs planned and done, 4 first written
  after the run started, none split, 66 measured, every one estimated (47 on all laps, 19 on a stated distance);
  (c) fired on 4; (a) agreed on 58 (caught 1, missed 3, fired 5 times with (c) quiet); (b) agreed on 62 (caught
  none, missed 4, never fired); each week's longest run alone (21): (a) 15, (b) 17, the same 4 spikes. Basis kept on
  minutes. The 4 were easy runs done at their planned minutes (recorded ÷ planned 1.00 to 1.05; planned ÷ the
  window's longest minutes 1.00 to 1.14) and farther than the window's longest (1.10 to 1.19): the runs went faster
  than the window's, and the estimate stayed below each recorded distance. The audit's reference window ends the day before the week's
  Monday, not each run's day: it leaves out the run's own week and holds up to six older days, so it can read more
  or fewer spikes (not built). Narrows E-S07.
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md); E-S07, E-S137, E-S179
- **Strength:** study (cohort) for the construct; none (repo measurement) for the estimate
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision C1 (pre; PMC full text via a fetch
  summary); post 2026-12-09 (exposure, merge rule and exclusion criterion re-read at PMC)
- **Used in:** `traen/analytics/audit/ramp.py` (`_long_run_spike`, `_spike_distance`), `traen/analytics/audit/baselines.py`
  (`DistanceReference`), `traen/coach/dose.py` (`_run_spike`), `traen/analytics/spike_agreement.py`
  (`traen db spike-agreement`), WORKLOG D229; **Status:** current

### E-S211: Planned run load against recorded is a calibration of the estimator, not a load ratio; recorded reads 0.87 of planned
- **Claim:** the 11-30 census: on matched runs a planned run's forecast on its day and its recorded load, median
  recorded ÷ planned 0.87 (planned about 15 % over recorded, not 13 %), the forecast mostly on the RPE floor (69/h
  for long RPE 2-3 runs, E-S130) against measured runs at 55/h (HR) and 62/h (pace). It compares two estimates of the
  same sessions, so E-S35's and E-S20's progression ratios do not apply. As printed: over the 60 days to today, the runs an activity matched, done within rule 0's minutes band
  (80-120 %, E-S182) and recorded on power, HR or pace (never the duration fallback, the frozen plan estimate, a
  self-reported RPE or a stated load, which measure nothing the forecast does not assume), the forecast on the
  thresholds of the run's day; the median of recorded ÷ planned with its inclusive quartiles and n, and each side's
  bases counted (the recording's basis, the forecast's largest part), from 5 pairs. The 60-day window and the
  5-pair minimum are heuristics; a median of 5 has a ~94 % CI equal to the range.
- **Source:** none (repo measurement, `traen db load-census`); E-S130, E-S182, E-S193
- **Strength:** none (measurement)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision C2 (pre); post 2026-12-09
- **Used in:** the brief's dose `calibration` (`traen/analytics/load_calibration.py`, `MEASURED_BASES`;
  `traen/coach/dose.py`'s `calibration_text`), WORKLOG D230; **Status:** current

### E-S212: Garmin wrist trackers overestimate total sleep time and score stages poorly; change in duration is supported for groups over time, not for one person's week
- **Claim:** 18 adults without sleep disorders (mean 56 y), one night of home PSG: Garmin Vivosmart 4 overestimated
  total sleep time by 27.8 min (95 % CI 14.2-41.5); sleep/wake κ 0.33 ± 0.18, sensitivity 0.98, specificity 0.30
  (0.28 in the abstract); four-stage κ 0.20. The authors: changes in onset, end and total sleep time "may be
  reliably detected in group settings over time", acceptable "in groups over longer periods, rather than in
  individuals over shorter periods". 49 sleep-lab patients (mean 55 y), one night of lab PSG: a Garmin Forerunner
  945 overestimated total sleep time by 83 min (95 % CI 53.5-112.7; MAE 84.6 min). With specificity about 0.3, the
  overestimate grows with time awake (E-S216: larger on poorer nights, no slope given). So traen names sleep
  duration the device's estimate
  and prints it beside the athlete's own band (7-day mean against the 28 nights before its seven, the wellness
  view's rule) as
  values and the view's word, with no verdict; no study here validates an individual's 7-day change. No
  validation of Garmin's sleep score was found, and the score is not read there.
- **Source:** [Mouritzen 2020](sources/mouritzen-2020-garmin-sleep-tracker.md),
  [Budig 2022](sources/budig-2022-garmin-forerunner-sleep-lab.md)
- **Strength:** study (n = 18, one device generation, full text via summariser); study (n = 49 sleep patients, lab,
  first 100,000 of 144,355 characters via summariser)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision C4 (pre; post 2026-12-09: Mouritzen's
  conclusion and §4.6 re-read at PMC7732119, Budig 2022 added)
- **Used in:** the dose's `latest` (`traen/analytics/latest_readings.py`, `READ_METRICS`: sleep duration, not the
  score; `traen/coach/dose.py`, `_READING_TEXT`: "sleep (device estimate)", WORKLOG D232); **Status:** current

### E-S213: Per-sport CTL, ATL and TSB are the same EWMA on each sport's load and sum to the total; descriptive only
- **Claim:** with one set of time constants and each curve seeded from its sport's stored history, per-sport CTL and
  ATL sum to the all-sport values on every day (the EWMA is linear), `other` included. Swim transfers no fitness to
  or from bike and run and bike-to-run transfer is partial (Millet 2002, n = 4, E-S111), which is why the curves are
  shown apart; no source shows a sport's ATL or TSB measures fatigue in that sport, Friel's TSB bands were set for the
  total (E-S195), and the fatigue term adds little prediction (E-S95). Printed under `estimate_labels`' wording, no
  band words; strength includes rehab at 30/h (E-S94), swim is the flat rate (E-S107).
- **Source:** [Millet 2002](sources/millet-2002-transfer-triathletes.md); E-S95, E-S97, E-S111, E-S195; arithmetic
- **Strength:** method definition (arithmetic); study (n = 4, abstract)
- **Checked:** 2026-12-09, by sport-science-reviewer, for coaching precision L1 (pre; post 2026-12-09)
- **Used in:** `training_forecast`'s per-sport rows (`traen/analytics/forecast/projection.py`, `SportWeekProjection`
  in `forecast/models.py`, seeded by `load.sport_seed_states`); **Status:** current

### E-S214: Garmin's daily resting HR is the lowest 30-min average in 24 h, untimestamped and unvalidated
- **Claim:** Garmin gives RHR as "the lowest 30 min average in a 24 h period"; with no timestamp, Dial 2025 left
  the Fenix 6 out of its RHR validation, so its error is unmeasured. A minimum may sit late in the night, after an
  evening session's or alcohol's first-hours effect (inference, untested).
- **Source:** [Dial 2025](sources/dial-2025-wearable-hrv-rhr-validation.md)
- **Strength:** study (n = 13, 536 nights; method quoted from vendor documents)
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; PMC12367097, first 100,000 of
  101,565 characters)
- **Used in:** `traen/analytics/plan_measures.py` (`print_resting_hr`: the source is Garmin's own method); E-S98,
  E-S180, E-S183; **Status:** current; supersedes E-S103

### E-S215: In recreational runners' overnight wrist data, HR separated overreaching at least as well as HRV
- **Claim:** 2-week overload, 24 recreational runners (39 ± 6 y), Polar wrist PPG: nocturnal HR OR +3.2 ± 3.1 % vs
  RESP −2.8 ± 3.7 % (p = 0.002); LnRMSSD OR −0.7 ± 1.8 % vs RESP +2.1 ± 1.6 % (p = 0.011); AUC whole-night HR 0.845,
  LnRMSSD 0.738; groups differed from day 6 (HR–running-power index), 9 (HR), 10 (HRV), 11 (readiness); at least two
  of HR, readiness and the index: PPV 92 %, NPV 100 % (in-sample). The index improved only in responders.
- **Source:** [Nuuttila 2024](sources/nuuttila-2024-nocturnal-hr-overreaching.md)
- **Strength:** study (n = 24, recreational runners; Polar, not Garmin)
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; PMC11235883, first 100,000 of
  101,497 characters)
- **Used in:** narrows E-S98 and E-S184; the one-recording wording (WORKLOG D234: `traen/app/tools/reads.py`, the
  comment above `wellness`); E-S180, E-S183; **Status:** current

### E-S216: Garmin's sleep overestimate grows on disrupted nights; its sleep score folds in HRV and is unvalidated
- **Claim:** 34 adults, 8 h in bed, one night disrupted: total sleep bias Fenix 5S +43.7 min, Vivosmart 3 +46.8 min,
  with proportional bias (R² 0.61 and 0.69) but no slope given for these devices; bias was "generally more variable
  and biased on nights with lower TST and SE", and "devices tended to perform worse on nights with poorer/disrupted
  sleep". The score blends duration, stages and "evidence of recovery activity … derived from heart rate
  variability data"; no validation found. So the score is not independent of HRV (r 0.45, repo), and duration
  reads broken nights long (its overestimate grows on them).
- **Source:** [Chinoy 2021](sources/chinoy-2021-consumer-sleep-trackers-psg.md),
  [Garmin 2021](sources/garmin-2021-sleep-score.md); E-S212
- **Strength:** study (lab, older Garmin models); practitioner (vendor)
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; Chinoy Table 1 and abstract at
  PMC8120339; PR 1 review: the discussion's sentence on lower TST and SE)
- **Used in:** `traen/analytics/wellness_view.py` (`PERSISTENT_CHANNELS`, `OVERNIGHT_METRICS` and `METRIC_CFG`: the
  score out; `SPREAD_FLOORS`); Today's sleep row (`traen/pages/dashboard/readiness.py`); the dose's `latest`
  (`traen/analytics/latest_readings.py`); the overview's monthly means (`overview/sections_training.py`) and
  `session_context`'s mornings (`session_analysis/context.py`); E-S212, E-S183; **Status:** current

### E-S217: A 7-day mean scored against a reference holding six of its nights is pulled toward normal
- **Claim:** repo simulation (independent Gaussian nights, median and 1.4826 × MAD, 20,000 draws): a +1 SD shift of
  the last 7 nights reads z 0.76 against D-28..D-1 and 1.03 against D-34..D-7, MILD on 26 % vs 52 %; with no shift the
  one-sided MILD rate is 0.7 % vs 2.2 %. On the athlete's data, resting-HR 7-day high days 17 → 40 and sleep-duration
  7-day low days 4 → 13 (405 days; repo measurement). The non-overlap is the HRV trend's construction; whether the
  trials' bands (E-S79) excluded the seven nights is unread: a heuristic.
- **Source:** none (arithmetic, repo measurement); E-S79, E-S84
- **Strength:** none (heuristic)
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre); the 40 and 13 days reproduced
  by the PR 1 build
- **Used in:** `traen/analytics/wellness_view.py` (`compute_one_baseline`'s 7-day z, `ROLLING_7D_REFERENCE_OFFSET`,
  `context_days`, `reference_reach`, `summary_view`'s `roll7_band`); the body cards' baseline
  (`traen/pages/dashboard/wellness.py`); the dose's `latest` (`traen/analytics/latest_readings.py`;
  `traen/coach/dose.py`, `READINGS_HEAD`); E-S183; **Status:** current

### E-S218: Three nights is the shortest average the evidence found informative; one Garmin night is mostly error
- **Claim:** standardised Ln rMSSD change plateaued at 3 days averaged (0.20, 0.33, 0.49 for 1-3; E-S84); Garmin's
  nightly HRV error was 0.51 ± 0.35 of the person's own night-to-night SD (Dial 2025), the width of a ±0.5 SD band,
  about 0.29 SD over three independent nights (arithmetic). A 3-night mean prints only on three nights.
- **Source:** [Dial 2025](sources/dial-2025-wearable-hrv-rhr-validation.md); E-S84, E-S98
- **Strength:** study (n = 13); study (trained triathletes, abstract)
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre)
- **Used in:** the week flags, no single night (`traen/analytics/week.py`, `week_wellness`;
  `wellness_view.summary_view`'s flags); the dose's `latest` trailing figure (`traen/analytics/latest_readings.py`;
  `traen/coach/dose.py`, `_three_nights`); **Status:** current

### E-S219: HR against speed on easy runs tracks fitness; a speed/HR ratio rises with speed
- **Claim:** index = v − (HR − HR_standing)/k, HR_standing = mean nocturnal HR + 26 bpm, k = (HRmax − HR_standing)/v_peak
  (HRmax and peak speed from a treadmill test), from the average speed and HR of every continuous run off trails, ill
  weeks left out, tracked peak-speed change (r 0.43-0.61; Vesterinen 2014) and alone separated responders (ES −0.84;
  Nuuttila 2021). On that model speed/HR rises ~12 % from 0.70 to 0.88 of threshold speed, ~6 % over 0.78-0.88
  (arithmetic, illustrative parameters), so a ratio compares like with like only in a narrow band (E-S87). In
  competitive athletes a long overload lowered submaximal exercise HR slightly (SMD −0.38; Bosquet 2008); in
  recreational runners the index improved only in responders (E-S215); 14 days off raised runners' submaximal HR 11 bpm
  (Houmard 1992). So a higher EF or a lower HR at a pace can be fitness or overload in trained athletes, the other way
  heat, illness, a break or a block not absorbed. traen holds no HRmax or peak speed and puts the pipeline's LTHR and
  threshold speed in their place (k from standing to threshold: a heuristic, not the sources' k), its HR_standing
  Garmin's resting HR (a day's lowest 30 minutes, below a nocturnal mean) as a 28-night median + 26; its figure, the
  current runs' median HR − k·v less the reference runs', is −k times the index's change. Its 21/56-day windows, 0.70
  floor and three runs a side are heuristics. A slope fitted to the athlete's own reference runs instead (as PR 2b
  built it) fell short on the snapshot: on the 118 days it printed, its median 13.1 bpm per m/s (IQR 3.7 to 29.8, below
  10 on 51; E-S63: 24 in the lab), and it predicted a held-out reference run worse than the anchors' k (median error
  2.8 against 2.6 bpm, 90th percentile 8.1 against 7.2; 2,067 held out): a line through a few runs takes up the drift
  and terrain that vary with their pace. On k, on the athlete's 2026 snapshot (repo measurement; the threshold speed on
  record from 2026-04-15, none before; k median 27.3 bpm per m/s, 26.5 to 27.6; no illness exported, no trail run in
  2026, every outdoor run located, so leaving out a run with no GPS fix drops none of its 60 easy runs): a figure on
  126 of 344 days (36.6 %; 52.5 % of the 240 days with a threshold; 58.4 % with that speed all year), median 0 bpm,
  IQR −2.2 to +2.8, range −4 to +5, 3 bpm or more either way on 55 days; runs a side median 5 and 10. Runs on the
  wrist sensor are left out (E-S62): kept in on the fitted rule, the median read +1.9, the range to +35.
- **Source:** [Vesterinen 2014](sources/vesterinen-2014-hr-speed-index.md),
  [Nuuttila 2021](sources/nuuttila-2021-intensity-volume-nocturnal-hr.md) (full text, PMC7967764: the formula, the
  runs and weeks left out), [Bosquet 2008](sources/bosquet-2008-hr-overreaching.md) (abstract),
  [Nuuttila 2024](sources/nuuttila-2024-nocturnal-hr-overreaching.md),
  [Houmard 1992](sources/houmard-1992-detraining-runners.md) (abstract); E-S62, E-S63, E-S65, E-S87, E-S215;
  arithmetic; repo measurement
- **Strength:** study (recreational runners); systematic review (competitive athletes, abstract); none for traen's
  substitution of LTHR and threshold speed
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre), and on PR 2's diff (post: must 1,
  k from the anchors for the fitted slope; must 3, Bosquet 2008 for Le Meur 2013, whose abstract reports resting HR
  and HRV, not exercise HR); the coverage re-measured by the post-review's build
- **Used in:** `traen/analytics/hr_at_pace.py` (the easy runs' HR at pace in the brief's `latest` and `week_review`;
  `slope_k`, `STANDING_ABOVE_RESTING`, `SPEED_BAND`, `CURRENT_DAYS`, `REFERENCE_DAYS`, `MIN_RUNS`, the wrist sensor,
  trail runs, runs with no GPS fix and the reference's ill days left out); `traen/analytics/efficiency.py`
  (`EfTrend`'s words, the definition's caveat both ways, each side's medians); `traen/analytics/overview/prepare.py`
  (`_EF_RUN_BAND`: Friel's Z2, the narrow band); `traen/analytics/latest_readings.py` (`Since`: a closed illness's
  days and the activities since, counted and named, never judged, D237); **Status:** current

### E-S220: A harder evening session moves that night's HR and HRV at any hour; sleep moves when it ends within about 4 h of habitual onset
- **Claim:** 14,689 WHOOP users (37.9 ± 10.8 y, 74 % men; "physically active", at least 50 logged exercises, not
  athletes), 4.08 million nights. Exercise end time was read relative to habitual sleep onset, "the participant's mean
  sleep onset of the corresponding calendar month", weekdays and weekends apart; timing was a smooth term, with
  estimates read at 2-h points; RHR and HRV are WHOOP's sleep averages weighted toward slow-wave sleep. Abstract:
  bouts ending ≥ 4 h before onset "are not associated with changes in sleep"; the Discussion advises ending "four or
  more hours before" sleep onset. Maximal against light strain (the tables' consecutive contrasts summed, which
  reproduces the paper's −2 h figures): at −2 h, sleep onset +36.0 min, sleep −22.2 min, RHR +3.9 bpm (6.8 %), HRV
  −8.3 ms RMSSD (−14.1 %); at −4 h, +17.8 min, −9.4 min, +2.9 bpm, −6.1 ms; at −6 h, −0.6 min, −0.7 min, +2.4 bpm,
  −4.6 ms. Light against none: RHR +0.3 to +0.5 bpm ending 10 to 2 h before onset, +2.0 ending at onset, +6.5 two
  hours after. So the 4 h line is the sleep outcome's line and the paper's advice, not a point of no effect, and
  strain moved RHR and HRV at every timing. Garmin's RHR is a day's lowest 30 min (E-S214), so a late session's RHR
  effect may read smaller on it. traen's habitual onset is the median of the athlete's stored sleep starts (Garmin's
  own start, read back from the stored end, minutes and efficiency) over the 28 nights before, all days together (a
  recorded illness's nights left out, as in every 28-night reference), from 14 nights: heuristics, not Leota's
  calendar-month mean or its weekday-weekend split. On the athlete's snapshot (repo measurement): last finish after
  22:00 on 64 of 2026's 238 training days (26.9 %), after 23:00 on 13 (5.5 %), median 20:19. The next morning after a
  finish at 22:00 or later against one before 19:00 (Welch 95 % CI, reviewer's arithmetic): in 2026 sleep −26 min (−41
  to −11; 64 vs 96 mornings), HRV −2.1 % on the ln scale (−5.9 to +1.6), RHR +0.4 bpm (−0.1 to +0.9); over all years
  sleep −35 min (−41 to −28; 478 vs 543), HRV −2.6 % (−5.7 to +0.5; 80 vs 131 nights), RHR +0.2 bpm (−0.1 to +0.5; 489
  vs 556). Only the sleep difference is clear of zero; none is adjusted for the session's strain (34 of the 64 late
  finishes are swims), and a later finish before a fixed wake time shortens sleep by itself. Sleep and HRV are the
  watch's estimates (E-S214, E-S216).
  Measured on production 2026-12-10 (a query over the build-4 snapshot, 2026; the evening approximated as the day
  before's last timed finish): habitual onset median 23:56 (range 23:34 to 01:02); the clause would print on 124 of
  344 mornings (36 %), 43 of them with a session typed into Garmin by hand, whose start the owner types as the real
  time, with a few slips (his word, 2026-12-10), so those starts are read as timed; onset on weekday nights 23:58,
  on Friday and Saturday nights 00:19 (SD 42 to 47 min); a weekday/weekend split, as Leota's, flips 2 of 344
  mornings, so traen keeps one median of all nights.
- **Source:** [Leota 2025](sources/leota-2025-exercise-timing-sleep.md); E-S214, E-S216; repo measurement
- **Strength:** study (cohort, wearable; physically active adults, not athletes; WHOOP-employed co-authors); none
  (heuristic) for traen's onset window and its 14-night floor
- **Checked:** 2026-12-10, by sport-science-reviewer, for recovery-readiness (pre; PMC12000559); post, on PR 3's diff:
  Tables 1-5, the methods' habitual-onset, timing-model and RHR/HRV sentences and the limitations re-read via a
  summariser; the sums and confidence intervals are the reviewer's arithmetic on the 12-10 snapshot
- **Used in:** `traen/analytics/evening_finish.py` (`LATE_HOURS`, `ONSET_NIGHTS`, `ONSET_MIN_NIGHTS`, the dose's
  `latest` evening clause); `traen/analytics/session_analysis/context.py` (`evening_before`); the overview's `end`
  column; **Status:** current

### E-S221: Across a 2-week overload, recreational runners' 7-day nocturnal HR, RMSSD and sleep time did not change at group level
- **Claim:** 24 recreational runners (38.6 ± 6.5 y), Polar Vantage V2; 3-week baseline, 2-week overload (+80 %
  planned), 1-week recovery. Nocturnal HR 51.4 → 51.7 bpm (ES 0.10, −0.31 to 0.51); RMSSD 70 → 71 ms; sleep 7.2 → 7.1 h
  (ES −0.20, −0.60 to 0.20). 3000 m improved 1.2 %. Individual change correlated with performance change: HR r 0.44,
  RMSSD r −0.48, the vendor's HR, RMSSD and breathing composite r −0.60 (in-sample). Apparently E-S215's cohort, so
  not independent of it.
- **Source:** [Nuuttila 2025](sources/nuuttila-2025-wearable-nightly-recovery.md)
- **Strength:** study (n = 24, Polar)
- **Checked:** 2026-12-10, by sport-science-reviewer, recovery-readiness PR 1 re-review (MDPI full text via
  summariser)
- **Used in:** E-S183; **Status:** current

### E-S222: Self-reported items are read one by one and dated; prior-week running pain predicted injury
- **Claim:** within studies, subjective well-being measures responded to training load more sensitively and
  consistently than objective ones in 22 of 54, and where the two differed (46 % of studies) 85 % favoured the
  subjective; folding subscales into a total "typically resulted in reduced sensitivity" (one in five studies
  reporting both saw a change in a subscale only). In 643 amateur runners over 16 weeks, pain related to running in
  the prior 7 days was the top feature of an injury model (no pain to moderate: OR 2.3 and 2.5). So the brief prints
  each check-in's answers apart, each dated, none combined into a total or a mean, a missing day left missing
  (E-S26). The 7-day window follows Fontana's prior-week item; its length is a product heuristic. For runners not
  yet injured the model discriminated poorly (AUROC 67 %, AUPRC 8 %).
- **Source:** [Saw, Main & Gastin 2016](sources/saw-2016-subjective-objective-measures.md),
  [Fontana, Egbert & Toresdahl 2026](sources/fontana-2026-marathon-injury-prediction.md) (both from the 2026-12-10
  review's digest, which read the full texts; citations checked against PubMed); E-S26
- **Strength:** systematic review (items read apart: group-level, mostly trained athletes, before wearables); study
  (prior-week pain: one cohort, weekly surveys, injury self-reported); none for the window's length
- **Checked:** 2026-12-10, pre (4a approve, should 5); post 2026-12-10: Saw 2016 (PMC4789708, first 100,000 of
  132,398 characters, summariser) and Fontana 2026 (Europe PMC abstract; PMC13193517 Table 1, top features and ORs,
  summariser) verified.
- **Used in:** `traen/coach/items/brief.py` (`check_in_lines`, `CHECK_IN_DAYS`), `traen/interactions/store.py`
  (`answer_figure`); **Status:** current

### E-S223: The standard HRV-guided rule gates hard sessions on HRV alone, a 7-day mean against a fixed four-week band; the combined-marker trial does not
- **Claim:** Vesterinen 2016 (40 recreational runners, 4-min morning supine RMSSD, chest belt, raw RMSSD rather than
  ln): the band for the 7-day rolling mean was mean ± 0.5 SD of four weeks' RMSSD values from the preparation
  period, fixed and updated once after four weeks. Outside the band, training was low intensity or rest; hard
  sessions resumed only when the 7-day mean returned to the band's mean. Weekly session and rest-day counts were
  held. HRV alone decided, and the judged seven days were outside their reference. Nuuttila 2022 (E-S79) decided on
  three markers, twice a week. So E-S183's "HRV-guided protocols gate on HRV alone" rests on this trial and E-S80's
  pool, not on E-S79; this answers E-S217's open question for this trial.
- **Source:** [Vesterinen 2016](sources/vesterinen-2016-hrv-guided-training.md); E-S79, E-S80
- **Strength:** study (RCT, n = 40, recreational runners, morning chest strap)
- **Checked:** 2026-12-10, by sport-science-reviewer, for the training-evidence skill pre review (accepted
  manuscript, the methods' HRV passage)
- **Used in:** E-S183 (its citation); E-S252 (the band's multiple across the trials);
  `plugins/traen/skills/training-evidence/references/recovery-readiness.md` (the HRV rule's description);
  **Status:** current

### E-S224: HR drift at a fixed speed was not significantly related to the loss of LT1 speed; HR at fixed power steps tracked the loss of VT1 power
- **Claim:** after 90 min at 90 % of LT1 speed (fixed, treadmill), LT1 speed fell 5.3-5.8 %; the change in HR was the
  strongest marker after DFA-a1 (r = 0.463) but not significant (r = −0.316, p = 0.083, n = 31: a trend too small a
  study to confirm). HR at fixed power steps before and after about 2.5 h tracked the loss of VT1 power (r_rm −0.76,
  95 % CI −0.87 to −0.58). Neither of these two tested free-paced field decoupling or proposed a cut-off. Two others read
  it in a marathon (35-40 km against 5-10 km): in 82,303 recreational runners the third with the least (ratio under 1.1)
  finished in 217.3 ± 33.1 min and the third with the most (1.2 or more) in 238.5 ± 30.7 min (Smyth 2022); in 17 runners
  neither its size (r = −0.058, p = 0.826) nor its onset (r = −0.067, p = 0.798) went with marathon speed, nor its size
  with the losses measured after 90 min in the laboratory (Hunter 2025). It came mostly from slowing down, not from a
  rising heart rate, so its link with finish time is partly built in. The 1.1 and 1.2 sort groups; no cut-off is validated
  for one person.
- **Source:** [Nuuttila 2025](sources/nuuttila-2025-durability-lt1-speed.md),
  [Rothschild 2025](sources/rothschild-2025-decoupling-durability-vt1.md),
  [Smyth 2022](sources/smyth-2022-marathon-decoupling.md),
  [Hunter 2025](sources/hunter-2025-durability-marathoners.md)
- **Strength:** studies (31 recreational runners; 51 trained cyclists; 82,303 marathon runners, observational; 17
  marathoners)
- **Checked:** 2026-12-10, by sport-science-reviewer, for item 1 / D239 (pre); the citations and abstracts checked
  against PubMed (PMID 39384626, 40402269) while D239 was built; 2026-12-11, by sport-science-reviewer (post; Nuuttila
  full text); 2026-12-30, by sport-science-reviewer, the training-evidence themes (Hunter full text; Smyth abstract and
  methods)
- **Used in:** `traen/transformers/domain_classifier.py` (`DECOUPLING_MIN_PAIRS_PER_HALF`: no drift strain
  label, no decoupling leg; `_compute_strain` and `traen/analytics/execution_flags.py` `_MIN_ADVERSE_SESSIONS`
  point to it); **Status:** current

### E-S225: HR drift grows with duration and dehydration: about 2.5-5 % half-to-half at 2 h
- **Claim:** 10 trained cyclists, 2 h at 70 % of VO2max at 22 °C: HR rose 10 % from minute 20 to 120 with no fluid
  (2.9 % of body mass lost) and 5 % with full replacement (Hamilton 1991); on a linear rise about 5 % and 2.5 %
  half-to-half. HR rose 5.5-5.9 % from minute 15 to 90 at a fixed running speed (Nuuttila 2025), about 2.8 %
  half-to-half. The halving is the reviewer's arithmetic.
- **Source:** [Hamilton 1991](sources/hamilton-1991-fluid-cardiovascular-drift.md),
  [Nuuttila 2025](sources/nuuttila-2025-durability-lt1-speed.md); arithmetic
- **Strength:** study; arithmetic (the halving)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D239 (pre); 2026-12-11, by sport-science-reviewer (post:
  the 2-h figure re-sourced to Hamilton 1991, whose with-fluid arm is half the no-fluid one)
- **Used in:** D239's argument for retiring the drift label and the overreach leg, stated once at
  `traen/transformers/domain_classifier.py` (`DECOUPLING_MIN_PAIRS_PER_HALF`; `_compute_strain` and
  `traen/analytics/execution_flags.py` `_MIN_ADVERSE_SESSIONS` point to it); **Status:** current

### E-S226: Rest breaks lower cardiovascular drift
- **Claim:** 3 × 10 min at 60 % of VO2max with 5-min passive rests, against 30 min continuous: HR 135.2 against
  140.1 bpm, stroke volume 144.5 against 138.9 mL, the same cardiac output. A decoupling figure read across stops
  reads low.
- **Source:** [Colakoglu 2018](sources/colakoglu-2018-intermittent-cv-drift.md)
- **Strength:** study (7 trained male cyclists)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D239 (pre); the citation and abstract checked against
  PubMed (PMID 30223593) while D239 was built
- **Used in:** D239 A's read-back (figures whose work window crosses a stop of 5 min or more);
  `traen/transformers/bout_detector.py` (`_steady`: a stop splits no steady session); **Status:** current

### E-S227: The decoupling cool-down tail rule has no source
- **Claim:** a trailing 60 s mean below 85 % of the work's median output, a 20 min cap and the HR condition (the
  tail's mean HR at least 3 bpm below the 10 min before it, since output falling at held HR is decoupling itself,
  E-S160, and a late fade whose HR eases by less is kept) are product heuristics. No automatic cool-down rule exists
  (Friel and House exclude it by hand, E-S186); Coggan's L1 (< 55 % of FTP) would strip the last 20 min of a recovery
  ride held wholly in L1, so the line is relative to the session's own median. Measured 2026-12-11 by a read-only dry
  run (commit 80e42c4, before the 3 bpm margin and the climbing rule) on the owner's production history since
  2024-01-01 (423 runs, 449 rides), at 0.80, 0.85 and 0.90: runs identical at all three (7 gain a figure, from D239's
  merge); rides 23, 24 and 25 change. At 0.85 the six 60-min indoor recovery rides since October that stored 4.3-8.3 %
  read 0.2-3.5 %, the 2-h rides at the same power 2.7-3.2 % read -1.3 to 2.4 %, four rides lose their figure (too
  short once the tail goes). At 0.80 up to 2.6 points of cool-down stay in (a ride 5.8 against 3.2); at 0.90 one ride
  moves 3.9 points more (2.4 to -1.5), the line cutting into its main set. Three winter rides whose output per beat
  rose through the ride read -6.5 to -10.1 % at every fraction (a figure; no flag reads it, E-S224). The report counts
  figures, not the seconds dropped. The final code's dry run (commit 2d7d261, the 3 bpm margin and the climbing rule
  in) left every figure as at 0.85, rides and runs alike.
- **Source:** none; [Coggan nd](sources/coggan-nd-power-training-levels.md) for the alternative weighed
- **Strength:** none (heuristic; measured on one athlete's history)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D239 (pre); 2026-12-11, the dry runs above (orchestrator)
- **Used in:** `traen/transformers/garmin.py` (`decoupling_tail`, `DECOUPLING_TAIL_FRACTION`,
  `DECOUPLING_TAIL_WINDOW_S`, `DECOUPLING_MAX_TAIL_S`, `DECOUPLING_TAIL_HR_LOOKBACK_S`,
  `DECOUPLING_TAIL_HR_DROP_BPM`); **Status:** current

### E-S228: Previous injury is the most replicated running-injury risk factor; 12 months is the studies' convention
- **Claim:** a previous injury in the last 12 months was the main risk factor in 5 of 8 cohorts, with no pooling
  possible (Saragiotto 2014); strong to moderate evidence across 15 longitudinal studies (van der Worp 2015). Time
  since the injury conflicts: one more than 12 months before raised risk in 417 women (HR 1.88, 1.03-3.45; van der
  Worp 2016), while a cross-sectional race survey found only injuries 0-3 months old did (OR 3.95; 4-12 months
  dropped; Leppe 2018). The often-quoted HR 2.7 (Hägglund 2006) is elite male football, any injury in the next season,
  not running. The 365 days are the studies' convention, not a cut-off they tested.
- **Source:** [Saragiotto 2014](sources/saragiotto-2014-running-injury-risk-factors.md),
  [van der Worp 2015](sources/van-der-worp-2015-runner-risk-sex.md),
  [van der Worp 2016](sources/van-der-worp-2016-marikenloop-women.md),
  [Leppe 2018](sources/leppe-2018-recent-vs-old-injury.md),
  [Hägglund 2006](sources/hagglund-2006-previous-injury-football.md)
- **Strength:** systematic review (abstracts)
- **Checked:** 2026-12-10, by sport-science-reviewer, for injury and durability item 2 (pre); 2026-12-11, items 2 and
  3 (post; van der Worp 2015's findings corrected)
- **Used in:** `traen/coach/items/brief.py` (`closed_injuries`, `CLOSED_INJURY_DAYS`; WORKLOG D242); **Status:** current

### E-S229: A resolved injury stays in the brief for 365 days from closed_on, with the running since derived
- **Claim:** `closed_on` (the last day with symptoms, included) anchors the window, inclusive at both ends. The count,
  first, longest and last run after it are derived from the recordings, by the athlete's day; a run on `closed_on`
  is a day with symptoms, not "since". No return day is stored, so the first run after closing stands in for it:
  in football cohorts the risk of a subsequent injury was highest on return and fell over weeks (recurrence 2-9 % in
  the first match back, raised for 15 weeks, Orchard 2020; after acute hamstring and adductor injuries raised for
  about 12 and 4 weeks, after an overuse calf injury peaking about 3 weeks after return, Zhang 2026). No running
  cohort has measured that course. The runs during the injury print when its onset is a date, a count from the
  recordings. An injury closed earlier is named on one line by site and day, with no running derived (E-S228: one
  more than 12 months before still counted in one cohort). The construct is the repository's.
- **Source:** [Orchard 2020](sources/orchard-2020-muscle-strain-recurrence-window.md),
  [Zhang 2026](sources/zhang-2026-subsequent-injury-after-return.md); E-S228
- **Strength:** study (cohorts, football, abstracts); none (the construct)
- **Checked:** 2026-12-10, by sport-science-reviewer, for injury and durability item 2 (pre); 2026-12-11, by
  sport-science-reviewer, items 2 and 3 (post; the return claim re-sourced)
- **Used in:** `traen/coach/items/brief.py` (`closed_injuries`, `_since`; WORKLOG D242); **Status:** current

### E-S230: Frandsen in absolute terms: about 2 overuse injuries per 1,000 runs, roughly 3 after a 10-100 % spike, 4-5 after one over 100 %
- **Claim:** 1,311 overuse injuries over 588,071 runs is 2.2 per 1,000; from the 30.5 % injured by 200 runs, 1.8, or
  2.0 allowing for the competing traumatic injuries (the paper estimates incidence by Aalen-Johansen; its Figure 2
  caption says "200 km" where the text says sessions). With the hazard ratios against runs at most 10 % above the
  30-day longest (1.64, 1.52; 2.28 over 100 %): roughly 3 and 4-5 per 1,000. Of the 1,311, 1,117 (85 %) followed
  runs at most 10 % above, 161 (12 %) spikes and 33 runs with no run in the 30 days before (no reference: HRR 0.80,
  0.40-1.61). Traumatic injuries rose too (HRR 1.56, 1.63, 1.79, the last not significant). Time to first
  injury; runners with a problem at the start excluded; sessions per category not reported. The arithmetic is the
  repository's. Narrows E-S07.
- **Source:** [Frandsen et al. 2025](sources/frandsen-2025-running-session-spikes.md)
- **Strength:** study (cohort counts); none (the arithmetic)
- **Checked:** 2026-12-10, by sport-science-reviewer, for injury and durability item 3 (pre; PMC full text re-read);
  2026-12-11, items 2 and 3 (post)
- **Used in:** `traen/analytics/audit/ramp.py` (`_FRANDSEN`, `_FRANDSEN_SEVERE`, `_SOURCE`; WORKLOG D243);
  `tests/traen/test_audit_ramp.py` (the counts pinned); **Status:** current

### E-S231: No minutes floor marks a return from a break
- **Claim:** the 30-minute weekly floor ("treat progression as return-from-break") and the 90-day note ("treat every
  planned run as a return") had no source and were removed (WORKLOG D243). One run a week or fewer, or under 25 km in
  the greatest week of the past 3 months, went with more injuries by 1,000 km (Abrahamson 2025, unadjusted), which
  sets no minutes line. The 28-day average prints for every
  sport (the ramp's `baseline_weekly_minutes_28d`, and on a week after today `executed_weekly_minutes_28d` as of
  today); with no run in the 30 days the spike's info names the last run on record, at any age the history read holds.
- **Source:** [Abrahamson 2025](sources/abrahamson-2025-garmin-runsafe-training.md); E-S230
- **Strength:** none
- **Checked:** 2026-12-10, by sport-science-reviewer, for injury and durability item 3 (pre); 2026-12-11, items 2 and
  3 (post)
- **Used in:** `traen/analytics/audit/ramp.py` (`_no_reference`), `traen/analytics/audit/baselines.py`
  (`SportBaselines.last_day`); **Status:** current

### E-S232: Runs per week is exposure, with no threshold
- **Claim:** at 1,000 km, 71.8 % of runners were injured at one run a week or fewer, 66.8 % at 2 (not significant
  against one or fewer), 59.9 % at 3, 51.4 % at 4, 48.8 % at 5, 43.3 % at 6, 24.7 % at 7 and 41.7 % at more than 7
  (Abrahamson 2025, 7,391 Garmin runners). Frequency was self-reported for the 3 months before inclusion, and the
  figures are unadjusted (no covariates, previous injury included). traen shows the count beside the minutes, each
  recording one run, and no line.
- **Source:** [Abrahamson 2025](sources/abrahamson-2025-garmin-runsafe-training.md)
- **Strength:** study (cohort; PMC full text)
- **Checked:** 2026-12-10, by sport-science-reviewer, for injury and durability item 3 (pre); 2026-12-11, by
  sport-science-reviewer, items 2 and 3 (post; Table 2 re-read by the orchestrator)
- **Used in:** `traen/coach/block.py` (the weeks' `runs` column; WORKLOG D243); **Status:** current

### E-S233: In one crossover study a plated race shoe lowered heart rate at a given speed by about 5 bpm, so a run's numbers read the shoe too
- **Claim:** 30 recreational runners on a treadmill at 10.8 and 12.6 km/h ran with HR 4.75 and 5.43 bpm lower, and
  oxygen uptake 1.7 and 1.9 ml/kg/min lower, in a carbon-plated PEBA shoe than in two trainers (Wang 2026); across 14
  crossover trials plated shoes lowered metabolic demand by about 2-3 % (Kobayashi 2025, moderate certainty). A run's
  HR at pace and EF therefore carry the shoe as well as the runner (E-S36, E-S87); a within-run ratio such as
  decoupling is not shown to. So traen serves each
  run's shoe beside its numbers. A shoe's distance is served as a figure: no source here sets a retirement distance,
  and the one link between plated shoes and bone stress injury is five cases (E-S52), so no rule reads it and the
  brief carries no shoe.
- **Source:** [Wang 2026](sources/wang-2026-aft-economy-heart-rate.md),
  [Kobayashi 2025](sources/kobayashi-2025-carbon-plate-metabolic-meta.md); E-S45, E-S52
- **Strength:** study (crossover; meta-analysis; abstracts); none (serving the shoe)
- **Checked:** 2026-12-11, by the orchestrator (both PubMed records), for injury and durability item 4; by
  sport-science-reviewer (post review: one study's 5 bpm; decoupling out of the claim)
- **Used in:** `traen/analytics/training_query/snapshot.py` (`_shoe_rows`), `traen/analytics/activity_view.py`
  (`_run_shoe`; WORKLOG D244); **Status:** current

### E-S234: Strength keeps or fades by the load lifted over weeks, so the sets are served as rows across sessions
- **Claim:** tendon stiffness adapts to high loads (SMD 0.90 above about 70 % of maximum against 0.04 below, 5
  interventions; Bohm 2015, 27 studies, healthy adults aged 18-50; 12 weeks or more 0.91 against 0.81, p = 0.7); a
  later meta-analysis found a moderate rise below 70 % too (SMD 0.74, 5 groups, not significantly under 0.86 above)
  and a split by tendon strain, about 5 % against 3 % (Lazarczuk 2022, 61 studies). Strength gained was kept through
  the first 13 weeks of a competition period with one maintenance session a week, after 12 weeks of heavy work twice
  a week (Rønnestad 2010, 6 cyclists a group), and kept up to 32 weeks at one session a week while the relative load
  held (Spiering 2021, narrative, general populations). So what matters is the load
  and its course over weeks, which one session's view cannot show: traen serves each logged set as a row
  (`query_training_data`'s `strength_sets`) beside its planned set, a set logged as prescribed taking the plan's
  exact values. No rule reads it.
- **Source:** [Bohm 2015](sources/bohm-2015-tendon-loading-meta.md),
  [Lazarczuk 2022](sources/lazarczuk-2022-tendon-loading-meta.md), [Rønnestad 2010](sources/ronnestad-2010-in-season-strength-maintenance.md),
  [Spiering 2021](sources/spiering-2021-minimal-maintenance-dose.md)
- **Strength:** study (meta-analysis; controlled trial; narrative review; abstracts); none (serving the sets)
- **Checked:** 2026-12-11, by the orchestrator (the PubMed records; Bohm's and Lazarczuk's subgroups in the PMC
  full texts), for injury and durability item 5; by sport-science-reviewer (post review)
- **Used in:** `traen/analytics/training_query/snapshot.py` (`_strength_rows`; WORKLOG D257); **Status:** current

### E-S235: The running-problem question's words, and a man's signs of low energy availability, are flag words
- **Claim:** the Garmin-RUNSAFE baseline asked about running-related problems as "pain, ache, stiffness, swelling,
  instability/giving way, locking, or other complaints"; among 6,861 Garmin runners of whom 54 % said yes, runners of
  normal weight were injured by 1,000 km in 67.4 % with a problem against 43.4 % without (Lindman 2025, unadjusted).
  Weekly problem questions found far more overuse problems than time-loss registration (Clarsen 2013). In men, low
  energy availability may lower libido and testosterone, and weight can stay stable (Melin 2019; Mountjoy 2023,
  E-S27). So `list_interactions`' health flag reads "ache", "tender", a joint giving way, giving out, unstable or
  locking, "morning stiffness" and a joint or tendon named stiff, and its energy flag lower libido and fewer morning
  erections, in English and Danish. "Ache", "giving way", instability and locking come from the question; "tender"
  from localized bone tenderness, the cardinal sign of bone stress injury (Hoenig 2022), and pain on palpation, the
  most accurate Achilles test (Hutchison 2013, 21 people); "morning stiffness" from a narrative review that names it a
  useful Achilles sign (Knapik 2020; Hutchison did not retain it); low sex drive and fewer morning erections from
  LEAM-Q (Lundy 2022: of 310 male athletes, the sex-drive section, morning erections included, was the one that
  separated LEA cases from controls). "Sore", "stiff" alone and an ache of the big muscles after a session stay out,
  since training talk uses them for ordinary soreness (a vocabulary choice, no source). A flag points at the words; it
  is no finding.
- **Source:** [Lindman 2025](sources/lindman-2025-running-problems-bmi.md),
  [Clarsen 2013](https://doi.org/10.1136/bjsports-2012-091524) (abstract, PMID 23038786),
  [Melin 2019](sources/melin-2019-energy-availability-athletics.md), [Mountjoy 2023](sources/mountjoy-2023-ioc-reds.md),
  [Hoenig 2022](sources/hoenig-2022-bone-stress-injuries.md),
  [Hutchison 2013](sources/hutchison-2013-achilles-clinical-tests.md),
  [Knapik 2020](sources/knapik-2020-achilles-tendinopathy.md), [Lundy 2022](sources/lundy-2022-leam-q.md)
- **Strength:** study (cohort; questionnaire validation; reviews); none (the word choice)
- **Checked:** 2026-12-11, by the orchestrator (PubMed records; Lindman's, Hoenig's and Lundy's PMC full texts), for
  injury and durability item 6; by sport-science-reviewer (post review: each word's source)
- **Used in:** `traen/interactions/health_words.py` (`INJURY_TERMS`, `ENERGY_PHRASES`),
  `traen/interactions/athlete_input.py` (`DANISH_HEALTH_WORDS`, `HEALTH_PHRASES`, `DANISH_ENERGY_PHRASES`,
  `TRAINING_TALK`; WORKLOG D258); **Status:** current

### E-S240: Below VT1 the acute autonomic cost is small even at 120 min; work above VT1 delays recovery alike at threshold and in intervals
- **Claim:** In highly trained runners, HRV returned within 5-10 min after 60 or 120 min below VT1. Sessions at
  threshold (30 min between VT1 and VT2, 2.7 mM) and above VT2 (6x3 min) delayed it by the same amount, about 30 min.
  In trained men recovery after intervals took >= 90 min. Only one below-VT1 intensity was tested.
- **Source:** [Seiler 2007](sources/seiler-2007-autonomic-recovery-intensity.md); E-S205, E-S22
- **Strength:** study (9 highly trained, 8 trained men; abstract)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D246 and (a) (pre)
- **Used in:** `traen/analytics/execution.py` (`_zone_discipline_score`, the steady score one-sided on an easy target,
  WORKLOG D246); `traen/plan/validation.py` (`_QUALITY_BY_SPORT`: run and bike tempo are quality, never spaced as
  hard, WORKLOG D255(a)); `traen/coach/week_sports.py` (the module docstring: easy-day control read per intent);
  **Status:** current; qualifies E-S22

### E-S241: After about 2 h, power at the first threshold falls and the HR at it rises
- **Claim:** After 2 h at 90 % of VT1 power, VT1 power fell from 217 to 196 W (lactate threshold 212 to 190 W). HR at
  VT1 rose from 142 to 151 bpm. After 150 min of moderate cycling, VT1 power fell from 211 to 198 W (13 well-trained
  cyclists and triathletes). So late in a long ride, power minutes zoned on rested thresholds read low. HR above a
  rested-LTHR line overstates the domain only in part.
- **Source:** [Stevenson 2022](sources/stevenson-2022-prolonged-cycling-vt1.md),
  [Hamilton 2024](sources/hamilton-2024-durability-vt1.md); E-S65
- **Strength:** studies (14 and 13 trained cyclists and triathletes; abstracts)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D245 and D250 (pre); Hamilton 2024's authors, title and
  numbers checked against its abstract (Europe PMC, PMID 38546844) the same day, by the build agent
- **Used in:** `traen/analytics/intensity_done.py` (the module docstring's basis paragraph), `traen/coach/week_sports.py`
  (`LEGEND`), `traen/coach/dose.py` (`INTENSITY_DONE_RULE`), WORKLOG D245, D250; **Status:** current; extends E-S206

### E-S242: HR time in zone reads short hard work lower than output does
- **Claim:** Runners: zone 2 17.0 % by HR vs 5.3 % by speed; zone 3 3.4 % vs 14.7 %. Cyclists: zone 2 8.8 % by HR vs
  9.0 % by power; zone 3 4.4 % vs 11.5 %; zone 1 86.8 % vs 79.5 %. RPE zones (1-4, 5-6, 7-10) read 44.9 / 29.9 /
  25.2 %.
- **Source:** [Bellinger 2020](sources/bellinger-2020-tid-quantification-runners.md),
  [Sanders 2017](sources/sanders-2017-tid-objective-subjective.md)
- **Strength:** study (14 highly trained runners; 15 road cyclists; abstracts)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D245 (pre)
- **Used in:** the lag clause: `traen/analytics/intensity_done.py` (the module docstring), `traen/coach/dose.py`
  (`INTENSITY_DONE_RULE`), `traen/coach/week_sports.py` (`LEGEND`), WORKLOG D245; **Status:** current; extends E-S188

### E-S243: LT1 lies between the talk test's last comfortable and equivocal stages
- **Claim:** The last positive stage's workload, VO2 and HR did not differ from VT1 (systematic review, mostly cardiac
  patients). In highly trained cyclists the equivocal stage matched VT (148 vs 150 bpm) and the negative stage matched
  the RCT. In active adults the equivocal stage was "higher intensity" training. Errors lean toward passing above VT.
- **Source:** [Vieira 2022](sources/vieira-2022-talk-test-systematic-review.md),
  [Rodríguez-Marroyo 2013](sources/rodriguez-marroyo-2013-talk-test-cyclists.md),
  [Woltmann 2015](sources/woltmann-2015-talk-test-intensity.md), [Foster 2008](sources/foster-2008-talk-test-marker.md)
- **Strength:** systematic review (clinical); studies (abstracts)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D254 and D247 (pre)
- **Used in:** `traen/analytics/threshold_state/config.py` (`TALK_TEST_RULE`, served as `test_review`'s refusal for
  `lt1_power_talk` / `lt1_pace_talk`, WORKLOG D254), `traen/analytics/threshold_state/actions.py`
  (`merge_due_retests`: the talk retest's rationale), `traen/analytics/threshold_state/view.py` (`stage mean HR`);
  **Status:** current

### E-S244: A DFA-alpha1 LT1 agrees with VT1 at group level only, and reads low when fatigued
- **Claim:** In 56 sub-elite cyclists, VT1 vs HRVT1 limits of agreement were -39 to +27 bpm and -118 to +83 W. In 14
  runners the bias was -0.9 bpm (-12 to +10.5) fresh and -12.3 bpm (-30 to +6) on a second ramp.
- **Source:** [Cassirame 2025](sources/cassirame-2025-dfa-a1-cyclists.md),
  [Van Hooren 2025](sources/van-hooren-2025-dfa-a1-fatigue.md)
- **Strength:** study (abstracts)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D253 (pre)
- **Used in:** `traen/analytics/threshold_state/config.py` (`SUBMAX_MODEL_PROTOCOLS`), `declare.py`
  (`record_declared_candidate`: a DFA-alpha1 result enters as a submaximal model's reading, provisional, setting no
  zone; WORKLOG D253), `actions.py` (`retest_protocol` never names it); **Status:** current

### E-S245: LT1 power rose as much as LT2 power in amateur cyclists
- **Claim:** Over 11 weeks (8.7 h a week), the control group's LT1 power rose from 216 to 238 W and its LT2 power from
  290 to 318 W, both about +10 %. No source supports a longer LT1 staleness band.
- **Source:** [de Lange 2025](sources/de-lange-2025-taper-lt1-lt2.md)
- **Strength:** study (15 male cyclists; abstract)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D252 (pre)
- **Used in:** `traen/analytics/threshold_state/config.py` (`STALENESS_BANDS`, the LT1 rows at 42/98/168 d, WORKLOG
  D252); **Status:** current; supersedes E-S16's LT1 clause

### E-S246: An earlier result is a change, not a disagreement
- **Claim:** A gap between a later lab or protocol result and an earlier one is reported as a change and caps
  confidence at moderate; only a result dated on or after the selected one can make it major. traen's MDC (SEM x 1.96
  x sqrt2) is the bar for real change. Thresholds move within weeks (E-S140, E-S245). HR at threshold has an MDC of
  about 15 bpm (E-S135).
- **Source:** none for the rule; E-S133, E-S135, E-S140, E-S245
- **Strength:** method definition (MDC); none (rule)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D251 (pre)
- **Used in:** `traen/analytics/threshold_state/selector.py` (`_disagreement_against`, `_a_change`, WORKLOG D251;
  a result under `MIN_SEPARATION_DAYS` before the selected one is one fitness measured twice and keeps the bands);
  **Status:** current; resolves E-S181's parked note

### E-S247: CR10 >= 7 sits above the second threshold for most people; 6 sits at or below it
- **Claim:** Trained cyclists: CR10 at VT 4.1 ± 1.4, at the RCT 7.2 ± 1.0. 6,311 lab tests: LT2 at Borg 15 [14-16],
  4 mM at 16 [15-17]; Borg 15 "hard" ≈ Foster CR10 5, Borg 17 "very hard" ≈ CR10 7. RPE zone 3 = 7-10. So an authored
  >= 7 is hard, and 6 reads Coggan L4, not L5. The >= 10 min bar has no source.
- **Source:** [Rodríguez-Marroyo 2013](sources/rodriguez-marroyo-2013-talk-test-cyclists.md),
  [Grummt 2024](sources/grummt-2024-rpe-lactate-thresholds.md),
  [Sanders 2017](sources/sanders-2017-tid-objective-subjective.md); E-S37, E-S128, E-S129
- **Strength:** study (abstracts); none (10 min)
- **Checked:** 2026-12-10, by sport-science-reviewer, for D255 and (b) (pre)
- **Used in:** `traen/analytics/prescription/analysis.py` (`HARD_AUTHORED_RPE`, `_authored_hard`, WORKLOG D255; the
  10 min is `HARD_HIGH_MINUTES`), `traen/rpe.py` (`VO2MAX_ABOVE_RPE`, `bout_level`); **Status:** current; narrows
  E-S128

### E-S248: Retest cadences and the lookback notice are engineering choices
- **Claim:** An LTHR retest once aging (> 182 d), an LT1 retest once stale, and a notice 30 days before a selected
  anchor leaves the 365-day lookback. No trial compares retest frequencies. LTHR is stable within a season (E-S133),
  but no study measured it across a break.
- **Source:** none; E-S16, E-S133
- **Strength:** none
- **Checked:** 2026-12-10, by sport-science-reviewer, for D252 (pre)
- **Used in:** `traen/analytics/threshold_state/actions.py` (`_due_retests`, `merge_due_retests`),
  `config.py` (`RETEST_PROTOCOLS`, `LOOKBACK_NOTICE_DAYS`), WORKLOG D252; **Status:** current

### E-S249: Swimming 5 % below critical speed holds a lactate steady state in the heavy domain; at critical speed it is severe
- **Claim:** 9 competitive male swimmers, critical speed from the slope of four all-out swims (100, 200, 400, 800 m).
  At 0.95 of it, lactate, VO2 and RPE stayed stable (end 3.8 ± 1.9 mmol/L, 87 ± 14 % of peak VO2, RPE 4.7 ± 1.3;
  48.9 ± 14.1 min to exhaustion): heavy. At critical speed, 24.3 ± 7.7 min, VO2 reaching 95 % of peak; at 1.05 of it,
  8.6 ± 3.1 min: severe. 10 × 400 m at critical speed with 40 s rests held lactate steady while RPE rose. With MLSS
  at about 0.95 of CSS (E-S43), 0.90-0.95 of CSS is heavy work below MLSS (traen's swim Tempo, mid) and 0.95-1.02
  spans MLSS to CSS and just above (Threshold, hard). The 0.90 bound between Endurance and Tempo sits at a group's
  first lactate threshold (E-S250); neither study used traen's 400-and-200 CSS.
- **Source:** [Dekerle 2010](sources/dekerle-2010-cs-swimming-domains.md); E-S43
- **Strength:** study (9 competitive male swimmers; abstract)
- **Checked:** 2026-12-10, by the build agent from the abstract (PubMed and Europe PMC, PMID 19577514), for the
  sport-science-reviewer's post review of D256; 2026-12-11, by sport-science-reviewer (post): abstract re-read on
  Europe PMC, every number matches
- **Used in:** `traen/zone_defaults.py` (`SWIM_PACE_DEFAULTS`, `ZONE_RANKS`' Tempo), `traen/intensity_domains.py` (the
  swim Tempo row, mid), `traen/schemas/plan_vocabulary.py` (swim `aerobic_endurance` accepts tempo),
  `traen/analytics/prescription/analysis.py` (`_effective`: that set reads quality), WORKLOG D256;
  **Status:** current; refines E-S43's zone mapping

### E-S250: Swimming's first lactate threshold sits at about 0.89 of critical speed; 0.90-0.95 of CSS is the heavy domain
- **Claim:** 13 swimmers: the speeds at the lactate threshold (moderate-heavy boundary), the lactate turn point
  (heavy-severe) and maximal aerobic speed were predicted at 89, 98 and 104 % of critical speed from a 3-min all-out
  test (regression through origin); step test and 3MT agreed (LT 1.21 ± 0.06 m/s both, r = 0.92; LTP 1.33 ± 0.07 m/s,
  r = 0.90). A 2026 systematic review of 26 swimming studies supports a three-zone model (aerobic threshold about
  1 mmol/L, near GET; anaerobic threshold 3-6 mmol/L, near RCP), MLSS and CS generally in zone 3 or at the 2/3
  boundary, and boundaries athlete- and method-dependent. So 0.90-0.95 of CSS is zone 2, heavy work above the first
  threshold, not easy; traen's Endurance/Tempo bound at 0.90 sits at the group LT. CS here is the 3MT's, not a
  400-and-200 CSS.
- **Source:** [Piatrikova 2020](sources/piatrikova-2020-swim-intensity-domains.md),
  [Iturralde-Stokman 2026](sources/iturralde-stokman-2026-swim-intensity-zones-review.md); E-S43, E-S249, E-S240
- **Strength:** study (13 swimmers; abstract); systematic review (26 studies, no meta-analysis)
- **Checked:** 2026-12-11, by sport-science-reviewer, for D256 (post, fix round)
- **Used in:** `traen/zone_defaults.py` (`SWIM_PACE_DEFAULTS`: Endurance/Tempo at 0.90),
  `traen/analytics/prescription/analysis.py` (`_effective`: a swim aerobic_endurance reading tempo is quality), WORKLOG
  D256; **Status:** current; refines E-S249

### E-S251: A stored link completes a planned session within 7 days of its day, a named heuristic
- **Claim:** an activity's stored link completes the session it names when the activity's athlete day is within 7 days
  of the session's day; further off, the link dangles and the activity is read as unlinked. No source defines a day
  window for when a planned session counts as done: adherence studies count sessions completed per period. The writers
  link at most a day off and inside the ISO week (the sync's DATE_SHIFTED; a tick on the session's own day;
  `log_activity` names none), so the reach only stops a stale link (a session moved after its activity linked) from
  completing it. Seven days is one microcycle and OSTRC's participation window (E-S125), the nearest anchor.
- **Source:** [Clarsen 2020](sources/clarsen-2020-ostrc-update.md) (the 7-day window only)
- **Strength:** none (product heuristic)
- **Checked:** 2026-12-12, by sport-science-reviewer, for the D263 post review (search snippets only; no day-window
  source found)
- **Used in:** `traen/plan/completion.py` (`OFF_DAY_REACH`, `completions`, `completions_between`),
  `traen/interactions/schedule.py` (`asked_today`'s reach); **Status:** current

### E-S252: One of the two commonest HRV-guided rules (3 of 8 trials each in Manresa-Rocamora 2021) judges a 7-day mean against ±0.5 × the athlete's day-to-day spread; the 0.5 has no outcome derivation
- **Claim:** the HRV-guided trials and guidance that use the 0.5 read a mean of rMSSD, mostly ln and over 7 days
  (rolling or weekly), against a band of 0.5 × the athlete's day-to-day SD or CV around a baseline of daily values.
  Plews 2012 (2 elite triathletes): 0.5 × the CV of Ln rMSSD over the first two weeks, on the 7-day rolling mean. Plews
  2017 (4 world-champion rowers): 0.5 × the CV of the first, light week, on Monday-Sunday means. Vesterinen 2016
  (E-S223): mean ± 0.5 SD of four weeks' raw RMSSD, fixed, updated once. Javaloyes 2019 (17 well-trained cyclists): mean
  ± 0.5 SD of ln rMSSD over 4 baseline weeks, updated after four weeks. Casanova-Lizón 2025 (70 sedentary adults,
  morning smartphone PPG): the 7-day rolling Ln rMSSD against mean ± 0.5 SD after a 2-week baseline. AIS 2023
  (practitioner guideline): SWC = within-athlete CV × 0.5 around a rolling 60-day mean, with 7-day rolling averages
  assessed against it. Nuuttila 2022 (E-S79) reads no 7-day mean: a 3-night nocturnal wrist mean ("3-d HRV"), judged
  Monday and Thursday against a rolling 4-week mean ± 0.5 SD (Methods; 0.5 × CV in the Fig. 5 caption). 0.5 × SD of ln
  equals Plews's 0.5 × CV of ln rMSSD. The multiple is a convention: AIS 2023 takes it because, unlike for performance,
  "the same accuracy cannot occur" for HR and HRV; Plews cites Hopkins 2009 for the 0.5; Hopkins sets 0.3 × CV for
  performance (Buchheit 2014). Buchheit 2014 lists 0.5 and 1 × CV in use; Manresa-Rocamora 2021 found 3 of 8 trials on
  ±0.5 SD and 3 on a single day against mean − 1 SD, which is superior unclear; Schaffarczyk & Sperlich 2026 find no
  consensus on reference values; no trial compared band widths. traen's band differs in three ways: median and 1.4826 ×
  MAD for mean and SD; a reference that rolls and ends 7 nights back (E-S217); overnight wrist HRV, which only Nuuttila
  2022 used.
- **Source:** [Plews 2012](sources/plews-2012-hrv-elite-triathletes-case.md),
  [Plews 2017](sources/plews-2017-hrv-world-champion-rowers.md),
  [Vesterinen 2016](sources/vesterinen-2016-hrv-guided-training.md),
  [Javaloyes 2019](sources/javaloyes-2019-hrv-guided-cycling.md),
  [Nuuttila 2022](sources/nuuttila-2022-individualized-endurance-training.md),
  [Casanova-Lizón 2025](sources/casanova-lizon-2025-hrv-app-sedentary.md),
  [Bellenger 2023 (AIS)](sources/bellenger-2023-ais-hrv-guidelines.md),
  [Buchheit 2014](sources/buchheit-2014-hr-monitoring-rome.md),
  [Manresa-Rocamora 2021](sources/manresa-rocamora-2021-hrv-guided-meta.md),
  [Schaffarczyk & Sperlich 2026](sources/schaffarczyk-2026-hrv-guided-swot.md); E-S79, E-S223
- **Strength:** method definition (RCTs and controlled trials: Vesterinen 2016, Javaloyes 2019, Nuuttila 2022,
  Casanova-Lizón 2025; case reports: Plews 2012, 2017); practitioner (AIS 2023); none for the multiple itself
- **Checked:** 2026-12-12, by sport-science-reviewer, pre review of
  `research/investigations/2026-12-11-shown-numbers-noise` (through a summariser; Plews 2012 through the thesis
  chapter); 2026-12-12, by the HRV-word build (D273): every PMID on PubMed, AIS 2023 in full, Casanova-Lizón 2025 and
  Schaffarczyk 2026 at PMC, Buchheit 2014's multiples at PMC; the methods of Plews 2012, Plews 2017 and Javaloyes
  2019 not re-read (abstracts only); 2026-12-12, sport-science-reviewer, D273 post: Plews 2012 methods (AUT thesis
  ch. 3 and 8), Javaloyes 2019 methods (UMH thesis), Nuuttila 2022 at PMC
- **Used in:** `traen/analytics/wellness_view.py` (`HRV_REFERENCE_BAND_SIGMA`, `_compute_hrv_endpoint`'s band,
  `HrvTrendSignal.band`); `plugins/traen/skills/training-evidence/references/recovery-readiness.md` (the commonest
  7-day rule); **Status:** current

### E-S253: Noise alone puts an unchanged athlete's 7-day mean outside an estimated ±0.5 band on about 0.29 of days
- **Claim:** arithmetic, not a study. Independent Gaussian nights in ln HRV, scored by traen's rule (the 7-day mean
  of ln HRV against the median of the 28 nights before the seven, ±0.5 × 1.4826 MAD; scale-free while the 0.05 ln
  floor does not bind), put an unchanged athlete's 7-day mean outside the band on these shares of days:

  | Nights in the week / reference | Outside ±0.5 | Low side |
  |---|---|---|
  | 7 / 28 | 0.287 | 0.142 |
  | 5 / 28 | 0.346 | 0.172 |
  | 7 / 21 | 0.318 | 0.159 |
  | 5 / 21 | 0.370 | 0.187 |

  Correlated nights raise each rate (AR(1) 0.2: 0.363 at 7 / 28). The trials' own rule (a fixed 28-night mean ± 0.5
  SD) gives 0.249, and a band whose centre and width are known 0.186 (a 7-day mean's SD is 0.38 of a night's, so
  P(|Z| > 1.32)): every band in use is estimated. The comparison (7-day mean − reference median) has a 95 % noise interval
  of about ±0.98-0.99 robust nightly spreads at 7 / 28 (±1.12 at 5 / 28, ±1.08 at 7 / 21, ±1.21 at 5 / 21), so the band's
  half-width is about one standard error of the comparison; the normal interval ±1.96 × s × √(1/n7 + π/(2·n28)) covers
  only 0.91-0.92 of such weeks, because s is itself estimated from the reference. A whole-week true shift of −0.5 and −1.0 spreads reads low
  on 0.51 and 0.87 of days. The printed range's coverage falls with correlated nights: AR(1) 0.2 gives 0.91-0.92, 0.4
  gives 0.85-0.88 (5-7 / 14-28 nights). A whole-week true shift of −0.5 and −1.0 spreads lands inside the 7 / 28 range
  on 0.82-0.83 and 0.47 of weeks. A trailing 3-night mean's 95 % noise interval against the reference median is ±1.38
  spreads (beyond ±0.5 on 0.44 of days). One athlete's held-out year gave 0.29-0.31 under three nulls
  (`research/investigations/2026-12-11-shown-numbers-noise`, reviewed). The HRV concern streak's noise-only rate
  (E-S183, 6.9 %) follows from the same arithmetic.
- **Source:** none (arithmetic and simulation: the sport-science reviewer's, 2026-12-12, on independent Gaussian
  nights; reproduced by the HRV-word build with an independent simulation of 200,000 draws: 0.286, 0.345, 0.317,
  0.373; the trials' rule 0.246; a known band 0.185; AR(1) 0.2, 0.362; the low sides below 7 / 28 are the build's;
  the four intervals reproduced by the noise-range build (D281) with traen's own estimator, 200,000 draws a cell:
  ±0.99, ±1.12, ±1.08, ±1.21 (covering 0.950-0.951 of 15,000 endpoints each through `compute_hrv_trend_signal`),
  and through it the −1.0 shift 0.870 (5,000 endpoints) and the concern streak 0.071 (10,000 rolling days); the
  normal interval's coverage 0.923, 0.925, 0.912, 0.914 (100,000 draws a cell); the correlated-night coverage and the
  shifts inside the range: sport-science-reviewer, D281 post, independent simulation, 200,000 draws a cell,
  independent and AR(1) Gaussian nights (0.82 and 0.47 at its ±0.98), reproduced by the D281 review fixes through
  `compute_hrv_trend_signal` with the printed multipliers (±0.99 at 7 / 28): the shifts 0.828 and 0.472 (200,000
  endpoints each); AR(1) 0.2 and 0.4 with the missing nights at each window's old end 0.913-0.918 and 0.853-0.867
  (5 and 7 by 14 and 28 nights), and scattered at random 0.917-0.930 and 0.859-0.897 (5 and 7 by 14, 21 and 28), the
  scattered 5-night cells above the claim's ranges (20,000 endpoints a cell));
  E-S183, E-S252, E-S254
- **Strength:** none (arithmetic on independent nights)
- **Checked:** 2026-12-12, by sport-science-reviewer, pre review of
  `research/investigations/2026-12-11-shown-numbers-noise`; 2026-12-12, by the HRV-word build (D273), the band rates
  reproduced (not the intervals, shifts or 3-night figures); 2026-12-12, by the noise-range build (D281), the
  intervals, the −1.0 shift and the concern streak reproduced (not the 3-night figures); 2026-12-12, by
  sport-science-reviewer, D281 post, the correlated-night coverage and the shifts inside the range; 2026-12-12, by
  the D281 review fixes, both reproduced through `compute_hrv_trend_signal`
- **Used in:** `traen/analytics/wellness_view.py` (`HRV_REFERENCE_BAND_SIGMA`'s comment; `HrvTrendSignal.noise_95_ms`
  and `HRV_METHOD`, the `wellness` tool's `hrv_trend` and `hrv_method`, WORKLOG D281); `traen/analytics/hrv_noise.py`
  (`NOISE_95_MULTIPLIER`, the 95 % intervals simulated for every pair of night counts, 5-7 by 14-28, and their
  generator); `plugins/traen/skills/training-evidence/references/recovery-readiness.md` (the arithmetic paragraph: a
  quarter to a third of days, 19 % for a known band); `tests/traen/analytics/test_wellness_baselines.py` (the seeded
  noise test, 7 / 28 within 0.25-0.33); `tests/traen/analytics/test_hrv_noise.py` (coverage 0.95 ± 0.012 at the four
  counts, above 0.97 where the floor binds, the −0.5 and −1.0 shifts inside the range and low, the concern streak,
  the band's ±0.5 boundary); **Status:** current

### E-S254: An individual's change is read against the smallest worthwhile change and its own noise together
- **Claim:** Buchheit 2014: a measure is ideal when its typical error is under half the SWC, so that a change beyond the
  SWC is almost certainly substantial; a change whose error overlaps both zero and the SWC is unclear. Hopkins 2017: the
  error of a mean of n measurements is the typical error / √n; when the error exceeds half the smallest important
  change, some trivial changes are unclear (with more noise, all trivial and some small ones); an "unusual" change sets
  that change to zero (beyond about 2 typical errors by default). Swinton 2018: an individual's change is meaningful
  when its interval from the typical error lies beyond the SWC. A 7-day mean of independent nights has an error of about
  0.38 nightly SD (1/√7), three quarters of a 0.5 SWC (arithmetic), so a 7-day mean just beyond the band is an unclear
  change by Buchheit's reading and not a meaningful one by Swinton's, while by Hopkins's criteria it is possibly
  substantial (E-S253). No HRV-guided trial used the noise interval or the unusual-change rule.
- **Source:** [Buchheit 2014](sources/buchheit-2014-hr-monitoring-rome.md),
  [Hopkins 2017](sources/hopkins-2017-monitoring-spreadsheet.md),
  [Swinton 2018](sources/swinton-2018-individual-response-framework.md)
- **Strength:** method definition (statistics; narrative reviews)
- **Checked:** 2026-12-12, by sport-science-reviewer, pre review of
  `research/investigations/2026-12-11-shown-numbers-noise` (through a summariser); 2026-12-12, by the HRV-word build
  (D273): Buchheit 2014 and Swinton 2018 at PMC, Hopkins 2017 at sportsci.org (through a summariser), the PMIDs on
  PubMed; 2026-12-12, sport-science-reviewer, D273 post: the verdict by each source's criteria
- **Used in:** E-S253; `traen/analytics/wellness_view.py` (`HrvTrendSignal.noise_95_ms`: the 95 % noise range of
  (7-day mean − reference median), centred on the reference median (Hopkins 2017's unusual-change zone, smallest
  change zero); the word stays the trials' ±0.5 (WORKLOG D281)); **Status:** current

### E-S255: traen's three domains group zones by number; the mid/high edge sits at 1.05 FTP on power, 1.01 threshold speed, 1.00 LTHR, 1.02 CSS
- **Claim:** Z1-2 low, Z3-4 mid, Z5+ high in every served zone system (Coggan's power, Friel's pace and HR); swim's
  named zones by rank: Recovery-Endurance low, Tempo-Threshold mid, VO2max-Sprint high. The mid/high edge is a zone
  number's, not a measured threshold's. MLSS sat at 93.1 ± 5.1 % of FTP95 (n = 18); the 95 % factor over-read MLSS by
  12 ± 7 W (n = 11); FTP against MLSS, bias 1.4 % with wide 95 % limits of agreement, ± 9.2 % (n = 15, whose authors
  still read FTP as a practical estimate). So bike mid, Coggan's Z4 up to 1.05 of FTP, holds severe-domain minutes,
  and swim Threshold above 0.98 of CS, the lactate turn point (E-S250), does too. On heart rate the low/mid edge sits
  near VT1 at group level (E-S205).
- **Source:** [Inglis 2020](sources/inglis-2020-mlss-vs-ftp20.md), [Lillo-Beviá 2022](sources/lillo-bevia-2022-ftp-mlss.md),
  [Klitzke Borszcz 2019](sources/klitzke-borszcz-2019-ftp-mlss.md); E-S205, E-S249, E-S250
- **Strength:** studies (small n; abstracts); none for Coggan's Z4 as mid (a heuristic)
- **Checked:** 2026-12-12, by sport-science-reviewer, D274 post (abstracts, Europe PMC); PMIDs, titles and numbers
  checked against PubMed by the build agent the same day
- **Used in:** `traen/coach/dose.py` (`DOMAINS`, said at the head of `time_in_zone_28d`), `traen/intensity_domains.py`
  (`DOMAIN_TABLE`), WORKLOG D274; **Status:** current

### E-S256: A planned swim set's zone minutes count its swims; the rest a send-off leaves is wall time, in the lowest band
- **Claim:** in a planned "N × D on T" with a usable CSS, each rep's swim counts in its zone at its pace time,
  capped at T, and T less the swim counts as rest in the swim's lowest band: the same minutes as the set written
  with explicit rest steps (E-S138). This is time in zone on the prescription's own metric (speed is 0 at the
  wall). Planned swim intensity is counted on the swim bouts (Sixsmith 2023: planned volume at set intensities
  from each bout's planned distance and intensity), and interval work as the summed work bouts only (Tønnessen
  2024's accumulated work duration). Time in zone reads high intensity lower than session goal (E-S188), and HR
  stays raised through a short wall rest, so the low minutes are an external-load reading. Without a pace anchor
  there is no swim/rest split: the stored minutes count T whole (E-S138) and a zone reader leaves the set untimed.
- **Source:** [Tønnessen 2024](sources/tonnessen-2024-session-models-endurance.md),
  [Sixsmith 2023](sources/sixsmith-2023-hr-monitoring-swimmers.md),
  [Sylta 2014](sources/sylta-2014-tid-quantification-methods.md)
- **Strength:** practitioner (elite coaches, qualitative); study (10 competitive swimmers, abstract); none for
  the lowest band itself (convention)
- **Checked:** 2026-12-15, by sport-science-reviewer, for plan_audit's send-off timing (post review: REVISE, a
  send-off with no pace anchor counted as clean zone minutes; applied); PMIDs checked against PubMed the same day
- **Used in:** `traen/analytics/audit/distribution.py` (`_timed`), `traen/analytics/prescription/analysis.py`
  (`_resolved`), `traen/analytics/forecast/estimator.py` (`send_off_rest_hours`, `implicit_rest`); **Status:** current

### E-S257: The rest share of a triathlon swim set's clock rises with intensity, from about 1/11 at Z2 to over half at Z5
- **Claim:** coaches of world-class Norwegian triathletes prescribe swim intervals at work:rest 10-5:1 (Z2),
  5-2.5:1 (Z3), 3-2:1 (Z4) and 1.3-0.7:1 (Z5) on the Norwegian six-zone scale (pool swimmers 50-20:1 at Z1 to
  2-1:1 at Z5). The rest is then 9-17 %, 17-29 %, 25-33 % and 43-59 % of the clock, so counting a whole send-off
  in the rep's zone overstates that zone's minutes by 10-20 %, 20-40 %, 33-50 % and 77-143 %.
- **Source:** [Tønnessen 2024](sources/tonnessen-2024-session-models-endurance.md)
- **Strength:** practitioner (elite coaches' prescriptions; amateurs not described)
- **Checked:** 2026-12-15, by sport-science-reviewer, for plan_audit's send-off timing (post review)
- **Used in:** why `traen/analytics/audit/distribution.py` does not count a send-off with no pace anchor as clean
  zone minutes; **Status:** current

### E-S258: A prescribed run or ride recovery is at least about a tenth of the rep, and often a stop
- **Claim:** coaches of world-class endurance athletes prescribe threshold-zone work:rest at 5-3:1 (running, Z3) and
  10-4:1 (road cycling, Z2-Z3), shorter recoveries the easier the work, and most apply passive ones; the same tables
  reach 20:1 in speed skating and 50:1 in swimming, so this is about running and riding only. No source sets the
  share under which a break is no recovery. traen's 8 % of the shorter rep sits under the least prescribed (10 %) and
  the least measured on labelled runs (12.3 %, E-S118), and over a steady run's stops (at most 5 %): a heuristic.
- **Source:** [Tønnessen 2024](sources/tonnessen-2024-session-models-endurance.md); E-S118
- **Strength:** practitioner (elite coaches); none for the cut-off
- **Checked:** 2026-12-23, by sport-science-reviewer, for the bout detector (pre)
- **Used in:** `traen/transformers/rep_finder.py` (`least_recovery`), `traen/analytics/execution.py`
  (`_recovery_shows`), WORKLOG D306; **Status:** current

### E-S259: Interval studies set the easier part 11 to 50 % under the work; none gives a line
- **Claim:** an interval session is work at or above the maximal lactate steady state with light exercise or rest
  between (Billat 2001, review). Studied alternations: 15/15 s at 90/80, 100/70 and 110/60 % of vVO2max (the easier
  part 11, 30 and 45 % below), 30/30 s at 100/50 %. traen reads a rep as what stands above its own recoveries, its
  own choice: Billat's definition also sets an intensity, of which traen keeps only the tempo line. Its 13 % is a
  heuristic inside that range for reps of about 2 min or more; shorter ones need more to be told from noise (37 % at
  15/15 s, 26 % at 30/30, 18 % at 60/60), so 15/15 at 90/80 and at 100/70 read as one block.
- **Source:** [Billat 2001](sources/billat-2001-short-intervals-critical-velocity.md),
  [Billat 2000](sources/billat-2000-intermittent-runs-vo2max.md),
  [Billat 2001, review](sources/billat-2001-interval-training-review.md)
- **Strength:** studies (small n; abstracts); none for the line
- **Checked:** 2026-12-23, by sport-science-reviewer, for the bout detector (pre); PMIDs, titles and numbers checked
  against PubMed by the build session the same day
- **Used in:** `traen/transformers/rep_finder.py` (`CONTRAST`), WORKLOG D306; **Status:** current

### E-S260: One work interval can hold uneven output
- **Claim:** 5 × 5 min whose first 1.5 min were at 100 % and the rest at 85 % of maximal aerobic speed are five work
  intervals, 15 % apart inside each. A burst inside a rep (a fast start, a kick) is part of the rep, not a rep.
- **Source:** [Rønnestad 2020](sources/ronnestad-2020-fast-start-intervals.md)
- **Strength:** study (11 skiers; abstract)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the bout detector (pre); PMID, title and numbers checked
  against PubMed by the build session the same day
- **Used in:** `traen/transformers/rep_finder.py` (`_efforts`), WORKLOG D306; **Status:** current

### E-S261: Where a set of reps ends, what counts as moving and how long one effort is are traen's own numbers
- **Claim:** no source sets when one set of reps ends and the next begins (traen: a rep half as long again, 13 % harder
  or easier, or a rest three times the set's), under which output an athlete is not riding or running (a fifth of the
  typical power, 60 % of the typical speed and at most 2.0 m/s), how short a recovery can be in seconds (20, or a
  quarter of the rep), how long a lone effort is before it is what the session was about (18 min, a 20 min test
  less its edges), what makes three alike efforts a set and not one effort that stops cut (three in four within 15 %
  of the typical length, a third of it as rest, or next to no stop between), when two efforts are a pair without a
  threshold (26 % over what surrounds them, under three times the shorter rep between them and half of it moving; two
  of 3 min or more above the tempo line however far apart), what rest makes a set of efforts with no easy running
  between (half a rep, at most 10 min), or what is steady (90 % of the moving time within 13 % of the median level, up
  to 20 min easier at each end left out). Nor how far output may move with heart rate from half to half before
  decoupling reads the change and not the drift (5 %, with 3 bpm; what a change is worth: E-S282). Partial support for
  the 13 %: coaches let output rise 10-25 W or 0.5 km/h from the first rep to the last, which is under it.
- **Source:** [Tønnessen 2024](sources/tonnessen-2024-session-models-endurance.md) for the rise; none for the rest
- **Strength:** none (heuristics, set on simulated sessions, 50 labelled runs and one athlete's 1,620 recorded runs and
  rides, read against the steps and laps that state the reps: tuned and checked on the same sessions, none held out,
  and the share found counts stated reps, not false ones)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the bout detector (post)
- **Used in:** `traen/transformers/rep_finder.py` (`find_reps`, `rep_sets`, `moving_floor`, `least_recovery`),
  `traen/transformers/bout_detector.py` (`_LONG_EFFORT`, `_comes_back`, `_steady`), `traen/transformers/garmin.py`
  (`DECOUPLING_MAX_CHANGE`), WORKLOG D306; **Status:** current

### E-S262: Heart rate is linear in power up to about the second threshold, on a line that is the athlete's own
- **Claim:** linear in all 53 male cyclists tested, with the %Wmax-%HRmax relation to be determined individually. In
  26 elite cyclists %HRR = 1.003 × %VO2R + 0.76. In 24 professionals linear to a deflection that coincided with the
  ventilatory threshold, curvilinear above.
- **Source:** [Arts & Kuipers 1994](sources/arts-1994-power-vo2-hr-cyclists.md), [Lounana
  2007](sources/lounana-2007-hrr-vo2r-elite-cyclists.md), [Grazzi 2008](sources/grazzi-2008-vo2-hr-deflection.md)
- **Strength:** studies (incremental tests; abstracts)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/personal.py` (one line in output, at or below threshold); **Status:** current

### E-S263: No source gives a cyclist's heart rate at unloaded pedalling from a nocturnal resting heart rate
- **Claim:** 2 min of unloaded cycling raised HR 8 ± 1.8 bpm over rest in 18 sedentary men. Minute-5 HR at four loads
  in 31 men (26 W 89, 96 W 112, 187 W 138, 212 W 144 bpm) extrapolates to about 82 bpm at 0 W; resting HR was not
  reported. traen's resting + 26 on the bike is Vesterinen's standing value for runners (E-S219) carried over: a
  heuristic. Moving it by ±10 bpm moves the line about 3.5 bpm at 0.65 FTP and 0 at FTP (LTHR 165, resting 50).
- **Source:** [Ba 2015](sources/ba-2015-unloaded-cycling.md), [Teso
  2025](sources/teso-2025-hr-slow-component-model.md); arithmetic; E-S219
- **Strength:** none for the +26; studies for the inputs
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/personal.py` (the slope's centre, `slope_k`); **Status:** current

### E-S264: Submaximal heart rate at a fixed output varies about 2-3 bpm between days in the laboratory, more at low intensity and in the field
- **Claim:** SEM 1.1-1.4 % over 5 days at about 90 % HRmax, the steadiest of four stages (n = 44). 3 ± 1 bpm at 85-90 % HRmax, larger below (n = 38). Pooled typical
  error 1.6 points of %HRmax (95 % CI 1.4-1.9; prediction interval 0.9-3.0), 95 % MDC 4.4 points. 2 bpm through a
  90-min run, the CV rising with time (n = 14). 3.2 % on a cycle ergometer (n = 4). A model of 270,707 consumer-watch
  runs had a per-workout median error of 6.1 bpm. An 80 % range of a single new bout is 2.56 sd wide: 5, 8, 10 and 13
  bpm at sd 2, 3, 4 and 5.
- **Source:** [Lamberts 2004](sources/lamberts-2004-submaximal-hr-variation.md), [Lamberts
  2009](sources/lamberts-2009-hr-variation-by-intensity.md), [Shushan 2023](sources/shushan-2023-smft-exercise-hr.md),
  [Zanini 2025](sources/zanini-2025-90min-run-reliability.md), [Becque
  1993](sources/becque-1993-cycling-hr-reliability.md), [Nazaret 2023](sources/nazaret-2023-personal-hr-model.md);
  arithmetic; E-S219
- **Strength:** meta-analysis (team sports); studies
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/personal.py` (`RESIDUAL_SD`, `FLOOR_SD`); **Status:** current

### E-S265: Heart-rate drift is front-loaded and grows with intensity
- **Claim:** over 30 min of cycling HR rose 0.11, 0.25, 0.42, 0.57 and 0.70 bpm/min at 40, 50, 60, 70 and 80 % VO2max
  (18 postmenopausal women). From minute 5 to 9 about 0.55, 1.35 and 2.2 bpm/min in the moderate, heavy and severe
  domains (men). In a 90-min run HR was 155, 159, 161, 162, 163 and 165 bpm at 15-min steps, closer to a log curve
  than a line (rms 0.4 against 0.8 bpm). Per e-fold of elapsed minutes the sources give about 3-5 bpm for easy to
  moderate work with fluid or airflow and 8-10 for harder work. A 60-min ride at 75 % FTP with a fan drifted 2.09 ±
  2.29 % half to half.
- **Source:** [Teso 2022](sources/teso-2022-hr-slow-component-women.md), [Teso
  2025](sources/teso-2025-hr-slow-component-model.md), [Zanini 2025](sources/zanini-2025-90min-run-reliability.md),
  [Barsumyan 2026](sources/barsumyan-2026-cadence-drift.md); E-S225; arithmetic
- **Strength:** studies; arithmetic (the log form and its coefficients)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** why `traen/analytics/response/personal.py` tried drift in log time; a straight line predicted the owner's
  rides better (D307); **Status:** current

### E-S266: Without airflow, heart rate drifts about three times as much at 62 % of VO2max and 24 °C
- **Claim:** HR rose 21.6 bpm from minute 10 to 70 with under 0.2 m/s of airflow and 7.6
  (not significant) with 4.3 m/s. At 43 % VO2max neither rise was significant. An indoor ride without a strong fan is
  not comparable with an outdoor one at the same power late in the session (inference).
- **Source:** [Shaffrath & Adams 1984](sources/shaffrath-1984-airflow-drift.md)
- **Strength:** study (8 moderately trained men; abstract)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/personal.py` (why `DRIFT_INDOOR` has a term of its own); **Status:** current

### E-S267: Heart rate at a fixed output moves within 2-3 weeks of a change in training
- **Claim:** submaximal HR fell within the first 2-3 weeks of each of two training loads, then held until the load
  rose; VO2max rose with a half-time of 10-11 days. 14 days off raised it 11 bpm in runners (E-S219). So one
  unweighted level over 60-90 days can mix two states. No source sets a window or half-life for this use.
- **Source:** [Hickson 1981](sources/hickson-1981-time-course-hr.md), [Houmard
  1992](sources/houmard-1992-detraining-runners.md)
- **Strength:** studies (9 participants; 12 runners; abstracts); none for any window
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/personal.py` (the level's walk, `BREAK_DAYS`); **Status:** current

### E-S268: A 2 % net grade changes running cost by about 10-11 %, about 7-8 bpm at easy pace
- **Claim:** E-S163's polynomial gives a cost per metre of 1.113 and 0.897 times level at +2 % and −2 %, 1.055 and
  0.947 at ±1 %, and 1.027 and 0.973 at ±0.5 %. At 0.75 of threshold speed, with 89 bpm between standing and
  threshold, that is about +8/−7, ±3.6 and ±1.8 bpm.
- **Source:** [Minetti 2002](sources/minetti-2002-energy-cost-slopes.md); E-S163; arithmetic
- **Strength:** lab study; arithmetic
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/steady.py` (`running_cost`, `MAX_NET_GRADE`); **Status:** current

### E-S269: Range forecasts are compared by an interval score, which rewards narrowness and penalises misses
- **Claim:** for a central (1 − α) range [l, u] and an outcome x the score is (u − l) + (2/α)(l − x) if x is below l,
  + (2/α)(x − u) if above; lower is better, and it is proper. Coverage and width read separately can be traded against
  each other.
- **Source:** [Gneiting & Raftery 2007](sources/gneiting-2007-proper-scoring-rules.md)
- **Strength:** method definition (statistics)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review)
- **Used in:** `traen/analytics/response/backtest.py` (`Judged.score`); **Status:** current

### E-S270: Heart rate at a fixed power rises with air temperature, about 1 bpm per °C from 18 to 36 °C with a fan
- **Claim:** cycling 45 min at 70 % VO2peak at 18, 27 and 36 °C (matched absolute humidity, about 4.5 m/s airflow), heart
  rate rose about 1 bpm per °C (P < 0.001). It was significantly higher at 36 °C than at 18 °C from minute 15 and than at
  27 °C from minute 35; no significant 27 against 18 °C difference is reported (Jenkins 2023). At 4, 11, 21 and 31 °C
  (about 70 % VO2max, 0.7 m/s airflow) it was significantly higher at 31 °C than in every other trial. In a model of
  consumer-watch runs, high temperatures raised HR by up to 10 %; heat and humidity raised demand 3-6 % near 100 °F, about
  4.5-9 bpm at 150 bpm. traen's 30 °C mark stays a policy choice: the rise is gradual, so stretches at 25-29 °C may
  already carry part of it.
- **Source:** [Jenkins 2023](sources/jenkins-2023-air-temperature-humidity.md), [Galloway & Maughan
  1997](sources/galloway-1997-ambient-temperature-cycling.md), [Nazaret 2023](sources/nazaret-2023-personal-hr-model.md)
- **Strength:** studies (14 trained people, 13 analysed for heart rate, full text in part; 8 men, abstract);
  observational model
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, pre review); 2026-12-30, by
  sport-science-reviewer, the training-evidence themes (Jenkins 2023)
- **Used in:** `scripts/hr_model_backtest.py` and `traen/sync/own_hr.py` (no stretch at `HEAT_MARK_C` or hotter;
  outdoors in effect, since a ride indoors carries no temperature); **Status:** current

### E-S271: Heart rate at the same power is higher outdoors than on an ergometer in the two studies read here
- **Claim:** 7 trained cyclists held a mean 161 bpm over 55 km outdoors at 15 °C, 7-13 % above an equivalent 90 min on
  an ergometer at 20-23 °C, the core temperature rising less outdoors. 7 cyclists had a higher HR outdoors in sun than
  indoors at the same air temperature (30 °C or more, p = 0.05), at no different interval power. So a line fitted on
  indoor rides is not shown to hold outdoors (inference); neither abstract reports easy riding at a measured power.
- **Source:** [Brown & Banister 1985](sources/brown-1985-outdoor-lab-cycling.md), [O'Connor
  2022](sources/oconnor-2022-solar-radiation-cycling.md)
- **Strength:** studies (7 cyclists each; abstracts)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the personal heart-rate model (D307, post review)
- **Used in:** the backtest's indoor and outdoor cells (`traen/analytics/response/backtest.py`), and no comparison
  outdoors (`own_hr.why_not_compared`); **Status:** current

### E-S280: An athlete's estimate of how much longer they could hold an effort steps by doublings; one SD is about a factor of three in cyclists, and in runners it did not predict the time held
- **Claim:** the estimated time limit (ETL) scale asks how long the current intensity could still be held; its rating
  is 21 − 2·log2(minutes), so two points are a doubling or a halving of the time (15 min is 13, 30 min is 11). In 25
  competitive cyclists the time predicted for an effort at 90 % of maximal aerobic power was unbiased from randomised
  loads (0.3 ± 3.0 points; 10:14 predicted, 11:19 ± 3:40 held) and about a third too long from an incremental test
  (−1.3 ± 2.9; 14:56). One SD of 3 points is a factor of 2.8 in time, so 95 % of single answers lie within about a
  factor of 8 (arithmetic). Better cyclists seemed to judge it better. In 14 trained runners the rating was repeatable
  (r = 0.74 to 0.99) but did not correlate with the time held, and in 20 runners the ratings of the first 4 minutes did
  not predict exhaustion. The nearest analogue asked in repetitions: lifters under-predicted what was left by 0.95
  repetitions (95 % CI 0.17 to 1.73; 12 studies, n = 414), better near failure.
- **Source:** [Garcin 1999](sources/garcin-1999-estimated-time-limit-scale.md),
  [Garcin 2011](sources/garcin-2011-etl-cyclists.md), [Coquart 2007](sources/coquart-2007-etl-runners.md),
  [Garcin 2004](sources/garcin-2004-etl-exhausting-runs.md), [Coquart 2012](sources/coquart-2012-etl-review.md),
  [Halperin 2022](sources/halperin-2022-repetitions-in-reserve.md)
- **Strength:** studies (small n, men where stated; abstracts); method definition for the scale; exploratory
  meta-analysis for repetitions. All asked before or DURING an effort; traen asks after the session about its hardest
  part, which no source tested
- **Checked:** 2026-12-23, by the build (D308), abstracts on PubMed; the same day, sport-science-reviewer, D308 post
- **Used in:** `traen/db/session_report_models.py` (`minutes_in_reserve`), the steps the form offers
  (`web/src/lib/sessionReport.js`, `RESERVE_MINUTES`); no figure rests on an answer yet; **Status:** current

### E-S281: A best effort is timed on the clock: a stop inside it counts as time with no power and no distance
- **Claim:** Strava times segments and best efforts by elapsed time, resting being part of the time they took;
  GoldenCheetah's mean-maximal computation fills a gap in the recording with zeros (up to 3,600 samples, an hour at
  1 Hz) before it scans the windows. A stop counted this way can only slow a pace best or lower a power best
  (arithmetic), and the result does not depend on whether the watch was stopped for the rest or left running.
- **Source:** [Strava 2026](sources/strava-2026-elapsed-time-best-efforts.md),
  [GoldenCheetah 2026](sources/goldencheetah-2026-mean-max-gaps.md)
- **Strength:** practitioner (two tools' conventions); arithmetic for the direction of the error
- **Checked:** 2026-12-23, by the build (D308), at both sources, after sport-science-reviewer's post review
- **Used in:** `traen/transformers/peak_calculator.py`, `traen/transformers/garmin.py` (`_peak_efforts`); **Status:**
  current

### E-S282: Output per beat changes with the output itself, with no drift
- **Claim:** heart rate rises in a straight line with oxygen uptake from well above zero: 63, 76, 89 and 92 % of its
  maximum at 40, 60, 80 and 85 % of VO2max. So 1 % more output raises output per beat by about 0.4-0.5 % running and
  0.5-0.6 % riding (arithmetic, from 60 to 80 % of VO2max running and 50 to 75 % of maximal power riding; speed taken
  as proportional to oxygen uptake, unloaded pedalling as 14 % of VO2max). Halves whose output differs by 5 % with
  heart rate following can therefore read 2 to 3 points of decoupling where nothing drifted, against the 5 % the figure
  is read by (E-S117).
- **Source:** [Swain 1994](sources/swain-1994-hrmax-vo2max.md), [Arts & Kuipers
  1994](sources/arts-1994-power-vo2-hr-cyclists.md); E-S262
- **Strength:** studies (incremental tests; abstracts); arithmetic for the shares, which are the group's, not one
  athlete's
- **Checked:** 2026-12-23, by sport-science-reviewer, for the bout detector (D306, post review)
- **Used in:** `traen/transformers/garmin.py` (`DECOUPLING_MAX_CHANGE`); **Status:** current

### E-S283: A wrist optical sensor reads a run right on average and can be far off for minutes
- **Claim:** pooled over 44 articles the mean difference on a treadmill is -0.51 bpm (95 % CI -1.60 to 0.58), against -4.55
  cycling and -7.26 in resistance work. Single watches spread: in 10 trained men four Garmin models read 0 to -3 bpm (SD 4
  to 14) in an incremental run, 0 to -9 (SD 5 to 14) in intervals and 5 to 9 high in the cool-down; in 21 adults on a trail a
  wrist watch erred by 13.5 % (bias 15.9 bpm) and a second strap by 1.9 % against a strap. No source measured how often a
  wrist sensor locks onto cadence. So a wrist reading is no stand-in for a strap that lost contact.
- **Source:** [Zhang 2020](sources/zhang-2020-wrist-ppg-meta-analysis.md),
  [Oropesa 2026](sources/oropesa-2026-optical-hr-monitors-running.md),
  [Navalta 2020](sources/navalta-2020-trail-running-hr-validity.md); E-S62
- **Strength:** meta-analysis (abstract; the mean difference only); studies (n = 10 and 21)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/transformers/strap_hr.py`; **Status:** current

### E-S284: No source says how long a chest strap takes to settle in a run
- **Claim:** dry electrodes on 9 resting adults levelled off after about 3 to 5 minutes, and movement cut their signal (25
  to 8 dB for fabric); vendors advise wetting the strap (E-S60). Neither gives a time for a strap in a run, nor how long a
  lost contact takes to come back. The 30 seconds of good contact that establish it, the 60-second loss it holds through
  and every other limit of the rule are traen's own, measured on one athlete's recordings.
- **Source:** [Joutsen 2024](sources/joutsen-2024-dry-electrode-settling.md); E-S60
- **Strength:** none for the rule's numbers; study (n = 9, at rest) for settling as such
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/transformers/strap_hr.py` (`SETTLE_S`, `LONG_LOSS_S`); **Status:** current

### E-S285: Stored beats that agree with their own stated rate are consistent, not proven right
- **Claim:** Garmin's own merge of the beats a strap stored takes the mean of their stated rates and judges no beat.
  Artefact filters hold an interval against its neighbours, with limits of 20 to 40 % by age. A strap that misses every
  second beat passes a 15 % check against its own stated rate once that rate has followed (2 to 8 seconds), so
  agreement needs a second measure: the live strap. One premature beat puts 2 of about 75 beats out in 30 seconds at
  150 bpm, so a share of 90 % stands it (arithmetic). Measured on one athlete's 73 runs since July 2026 (the rule ran on
  67; 9 held stored beats): against the usual rate at the pace the live strap reads +0.2 bpm (SD 4.2), the stored beats
  -0.6 (3.6 to 7.1 by file) on eight files and +5 on the ninth, whose live part is short.
- **Source:** [Garmin FIT SDK](sources/garmin-nd-fit-sdk-hr-merge.md),
  [Karlsson 2012](sources/karlsson-2012-rr-interval-filter.md)
- **Strength:** method definitions; arithmetic
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/transformers/strap_hr.py` (`BEAT_TOLERANCE`, `MIN_BEATS_AGREEING`, the match with the live strap);
  **Status:** current

### E-S286: A chest strap with contact reads heart rate within 1 bpm of ECG up to exhaustion
- **Claim:** a Polar H10 against a 12-channel ECG in an incremental ride (25 adults, 11 women): bias under 1 bpm, and
  under about 1.5 ms per RR interval. Five of the 25 files had over 5 % artefacts and were left out, so the figures rest
  on 20 people, hold for a strap that has contact and say nothing of one that has not.
- **Source:** [Schaffarczyk 2022](sources/schaffarczyk-2022-h10-exercise-validity.md); E-S61
- **Strength:** study (lab, cycling)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/transformers/strap_hr.py`; **Status:** current

### E-S287: The average heart rate of part of a run is not the run's
- **Claim:** with the start lost, the average of the rest reads 2 to 3 bpm high on an easy run and 5 to 7 on a progressive,
  tempo or interval run at 80 % coverage, and 3 to 10 at 50 %; with the work lost it reads up to 17 low at 50 %. Set against
  the whole run's speed, a run without its start reads 3.3 bpm high at a pace; against the speed of the same seconds
  2.1; from minute 10 on, 0.2. The highest reading of a part is a lower bound of the run's.
- **Source:** simulation: 85 bpm at the start, time constant 58 s (E-S63), drift 4 bpm × ln(minute / 5) from minute 5
  (E-S265), 27 bpm per m/s
- **Strength:** none (arithmetic on two studied parameters)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/schemas/strap_hr.py` (no average under `MIN_HR_COVERAGE`), `traen/transformers/garmin.py` (a split,
  the label), `traen/pages/dashboard/recording_parts.py`, `traen/analytics/efficiency.py` (`speed_beside_hr`), `traen/analytics/hr_at_pace.py` (one method on both sides); **Status:** current

### E-S288: Decoupling needs four fifths of each half's heart rate
- **Claim:** with one stretch lost at a half's edge, 80 % left moves the decoupling by about a tenth of itself when the drift
  is linear and up to a fifth when most of it comes early; at 36 % left it moves by a third to a half or more, and
  both halves losing an edge can raise it by up to three quarters.
- **Source:** simulation: 140 bpm with 0.12 bpm a minute or 5 bpm × ln(minute / 10), 40 to 110 minutes of work after
  minute 10 (E-S187, E-S265)
- **Strength:** none (arithmetic)
- **Checked:** 2026-12-23, by sport-science-reviewer, for the strap-contact rule (D309, pre)
- **Used in:** `traen/transformers/garmin.py` (`_aerobic_decoupling`); **Status:** current

### E-S289: Hour power is about nine tenths of 20-minute power on average
- **Claim:** in 8 trained men 60-min power was 309 ± 26 W where the two 20-min trials gave 342 and 344 W: 90 %. In 23
  trained men 95 % of 20-min power agreed with 60-min power on average, with limits of agreement of at least -40 to
  32 W, and was held for 51 ± 16 min. The share depends on the rider's level (E-S292).
- **Source:** [MacInnis 2019](sources/macinnis-2019-tt-reliability.md), [Borszcz
  2018](sources/borszcz-2018-ftp-validity.md)
- **Strength:** studies (small n, men; abstracts); the 90 % is arithmetic on group means
- **Checked:** 2026-12-23, by the build (D310) and sport-science-reviewer, post review
- **Used in:** `traen/analytics/ability_curve.py` (`BIKE.shares`, 1,200 s and longer); **Status:** current, with E-S292

### E-S290: Best power under 10 minutes over 20-minute power: about 1.2 times at 5 min, 1.5 to 1.7 at 1 min, 3 at 5 s, and sprinters stand out at the short end
- **Claim:** the median season of GoldenCheetah's users gives 1.06, 1.18, 1.70, 2.21 and 3.36 times 20-min power at
  10 min, 5 min, 1 min, 30 s and 5 s; efforts inferred to be all out give less, 1.03, 1.13 and 1.46 at 10, 5 and 1 min.
  Professional women's records give 1.62 between 1 and 10 min, elite under-23 men's 2.9 between 5 s and 20 min, and two
  4-min trials 1.21 times two of 20 min. Riders' own shapes spread by 0.05 (log, per square root of log duration) in
  the inferred efforts and 0.10 in the season's bests: traen takes the wider for the short end.
- **Source:** [GoldenCheetah OpenData](sources/goldencheetah-opendata-power-tests.md), [Mateo-March
  2022](sources/mateo-march-2022-record-power-profile-women.md), [Mateo-March
  2026](sources/mateo-march-2026-record-power-profile-u23.md), [MacInnis
  2019](sources/macinnis-2019-tt-reliability.md), [Pallarés 2022](sources/pallares-2022-field-mmp-vs-time-trials.md)
- **Strength:** own analysis of open data; cohorts and one small study (abstracts). A season's best is no test: in
  professionals 1-min bests differ from a trial even with races in
- **Checked:** 2026-12-23, by the build (D310) and sport-science-reviewer, post review
- **Used in:** `traen/analytics/ability_curve.py` (`BIKE.shares` from 1 min up, `BIKE.walk_long`,
  `walk_short`); **Status:** current

### E-S291: The latest all-out effort, their average and the last month's training, in equal parts, predict the next one better than the latest alone
- **Claim:** on 18,894 inferred all-out efforts of 10 to 60 min by 1,628 cyclists the mean miss was 7.34 % against
  8.27 % for the effort before, and 9.0 against 10.5 % after 90 days without one. It was nearer in 52 %: the gain is in
  the large misses, and some of it is noise averaged away. 81 % fell in its 80 % range, half of which is about 12 %. It
  reads 2.5 % high. Leaving out the average or the training cost 0.2 to 0.3 points. At 1 to 5 min, where the best lately
  moves the estimate too, the gain is 0.7 to 1.5 points, with 79 to 88 % in the range; at 8 min 75 % (217). How much
  they had been riding, beside that, was worth 0.02 points. That training alone differs from a trial, so a rider's
  margin is needed, holds in professionals. Runs: E-S296.
- **Source:** [GoldenCheetah OpenData](sources/goldencheetah-opendata-power-tests.md), [Pallarés
  2022](sources/pallares-2022-field-mmp-vs-time-trials.md)
- **Strength:** own analysis of open data, efforts inferred from power and heart rate, held out by rider; a cohort
  (abstract) for the margin
- **Checked:** 2026-12-23, by the build (D310), after sport-science-reviewer's post review
- **Used in:** `traen/analytics/ability_curve.py` (the level, `BIKE.spread`, `RECENT_DAYS`, `LATELY`);
  **Status:** current

### E-S292: The hour's share of 20-minute power rises with level, from 0.88 to 0.96
- **Claim:** in 120 cyclists 60-min power was 0.96 (professional), 0.95 (well trained), 0.92 (trained) and 0.88
  (recreational) of 20-min power. On held-out riders the mean absolute error was 25 W, against 27 W for one 0.95. One
  share for all reads some riders about 5 % wrong at the hour.
- **Source:** [Sitko 2023](sources/sitko-2023-hour-power-by-level.md)
- **Strength:** study (abstract); narrows E-S289
- **Checked:** 2026-12-23, by sport-science-reviewer (D310, post review)
- **Used in:** `traen/analytics/ability_curve.py` (`BIKE.walk_long`: the range widens away from the last effort's
  duration);
  **Status:** current

### E-S293: Weeks off the bike cost fitness; three weeks of reduced training need not
- **Claim:** VO2max falls rapidly in highly trained athletes within 4 weeks of insufficient training. 14 days of rest
  cost 12 runners 4 % of VO2max and 9 % of time to exhaustion. 12 trained cyclists on 21 days of reduced training (2 h,
  3 days a week) kept maximal workload and VO2max.
- **Source:** [Mujika 2000](sources/mujika-2000-detraining-short-term.md), [Houmard
  1992](sources/houmard-1992-detraining-runners.md), [Rietjens 2001](sources/rietjens-2001-reduced-training-cyclists.md)
- **Strength:** review and two small studies (abstracts); that an estimate ends after 28 days off, and returns after as
  many, is traen's judgement
- **Checked:** 2026-12-23, by sport-science-reviewer (D310, post review)
- **Used in:** `traen/analytics/ability_curve.py` (`AbilityCurve._riding`); **Status:** current

### E-S294: The usual 20-minute test has a 5-minute time trial in its warm-up
- **Claim:** the protocol tested for reliability is a 45-min warm-up with a 5-min time trial in it, then 20 min all out.
  The trial repeated within 2.9 % (CV), the warm-up within 5.5. Such a ride can stand as high over the usual shape at
  5 min as at 20, and the 20 min is the test.
- **Source:** [Klitzke Borszcz 2020](sources/klitzke-borszcz-2020-ftp-reliability.md)
- **Strength:** one study (abstract) for the protocol; that a long duration within 3 % of the highest wins is traen's
  judgement. Untested: a rider whose five minutes stand further out than that is still read as going for the five
- **Checked:** 2026-12-23, by sport-science-reviewer (D310, second post review)
- **Used in:** `traen/analytics/ability_curve.py` (`NEAR`); **Status:** current

### E-S295: Between two all-out efforts, power on a past day is best read halfway between that morning's estimate and the straight line from one to the other
- **Claim:** with one of 6,223 inferred all-out efforts of 1,356 cyclists hidden at a time, the effort before it missed
  its 20-min power by 8.8 %, the curve of its morning (E-S291) by 7.9 and halfway to the straight line between the
  efforts beside it by 7.1: a gain of 0.73 points (95 % 0.63 to 0.83), nearer in 58 %, and 1.1 % high instead of 2.3.
  It holds from 10 days to over a year between the two (6.2 to 9.4 %). The line alone was no better than halfway, and
  the later effort's own power, all the way back, was worse than no hindsight (8.8): one effort also holds its day's
  form. Around a break, where the morning has no curve, the line alone missed by 8.9 % (390) against 12.0 for the
  effort before. The next effort carried back up to 90 days missed by 8.5 % (5,538): 8.0 to 30 days, 9.3 to 60, 10.0
  to 90. On one athlete's own 11 efforts halfway made no difference. A power 7 % off is a load about 14 % off. 0.95 of
  it as FTP keeps the load on a 20-min test's scale; the hour's share itself differs by rider (E-S292).
- **Source:** [GoldenCheetah OpenData](sources/goldencheetah-opendata-power-tests.md)
- **Strength:** own analysis of open data, efforts inferred; the rule was chosen on the same data, so the gain is not
  from an untouched set. Judgement: that the first effort speaks for the 90 days before it, and an effort's own day,
  costed halfway between its result and that morning's curve (the test hides that effort)
- **Checked:** 2026-12-24, by the build (D311) and sport-science-reviewer, post review
- **Used in:** `traen/analytics/ability_curve.py` (`AbilityCurve.settled`), `traen/analytics/ability_outings.py`
  (`settled_ftp`), `traen/transformers/garmin.py` (`_costed_on_the_curve`), `traen/sync/settled_loads.py`;
  **Status:** current

### E-S296: The bike's rule, with training read more warily, predicts the next all-out run better than the one before it, from 800 m to the half marathon
- **Claim:** on 2,642 inferred all-out runs of 3 km to the half marathon by 345 runners the rule missed the speed by 5.4
  % against 6.2 for the effort before: a gain of 0.85 points (95 % 0.69 to 1.01), most of it in the large misses (nearer
  in 50 %), 80 % in the 80 % range, half of which is about 9 %. At 800 m to 2 km (1,492 efforts) the gain is 1.1 to 1.5
  points with 74 to 78 % in the range. It reads 1.3 % fast from 3 km up, 2.7 % at 800 m and 1 km, and 2.5 % after a very
  easy month, where 66 % fall in the range (188). About a quarter of what training says against the efforts shows in the
  next one. Read as the mean of the best three days and within 10 % of the efforts, not as the best day, it took the
  miss from 5.5 to 5.3 or 5.4 % in both halves and the ordinary running days that move the estimate 4 % or more from 1.2
  to 0.3 %. The cost: after training more than 10 % under the efforts the rule reads 1.9 % fast, 75 % in the range
  (261). Leaving out the average cost 0.25 points, training 0.2; pace at a heart rate added nothing, weekly distance
  nothing that held in both halves. Speed over 5 km speed was 1.14 at 800 m, 1.09 at 1,500, 1.03 at 3 km, 0.97 at 10 km
  and 0.93 at the half marathon, near Riegel's power law, which held up to the half in 2,303 runners and read 10 min
  fast at the marathon: the curve ends at the half. A repeated 5 km trial varies by 2.0 %, a 1,500 m by 3.3. A
  twelve-minute test predicted the half marathon with a standard error of 5.2 min. Hills slow a run: the curve reads 2.9
  % fast at 15 to 25 m of climb a km. On four races of one runner the summed speed these bests are read from came within
  0.8 % of the course, the watch's own distance within 1.8 %, so nothing is scaled to it.
- **Source:** [GoldenCheetah OpenData](sources/goldencheetah-opendata-power-tests.md), [Vickers
  2016](sources/vickers-2016-race-times-recreational-runners.md), [Blythe
  2016](sources/blythe-2016-runners-performance-prediction.md), [Laursen
  2007](sources/laursen-2007-running-time-trial-reliability.md), [Alvero-Cruz
  2020](sources/alvero-cruz-2020-cooper-test-half-marathon.md)
- **Strength:** own analysis of open data, efforts inferred, held out by runner but for a second split; a survey, a race
  database and two small studies for the shape and the noise. Judgement: a result's spread (4.5 %) and how far runners
  stray from the shape, which the ranges bore out; the three days and the 10 %, chosen with both halves seen; that a
  trail run says nothing of speed on the flat. The four races' courses are the usual distances, inferred from the
  recordings
- **Checked:** 2026-12-24, by the build (D312) and sport-science-reviewer, post review
- **Used in:** `traen/analytics/ability_curve.py` (`RUN`), `traen/analytics/ability_outings.py`; **Status:** current

### E-S297: Strength volume load and the top set count a set left to the plan at the plan's one weight
- **Claim:** volume load = Σ reps × external load over the performed sets of at least one rep, in kg or lb, all in one
  unit (none on a mix), extras included. It is one of several volume methods, which give substantially different values
  across protocols. A set done each side counts its reps twice (traen's choice). The top set is the heaviest, more reps
  breaking a tie. A set ticked as prescribed counts at its planned reps and load, and a done set whose load was left
  empty at its planned load, only where the plan's minimum equals its maximum: a range or a single bound stays unknown,
  an extra set is never filled, and a typed load of 0 is 0. Neither figure is given when a set at an unknown weight was
  planned heavier than every known one. Assisted, added-to-body-weight and timed sets are in neither figure. A filled
  load records what the athlete says was done; it is no evidence of a maximum.
- **Source:** [McBride et al. 2009](sources/mcbride-2009-resistance-volume-methods.md) for volume load; one athlete's
  word (2026-12-25) for what an empty weight means
- **Strength:** method definition (VL, abstract only); the athlete's confirmation (a ticked set); traen's convention, no
  study (an empty weight, applied to every athlete and to earlier logs); none (each-side doubling)
- **Checked:** 2026-12-25, by sport-science-reviewer, pre and post review (D317)
- **Used in:** `traen/analytics/strength_execution.py` (`set_as_done`, `counted_sets`, `volume_load`, `top_set`),
  `traen/analytics/strength_progression.py`, `traen/analytics/execution_lines.py`,
  `traen/analytics/training_query/snapshot.py`; **Status:** current, full text unread

### E-S298: A set stands for a one rep max through how many reps it was from failure
- **Claim:** the load over the share of the one rep max that its reps to failure are done at. Mean reps (spread
  between people): 3.28 (1.66) at 95 %, 4.94 (1.90) at 90, 7.15 (2.19) at 85, 9.75 (2.51) at 80, 12.37 (2.88) at 75,
  14.80 (3.31) at 70, in straight lines, with one rep at 100 % added. Sets of more than 12 reps to failure are left
  out. Read the other way round, which its authors did not test, the table puts a five rep max at 0.90 of the one rep
  max; a bench press measured 0.88. Its authors give the bench press and the leg press tables of their own; traen
  reads one table for every lift, since the bench table is within about 2 % of it at eight reps and the leg press
  table would put a five rep max at 97 %, where about 85 % was measured. No deadlift was in it. Endurance runners new
  to lifting did 19.8 leg presses at 80 % against weightlifters' 11.8, so an endurance athlete's estimate can read
  high.
- **Source:** [Nuzzo et al. 2024](sources/nuzzo-2024-reps-at-percent-1rm.md), [Reynolds et al.
  2006](sources/reynolds-2006-1rm-from-multiple-rm.md), [Richens and Cleather
  2014](sources/richens-2014-reps-endurance-strength.md)
- **Strength:** meta-analysis (results and figures); two studies, one by its abstract; judgement: the inversion and
  one table for all lifts
- **Checked:** 2026-12-25, by sport-science-reviewer, for the strength history and rep max (D317, pre and post review)
- **Used in:** `traen/analytics/strength_max.py` (`CURVE`, `MOST_REPS`); **Status:** current

### E-S299: The reps a lifter says are left are off by about one, and by a habit of their own
- **Claim:** people get more reps than they said were left, by 0.95 (95 % CI 0.17 to 1.73, very uneven between
  studies), with a spread between people of 1.45 (0.99 to 2.12). Asked after the set the call missed by about one rep
  with 0 to 5 left on a chest press, 0 to 3 on a leg press, and by more than two with 7 to 10 left; trained lifters on
  the bench press by -0.17 (SD 1.00). In one long squat set it missed by 2 to 5 reps. So a stated number carries one
  rep of noise and a habit that lasts, five or more left is no evidence, and the mean error is not corrected. That a
  set done at the plan's reps left errs in the same way is traen's judgement; nobody observed it. Asked at the end of
  each of five sets of 10 at 70 %, the estimate predicted the true reps left in sets 3, 4 and 5. So the app asks once,
  of the last set at the heaviest weight, right after it; that set is the most tired, so the estimate leans low. Once
  the athlete has said what was left after a set, the plan's effort no longer stands for sets as heavy or lighter that
  day, even when the answer says too little to use.
- **Source:** [Halperin et al. 2022](sources/halperin-2022-repetitions-in-reserve.md), [Hackett et al.
  2017](sources/hackett-2017-estimated-reps-to-failure.md), [Hackett et al.
  2012](sources/hackett-2012-estimated-reps-scale.md), [Refalo et al.
  2024](sources/refalo-2024-rir-accuracy-bench.md), [Zourdos et al. 2021](sources/zourdos-2021-rir-proximity-squat.md)
- **Strength:** meta-analysis and four studies, all by their abstracts; judgement: the planned effort and what
  replaces it, the lean of the last set
- **Checked:** 2026-12-25, by sport-science-reviewer, for the strength history and rep max (D317, pre and post review)
- **Used in:** `traen/analytics/strength_max.py` (`OFFSET_SD`, `EASY`, `reps_left`, `evidence_of`),
  `web/src/lib/strength.js` (`repsLeftRow`); **Status:** current

### E-S300: A one rep max can rise several percent a week in an endurance athlete who takes up heavy lifting, and holds for weeks without it
- **Claim:** runners gained 33.2 % in the half squat in 8 weeks, female endurance athletes 40 % (SD 15) in leg
  exercises in 11: 3 to 4 % a week. Trained contact-sport athletes gained 0.9 to 1.8 % a week, held for up to three
  weeks without training and were down 14.5 % after a mean of 7. Two weeks off cost power athletes 0.9 % in the squat.
  So the estimate may move 5 % in a week, growing with the square root of the weeks, in either direction; no rate of
  loss is assumed, and an estimate ends a year after its last set.
- **Source:** [Storen et al. 2008](sources/storen-2008-maximal-strength-running-economy.md), [Vikmoen et al.
  2016](sources/vikmoen-2016-heavy-strength-female-endurance.md), [McMaster et al.
  2013](sources/mcmaster-2013-strength-decay-rates.md), [Hortobagyi et al.
  1993](sources/hortobagyi-1993-detraining-power-athletes.md)
- **Strength:** two small RCTs, a systematic review and a study, by their abstracts; the 5 % is judgement checked by
  simulation (E-S301), the year is judgement
- **Checked:** 2026-12-25, by sport-science-reviewer (D317, pre and post review), who read it at 3 and at 4 %; the
  build raised it to 5 when a lift's own noise went to 4.2 %, so that a fast gain is still followed
- **Used in:** `traen/analytics/strength_max.py` (`WEEKLY`, `LAPSES_DAYS`); **Status:** current

### E-S301: The rep max filter's constants, chosen on invented lifters
- **Claim:** two things are followed for each exercise: the one rep max (5 % a week, any lift 4.2 % from day to day,
  one rep 2.5 %) and how far the athlete's sets stand from the curve (its spread 1.3 times the curve's: 2.3 reps of
  curve and 1.45 of judgement make 1.18, taken wide). On 2,000 invented lifters a case, whose lifts vary by 4.2 % a
  day, all in sets of five, the 80 % range held the true one rep max in 82 % without a test, 76 % on the day of one,
  84 % eight weeks later and 74 to 79 % while gaining 2.5 % a week; with lifts varying by 3 % in 83, 85, 89 and 79 to
  84 %. The estimate missed by 8.0 % without a test, 4.2 % on the day of one, 4.9 to 6.4 % four to eight weeks later
  and up to 9.1 % in a fast gain, which it trails by 1.3 weeks. Unfavourable: for a lifter with a runner's curve
  (E-S298, 1.6 spreads out) it reads 5 to 7 % high before a test, and the true max was under 90 % of it in 15 to 22 %;
  with stated efforts and no test, following the habit is no better than leaving it out (8.2 against 8.0 %). After a
  test it is: 4.9 to 9.1 against 5.8 to 10.4 %. The three rep max is 0.956 of the one rep max with the curve's spread:
  read through the habit it missed by as much and its range held in 69 to 78 %, not 83 to 95 %. When a plan far too
  light is reset after a test the estimate can read about 5 % high until a stated effort or a test.
- **Source:** none
- **Strength:** none: simulation on assumed errors, no real lifter, a judging habit that never changes
- **Checked:** 2026-12-25, by the build (D317), on the sport-science-reviewer's pre review, rerun on the shipped code
  after its post review
- **Used in:** `traen/analytics/strength_max.py` (`NOISE`, `ONE_REP`, `WEEKLY`, `OFFSET_SD`, `followed`); **Status:**
  current

### E-S302: A tested one rep max repeats to about 4 %, and how traen has it tested
- **Claim:** median coefficient of variation between two tests 4.2 % (0.5 to 12.1, in 15 studies), 3.3 % with lifting
  experience and 5.5 % without; a back squat changed for certain by about 5 %. Protocols mostly warm up at 40 to 80 %,
  rest up to 5 minutes and take 3 to 8 attempts. Female endurance athletes learned the test first, then opened about 5
  % under the expected max and added about 5 % after each lift made; men new to lifting gained 2 kg from a first test
  to a second by learning it. So traen tests a lift trained in recent weeks. A failed squat was 102.8 % (SD 1.1) of
  the max, so a miss at most 6 % up makes the single before it the max. The app rounds its step to 2.5 kg or 5 lb, so it
  can be 7.4 % of the first single, and more under an estimate of 46 kg; a miss there leaves the single at what the
  athlete said was left. After a missed first single the weight goes down one step, once (the NSCA's protocol: 2.5 to
  5 % for the upper body, 5 to 10 % for the lower). The first single is at 90 %
  because an untested endurance athlete's estimate can read high (E-S301); that, the steps by the reps left and the
  limit of six are traen's choices.
- **Source:** [Grgic et al. 2020](sources/grgic-2020-1rm-reliability.md), [Comfort and McMahon
  2015](sources/comfort-2015-back-squat-reliability.md), [Vikmoen et al.
  2016](sources/vikmoen-2016-heavy-strength-female-endurance.md), [Urquhart et al.
  2015](sources/urquhart-2015-split-squat-1rm.md), [Carroll et al. 2017](sources/carroll-2017-graded-back-squat.md),
  [HPRC](sources/hprc-nsca-1rm-protocol.md)
- **Strength:** systematic review (results), two studies (protocol) and two by their abstracts; judgement: the
  opening, the steps and the limit
- **Checked:** 2026-12-25, by sport-science-reviewer, for the strength history and rep max (D317, pre and post review)
- **Used in:** `traen/analytics/strength_max.py` (`NOISE`, `NEXT_STEP`, `ladder_of`), `docs/mcp/authoring-contract.md`
  and the Strength screen (the test); **Status:** current

### E-S303: How many reps a person gets at a share of the max is their own, and lasts
- **Claim:** bench press reps to failure repeated a week later to 0.7 reps at 90 and 80 % of the max and 1.1 at 70 %
  (intraclass correlation 0.65, 0.82 and 0.86), against a spread between people of 1.2 to 2.6. A model per person
  fitted better than one for all (R² 0.97 to 0.98 against 0.89 to 0.93). So the rep max follows each athlete's own
  offset from the curve. That the judged effort's habit also lasts is judgement.
- **Source:** [Mitter et al. 2022](sources/mitter-2022-strength-endurance-profiles.md), [Mitter et al.
  2023](sources/mitter-2023-load-repetitions-model.md)
- **Strength:** two studies, one by its abstract; trained lifters, bench and pin press only
- **Checked:** 2026-12-25, by sport-science-reviewer (D317, post review)
- **Used in:** `traen/analytics/strength_max.py` (`State`, `followed`); **Status:** current

### E-S304: The curve is for bars and machines, not for one leg, the body or a light implement
- **Claim:** the pooled squats were with a barbell or a Smith machine and 89 % of the groups lifted with both sides.
  Where the body is most of the load, the outside weight over the curve's share reads far too low. In app data each
  rep was worth more at light loads (a conversion factor of 8 at 10 kg, 17.5 at 80 kg). So those lifts keep their
  history and best set and get no estimate.
- **Source:** [Nuzzo et al. 2024](sources/nuzzo-2024-reps-at-percent-1rm.md), [Marzagao
  2026](sources/marzagao-2026-weight-dependent-1rm.md)
- **Strength:** meta-analysis (what it covers); a preprint by an app's maker with no measured max; judgement: the
  exclusion
- **Checked:** 2026-12-25, by sport-science-reviewer (D317, post review)
- **Used in:** `traen/analytics/strength_catalogue.py` (`_NO_ESTIMATE`); **Status:** current

### E-S305: When a one rep max test is offered, and to whom it is a risk
- **Claim:** the Strength screen offers the test for a lift with three sessions on record and, on two days of the last
  28, a set that said something of its max, so the first single never rests on an old estimate. That does not remove
  learning: untrained women of 66 needed 8 to 9 sessions before a knee extension max settled (young women 3 to 4) and
  gained 22 % by practice; at 75, three sessions were enough. Testing injured 11 of 57 healthy people of 70 to 79, 2 of
  83 aged about 66, both without lifting experience, and none of 61 cardiac patients. No study of people with a current
  injury was found, so the screen says not to test with pain or an injury. How well a max typed from memory matches a
  tested one is unknown.
- **Source:** [Ploutz-Snyder and Giamis 2001](sources/ploutz-snyder-2001-1rm-familiarization.md), [Phillips et al.
  2004](sources/phillips-2004-1rm-reliability-older-adults.md), [Pollock et al.
  1991](sources/pollock-1991-injuries-elderly-training.md), [Shaw et al.
  1995](sources/shaw-1995-1rm-injuries-elderly.md), [Adams et al.
  1999](sources/adams-1999-cardiac-rehab-strength.md)
- **Strength:** five small studies by their abstracts; judgement: the 28 days, the two days, the warning
- **Checked:** 2026-12-25, by sport-science-reviewer (D317, third part, post review)
- **Used in:** `traen/pages/strength.py` (`READY_SESSIONS`, `READY_DAYS`, `READY_WITHIN_DAYS`),
  `web/src/lib/components/strength/MaxCard.svelte`; **Status:** current

### E-S306: The spread of a few AI estimates is their disagreement, not how well the athlete's number is known
- **Claim:** three independent, unbiased estimates would span the true value 75 % of the time (1 − 2 × 0.5³), and three
  agents of one model reading one athlete's data are not independent: over 350 language models, two that were both wrong
  on a question gave the same wrong answer 60 % of the time on one leaderboard. traen's own curve
  misses the next all-out effort by more than about 12 % riding and 9 % running one time in five (E-S291, E-S296), and
  three agents can agree far closer than that.
  So traen shows the median of the agents, which one wild estimate cannot carry off, names the band "lowest to highest
  estimate" and never a range the athlete is likely in, and keeps every estimate away from zones, targets and loads.
- **Source:** [Kim et al. 2025](sources/kim-2025-correlated-llm-errors.md)
- **Strength:** arithmetic; one study by its abstract, on multiple-choice questions, not of fitness
- **Checked:** 2026-12-27, by sport-science-reviewer (D318, pre review)
- **Used in:** `traen/analytics/ai_estimates.py` (`Spread`, `estimated_weeks`); **Status:** current

### E-S307: An all-out effort within a quarter of a duration or distance tests an estimate of that one to about 5 %
- **Claim:** on traen's usual shapes (E-S290, E-S296) a size 1.25 times longer or shorter moves the power by 1.7 to 2.2 %
  at 12 to 60 min and by 3.3 to 4.6 % at 3 and 5 min, and the pace by 0.9 to 1.5 % from 1 mile to the half marathon and
  up to 2.7 % at 1 km. A repeated laboratory trial alone moves 1.3 to 2.9 % at 20 min (E-S139), 2.0 % at 4 min, 2.0 % at
  5 km and 3.3 % at 1,500 m (E-S296). So the step in size is of the order of the effort's own noise from 12 min and 1 km
  up, and about twice it at 3 and 5 min, where a gap under about 5 % says nothing. From 1 to 2 min the power curve falls
  three to four times as steeply as from 10 to 60: 6.3 to 6.7 % for a quarter, 2.7 to 2.8 % for a tenth.
  So Stats sets an all-out effort beside the estimates of the point nearest its size within a quarter of it (a tenth
  under 3 min and 1 km), at its own value, never rescaled, with the size it was all out for in the readout. That size is
  read from the recording at sizes no more than a third apart: on the curve's own few, an even 2-hour race read as its
  best hour, 6 % under what that rider holds for one. One between two points is named and stands on none; one at the
  longest size read is not drawn, nor one over well before a minute or 800 m: its best 30 s above 1.3 times its best minute
  (2.21 / 1.70, E-S290), its 400 m above 1.09 times its 800 m in speed (a judgement). 45 s still reads as a minute, some
  10 % low. Only what the athlete called all out counts: a race may be paced for what comes after it.
- **Source:** [GoldenCheetah OpenData](sources/goldencheetah-opendata-power-tests.md), [MacInnis
  2019](sources/macinnis-2019-tt-reliability.md), [Klitzke Borszcz 2020](sources/klitzke-borszcz-2020-ftp-reliability.md),
  [Laursen 2007](sources/laursen-2007-running-time-trial-reliability.md)
- **Strength:** arithmetic on E-S290's and E-S296's shapes; three small laboratory studies (abstracts) for the noise; the
  cut-offs are a judgement
- **Checked:** 2026-12-27, by sport-science-reviewer (D318, pre and post review), figures recomputed
- **Used in:** `traen/analytics/ai_estimates.py` (`nearest_point`), `traen/analytics/ability_outings.py`
  (`all_out_efforts`), `traen/pages/dashboard/ai_estimates.py`; **Status:** current

### E-S308: A strength session is done at 85 % of its must-do sets, a convention
- **Claim:** a planned strength session reads partial when under 85 % of its planned `must_do` sets were performed;
  `nice_to_have` sets count on neither side, and a session with no required set is judged on all its sets. Under 7
  required sets that means every one; 7 to 13 allow one missed, 14 to 19 two. No source found sets a share of sets at
  which one session counts as done; one hip osteoarthritis trial calls 80 % of the prescribed sets over three months
  high fidelity. Research reports the share itself: 47 men with metastatic prostate cancer attended 79.5 % of sessions
  and lifted a mean 77.4 % of the prescribed reps × sets × load, and the authors warn that attendance alone overstates
  adherence. So the coach's line gives required and optional counts apart. The status
  describes the plan's own marking, not the stimulus lost. Known limits: a whole must-do exercise of three sets can be
  missed at 20 required sets; without a rating or minutes a skipped optional block still scores the plan's full load.
- **Source:** [Fairman et al. 2020](sources/fairman-2020-resistance-dose-adherence.md), [Kjeldsen et al.
  2022](sources/kjeldsen-2022-hip-booster-sap.md) (context, not the threshold)
- **Strength:** none (convention)
- **Checked:** 2026-12-27, by sport-science-reviewer (D319, pre and post review)
- **Used in:** `traen/analytics/execution.py` (`_STRENGTH_DONE_SHARE`, `_classify_completed`),
  `traen/analytics/strength_execution.py`, `traen/analytics/execution_lines.py`; **Status:** current

### E-S309: A prefilled set is a suggestion, and its default leans to the easier record
- **Claim:** no source found tests what a set-logging form should prefill. Defaults move choices (d = 0.68, 95 % CI
  0.53 to 0.83, 58 studies, 73,675 people; choices, not training logs), so an unedited value can be recorded unmeant.
  Progression advice adds 2 to 10 % load once one or two reps over the target are done, so a top-of-range default on a
  fixed load can signal progress nobody made. The rules are judgement. An exact target stands. Inside a range last
  time's set is offered if its load fits today's plan, it met today's fewest reps or its seconds, and it is at most 21
  days old (E-S300); reps are capped at today's most. Otherwise: the fewest reps at a fixed load, or the most reps at a
  range's easiest load (E-S298; for assisted lifts, the most help). In a session a changed load carries on with no more
  reps than were done at it; a missed set carries nothing. A figure is saved only by a tap on or beside it; "Round done"
  and "Log all" save none.
- **Source:** [Jachimowicz et al. 2019](sources/jachimowicz-2019-default-effects.md),
  [ACSM 2009](sources/acsm-2009-progression-models.md)
- **Strength:** meta-analysis (defaults, another field, abstract); position stand (abstract); judgement: the rules
- **Checked:** 2026-12-27, by sport-science-reviewer (D319, pre and post review)
- **Used in:** `traen/analytics/strength_suggestion.py`, `web/src/lib/strength.js`, `web/src/lib/myWeek.js`
  (`BLANK`: a new stretch's time starts not set); **Status:** current

### E-S310: How a set of reps held is read half against half, never first rep to last
- **Claim:** the change from the first rep to the last is the least reliable score of a fade, and a last rep that rises
  hides it. Over 12 × 30 m sprints its CV was 107 and 146 % (ICC 0.17 and 0.30), against 32 and 37 % (0.51 and 0.44) for a
  score that uses every sprint. Over 6 × 4 min in trained runners, first to last reads −1.7, −5.8, +0.8 and −0.8 % and the
  first half against the second −2.0, −5.1, −1.1 and −1.7 % (arithmetic on the group means). traen's own numbers, not
  sourced: at least 4 like reps, each 60 s or longer (30 s on a power meter), and halves as the split. A pace change is read
  with the watch in mind: over courses of 0.4 to 4.3 km a watch's distance varied (1 SD) by 1 to 3 % on an open track, 4 to
  11 % in a city and 3 to 13 % in a forest. How far two reps on the same ground differ is not known. Nor is a pace change
  given between two halves, or the last rep and the others, whose mean grades differ by half a point or more: a point of grade
  costs about 5 % of speed (E-S163).
- **Source:** [Glaister 2008](sources/glaister-2008-fatigue-measures-multiple-sprints.md), [Schoenmakers
  2019](sources/schoenmakers-2019-recovery-duration-thesis.md), [Gilgen-Ammann
  2020](sources/gilgen-ammann-2020-watch-distance.md)
- **Strength:** two small laboratory studies (n = 10 sprinting, n = 12 at 4 min) for the direction; the thresholds are
  heuristics
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review)
- **Used in:** `traen/chat/prompt.py`, `docs/mcp/authoring-contract.md`, `traen/analytics/key_part.py` (`HOLD_MIN_REPS`, `HALF_GRADE_DELTA_PCT`, the reading of a hold),
  `plugins/traen/skills/athlete-notes/SKILL.md`; **Status:** current

### E-S311: A hard set paced well still slows by a few percent
- **Claim:** over 6 × 4 min at the best even effort, cyclists' power fell 4 to 7 % while the last minute's
  heart rate rose 7 to 8 bpm from the first rep to the last (group means, not significant), and the final RPE of runners
  doing the same was about 19; over 3 × 10 min self-paced with long recoveries it fell about 3 % as RPE rose.
  No source sets the fade at which a set has failed (E-S261), so a few percent is no failure in itself and traen names no
  limit.
- **Source:** [Schoenmakers 2019](sources/schoenmakers-2019-recovery-duration-thesis.md), [Villerius
  2008](sources/villerius-2008-self-paced-intervals.md)
- **Strength:** small laboratory studies (n = 11, 12 and 12; one an abstract), group means
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review)
- **Used in:** `traen/chat/prompt.py`, `docs/mcp/authoring-contract.md`, `plugins/traen/skills/athlete-notes/SKILL.md` (judging a key session); **Status:** current

### E-S312: Heart rate is compared between reps over their last 30 s, in reps of 3 min or more
- **Claim:** heart rate lags the work with a time constant of about 58 s (E-S63), so a rep's mean heart rate depends on where
  it began. Two equal reps begun 20 bpm apart differ by 6.1 bpm in their 3-min means and by 1.2 bpm over the last 30 s; in
  2-min reps by 8.4 and 3.3, in 5-min reps by 3.8 and 0.1. With a slower response (81 s) the 3-min figures are 8.0 and 2.6.
  So a rep planned in a heart-rate zone is read on its last 30 s too: in 4-min reps the mean sat 5 to 10 bpm under the last
  minute's, which reads as "below the zone" for a rep that reached it. From 10 min the rep's mean is read instead: heart rate drifts at a
  held output after about 10 to 20 min (E-S65), while a 20 bpm difference at the start moves a 10-min mean by about 2 bpm. The
  10 min is traen's own number. A rep under 3 min is not read against a heart rate at all.
- **Source:** [Hunt 2015](sources/hunt-2015-hr-dynamics-treadmill.md), [Schoenmakers
  2019](sources/schoenmakers-2019-recovery-duration-thesis.md) (Table 7.4)
- **Strength:** arithmetic on E-S63's model; the 3 min and the 30 s are chosen on it
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review), figures recomputed
- **Used in:** `traen/analytics/key_part.py` (`HOLD_MIN_HR_REP_S`, `MEAN_HR_REP_S`: the heart rate beside a hold, and against a
  target); **Status:** current

### E-S313: Longer rest makes self-paced 4-min reps a little faster, at a similar strain
- **Claim:** six 4-min reps as hard as could be kept up. Runners uphill: 14.4, 14.7 and 14.7 km/h with 1, 2 and 4 min of
  rest. Runners on a curved treadmill: 11.6, 11.5 and 12.0 km/h with 1, 2 and 3 min, 3 min faster than all others. Cyclists:
  275, 280 and 286 W, 3 min above 1 min. The studies disagree on where the gain comes; it is 2 to 4 %. Time near VO2max did
  not differ in the last two. In 12 × 30 m sprints the decrement was 4.4 % on a short rest and 2.0 % on a longer one. So
  recoveries are given as taken beside prescribed: reps on longer rests than planned come easier, and the difference is no
  verdict on the set.
- **Source:** [Seiler and Hetlelid 2005](sources/seiler-2005-rest-duration.md), [Schoenmakers
  2019](sources/schoenmakers-2019-recovery-duration-thesis.md), [Glaister
  2008](sources/glaister-2008-fatigue-measures-multiple-sprints.md)
- **Strength:** small laboratory studies (n = 9, 12, 11 and 10; two read as abstracts)
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review)
- **Used in:** `traen/chat/prompt.py`, `docs/mcp/authoring-contract.md`, `traen/analytics/key_part.py` (the recoveries line), `plugins/traen/skills/athlete-notes/SKILL.md`;
  **Status:** current

### E-S314: No rule says when a session reached its stimulus, so traen gives facts and the coach judges
- **Claim:** equal mean output is not an equal stimulus: intervals matched for time and mean power gave 410 ± 207 s against
  286 ± 162 s above 90 % of VO2max, and the load read from heart rate or RPE showed no difference. Pooled, varied-intensity
  intervals gave more time near VO2max than even ones (SMD 0.80, 95 % CI 0.40 to 1.18), while a network meta-analysis found no
  clear difference (0.54, −0.42 to 1.49), and how that time relates to adaptation is not established. No source found defines
  the point at which a completed session has done its work. So traen computes no "achieved": the facts say what was measured
  and what was not, and the outcome is the coach's stored judgement. The five levels of evidence, and the rule that a session
  with neither a recording nor a word from the athlete takes "can't tell" alone, are traen's own conventions.
- **Source:** [Bossi 2020](sources/bossi-2020-power-variation-intervals.md), [Schoenmakers
  2026](sources/schoenmakers-2026-time-near-vo2max.md), [Held 2026](sources/held-2026-interval-designs-network.md)
- **Strength:** one laboratory study (n = 14, abstract) and two meta-analyses that disagree on the size; none for the levels
  (convention)
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review)
- **Used in:** `docs/mcp/authoring-contract.md`, `traen/chat/prompt.py`, `traen/analytics/key_part.py`, `traen/schemas/key_part.py`, `traen/schemas/plan_items.py`
  (`AssessmentFormat`), `traen/coach/items/checks.py` (`VERDICT_NO_EVIDENCE`), `traen/coach/assessments.py`;
  **Status:** current

### E-S315: Steady power on an indoor trainer may be the trainer's, not the rider's pacing
- **Claim:** in ERG mode a smart trainer changes its resistance to hold the target power, so a set that held there says nothing
  of how the rider paced it. traen stores no sign of the mode, so every indoor ride's hold carries the caveat.
- **Source:** [TrainerRoad, no date](sources/trainerroad-nd-smart-trainer-modes.md)
- **Strength:** practitioner (a vendor's description)
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (pre and post review)
- **Used in:** `traen/analytics/key_part.py` (`trainer_may_hold_power`); **Status:** current

### E-S316: A rep's output is on target within ±5 % of it, traen's own number
- **Claim:** the same 5 % is applied to power, speed and heart rate, though it is not the same effort on each: 5 % of a
  threshold heart rate is about a whole zone. So the mean signed deviation stands beside the count.
- **Source:** none
- **Strength:** none (convention)
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (post review)
- **Used in:** `traen/analytics/adherence.py` (`TARGET_TOLERANCE_PCT`), `traen/analytics/key_part.py`; **Status:** current

### E-S317: At a fixed effort or heart rate, output falls
- **Claim:** eight cyclists holding RPE 16 lost 1.6 W/min at 15 and 25 °C and 2.35 W/min at 35 °C. In 4 × 4 min at 90 to
  95 % of peak heart rate, power had to be reduced to keep the heart rate. So a fall across reps with an effort or a
  heart-rate target is what holding the target looks like.
- **Source:** [Tucker R 2006](sources/tucker-2006-fixed-rpe-power.md), [Tucker WJ
  2015](sources/tucker-2015-hr-guided-intervals.md)
- **Strength:** two small laboratory studies (n = 8 and 14), abstracts
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (post review)
- **Used in:** `traen/analytics/key_part.py` (the hold of such reps, and of steady work); **Status:** current

### E-S318: Swum reps are compared where the watch counts one distance; their times stay rough
- **Claim:** a watch counts freestyle well (99.5 % of 15,000 m; 0 % error over 400 m in the best case) and stroke changes
  badly (up to 92 % error on a 200 m medley changing every 25 m). One missed 25 m length is over 2 % of any rep under
  1,250 m. A rep within 2 % of its planned distance was counted as planned, so such reps' times compare. The count, and so
  the pace, is read as wrong where a rep's distance is neither the planned one nor the same number in yards; a whole number
  of 25 m lengths is never read as yards (275 m for 300 is a length missed, 274.3 m is 300 yards). The first length of an
  interval was timed 4.6 s long (limits −4.9 to +14.1) and the last 1.4 s (−4.2 to +6.9). No whole-rep error is reported, so
  a change of a few percent may be the watch.
- **Source:** [Mooney 2017](sources/mooney-2017-swim-monitors.md), [Jacko 2024](sources/jacko-2024-smartwatches-triathlon.md)
- **Strength:** studies (10 and 6 swimmers); the 2 % is arithmetic
- **Checked:** 2026-12-29, by sport-science-reviewer, session facts (post review)
- **Used in:** `traen/analytics/key_part.py` (`SWIM_DISTANCE_TOLERANCE`); **Status:** current

### E-S319: Standing time is left out of a steady session's halves, and "cut short" is said only of the watch's own steps
- **Claim:** a stop with the timer running is stored as 0 W at 0 m/s. A 20-min stop in one half of an even 180 W ride
  reads as a fall or a rise of that half, and hides a real 8 % fall when it is early. So a second with no output and no
  speed is no part of either half; on a ride 0 W under 2 m/s is standing, or walking (E-S178), and 0 W at speed (a descent)
  stays. The plan's warm-up and cool-down are placed on the timer, standing time included, since a planned minute is a timer
  minute: placed on the moving seconds, 4 min at traffic lights read as a 3.4 % fall. A rep under its planned size by more than 10 % was
  stopped only where the watch's own step ended there; a rep found in the signal can be short because its edges were read
  late. A step ended before half its size is paired with no planned rep, and is counted as begun and stopped.
- **Source:** none; simulated recordings
- **Strength:** none (measurement heuristic)
- **Checked:** 2026-12-30, by sport-science-reviewer, session facts (post review)
- **Used in:** `traen/analytics/key_part.py` (`_timed`, `STILL_RIDE_MS`, `_rep_work`, `_begun`); **Status:** current

### E-S320: What an athlete can hold is stable between sessions; what a training block gains them is hardly repeatable
- **Claim:** the same 8-week endurance block repeated after 8 weeks off: ICC of the individual gain 0.19 (0.00 to 0.37)
  for VO2max and 0.20 (0.00 to 0.37) for 15-min power, against 0.98 and 0.96 for the baselines (42 untrained middle-aged
  adults). Pooled trials show no strong evidence of true differences in VO2max gain (24 studies; 1,879 people in 8 trials).
  Four identical interval sessions to exhaustion: SD 9.3 min between and 4.5 min within 22 cyclists, about 0.81 of the
  variance personal. By Spearman-Brown an ICC of 0.19 needs about 5 repeats before a person's own mean outweighs the
  group's (2 at 0.37, never at 0).
- **Source:** [Odden 2026](sources/odden-2026-repeated-training-response.md),
  [Bossi 2024](sources/bossi-2024-delta-interval-variability.md), [Renwick 2024](sources/renwick-2024-sdir-vo2max.md),
  [Bonafiglia 2022](sources/bonafiglia-2022-trainability-ipd.md)
- **Strength:** studies and two meta-analyses, abstracts only; the repeat counts are arithmetic
- **Checked:** 2026-12-30, by sport-science-reviewer, the training-evidence themes (post review)
- **Used in:** `traen/chat/prompt.py`, `plugins/traen/skills/training-evidence/SKILL.md` ("Set it beside their own record"); **Status:** current

### E-S321: A body-weight test repeats to several reps, or to most of a minute on a plank
- **Claim:** maximal chins a week apart: typical error 14.2 % (about 1.4 reps at a mean of 10), smallest real difference
  4 reps, ICC 0.94 (20 male soldiers). Side bridge: 15 to 18 s at 107 to 116 s, real difference 42 to 50 s. Push-ups in
  40 s at home: 1.61 reps at a mean of 12.9, real difference 3.8 at 90 % (31 adults). Push-ups and modified pull-ups in
  15 s: real difference 2 reps (46 adults), which says nothing of a set to failure. A plank to exhaustion: ICC 0.915,
  mean 145 s (SD 72; 120 adults), by arithmetic a typical error of 21 s and a real difference of 58 s. No error was
  found for beginners at a few reps. A review rates the pull-up's reliability moderate to high and the plank's moderate.
- **Source:** [Larsson 2015](sources/larsson-2015-soldier-strength-tests.md), [Lin
  2021](sources/lin-2021-home-fitness-app-reliability.md), [Negrete 2010](sources/negrete-2010-upper-extremity-mdc.md),
  [Bohannon 2018](sources/bohannon-2018-prone-bridge.md), [Cuenca-Garcia
  2022](sources/cuenca-garcia-2022-field-test-reliability.md)
- **Strength:** small studies, two in full text; a systematic review (abstract); arithmetic for the plank
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `traen/chat/prompt.py`, `traen/analytics/goal_measures.py` (`print_exercise_best`),
  `plugins/traen/skills/training-evidence/references/ongoing-goals.md`; **Status:** current

### E-S322: A fall is read at 1.5 typical errors, twice, and like for like
- **Claim:** an unchanged athlete's later test lies below one start test by 1 typical error 24 % of the time, and two
  later tests both do 11 %; at 1.5 errors 14 and 5.5 %, at 2 errors 8 and 2 %, at 2.77 errors 2.5 and 0.5 %. Two later
  tests both lie below the start by any amount 33 % of the time. The best of 4, 8, 12 or 24 equal sessions reads 1.0,
  1.4, 1.6 or 1.9 errors above the usual one. Against such a start two ordinary later days both lie 1.5 errors below it
  17, 26, 33 or 45 % of the time, so a best over a window compares with a best over as many sessions, never with one
  session. A reading whose evidence is no newer than the start's says nothing about change.
- **Source:** none; arithmetic (independent, normal, equal errors); E-S254
- **Strength:** none for the choice of 1.5 errors and two days, nor for a first look after four weeks for a habit and
  four to six for a level kept (judgement)
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `docs/mcp/authoring-contract.md`, `traen/plan/goal_progress.py` (`nothing_newer`, `LATEST_SHOWN`), `traen/coach/items/brief.py`
  (`_progress_lines`), `traen/pages/dashboard/item_measures.py` (`measure_views`),
  `plugins/traen/skills/athlete-notes/SKILL.md`, `plugins/traen/skills/training-evidence/references/ongoing-goals.md`;
  **Status:** current

### E-S323: Eight weeks can add several pull-ups in inactive men; five weeks hardly move strong climbers
- **Claim:** 30 inactive men (21 years) trained to failure twice a week for 8 weeks and went from 4.3 to 7.0, 4.0 to
  12.9 and 2.7 to 6.5 reps, with no untrained control and no repeat error reported. Climbers at 21 to 28 reps gained 2.3
  to 4.3 in 5 weeks against 1.3 in controls, not clearly different. One study was found of women training towards a
  pull-up; its abstract gives no count of those who got there.
- **Source:** [Sepehri Rahnama 2025](sources/sepehri-rahnama-2025-pull-up-training.md), [Vigouroux
  2024](sources/vigouroux-2024-pull-up-climbers.md), [Flanagan 2003](sources/flanagan-2003-women-pull-up.md)
- **Strength:** small trials; one abstract; eight weeks as the first look is read off one trial's length
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `docs/mcp/authoring-contract.md`, `plugins/traen/skills/training-evidence/references/ongoing-goals.md`,
  `plugins/traen/skills/training-evidence/references/strength.md` (Pull-ups),
  `plugins/traen/skills/athlete-notes/SKILL.md` (eight weeks); **Status:** current

### E-S324: A skill is judged on a later day and in its own setting
- **Claim:** delayed retention or transfer shows learning better than performance at the end of practice, and people
  often mistake the second for the first. How far practice misleads in sport is disputed: in 61 papers (2,228 people,
  most studies far too small) reduced feedback frequency had no significant effect at any time point; random practice
  helped retention in the laboratory and almost not in applied settings, where transfer was SMD 0.34, not significant.
  87 % of 23 studies teaching children to swim had no retention or transfer test. No study was found that follows adults
  learning bilateral breathing or a flip turn. 84 % of 3,603 people could swim 25 m and float more than ten years after
  childhood lessons; the abstract gives no result from the time of the lessons.
- **Source:** [Kantak 2012](sources/kantak-2012-learning-performance.md), [Soderstrom
  2015](sources/soderstrom-2015-learning-versus-performance.md), [McKay 2022](sources/mckay-2022-feedback-frequency.md),
  [Czyż 2024a](sources/czyz-2024-contextual-interference-retention.md), [Czyż
  2024b](sources/czyz-2024-contextual-interference-transfer.md), [Minkels
  2025](sources/minkels-2025-learning-to-swim.md), [Rahman 2025](sources/rahman-2025-swim-skill-retention.md)
- **Strength:** narrative reviews and meta-analyses, abstracts only; "more than once" and "without a cue" are judgement
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `docs/mcp/authoring-contract.md`, `traen/coach/items/checks.py` (`goal_fact`), `plugins/traen/skills/athlete-notes/SKILL.md`,
  `plugins/traen/skills/training-evidence/references/ongoing-goals.md`; **Status:** current

### E-S325: One missed day did not harm a forming daily habit; a growing gap goes with not coming back
- **Claim:** over 12 weeks one missed opportunity did not materially affect a forming daily habit, which by fitted
  curves took 18 to 254 days to reach 95 % of its limit (96 volunteers, 82 analysed). For 76 % of 30,110 gym members a
  longer time since the last visit went with a lower chance of one. New members needed at least four bouts a week for
  six weeks in one survey (111). A seven-day step goal with two allowed skips was met on 4.0 days a week, against 3.1
  with a five-day goal and 2.8 with a strict seven, and on the day after a miss 55 % of the time against 44 and 37 %
  (273 randomised). No study was found that tests a short week, so nothing shows that a habit survives one or that one
  harms it.
- **Source:** [Lally 2010](sources/lally-2010-habit-formation.md), [Buyalskaya
  2023](sources/buyalskaya-2023-gym-habit.md), [Kaushal 2015](sources/kaushal-2015-gym-habit.md), [Sharif
  2021](sources/sharif-2021-emergency-reserves.md)
- **Strength:** one large cohort; small studies, two by their abstracts; not judging one short week is judgement
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `traen/chat/prompt.py`, `docs/mcp/authoring-contract.md`, `traen/analytics/goal_measures.py` (`print_weekly_sessions`),
  `plugins/traen/skills/athlete-notes/SKILL.md`, `plugins/traen/skills/training-evidence/references/ongoing-goals.md`;
  **Status:** current

### E-S326: Regular training is counted in days unless the athlete means sessions
- **Claim:** both large gym datasets count days with a visit. A session count rises with split recordings, bricks and
  multisport files, so it errs towards "kept"; a day count misses true doubles. Rehabilitation, mobility and breathwork
  count apart where the plan or the watch names them so (E-S207 for planned ones; for unplanned ones judgement). Any
  other recording counts, a walk or yoga too.
- **Source:** [Milkman 2021](sources/milkman-2021-gym-megastudy.md), [Buyalskaya
  2023](sources/buyalskaya-2023-gym-habit.md); E-S207
- **Strength:** none for the choice (a convention)
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `traen/schemas/plan_items.py` (`SessionCount`), `traen/analytics/goal_measures.py`; **Status:** current

### E-S327: Self-logged training is right on average for distance, and uncertain for one session or a strength diary
- **Claim:** weekly running distance against a watch: ICC 0.88, medians 26.2 and 25.9 km (475 runners). One run: mean
  difference 1.9 %, limits -28 to +40 % (100). Home strength work over 12 weeks: 220 exercises in the diary against 176
  on a hidden accelerometer (54 adults with knee pain). Paper pain diaries claimed 90 % against 11 % real, electronic
  ones reached 94 %. No study was found that measures how completely amateurs log their sets. So a missing log is
  unknown, neither done nor missed, and is asked about while it is fresh.
- **Source:** [Bullock 2024](sources/bullock-2024-self-reported-running.md), [Dideriksen
  2016](sources/dideriksen-2016-self-reported-distance.md), [Nicolson 2018](sources/nicolson-2018-exercise-diaries.md),
  [Stone 2003](sources/stone-2003-paper-diaries.md); E-S26
- **Strength:** studies, three by their abstracts and two in patients; the handling is judgement
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `traen/analytics/goal_measures.py` (`unknown`, `without_log`),
  `plugins/traen/skills/training-evidence/references/ongoing-goals.md`; **Status:** current

### E-S328: Strength holds for months on a small dose; muscle size in older people does not
- **Claim:** beyond E-S234: older women who dropped from two sessions a week to one after 12 weeks still gained about
  5 % on the leg press over 24 weeks (8 % at two) and lost the thigh muscle they had gained. After 16 weeks at three a
  week, a third or a ninth of the dose for 32 weeks kept muscle size in the young and not in the old (70 adults), and
  strength was largely retained even without training.
- **Source:** [Walker 2018](sources/walker-2018-reduced-frequency-older-women.md), [Bickel
  2011](sources/bickel-2011-maintenance-dose.md); E-S234
- **Strength:** two trials, abstracts only, in people new to lifting
- **Checked:** 2026-12-30, by sport-science-reviewer, goals beyond racing (pre; post 2026-12-30)
- **Used in:** `plugins/traen/skills/training-evidence/references/ongoing-goals.md`; **Status:** current

### E-S329: No study measures how far endurance coaches agree when prescribing for one athlete; neighbours differ
- **Claim:** none was found on 2026-12-30. 53 cardiac-rehabilitation clinicians prescribing for the same five
  patients: median (IQR) 83 (13) % of peak heart rate, 4 (2) days a week, 45 (18) min, 12 (18) weeks. 464 sports
  clinicians' return-to-activity advice on five vignettes varied by profession and case. Ten strength coaches rating
  the same AI plans: Fleiss' kappa -0.051 to 0.001; 32 swim experts rating warm-up and cool-down plans: single-rater
  ICC 0.77, item-level alpha 0.55. Twelve world-class Norwegian coaches shared principles and differed by sport in
  volume, frequency and intensity.
- **Source:** [Hansen 2018](sources/hansen-2018-exercise-prescription-variance.md), [Mazer
  2010](sources/mazer-2010-return-to-activity-vignettes.md), [Havers
  2025](sources/havers-2025-ai-strength-plans-coach-ratings.md), [Zhao
  2026](sources/zhao-2026-ai-swim-plans-expert-ratings.md), [Sandbakk
  2025](sources/sandbakk-2025-norwegian-world-class-coaches.md)
- **Strength:** surveys and rating studies in other populations; none for endurance coaches
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/opinion/reader.py` (the rule's split between `material` and `choice`); **Status:** current

### E-S330: A second opinion often differs from the first; whether it is better is mostly unknown
- **Claim:** patient-initiated second opinions usually confirm the first, and brought a major change in diagnosis,
  treatment or prognosis in 10-62 % of cases, more often in treatment than in diagnosis; in oncology 12-69 % changed.
  Accuracy on follow-up is generally unknown and outcome data are missing. None is in coaching.
- **Source:** [Payne 2014](sources/payne-2014-second-opinions.md), [Ruetters
  2016](sources/ruetters-2016-second-opinion-oncology.md)
- **Strength:** two systematic reviews of few, mixed studies (abstracts only)
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/app/tools/opinions.py` and `traen/app/memory.py` (both say the reader can be wrong);
  **Status:** current

### E-S331: A judge who sees the first answer moves towards it; judging first lowers that, in people with no gain shown
- **Claim:** in 1,119,191 screened women a second reader who saw the first reader's recall was likelier to recall too;
  blinded, recall was lower (OR 0.923, 0.864-0.986) with no clear change in cancers found (1.029, 0.970-1.089). 19
  veterinary radiologists: with the AI shown first, 71 % of its flags were adopted against 65 % when they judged first
  (P 0.07); accuracy 91 and 90 %; those who judged first revised 5 % of their disagreements. People move 32-48 % of
  the way towards advice, by how good they think the adviser is. A language model judging school maths passed 71.9 % of
  wrong answers, and 1.2 % when it answered first itself.
- **Source:** [Cooper 2022](sources/cooper-2022-blinding-second-reader.md), [Fogliato
  2022](sources/fogliato-2022-who-goes-first.md), [Bailey 2023](sources/bailey-2023-weight-of-advice.md),
  [Zhou 2026](sources/zhou-2026-judge-answers-first.md)
- **Strength:** one large observational cohort and a meta-analysis (abstracts), one small experiment, one preprint on
  questions with a checkable answer (abstract); none in coaching
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/opinion/reader.py` (the blind first step); **Status:** current

### E-S332: A second model run is not an independent opinion, and a model gives way to a reasoned rebuttal
- **Claim:** nine frontier models from seven families carried about two independent votes' worth of information. Eight
  models that had answered correctly switched to a wrong answer 45.2 % of the time on average when the rebuttal
  carried full reasoning and 16.4 % when it gave the answer alone; most switched more in a follow-up turn than when
  judging both answers side by side. So the reader is never called independent, and withdraws a point only for a named
  fact, record or finding.
- **Source:** [Kohli 2026](sources/kohli-2026-nine-judges-two-votes.md), [Kim & Khashabi
  2025](sources/kim-2025-llm-sycophancy-rebuttal.md); E-S306
- **Strength:** two studies on benchmark questions, none on training plans; the withdrawal rule is judgement
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/opinion/reader.py` (the third step's text), `traen/opinion/report.py` (what a withdrawn point
  states); **Status:** current

### E-S333: What makes a difference between two plans material is traen's own convention
- **Claim:** no source defines it. What bounds the tests: weekly change did not separate injury rates (E-S20, E-S194),
  so no percentage is a reason; a run over 10 % beyond the 30-day longest is the one measured load signal, for running
  (E-S07, E-S230); no taper dose is set by event length, and cuts and lengths are not clearly separated (E-S21); no
  rate of return is tested; what an athlete tolerates repeats, what a block gains them hardly does (E-S320). So
  interval format, distribution, block order, easy-week pattern and a taper's exact length are choices.
- **Source:** E-S07, E-S20, E-S21, E-S194, E-S230, E-S320; [Frandsen
  2025](sources/frandsen-2025-running-session-spikes.md), [Wang
  2023](sources/wang-2023-tapering-endurance-meta-analysis.md)
- **Strength:** none for the tests (convention); the bounds as graded in those entries
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/opinion/reader.py` (the rule for a `material` point), `traen/opinion/report.py` (what code holds
  of it); **Status:** current

### E-S334: One athlete's block or race cannot show whether a changed plan was better
- **Claim:** the gain from one block hardly repeats in the same person (ICC 0.19, E-S320). Race times vary 2.6 %
  between marathons and 2.7-4.2 % between half marathons in the fastest quarter of male runners; the
  slower half varies 1.0-2.3 times as much as the faster half; a strict three-week taper went with 2.6 % in recreational marathoners. To tell a 2.5 % effect
  from 2.6 % noise (two-sided 5 %, power 80 %) takes about 17 races on each side, at 4.2 % about 45. The plan not
  trained is never observed.
- **Source:** [Odden 2026](sources/odden-2026-repeated-training-response.md), [Hopkins & Hewson
  2001](sources/hopkins-2001-race-time-variability.md), [Smyth & Lawlor
  2021](sources/smyth-2021-marathon-taper.md)
- **Strength:** studies (abstracts); the count is the repository's arithmetic
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/opinion/reader.py` (what to watch for, never who was right); **Status:** current

### E-S335: Which plan changes get a second reading is a convention
- **Claim:** no source ranks coaching decisions by need of a second look. `return`: previous injury is the most
  replicated risk factor (E-S228) and return guidance is expert opinion. `taper`: gains are a few percent, and the one
  priority source describes A and C events, not B (E-S81). A gap of 7 days or more in the weeks before a marathon went
  with a 5-8 % slower finish in the same runners, one of 7-13 days with 4.25 %, so "about a week" marks a return, a
  heuristic.
- **Source:** [Feely 2022](sources/feely-2022-training-disruptions.md), [TrainingPeaks
  2026](sources/trainingpeaks-2026-annual-training-plan.md); E-S81, E-S228
- **Strength:** none for the list; one large observational study for the week
- **Checked:** 2026-12-30, by sport-science-reviewer, the second reading of a plan change (pre; post 2026-12-30)
- **Used in:** `traen/chat/prompt.py`, `traen/db/second_opinion_models.py` (the closed list), `traen/opinion/reader.py`,
  `traen/app/tools/opinions.py` and `plugins/traen/skills/athlete-notes/SKILL.md` (what each is); **Status:** current

### E-S336: One session rating carries about a point of its own error, so no single-session RPE margin is defended
- **Claim:** the same 30-min constant bout rated twice: r 0.88, standard error of estimate 1.2 on a 0-10 scale (14
  healthy volunteers, three intensities pooled). The same ergometer session rated twice by 30 professional rowers: ICC
  0.755 (0.412 to 0.910), CV 14.4 %, about 1 point at a rating of 7. In sessions done as planned, riders' ratings
  against their coach's intended ones: moderate to very large errors, a different relation for each rider (11
  cyclists, 747 sessions collected). Athletes rate easy sessions harder than intended on average; moderate and hard
  ones do not differ (27 studies, 20 of them on easy RPE). If a rating's SD is 1.0 to 1.2, an unchanged session rates
  2 or more whole points high 7 to 11 % of the time (arithmetic, ratings rounded to whole points; 2 to 5 %
  unrounded). The rise in overreached triathletes (+0.7 to +2.1, E-S08) was at fixed running speeds on a scale the
  abstract does not name, so it gives no margin for a session rating.
- **Source:** [Herman 2006](sources/herman-2006-session-rpe-reliability.md), [Dai
  2025](sources/dai-2025-session-rpe-rowers.md), [Voet 2022](sources/voet-2022-cyclists-coach-rpe.md), [Inoue
  2022](sources/inoue-2022-coach-athlete-rpe-meta.md); E-S08, E-S168
- **Strength:** small studies; a meta-analysis; arithmetic
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (pre; post 2026-12-30)
- **Used in:** `traen/coach/events.py` (a rating of effort is no event); **Status:** current

### E-S337: Making up a missed session is untested; coaches agree not to squeeze it in, and some replace part of a longer gap
- **Claim:** no trial was found. Practitioners: up to three missed days, carry on and do not squeeze them in; four to
  seven, reschedule selected workouts over up to two weeks (Friel, as summarised by a reader). One or two workouts,
  usually let go, no catching up in a few days; after one to five days off, one to three easy days first; after more
  than six, three to four mostly aerobic days or longer (Mantak). One or two days, play on; more than three, replace
  about 50-75 % over 4-6 weeks, key sessions first, no single day more than 25 % above its prescription (Koop).
  Spacing rests on E-S22; adding the lost distance to another run can pass the 30-day longest by over 10 % (E-S07).
- **Source:** [Friel 2012](sources/friel-2012-missed-workouts.md), [Mantak
  2016](sources/mantak-2016-missed-workout.md), [Koop 2025](sources/koop-2025-missed-training.md); E-S07, E-S22
- **Strength:** practitioner
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (pre; post 2026-12-30)
- **Used in:** `traen/chat/looks.py` (what the coach is told of work not done, and of the days after a gap);
  **Status:** current

### E-S338: No trial compares how often a plan is adjusted
- **Claim:** no study was found that compares event-driven, daily and weekly adjustment. HRV-guided trials have been
  pooled: endurance performance no better than predefined training (E-S80, k = 5). One trial that decided twice a week
  on three markers gained more over 10 km (E-S79, 30 analysed); it gives feasibility among its reasons for a 3- to
  4-day period, 55 % of decisions kept the load, and treadmill speed did not differ. HR-, race-pace- and HRV-based
  prescription showed no group interaction in 28 runners over 6 weeks. Compensating each random deviation in full
  doubles the variance of a stable process (arithmetic). So a cap on looks a day or a week is a limit on cost and
  attention, not a training rule.
- **Source:** [Nuuttila 2022](sources/nuuttila-2022-individualized-endurance-training.md), [Ranieri
  2025](sources/ranieri-2025-race-pace-vs-hrv-runners.md); E-S79, E-S80
- **Strength:** none for the caps; two small trials and a pooled result for the context
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (pre; post 2026-12-30)
- **Used in:** `traen/chat/looks.py` (the limits); **Status:** current

### E-S339: A run of adverse nights is no reason for a look of its own
- **Claim:** a smartwatch alert on resting HR, breathing rate and HRV fired 665 times in 470 health care workers over
  16 weeks; 63 (9 %) were a confirmed respiratory infection, the 153 untested counted as none. Stress, poor sleep,
  hard exercise and alcohol were reported after others. In traen's one measured athlete a multi-day line stood on
  23.7 % of days (E-S183), and the two-channel count did no better than shuffled weeks (E-S180). Overreached runners
  separated on nocturnal HR from day 9 in one sample of 24 (E-S215). Trials that acted on HRV outside its band, in one
  a 7-day mean (E-S223), did not gain significantly in endurance performance (E-S80). No study was found that tests an
  extra plan check on such a reading. So nights are read as days together in the weekly review, in a look made for
  another reason, or on a day the coach set.
- **Source:** [Esmaeilpour 2024](sources/esmaeilpour-2024-wearable-infection-alerts.md); E-S80, E-S180, E-S183,
  E-S215, E-S221, E-S223
- **Strength:** one prospective cohort, not athletes; repo measurement (one athlete)
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (pre; post 2026-12-30)
- **Used in:** `traen/coach/events.py` (no wellness reading is an event); **Status:** current

### E-S340: Which events get a look between reviews is a convention; a reported symptom has the best support
- **Claim:** no source ranks events by need of a prompt look. Symptoms are judged the following day, before load is
  raised (E-S124, a clinical review of one tendinopathy), and prior-week pain was the top feature of an injury model
  that discriminated poorly (E-S222), so a report is not held by a daily limit. Code cannot tell a symptom from a
  routine note, so every note is treated alike. A session without a trace is unknown (E-S26, E-S327): it is asked
  about, never read as missed. Its haste is that a session can only be moved for some days, not lost fitness. Three
  planned days without training is traen's number: the one study of race cost counts gaps of 7 days or more and did
  not study shorter ones (E-S335), a growing gap goes with not coming back (E-S325, gym members), and at 80 %
  completion of five planned days a week such a run happens by chance about 1.7 times a year (arithmetic, misses
  independent).
- **Source:** E-S26, E-S124, E-S222, E-S325, E-S327, E-S335
- **Strength:** none for the list and its numbers (convention)
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (pre; post 2026-12-30)
- **Used in:** `traen/coach/events.py` (the list and its numbers); **Status:** current

### E-S341: An injury on record does not explain an empty training day
- **Claim:** 174 iron-distance triathletes over 26 weeks: 56 % (51 to 61) had an overuse problem at any time, 20 % (18
  to 21) a substantial one. 313 athletes in five sports over 13 weeks: 142 of 419 overuse problems were substantial,
  and time-loss registration caught 40. Continued loading under pain monitoring did no worse than rest (E-S23). So a
  session still planned after an injury was recorded is taken as meant to be done; that the injury explains days only
  until its episode was last written is traen's rule.
- **Source:** [Andersen 2013](sources/andersen-2013-overuse-iron-distance.md), [Clarsen
  2013](sources/clarsen-2013-ostrc-overuse-questionnaire.md); E-S23
- **Strength:** two cohorts (abstracts); none for the rule
- **Checked:** 2026-12-30, by sport-science-reviewer, looks between two weekly reviews (post)
- **Used in:** `traen/plan/items_read.py` (`explained_days`), `traen/coach/events.py`; **Status:** current

### E-S342: What an athlete's time for a day counts, and when a day is over it, are traen's conventions
- **Claim:** no source was found that says what a day's training time counts, which of two statements about one day
  holds, or how far over is over. traen counts the planned minutes of every session, strength and rehab included
  (rehab takes time though its day stays a rest day, E-S207; loads are unchanged, E-S94); a standing commitment only
  where the athlete put it inside their training time; and, by name and in this sum alone, a session tied to that
  weekday, where no session of its sport is planned that day, its sport is not closed and no stretch states its own
  time for the day. A closed sport closes no rehab (E-S207). A day nobody stated is unknown, never 0 and never another
  day's (the principle of E-S26), and so is a day of a stretch that neither states minutes nor closes a sport, unless
  another stretch over it states them. That the usual time holds over a stretch is a statement too: a form asks for it
  and never assumes it (E-S309). Of two stretches that state minutes the shorter holds, a tie the lesser, so an older
  short one stands over a later, stricter long one. Over is said from 5 whole minutes, on today and later days. An
  unresolved session, planned swim minutes (E-S138) and a club night hidden by another session of its sport (rehab
  hides a strength class) err low; one planned under another sport counts twice, and the line names it. Looking back,
  an ended stretch holds to the day before it was ended, one added and ended on one day never did, nor did a withdrawn
  one; a day a stretch leaves with no time explains an empty day, a weekday whose usual time is 0 does not.
- **Source:** none; E-S26, E-S94, E-S138, E-S207, E-S309
- **Strength:** none (convention)
- **Checked:** 2026-12-31, by sport-science-reviewer, the athlete's own week (pre and post)
- **Used in:** `traen/plan/my_week.py` (`time_on`, `days_outside`, `closed_on`, `without_time`, `OVER_FROM_MIN`),
  `traen/plan/items_read.py` (`_entries_as_held`), `traen/coach/events.py` (`no_trace`, `gap`),
  `web/src/lib/myWeek.js` (`BLANK`); **Status:** current

### E-S343: The time an athlete has bounds a day and says nothing of the load they tolerate; whether planners fill it is untested
- **Claim:** the load signal traen flags for running is a session over 10 % beyond the 30-day longest (E-S07); weekly
  change did not separate injury rates overall (E-S20, E-S194). None of them reads the hours available, so more time on a day
  or a trip changes no load figure and quiets no flag. No study was found that tests, in coaches or language models,
  whether a training plan grows to the time stated. That "a limit, never a target" prevents it is traen's claim and
  untested: the paired run that would test it had not been run on 2026-12-31. Until it has, no reader sums the time
  over a week or says how much of a day's the plan uses or leaves.
- **Source:** E-S07, E-S20, E-S194; none for the filling
- **Strength:** as graded in those entries; none for the filling
- **Checked:** 2026-12-31, by sport-science-reviewer, the athlete's own week (pre and post; web search summaries only)
- **Used in:** `traen/plan/my_week.py`, `docs/mcp/authoring-contract.md` ("Plan items", `schedule`); **Status:** current

### E-S344: Who sets a training limit decides where traen keeps it and when it is asked about; all of it is convention
- **Claim:** no source was found that sorts training limits by who set them, or says when an athlete's own limit should
  be questioned (as E-S28 for a rule's review). traen keeps what the athlete sets for themselves as theirs (`profile`)
  and what a present injury or illness or a clinician sets as a `rule`. A setter nobody stated is unknown, never read as
  the athlete (the principle of E-S26). A limit only holds training back: a least amount is a preference, and a rest day
  they asked for is a limit, the stricter reading (E-S208). A limit of theirs closes only what it names, since they can
  widen it themselves; where it guards an old injury other training may load the same tissue (E-S24, E-S347), so the
  coach weighs why they set it. The coach asks when a limit stands in the goal's way, never because of its age; leaving
  one errs toward less training. A lasting condition is no illness episode: an active one explains every empty day, and
  once it covers the 56 days a reference may reach back, no night is left in it.
- **Source:** none; E-S24, E-S26, E-S28, E-S116, E-S208, E-S347
- **Strength:** none (convention)
- **Checked:** 2027-01-01, by sport-science-reviewer, the athlete's own profile entries (pre and post)
- **Used in:** `traen/schemas/plan_items.py` (`profile`, `rule`), `traen/coach/items/checks.py`,
  `traen/chat/prompt.py`, `traen/app/athlete_card.py`, `docs/mcp/authoring-contract.md` (`profile`, `rule`,
  `schedule`), `plugins/traen/skills/athlete-notes/SKILL.md` (point 7), `web/src/lib/ownProfile.js` (`LIMITS`); **Status:** current

### E-S345: How far a preference binds a plan against a goal is a convention; being heard goes with motivation, its effect on results is not settled
- **Claim:** athletes who feel their coach explains, listens and offers choice report more autonomous motivation (rho
  0.39; 131 samples, 38,844 athletes and exercisers, three quarters of the studies cross-sectional). In 336 German
  national-squad athletes, training fitted to their wishes and a say in it went with better multi-year development
  (questionnaire, correlational). A plan with built-in choice and a rigid one were followed equally by 30 sedentary
  adults (Montgomery 2026, in the `motivation` theme). In 77 adults at risk of type 2 diabetes, choosing between
  interval and continuous training raised neither perceived autonomy support nor motivation over a set one; activity and
  fitness rose over time in the choice arm (4 weeks, preliminary). An opinion paper accepts that the most effective
  training is at times set aside for the athlete's wishes. No study was found that tests how a coach should settle a
  preference against a goal. That the coach follows it until the athlete chooses otherwise, and says why where the goal
  needs it, is traen's convention.
- **Source:** [Mossman 2022](sources/mossman-2022-autonomy-support-sport.md), [Sigmund & Güllich
  2022](sources/sigmund-2022-athlete-codetermination.md), [Wackerhage & Schoenfeld
  2021](sources/wackerhage-2021-evidence-informed-training-plans.md), [Santos
  2025](sources/santos-2025-choice-of-training-type.md)
- **Strength:** meta-analysis and one survey for the association, one small trial on choice (search summaries); none
  for the rule
- **Checked:** 2027-01-01, by sport-science-reviewer, the athlete's own profile entries (pre and post)
- **Used in:** `docs/mcp/authoring-contract.md` (`profile`), `traen/chat/prompt.py`, `traen/opinion/reader.py` (a
  preference set aside with its reason is a `choice`); **Status:** current

### E-S346: Equipment an athlete has not listed is unknown; whether a listed item draws sessions onto it is untested
- **Claim:** silence about equipment is no lack of it (the principle of E-S26 and E-S342), so the coach asks. No study
  was found that tests, in coaches or language models, whether equipment named each time the plan is read draws sessions
  onto it: the open question of E-S343, for things instead of time.
- **Source:** none; E-S26, E-S342, E-S343
- **Strength:** none (convention)
- **Checked:** 2027-01-01, by sport-science-reviewer, the athlete's own profile entries (pre and post; one web
  search)
- **Used in:** `docs/mcp/authoring-contract.md` (`profile`), `traen/chat/prompt.py`, `traen/app/athlete_card.py`,
  `traen/coach/items/brief.py` (`their_preferences_and_equipment`); **Status:** current

### E-S347: Hopping and jumping load the Achilles tendon as much as running does; walking and heel raises less
- **Claim:** peak tendon load in body weights. 11 studies: walking 2.7 to 3.95, running 4.15 to 7.71, strengthening
  exercises 0.41 to 7.3. 24 male recreational runners with Achilles tendinopathy: heel raises and walking 1.10 to 2.76,
  running, jumping and hopping 5.13 to 6.35, load and pain at best weakly related. 8 healthy adults: 0.5 (seated heel
  raise) to 7.3 (forward single-leg hop). So "no running" for this tendon leaves exercises open that load it as much:
  E-S24's principle, measured for one tissue. It gives no dose that is safe.
- **Source:** [Demangeot 2023](sources/demangeot-2023-achilles-load-normative-values.md), [Sancho
  2023](sources/sancho-2023-achilles-forces-rehab-exercises.md), [Baxter
  2021](sources/baxter-2021-achilles-exercise-progression.md); E-S24
- **Strength:** systematic review and two laboratory studies (abstracts only)
- **Checked:** 2027-01-01, by sport-science-reviewer, the athlete's own profile entries (pre and post)
- **Used in:** `plugins/traen/skills/athlete-notes/SKILL.md` (point 7 says of the athlete's own limit, and never of a
  rule, that it closes only what it names); **Status:** current

### E-S348: A typed body weight is one dated reading; the later of it and the newest weigh-in counts
- **Claim:** convention: no source was found on whether a typed weight or an older weigh-in is nearer the truth on a
  day. What bounds it: self-reported weight read 0.94 kg low (95 % CI 0.71 to 1.17; 21 studies, 18,749 women of
  reproductive age) and height 0.36 cm high (0.20 to 0.51); a review of 62 publications found the same directions in
  both sexes. In 167 recreational marathon runners weight read 0.65 kg low, and 1,618 endurance athletes understated it
  too, within a normal day's variation. A first-morning weight moves about 0.5 kg from day to day (E-S85). So the later
  day wins, a tie goes to the measurement, and a typed value is marked as the athlete's own and enters no mean, load,
  zone or threshold. Where the week to an FTP test holds no weigh-in, the Profile divides by the newest typed weight,
  however far its day is from the test's, and prints that day; the tools print no ratio there (E-S89, E-S104). That too
  is convention. Age and height are shown and read by no formula.
- **Source:** [Seijo 2018](sources/seijo-2018-self-reported-weight-women.md), [Maukonen
  2018](sources/maukonen-2018-measured-vs-self-reported.md), [Knechtle
  2012](sources/knechtle-2012-estimation-bias-endurance-athletes.md), [Nikolaidis
  2020](sources/nikolaidis-2020-marathon-runners-self-reported-mass.md); E-S85, E-S89, E-S104, E-S126
- **Strength:** meta-analysis for the bias (one population, abstract only), two athlete samples (abstracts only); none
  for the rules
- **Checked:** 2027-01-01, by sport-science-reviewer, the athlete's own profile entries (pre and post)
- **Used in:** `traen/pages/dashboard/profile.py` (`body_rows`, `you_line`, `_per_kg`),
  `traen/coach/items/profile_edit.py` (`state_values`); **Status:** current
