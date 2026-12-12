---
id: 2026-12-11-shown-numbers-noise
question: For the numbers the opening and common reads put in front of the coach, how large is each one's usual movement from noise on this athlete's data, and how often does a shown movement exceed it?
lens: measurement
topic: noise
status: inconclusive
data: athlete
started: 2026-12-11
---

# For the numbers the opening and common reads put in front of the coach, how large is each one's usual movement from noise on this athlete's data, and how often does a shown movement exceed it?

**Review** (`review.md`, added by the principal): unsupported, so the status stays `inconclusive`. Every number
reproduces exactly, the export matches an independent query and there was no leakage. Two parts hold: the resting-HR
control, and noise alone crossing the HRV ±0.5 band on about 0.30 of days, which is arithmetic, true of any
independent noise, and so a property of the rule rather than a finding about the athlete. What the claim reads into
the numbers does not hold: NOR is not the share of HRV words that noise produced, and models that match how often the
word repeats when computed from two disjoint sets of the real nights put that share at 0.31-0.44, so "about half
noise" is not shown. The HRV and resting-HR 3-night means carry persistent signal, so "inside their noise" does not
make them noise; the contrast with resting HR comes mostly from the two cuts (0.5 against 1.0), not from HRV being
noisier. **Sport-science pre review** of the idea (`science-review.md`): REVISE. The ±0.5 band is the HRV-guided
trials' own rule; widening it rests on a misreading of those trials and would miss real drops; printing a calibrated
noise interval beside the word is the best-supported change, once `science/` sources the 0.5, records the
noise-alone rate and corrects the skill's "about 19 %". On the way it found a rule written into a tool result ("HRV
alone never changes training", `traen/analytics/wellness_view.py`) that contradicts E-S223 and E-S183. Scores V2 O1
E2 S2 R2 F3.

The investigation's summary, kept current by its researcher: what is being tested and why it matters for an
athlete or for traen, what was found, at which evidence level (research/README.md, "Evidence"), and what is
left open. The working record is `log.md`; the frozen plan `prereg.md`; the claim, once there is one,
`finding.md`; the review `review.md`.

## Summary

**What was tested.** The overnight readings the dose's `latest` line and the `wellness` tool print first carry a
word scored on a 7-day mean against the 28 nights before its seven (HRV: a band at ±0.5 robust nightly spreads;
resting HR and sleep: |z| >= 1), and beside it the last three nights' mean with no band. On the athlete's own nights,
each shown difference was set against a noise-only null built from his night-to-night variation (a constant level
plus the year's own night deviations about a 29-night rolling median; his missing nights; device rounding), with
traen's own functions as the rule (a numpy copy agreed on every scored day). "Noise" here is the variation that does
not persist from night to night (device error and transient biology), what a 7-day reading exists to average away;
an instrument-only noise would be smaller. The other numbers the reads show were sorted first (log.md): minutes and
sessions are exact counts, so a noise band does not apply to them; the load model's error is mostly systematic,
the pilot's thread; RPE and time in zone were set aside.

**What was found** (empirical observations, one athlete; frozen prereg, one confirmatory run on 2026):

- *Resting HR's word stands above its noise* (the pre-specified control, supported): noise alone would give about
  one in seven of its non-typical words (NOR 0.15, 95 % 0.10-0.29).
- *HRV's band word is about half noise* (H1, undecided at the frozen 0.5 cut): noise alone crosses the ±0.5 band on
  0.29-0.31 of scored days, in both windows and under three nulls, because the band sits inside the 7-day mean's own
  noise interval (about ±1.0 spreads); in 2026 the word was non-typical on 0.58 of days, NOR 0.53 (97.5 %
  0.43-0.71); in the calmer exploration autumn about 0.9.
- *Sleep's 7-day word is mostly noise and leans high by construction*: the night deviations sit above the median on
  average, so a 7-day mean against a 28-night median reads high; the frozen null reproduces nearly all high words
  (NOR 0.85, 0.55-1.76), symmetric nulls about half (0.45-0.55). The adverse (low) side fires on 0.04 of days.
- *The 3-night means mostly sit inside their noise* (H3, undecided as a joint test): outside the noise-only 95 %
  interval on 0.06 of days for sleep (0.02-0.11; 0.05 from noise alone), 0.15 for HRV (0.07-0.22) and 0.17 for
  resting HR (0.08-0.25). Printed with no band, a reader cannot tell the one day in six to sixteen that carries more.

**What it means for what the coach reads first** (plausible hypothesis, not tested here): the number that stands
above its noise (resting HR's word) is printed after one that is about half noise (HRV's word, first); the 3-night
means and the sleep word would mislead without a band. Whether a band at the 7-day mean's noise interval, or a
noise-band figure beside the 3-night mean, would change a coaching decision is not shown.

**Open.** H1 and H3 need another held-out year, or another athlete; the HRV noise decomposition rests on one
autumn; the instrument-only share of the noise is unmeasured (no repeated recording of a night).
