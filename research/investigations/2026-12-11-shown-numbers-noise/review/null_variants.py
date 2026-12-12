"""Reviewer's attacks on the null and the interval (review.md, attacks 1-4), on the held-out slice the frozen run used.

1. Arithmetic: independent Gaussian nights, no level change, no missing nights, no rounding, floors never binding:
   the non-typical rate of a 7-day mean against the 28 nights before its seven at |z| 0.5 and 1.0. Scale-free.
2. The null's construction, per metric: the frozen `resample` null (deviations from a centred 29-night rolling
   median, drawn independently) against deviations from a 15- or 57-night median, residuals from a fitted local
   level (Kalman smoother), the same residuals resampled in circular blocks of 3 and 7 nights (short-range
   dependence kept), and AR(1) Gaussian noise at the residuals' lag-1 autocorrelation and SD.
3. The interval: NOR's 97.5 % moving-block interval for blocks of 7 to 91 scored days, and the word indicator's
   effective sample size (research.lab.stats).
4. The halves of the window apart, and the share of scored days whose spread is the metric's floor.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/null_variants.py

Rates, ratios and intervals only are printed; the private review/ folder keeps the same text."""

from __future__ import annotations

import numpy as np
import pandas as pd
from common import FLOOR, METRICS, heldout, null_rate, out_dir, shown, word_rate
from statsmodels.tsa.statespace.structural import UnobservedComponents

from research.lab.stats import block_bootstrap_ci, effective_sample_size

out: list[str] = []


def say(line: str) -> None:
    out.append(line)
    print(line, flush=True)


# 1. arithmetic
rng = np.random.default_rng(5)
for m, cut in (("overnight_hrv", 0.5), ("resting_hr", 1.0)):
    rates = []
    for _ in range(200):
        x = rng.normal(0, 100.0, 400)  # floors (0.05 ln, 1.48 bpm) never bind at this scale
        s = shown(x, m)
        k = ~np.isnan(s["sign"])
        rates.append(np.mean(s["sign"][k] != 0))
    say(f"1. arithmetic, iid Gaussian, |z| > {cut}: non-typical rate {np.mean(rates):.3f} "
        f"(SD over 200 years {np.std(rates):.3f})")

H = heldout()
in_win = H["in_win"]
n_sl = len(in_win)


def rolling_dev(x: np.ndarray, w: int) -> np.ndarray:
    s = pd.Series(x)
    return (s - s.rolling(w, center=True, min_periods=max(5, w // 3)).median()).to_numpy()


def smoother_resid(x: np.ndarray) -> np.ndarray:
    res = UnobservedComponents(x, level="llevel").fit(disp=False)
    return x - res.smoothed_state[0]


def iid_from(dev: np.ndarray):
    pool = dev[~np.isnan(dev)]
    return lambda r: r.choice(pool, n_sl)


def blocks_from(dev: np.ndarray, length: int):
    pool = dev[~np.isnan(dev)]

    def gen(r: np.random.Generator) -> np.ndarray:
        e = []
        while len(e) < n_sl:
            s = r.integers(n_sl)
            e.extend(dev[(s + np.arange(length)) % n_sl])
        e = np.array(e[:n_sl])
        miss = np.isnan(e)
        e[miss] = r.choice(pool, miss.sum())
        return e
    return gen


def ar1_from(dev: np.ndarray):
    ok = ~np.isnan(dev[:-1]) & ~np.isnan(dev[1:])
    phi = float(np.corrcoef(dev[:-1][ok], dev[1:][ok])[0, 1])
    sd = float(np.nanstd(dev))

    def gen(r: np.random.Generator) -> np.ndarray:
        e = np.empty(n_sl)
        e[0] = r.normal(0, sd)
        z = r.normal(0, sd * np.sqrt(1 - phi ** 2), n_sl)
        for i in range(1, n_sl):
            e[i] = phi * e[i - 1] + z[i]
        return e
    return gen, phi


for m in METRICS:
    x = H["x"][m]
    real, ind = word_rate(x, m, in_win)
    say(f"\n{m}: real non-typical rate {real:.3f} on {len(ind)} scored days")
    # 2. the null's construction
    sm = smoother_resid(x)
    ar1, phi = ar1_from(sm)
    variants = [("frozen resample (29-night median)", iid_from(rolling_dev(x, 29))),
                ("15-night median", iid_from(rolling_dev(x, 15))),
                ("57-night median", iid_from(rolling_dev(x, 57))),
                ("local-level smoother residuals", iid_from(sm)),
                ("smoother residuals, blocks of 3", blocks_from(sm, 3)),
                ("smoother residuals, blocks of 7", blocks_from(sm, 7)),
                (f"AR(1) Gaussian, phi {phi:.2f}", ar1)]
    for name, gen in variants:
        nr = null_rate(x, m, gen, draws=200, seed=11)
        say(f"  2. null {name}: rate {nr:.3f}, NOR {nr / real:.2f}")
    # 3. the interval
    frozen = null_rate(x, m, iid_from(rolling_dev(x, 29)), draws=200, seed=11)
    say(f"  3. word indicator: lag-1 autocorrelation {pd.Series(ind).autocorr():.2f}, "
        f"effective n {effective_sample_size(list(ind)):.0f} of {len(ind)}")
    for b in (7, 14, 28, 56, 91):
        iv = block_bootstrap_ci(list(ind), block_length=b, draws=4000, seed=0, alpha=0.025)
        say(f"  3. block {b}: real rate 97.5 % [{iv.low:.3f}, {iv.high:.3f}] -> NOR [{frozen / iv.high:.2f}, "
            f"{frozen / iv.low:.2f}]")
    # 4. halves and the floor
    s = shown(x, m)
    k = ~np.isnan(s["sign"]) & in_win
    idx = np.flatnonzero(k)
    half = idx[len(idx) // 2]
    for name, mask in (("first half", in_win & (np.arange(n_sl) < half)),
                       ("second half", in_win & (np.arange(n_sl) >= half))):
        r_h, _ = word_rate(x, m, mask)
        say(f"  4. {name}: real rate {r_h:.3f}, NOR at the frozen null {frozen / r_h:.2f}")
    say(f"  4. scored days whose spread is the floor: {np.mean(s['spread'][k] <= FLOOR[m] + 1e-12):.3f}")

(out_dir() / "null_variants.txt").write_text("\n".join(out) + "\n")
