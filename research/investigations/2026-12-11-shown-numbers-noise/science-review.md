# Sport-science pre review: the HRV band idea

The `sport-science-reviewer` (`.claude/agents/sport-science-reviewer.md`), run by the principal of
`research/sessions/2026-12-11-tools-and-memory.md` on 2026-12-12, in parallel with this investigation's own
`review.md`, on the idea the investigation suggests. Nothing was proposed for build and the owner had decided
nothing. Its brief named four options: (a) leave the rule and print the band's noise-alone rate, or the 7-day mean's
own noise interval, beside the word; (b) set the band on the noise of the quantity compared (the 7-day mean against
its reference); (c) drop the 3-night means, or print a noise band with them; (d) leave everything as it is. Its
report follows as returned, its lists and tables kept; it holds no athlete values (simulations on independent
Gaussian nights, and the sources). The new evidence entries and source notes it proposes are proposals only: they
enter `science/` through the normal process, if the owner takes the idea forward (research/README.md, "Review").

## Verdict

REVISE (pre): traen's ±0.5 band is the HRV-guided trials' own rule, so its noise-alone rate of about 0.29 belongs to
that rule and is no encoding error. Option (b) rests on a misreading of that literature. Option (a) is the
best-supported change, but only as a calibrated noise interval, and only after `science/` sources the 0.5, records
the rate and the skill's 19 % is reconciled.

## Claims checked

1. **The HRV word's construct:** the back-transformed 7-day mean of ln overnight HRV (at least 5 of 7 nights) is
   scored against the median of the 28 nights before those seven (at least 21 nights for a word), with the band at
   ±0.5 × max(1.4826 MAD, 0.05 ln). SOUND as an encoding of the HRV-guided rule.
   - Basis: Plews 2012 (Plews 2014 thesis, ch. 3: the SWC from the athlete's CV in ln rMSSD over the first two weeks,
     a change beyond 0.5 of it worthwhile, read on the 7-day rolling average); Plews 2017 (0.5 × the CV of the first
     light week, Monday-Sunday means); Vesterinen 2016 (E-S223, methods re-read: "mean ± 0.5 * SD" from "RMSSD values
     of four weeks", updated once); Javaloyes 2019 (mean ± 0.5 × SD of ln rMSSD over a 4-week baseline, updated after
     4 weeks, on the 7-day rolling mean, citing Plews 2012); Nuuttila 2022 (E-S79: a 4-week rolling average ± 0.5
     SD, constantly updated); Casanova-Lizón 2025 (the same rule); AIS 2023 (within-athlete CV × 0.5 over a rolling
     60 days). 0.5 × SD(ln) equals Plews's 0.5 × CV of ln rMSSD.
   - traen differs from the trials in three ways: a median and MAD for the mean and SD; a reference that rolls and
     ends 7 nights back (E-S217), where the trials held it fixed for four weeks; overnight wrist HRV, which only
     Nuuttila's trial used.
   - Plews 2012 was read only through the thesis chapter; Plews 2013 (Sports Med) was not reached.
   - Encoded at `traen/analytics/wellness_view.py:302-307`, `:504-541`.
2. **The multiple 0.5 as a "worthwhile" change:** WEAK, and UNSOURCED in `science/`.
   - Basis: Buchheit 2014 (0.5 or 1 × CV both in use, no evidence a change beyond any CV fraction matters); AIS 2023
     (the 0.5 justified only because an SWC cannot be quantified for HR or HRV); Manresa-Rocamora 2021 (3 of 8 trials
     ±0.5 SD, 3 mean − 1 SD on single days, "unclear which approach may be superior"); Schaffarczyk & Sperlich 2026
     (no consensus); the skill lists band widths as never compared.
   - The constants cite E-S84 (`evidence.md:801`), which covers weekly averaging and the 3-day minimum, not the 0.5.
     E-S223 describes the band but is not cited at the constant. Lundstrom 2023 (IJSM review) was not reached.
   - Encoded at `wellness_view.py:307` and `:1093-1095` ("engineering reference band").
3. **Noise alone crosses the ±0.5 band on about 0.30 of scored days:** SOUND, and arithmetic, not specific to one
   athlete. The reviewer's simulation of traen's rule on independent Gaussian ln nights (scale-free while the floor
   does not bind; no athlete data):

   | Nights in the week / reference | Outside ±0.5 |
   |---|---|
   | 7 / 28 | 0.287 (low side 0.142) |
   | 5 / 28 | 0.346 |
   | 7 / 21 | 0.318 |
   | 5 / 21 | 0.370 |

   Autocorrelated night noise raises it (AR(1) 0.2: 0.363). The trials' own rule (a fixed 28-day mean ± 0.5 SD)
   gives 0.249; a band with a known centre and width 0.186. Encoded at `wellness_view.py:529-541`; printed first at
   `latest_readings.py:158-169`.
4. **"The 7-day mean's sampling spread against a 28-night median is about ±1.0 nightly spreads":** SOUND as the
   comparison's 95 % noise interval, not as its spread. Simulated half-widths ±0.98 (7/28), ±1.12 (5/28), ±1.21
   (5/21). Its SD is about 0.45 spreads with a known spread, 0.49 with the MAD estimate; the lab's components (0.38
   and 0.24) are right. The band is about one standard error of the comparison wide.
5. **Option (b)'s premise, that the literature computes its SWC on the noise of the 7-day average:** WRONG. Every
   source read that names the values uses the daily values over the baseline (Plews 2012; Plews 2017, whose one-week
   baseline makes its CV one of daily values; AIS 2023; Nuuttila 2022); Vesterinen and Javaloyes do not say, and both
   cite Plews 2012. No source read uses the SD of 7-day averages, and 0.5 × that SD would be a narrower band, not a
   wider one: overlapping 7-day means in a 28-day baseline spread by about 0.31 of the nightly SD, and noise alone
   then crosses the band on 0.72 of days (simulation). A band at the 95 % noise interval is Hopkins 2017's
   unusual-change rule (SWC set to zero), which no HRV-guided trial used.
6. **Option (b)'s consequence:** it errs in the less safe direction (the low-word rate by a whole-week shift;
   simulation):

   | Week's true shift (robust spreads) | ±0.5 band (now) | ±1.0 band (b) |
   |---|---|---|
   | none (false alarm) | 0.14 | 0.02 |
   | −0.5 (the trials' SWC) | 0.51 | 0.17 |
   | −1.0 | 0.87 | 0.53 |
   | −1.5 | 0.99 | 0.86 |

   The band also drives the concern and alarm streaks (`wellness_view.py:1153-1180`), Today's HRV lines
   (`readiness.py:92`) and the headroom gate's veto (`execution_flags.py:90-110`, for which E-S183 names withholding
   as the safe direction), so (b) changes a gate, not only what is printed.
7. **Option (a), a reading shown with its own noise beside the SWC:** SOUND. Buchheit 2014 (an ideal measure's error
   is under half the SWC; Fig. 7, a change outside the trivial zone whose CV overlaps zero and the SWC is
   "unclear"); Hopkins 2017 (the error of an average of n is TE/√n; when TE exceeds half the SWC, small changes are
   unclear; error rates are best found by simulation); Swinton 2018 (the change ± TE must lie beyond the SWC). A 7-day
   mean's error is about 0.38 nightly SD, three quarters of a 0.5 SWC. Not yet encoded.
8. **The plain normal interval ±1.96 × s × √(1/n7 + π/(2·n28)):** WRONG if used as the printed band: it covers zero
   on only 0.91-0.92 of noise-only endpoints, because s is itself estimated by MAD from 21-28 nights.
9. **"Three nights is the shortest informative average", applied to the trailing 3-night mean (E-S218, via Plews
   2014):** WEAK. Plews 2014 (abstract; the thesis gave only chapter 5's abstract) shows that at least 3 randomly
   selected days reproduce a week's mean change at group level, not that a trailing 3-night mean can be read on its
   own. Against the reference median a 3-night mean's 95 % noise interval is ±1.38 spreads, and noise alone puts it
   beyond ±0.5 on 0.44 of days. Encoded at `wellness_view.py:131`, `:695-697`; `latest_readings.py:24-28`;
   `dose.py:986-990`.
10. **The skill's "An unchanged person's 7-day mean sits outside a ±0.5 SD band about 19 % of the time":** WEAK.
    Right for a known band (P(|Z| > 1.32) = 0.186), but every band in use is estimated: 0.25 with the trials' rule,
    0.29-0.37 with traen's. Encoded at `plugins/traen/skills/training-evidence/references/recovery-readiness.md:194-196`.
11. **"HRV alone never changes training" (the wellness summary's `hrv_method`):** WRONG. It contradicts E-S223 (the
    standard rule gates on HRV alone) and E-S183 (the headroom gate's single-channel veto), and it puts a rule in a
    tool result, which CLAUDE.md forbids. Encoded at `wellness_view.py:1490-1493`.
12. **Resting-HR and sleep words at |z| ≥ 1 on the 7-day mean:** UNSOURCED as a band (E-S183 names it a heuristic).
    It sits about 2 standard errors out: noise-alone rate 0.02-0.04 (the lab) against HRV's 0.29, so the two words
    printed side by side differ about eightfold in false-alarm rate, and nothing in the line shows it. For sleep a
    7-day mean is compared with a 28-night median, which tilts words toward the skewed side; the trials compare mean
    with mean; the lab's S1 (n = 1, unreviewed) points the same way. Encoded at `wellness_view.py:257`, `:701-707`.
13. **The lab's reading of the sources** (0.5 × within-athlete SD or CV; AIS: rolling 60-day CV, 0.5 unsupported, no
    false-positive rate; no published noise-alone rate): SOUND but thin. The lab read Vesterinen as an abstract only;
    no newer report of a noise-alone rate was found (AIS 2023, Casanova-Lizón 2025 and Schaffarczyk 2026 report
    none); the lab's NOR of 0.53 is a ratio of rates on one athlete and does not say which words are noise; its
    "noise" includes transient biology, which the 7-day mean is meant to average out.
14. **The concern streak's noise-only rate of 6.9 % (E-S183):** SOUND: the reviewer's simulation reproduces 0.067
    (rolling references, independent nights).

## Must change (if the idea is taken forward)

1. **Drop option (b) as framed:** its premise is wrong (claim 5), it errs toward missed drops and moves the gate
   (claim 6), and no trial supports any band width (claim 2). Take it forward only re-framed as an unusual-change
   threshold with no trial behind it, with its miss rates and its effect on the streaks, Today's lines and the
   headroom gate shown to the owner.
2. **Source the 0.5:** E-S84 is cited for a constant it does not cover. Add E-S251 (below), cite it at
   `HRV_REFERENCE_BAND_SIGMA` (`wellness_view.py:307`), replace "engineering reference band" in `HrvTrendSignal.band`'s
   description (`:1093-1095`) with the trials' band and its E-ID, and take the constant off E-S84's "Used in".
3. **Record the word's noise-alone rate before any option ships** (E-S252), and in the same change correct the
   skill's "about 19 %": it holds for a known band, while an estimated band, as the trials and traen estimate it, is
   crossed on a quarter to a third of days (`science/README.md`: the skill and the entry must not disagree).
4. **If (a) is built, print the comparison's interval, not a rate, and calibrate it:** the 95 % interval of (7-day
   mean − reference median) from the nights actually counted, its half-width from a simulated multiplier by (n7,
   n28) (about ±0.98, ±1.12, ±1.08 and ±1.21 robust spreads at 7/28, 5/28, 7/21 and 5/21), back-transformed to ms,
   saying it assumes independent nights; never the plain normal formula. The noise-alone rate is a constant of the
   rule (0.29-0.37 by night counts): at most one line in the method note.
5. **Narrow E-S218** (claim 9) to "at least 3 random days reproduce a week's change at group level; a trailing
   3-night mean is not tested", with the ±1.38 interval, and re-read Plews 2014 beyond its abstract before (c) rests
   on it.

## Should change

1. Delete "HRV alone never changes training" from `hrv_method` (claim 11) and state only the method.
2. For (c), the 3-night figure: say its noise once in the readings' head (95 % about ±1.4 spreads under
   independence), or drop it for sleep. The science supports either, not the bare figure; the owner's call.
3. Sleep's 7-day word: compare like with like (the 7-day mean against the reference's mean, or medians on both
   sides). An interval from (a) applied to sleep would inherit the current bias.
4. The order of the readings: no evidence puts HRV first for overnight wrist data (E-S215: nocturnal HR's AUC 0.845
   against ln rMSSD's 0.738, HR separating from day 9 and HRV from day 10; the lab's control found resting HR's word
   above its noise). A reworked head should not claim a precedence the evidence does not give.
5. The Buchheit 2014 note should record that it attributes "1 × CV" to Plews 2012 and 2013b, while Plews's own
   chapter 3 states 0.5 (an attribution conflict that does not change the rule).

## Tests the science needs

- The noise-alone rate through traen's own `_compute_hrv_endpoint` on independent Gaussian ln nights (σ 0.12, fixed
  seed, at least 20,000 endpoints): non-typical 0.287 ± 0.01 and low 0.142 ± 0.007 at 7 and 28 nights; 0.370 ± 0.012
  at 5 and 21.
- The trials' boundary: with a reference spread above the floor, a 7-day ln mean at median − 0.49 s reads `typical`
  and at − 0.51 s reads `low_outside`, and the mirror for high.
- The concern streak (at least 3 consecutive `low_outside` endpoints) fires on 0.067 ± 0.01 of days on rolling
  independent nights (E-S183).
- If (a) is built: the printed 95 % interval contains the reference median on 0.95 ± 0.01 of noise-only endpoints at
  (7, 28), (5, 28), (7, 21) and (5, 21); a whole-week shift of −1.0 robust spread reads `low_outside` on 0.87 ± 0.02.
- If (c) keeps a banded 3-night figure: coverage 0.95 ± 0.01 at 3 and 28 nights (±1.38 spreads).
- If (b) is ever built: its change pins the sensitivity rows at its width and the concern rate at that width.

## Proposed evidence entries (for a promotion, not added here)

- **E-S251:** HRV-guided protocols judge a 7-day mean against 0.5 × the athlete's day-to-day SD or CV; the multiple
  has no outcome derivation. Sources: Plews 2014 thesis, Plews 2017, Vesterinen 2016, Javaloyes 2019, Nuuttila 2022,
  Casanova-Lizón 2025, AIS 2023 (Bellenger et al.), Manresa-Rocamora 2021, Buchheit 2014, Schaffarczyk & Sperlich
  2026. Strength: method definitions (RCTs, case reports), a practitioner guideline, none for the multiple itself.
- **E-S252:** a 7-day mean read against an estimated ±0.5 band is outside it on about 0.29 of days from noise alone
  (the simulation rows above; the trials' rule 0.249; a known band 0.186; the comparison's 95 % noise interval;
  the sensitivity rows; the concern streak 0.067; a 3-night mean's ±1.38). Source: arithmetic and simulation.
- **E-S253:** an individual's change is read against the smallest worthwhile change and its own noise together
  (Buchheit 2014, Hopkins 2017, Swinton 2018).
- Amendments: narrow **E-S218** (claim 9); take `HRV_REFERENCE_BAND_SIGMA` off **E-S84**'s "Used in"; add to **E-S223**
  that Javaloyes 2019, Nuuttila 2022 and Casanova-Lizón 2025 used the same multiple.

The reviewer also drafted source notes for Plews 2014 (thesis), Plews 2017, Javaloyes 2019, AIS 2023, Hopkins 2017,
Swinton 2018, Schaffarczyk & Sperlich 2026 and Casanova-Lizón 2025, and updates to the Vesterinen 2016, Nuuttila
2022, Manresa-Rocamora 2021 and Buchheit 2014 notes; all were read through a summariser. Not reachable, so not relied
on: Javaloyes's doctoral thesis, Lundstrom 2023, PubMed abstracts behind a captcha, Plews 2013 (Sports Med) and
Plews 2014's methods.
