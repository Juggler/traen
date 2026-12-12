# Finding: 2026-12-11-shown-numbers-noise

**Claim.** On one athlete's held-out year (2026, about 340 scored days a metric), the resting-HR 7-day word that traen
prints stands above the athlete's own night-to-night noise (noise alone would give 0.15 of its rate, 95 % 0.10-0.29),
while the HRV band word printed before it is crossed by noise alone on about 0.30 of days, so about half its 2026
words (NOR 0.53, 97.5 % 0.43-0.71) are the rate noise produces; the 3-night means printed beside the readings lie
inside their noise on 0.83-0.94 of days.

**Level.** Empirical observation, one athlete. The two primaries (H1: HRV word NOR >= 0.5; H3: the 3-night means of
HRV and sleep both outside their noise on under 0.15 of days) ended **undecided**; the control (H2, resting HR) was
**supported**. The noise-alone crossing rates are the most stable numbers here (the same in the exploration and
held-out windows and under three nulls), but they were not themselves a frozen hypothesis.

**Rests on.** `prereg.md` (frozen, sha256 1dab94a39de7497b...), the confirmatory run `heldout-2026` (ledger; log
private), `code/confirm.py`. Exploration: 2022-2025 (HRV: its last 97 nights).

**Key numbers** (rates are shares of scored days; NOR = noise-only rate / real rate; E = share of days whose shown
difference lies outside the noise-only central 95 % interval, 0.05 from noise alone):

| Shown number | Real rate | Noise-alone rate | NOR | E |
|---|---|---|---|---|
| HRV band word (±0.5) | 0.58 | 0.30 | 0.53 (0.43-0.71, 97.5 %) | E7 0.22 (0.13-0.27) |
| Resting-HR 7-day word | 0.20 | 0.03 | 0.15 (0.10-0.29) | E7 0.22 (0.11-0.31) |
| Sleep 7-day word | 0.11 | 0.05-0.10 by null | 0.85 (0.55-1.76); 0.45-0.55 under symmetric nulls | E7 0.07 (0.02-0.12) |
| HRV 3-night mean | | | | E3 0.15 (0.07-0.22, 97.5 %) |
| Resting-HR 3-night mean | | | | E3 0.17 (0.08-0.25) |
| Sleep 3-night mean | | | | E3 0.06 (0.02-0.11, 97.5 %) |

**What would refute it.** Another held-out year or athlete where the HRV band's noise-alone rate falls well below
0.3 (it is set mostly by arithmetic: a ±0.5 band inside a ±1.0 noise interval), or where resting HR's NOR exceeds
0.5; a repeated-recording study showing that the night-only variation is persistent biology rather than noise.

**Limits.** n = 1, one held-out year; HRV's decomposition rests on one autumn; "noise" is the non-persistent night
variation (device error plus transient biology), so instrument-only noise is smaller and a transient biological dip
counts as noise here; the null holds the level constant and its rate fixed in the intervals (Monte-Carlo error about
0.01); the block bootstrap has about twelve 28-day blocks; sleep's verdict depends on whether the null keeps the
night deviations' asymmetry; whether a band would change a coaching decision is untested.

**Closest prior work.** traen's own E-S183 and E-S217 (independent Gaussian nights at a generic athlete's sizes;
the streak words, not the single-endpoint band; not the athlete's own noise). HRV-guided training's individual band
of 0.5 x the within-athlete SD or CV (Vesterinen 2016, doi:10.1249/MSS.0000000000000910, abstract read; the AIS HRV
best-practice guide, read through a fetching tool's summary: SWC = 0.5 x a rolling 60-day CV, the 0.5 unsupported, no
false-positive rate). The search (log.md) found no report of how often such a band is crossed by noise alone on a
wearable's nights.
