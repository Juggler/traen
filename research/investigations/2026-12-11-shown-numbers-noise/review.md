# Review: 2026-12-11-shown-numbers-noise

Reviewer: a fresh `research-reviewer` (run as a general-purpose agent with the definition's body, session
`research/sessions/2026-12-11-tools-and-memory.md`), 2026-12-12. Read in order: the claim (`finding.md`, first
paragraph), `prereg.md` and the ledger's lines, the code and the private outputs (re-run), then `log.md`, the rest of
`finding.md` and `README.md`. Every number below is a rate, a ratio, a correlation or an interval; the outputs with the
athlete's values are in the private folder's `review/` subfolder.

## Verdict

**unsupported.** The numbers are real: every one reproduces exactly, the export matches an independent query, there
was no leakage, and two parts hold under attack: the resting-HR control, and noise alone crossing the HRV ±0.5 band
on about 0.30 of days (arithmetic, true of any independent noise). What the claim reads into the numbers does not hold.
NOR is not the share of HRV words that noise produced. Models that match the real nights' replication put that share
at 0.31-0.44 (0.18-0.47 across every model tried), below NOR (0.53) in 80-100 % of simulated years, and no model
reaches the "mostly" of H1. The HRV and resting-HR 3-night means carry persistent
signal, so "inside their noise" does not mean noise. The contrast with resting HR comes mostly from its cut (1.0
against 0.5), not from HRV being noisier. Both primaries ended undecided.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 2 | Computations sound and reproduced exactly; but the statistic does not measure what the claim reads into it (attack 2, own test), an alternative the researcher did not test |
| Originality | 1 | The band-inside-noise arithmetic and judging a change against its typical error and smallest worthwhile change are known (Hopkins 2004, Buchheit 2014, SPC false-alarm rates; traen's E-S183, E-S217, E-S218); the athlete's own noise moves the HRV rate by at most 0.02 |
| Strength of evidence | 2 | One held-out year, one athlete, one confirmatory run; both primaries undecided, NOR interval 0.43-0.71 |
| Practical significance | 2 | Would refine what traen prints beside the HRV word (its noise-alone rate); the corrected size (0.3-0.45 of HRV words) is still notable; no coaching decision shown to change |
| Robustness and generalisability | 2 | Holds across null constructions and bootstrap blocks for this athlete, but NOR moves from 0.45 to 0.65 between the halves of the year and rises if the night noise persists; sleep depends on the null; n = 1 |
| Feasibility of further investigation | 3 | A cheap, decisive test exists: preregister the false-word share (own test A and B) on the athlete's next unseen stretch of nights; other athletes need data the lab lacks |

## Provenance checks

- **Ledger.** The prereg was frozen at 00:07:00Z and its file still hashes to the ledger's sha256. One confirmatory run
  (`heldout-2026`, 00:08:08Z, no rerun). One redaction of `log.md` afterwards.
- **Re-run.** `code/confirm.py` re-run with the ledger's arguments: output identical to the private log, whose sha256
  matches the ledger. Replayed in a private copy: `explore.py`, `explore_nulls.py` and `power_hrv.py` reproduce their
  pre-freeze outputs exactly, and the 2023 lines of `explore_by_year.txt` reproduce with `analysis.py`.
  `power_hrv.py` and `explore_nulls.py` were edited after the confirmatory run, to move the athlete's figures into a
  private `params.json`; the replay shows the edit changed no result. `power_years.txt` has no committed generator.
- **Data.** An independent query of each month's counts and sums of the three metrics, 2025-11 to 2026-12, matches
  the export: 0 mismatches (`review/check_export.py`).
- **Step 0.** The numpy rules agree with traen's own functions on every held-out scored day. traen's `latest` line
  prints the band word (`latest_readings._hrv`, `band or state`) and the 3-night mean with no band
  (`dose._three_nights`), so the measured object is what the coach sees.

## Attacks

1. **Time and leakage.** The held-out files were written 25 s after the freeze. No file older than the freeze holds a
   held-out night: the exploration exports and traen's words on them end with 2025. The declared leaks are small.
   E-S183's 2026 streak rates were seen before freezing. The orientation `wellness` call showed the latest 28 days of
   the held-out year. The result went against the researcher's expectation (exploration
   NOR about 0.9, held-out 0.53). No leakage that could favour the claim.
2. **The plan.** The confirmatory analysis is the frozen one, run once. The forking paths are all disclosed: three
   nulls, `resample` primary; the cut E3 < 0.15 set where the exploration years' bounds fell; H2 moved to the
   secondaries after the power check. The claim then reports the point estimates of two undecided primaries and the
   noise-alone rates, which were not frozen as a hypothesis.
   The larger problem is that **the H1 cut does not test H1's construct** ("mostly what noise alone produces").
   NOR = 0.30 / the real rate. With signal present, many words fall on days whose noise-free level is already outside
   the band, and noise has nothing to do with those words. In a model of signal plus noise (`review/nor_vs_fws.py`),
   NOR 0.52 goes with a false-word share of 0.31, and a false-word share of 0.5 goes with NOR of about 0.62. For
   realistic signal NOR cannot fall below about 0.33-0.40 (0.39 even when 93 % of the words are real). At the
   held-out interval's width, the support branch needed a false-word share above about 0.53, so it was calibrated.
   The refutation branch needed one below about 0.13, almost every word real. Any share between ended undecided, as
   the held-out year's did (0.31-0.44, own test). The claim's point reading, "about half", carries NOR's bias.
3. **Baselines.** traen's rule is the object, and the noise-only null is the naive baseline. No alternative rule is
   claimed, so none was owed.
4. **Alternative explanations.**
   - *The cut, not the metric* (`review/cut_swap.py`). Scored at the same cut, the two metrics come out close: at
     |z| 0.5, HRV NOR 0.53 and resting HR 0.43; at 1.0, 0.25 and 0.15; at 1.5, 0.11 and 0.03. The control's contrast
     with H1 is mostly traen's two cuts.
   - *The floor.* The resting-HR band's spread sat at traen's floor on most scored days (whole-beat readings). That
     pulls its noise-alone rate (0.029) below the independent-Gaussian 0.045, which is part of why the control
     passes.
   - *Persistent night noise.* The held-out year's one-step errors have a lag-1 autocorrelation of 0.12. AR(1)
     noise at phi 0.17 crosses the HRV band on 0.35 of days (0.30 if independent), which would put NOR near 0.6. The
     claim's independent-night null is a lower bound if transient variation lasts more than a night.
   - *Heterogeneity.* HRV NOR is 0.45 in the first half of the held-out year and 0.65 in the second. "About half" is
     an average over two different regimes.
   - *"Inside the noise interval" is not "noise".* The post-hoc reading in the log says 0.62 of the HRV words had a
     7-day mean inside its noise interval. It ignores how often signal is present. The own test measures the share
     directly.
5. **Uncertainty.** The intervals barely move with block length. HRV NOR at 97.5 % runs from [0.44, 0.67] at
   block 7 to [0.46, 0.64] at block 91. The word indicator's effective n is about 68 of 338 (lag-1 0.67). The interval
   holds the null rate fixed. The null's construction uncertainty, 0.29-0.32 across independent-noise variants and
   0.35-0.40 under AR(1), is not in it. The design could hardly decide in the regime 2026 turned out to be: the
   held-out year's fitted level change was about three times the exploration autumn's. The researcher's own power
   simulation gave 4 of 40 years supported there and said so before the run.
6. **Robustness** (`review/null_variants.py`). HRV NOR under other nulls:
   - 0.55 with a 15-night median, 0.54 with a 57-night median;
   - 0.55 with local-level smoother residuals;
   - 0.48 with AR(1) noise at the smoother's own phi;
   - 0.50 with blocks of 3 and 0.42 with blocks of 7. Smoother residuals are over-differenced, so the block versions
     understate the noise.

   Resting-HR NOR stays between 0.01 and 0.24 under every variant, so the control is robust. Sleep NOR runs from 0.60
   to 1.04.
7. **Scope.** The claim stays individual-level and labels its level. The README's design implications are marked as
   a plausible hypothesis, correctly. Its summary lines go beyond the evidence. "HRV's band word is about half noise"
   overstates it (own test). "A reader cannot tell the one day in six to sixteen that carries more" does not hold for
   the HRV and resting-HR 3-night means (own test, D).
8. **Novelty.** See the search below. The 0.30 is closed-form arithmetic: a 7-day mean minus a 28-night median has a
   noise SD of about 0.45 spreads, and the researcher derived this. Independent Gaussian nights give 0.286 at
   |z| 0.5 and 0.045 at 1.0, whatever their scale. Applying it to traen with the athlete's own deviations is
   engineering, a known idea in a new setting.
9. **Data rules** (each judged by the principal; not repeated here):
   - `code/traen_rules.py` line 7 says in which years the athlete has and has not recorded an illness. That is a
     health record tied to a period, beyond the file name the principal kept.
   - `log.md` line 73 states the same for the exploration years. Together with the line above, it places the
     athlete's recorded illness in the held-out year.
   - `code/explore.py` line 46 hard-codes a calendar date tied to the athlete's device history (the start of the HRV
     window). The lab's rule asks a script to find such a date by its rule. `log.md` lines 72-73 and `finding.md`'s
     "one autumn" name the same period in words: borderline.

## Own test

Its question: does the frozen statistic measure the share of the HRV words, and of the 3-night movements, that noise
produced? All scripts are in `review/`; outputs are private.

- **A. Model-free replication on the real held-out nights** (`common.split_half`, `review/word_reliability.py`,
  `review/replication_all.py`). Each day's 7-day word is computed twice, from two disjoint interleaved sets of seven
  nights in the last fourteen, against one reference. Noise in one set is independent of the other, so agreement
  beyond the null is persistent signal. Each result is real against the frozen null (200 years), the null's central
  95 % range in brackets:

  | Metric | halves correlate | B repeats A's non-typical word on the same side |
  |---|---|---|
  | HRV | 0.78 vs 0.20 | 0.67 vs 0.26 (0.07-0.46) |
  | Resting HR | 0.85 vs 0.18 | 0.70 vs 0.10 |
  | Sleep | 0.64 vs 0.13 | 0.37 vs 0.12 (0.00-0.42): the sleep word does not repeat beyond noise |

- **B. Known truth** (`review/word_reliability.py`). Synthetic years from a local level (random-walk level plus
  independent nights), fitted to the held-out ln HRV by maximum likelihood, with the level step scaled ×0.5 to ×3.
  The real missing nights and whole-ms rounding are kept, and NOR is computed exactly as frozen. FWS is the share of
  shown non-typical words whose noise-free word (the same rule on the level) is typical.
  - ×0.5, the scale that matches A's real statistics (correlation 0.75, repeats 0.67): NOR 0.59, FWS 0.40. Among
    years whose shown rate is near the real 0.577: NOR 0.52, FWS 0.37.
  - ×1, the fitted scale: NOR 0.45, FWS 0.18. It overpredicts A's statistics (0.91, 0.84).
  - ×3: NOR 0.39, FWS 0.07.

  NOR exceeded FWS in 97-100 % of years at every scale. No shown word ever pointed to the side opposite a noise-free
  word that was outside the band (wrong-side share 0.000). At ×0.5 and ×1, 0.27 and 0.15 of the noise-free
  non-typical days were shown as typical.
- **C. The real smoothed level as truth**, plus the real residuals drawn independently: shown rate 0.591, NOR 0.50,
  FWS 0.26.
- **Gaussian calibration** (`review/nor_vs_fws.py`). A model of signal plus independent noise fitted to the real rate
  (0.577) and the null rate (0.30) implies a reliability of 0.71. A's real data give 0.73 ((0.78 − 0.20) /
  (1 − 0.20)), so the model is consistent with them. It gives FWS 0.32 against NOR 0.52. With a noise-alone rate of
  0.33-0.40, FWS is 0.35-0.42 against NOR 0.57-0.69.
- **Robustness of the own test to persistent noise** (`review/word_reliability_ar1.py`). Pure AR(1) noise moves A's
  null: at phi 0.17 the halves correlate 0.49 and the word repeats 0.41 (0.21-0.62); at phi 0.30, 0.64 and 0.52
  (0.31-0.68). The real 0.67 sits above the first and at the edge of the second. In B with AR(1) noise, years near the
  real rate give FWS 0.44 (phi 0.17) and 0.47 (phi 0.30) at ×0.5, and 0.25 to 0.26 at ×1, against NOR 0.50-0.53;
  NOR exceeded FWS in 80-100 % of years.
- **D. The 3-night means** (`review/replication_all.py`). Each day's 3-night mean minus the reference median is set
  against the next, disjoint three nights' difference from the same reference.

  | Metric | real | null (central 95 %) |
  |---|---|---|
  | HRV | 0.63 | 0.09 (-0.07 to 0.29) |
  | Resting HR | 0.64 | 0.08 |
  | Sleep | 0.18 | 0.06 (-0.14 to 0.20) |

  So about 0.6 of the HRV and resting-HR 3-night movement is shared with the next three nights beyond what noise
  shares ((0.63 − 0.09) / (1 − 0.09) = 0.59; 0.61): E3's "inside their noise" does not mean noise. Sleep's movement
  is close to noise.

**Result.** The HRV word is noisy at the margin, never on the wrong side. Its false-word share is 0.31-0.44 in the
models that match the real nights' replication statistics: iid or AR(1) phi 0.17 noise at ×0.5, and the Gaussian
calibration. Across every model tried it is 0.18-0.47. NOR's "about half" (0.53) overstates it, and no model tried
supports H1's "mostly". H3's construct fails for HRV and holds for sleep.

## Novelty search

- PubMed:
  - "smallest worthwhile change heart rate variability rolling average" (1)
  - "statistical process control athlete monitoring" (152; Sands 2017 doi:10.1123/ijspp.2016-0405 and Sands 2019
    doi:10.3390/sports7050105: control charts for athletes)
  - "heart rate variability smallest worthwhile change endurance" (4; Vesterinen 2016 doi:10.1249/MSS.0000000000000910)
  - "Buchheit monitoring training status heart rate measures roads Rome" (Buchheit 2014 doi:10.3389/fphys.2014.00073)
  - "nocturnal heart rate variability wearable day-to-day variability reliability athletes" (Grosicki 2026
    doi:10.1152/ajpheart.00738.2025)
  - "Altini Plews ... free-living" (Altini 2021 doi:10.3390/s21237932)
  - Plews 2012 doi:10.1007/s00421-012-2354-4
  - Javaloyes 2019 doi:10.1123/ijspp.2018-0122 and 2020 doi:10.1519/JSC.0000000000003337
  - "athlete monitoring false positive flag z-score" (0)
  - "heart rate variability guided training 7-day rolling average lnRMSSD" (0)
- Web: queries on the HRV normal range's chance crossings, on moving-average control-chart false-alarm rates, and on
  Hopkins 2004.
  - Fetched: the AIS HRV best-practice guide (SWC = 0.5 × a rolling 60-day CV, no false-positive rate) and Altini's
    history of HRV-guided training (no definition of the band, no chance rate).
  - Fetched: Hopkins 2004 (Sportscience 8, sportsci.org/jour/04/wghtests.htm): judge an individual's change against
    the typical error and the smallest worthwhile change; when the noise exceeds that change, assessing it "can be
    problematic".
- **Closest prior work.**
  - Hopkins 2004 and Buchheit 2014, the principle.
  - traen's E-S183 and E-S217, which simulated chance rates of the shipped words under independent nights.
  - E-S218, which put Garmin's nightly HRV error at about the width of the ±0.5 band.
  - SPC's in-control false-alarm rate, the method.
  - NOR is a Storey or Benjamini-Hochberg style false-discovery estimate with all hypotheses taken as null.
    Near a band edge the nulls are composite, so the null cases fire at more than the point-null rate and the
    estimate does not bound the share; attack 2 shows the gap.
- **Not found** in the sources read: a published chance-crossing rate of the ±0.5 band on a 7-day mean of a
  wearable's nights, or a split-half reliability of such a word. "Not found" is not "novel": the rate follows in
  closed form.

## What would change the verdict

- **To survives:** a frozen test of the false-word share itself (own test A or B, preregistered) on nights no one
  has seen, such as the athlete's next months or another athlete, finding it at or above 0.5. Or evidence that the
  night-only variation persists for several nights (phi 0.3 or more), which pushes FWS toward NOR.
- **To refuted:** the same frozen test finding FWS clearly below 0.4, and the HRV 3-night persistence replicating.
- **If the lab relies only on the noise-alone crossing rate (0.29-0.32) and the resting-HR control,** both survive
  this review. They are a property of the rule, not a finding about the athlete.
