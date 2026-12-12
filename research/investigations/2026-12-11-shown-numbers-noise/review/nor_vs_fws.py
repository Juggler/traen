"""Reviewer (review.md, "The plan"): what NOR, the frozen statistic, says about the share of words noise produced.
Synthetic only, no athlete data: a shown z = S + N with S the noise-free 7-day difference (centred normal, SD s) and N
the noise part (centred normal, SD tau set so that noise alone crosses |z| 0.5 on 0.30 of days, the frozen null's HRV
rate). For each signal size: the shown non-typical rate, NOR = 0.30 / that rate, and FWS, the share of non-typical
words whose noise-free S lies inside the band; then the FWS at H1's two frozen decision boundaries. Seed 0, 2,000,000
draws a row.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/nor_vs_fws.py
"""

from __future__ import annotations

import numpy as np
from scipy import optimize, stats

P0, CUT = 0.30, 0.5
tau = optimize.brentq(lambda t: 2 * stats.norm.sf(CUT / t) - P0, 0.05, 10)
rng = np.random.default_rng(0)
noise = rng.normal(0, tau, 2_000_000)
base = rng.normal(0, 1, 2_000_000)
print(f"noise SD in spreads {tau:.3f} (noise alone crosses |z| {CUT} on {P0:.2f})")
for s in (0.0, 0.2, 0.4, 0.6, 0.77, 1.0, 1.5, 2.5, 5.0):
    S = s * base
    z = S + noise
    nt = np.abs(z) >= CUT
    rate = nt.mean()
    fws = np.mean(np.abs(S[nt]) < CUT)
    print(f"signal SD {s:.2f}: shown rate {rate:.3f}, NOR {P0 / rate:.2f}, FWS {fws:.2f}")


def fws_at(rate: float) -> float:
    s = optimize.brentq(lambda s: np.mean(np.abs(s * base + noise) >= CUT) - rate, 0.0, 20)
    nt = np.abs(s * base + noise) >= CUT
    return float(np.mean(np.abs(s * base[nt]) < CUT))


def sd_for(rate: float) -> float:
    """The SD of a centred normal whose |z| >= CUT share is `rate`."""
    return optimize.brentq(lambda t: 2 * stats.norm.sf(CUT / t) - rate, 0.05, 10)


# Calibrated to the held-out HRV word's shown rate (0.577) and a noise-alone rate of 0.286 to 0.40: the signal SD
# follows (v^2 - tau^2), its reliability (signal share of the shown z's variance), NOR and FWS.
for p0 in (0.286, 0.30, 0.33, 0.35, 0.40):
    v, t = sd_for(0.577), sd_for(p0)
    s = float(np.sqrt(max(v ** 2 - t ** 2, 0.0)))
    z = s * base + base[::-1] * t
    nt = np.abs(z) >= CUT
    print(f"calibrated, noise-alone rate {p0:.3f}: NOR {p0 / 0.577:.2f}, reliability {s ** 2 / v ** 2:.2f}, "
          f"FWS {np.mean(np.abs(s * base[nt]) < CUT):.2f}")


# H1's frozen rule at the held-out interval's width (real rate 0.577, 97.5 % interval -0.148 / +0.127): supported
# needs the real rate's upper bound below 0.30 / 0.5 = 0.60, refuted needs its lower bound above it.
print(f"H1 supported needs a point rate below about {0.60 - 0.127:.3f}: FWS there {fws_at(0.60 - 0.127):.2f}")
print(f"H1 refuted needs a point rate above about {0.60 + 0.148:.3f}: FWS there {fws_at(0.60 + 0.148):.2f}")
