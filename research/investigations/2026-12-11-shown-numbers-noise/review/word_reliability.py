"""Reviewer's own test (review.md, "Own test"): does NOR, the frozen ratio of rates, measure the share of the HRV
words that noise produced? The claim reads it so ("about half its 2026 words ... are the rate noise produces").

A. Model-free, on the real held-out nights: the 7-day word computed twice, from two disjoint interleaved sets of
   seven nights (common.split_half), against one reference. Noise in one set is independent of the other's, so how
   often the second set repeats the first's non-typical word, against the same statistic under the frozen null,
   says how much of the word is shared, persistent signal.
B. Known truth: synthetic years from a local-level model (random-walk level plus independent Gaussian nights),
   fitted to the held-out ln HRV by maximum likelihood, then with the level's step SD scaled x0.5 to x3 around the
   fit; the real missing nights and whole-ms rounding kept. In each year: the shown word; the noise-free word (the
   same rule on the level itself, the 7-day mean and reference median of the level, in the shown spread); NOR as the
   frozen analysis computes it (resample null, 40 draws); the false-word share FWS (shown non-typical, noise-free
   typical), the wrong-side share and the miss share (noise-free non-typical, shown typical); and statistic A, to
   find which scale matches the real nights.
C. The real level as truth: the Kalman-smoothed level of the held-out nights plus their own smoother residuals drawn
   independently, as B.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/word_reliability.py

Prints rates and ratios only; the fitted parameters go to the private review/ folder."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from common import CUT, heldout, null_rate, out_dir, shown, split_stats
from statsmodels.tsa.statespace.structural import UnobservedComponents

M = "overnight_hrv"
H = heldout()
x = H["x"][M]
in_win = H["in_win"]
n = len(x)
obs = ~np.isnan(x)
out: list[str] = []


def say(line: str) -> None:
    out.append(line)
    print(line, flush=True)


def rolling_pool(y: np.ndarray) -> np.ndarray:
    s = pd.Series(y)
    d = (s - s.rolling(29, center=True, min_periods=10).median()).to_numpy()
    return d[~np.isnan(d)]


def judge(y: np.ndarray, truth: np.ndarray, null_draws: int, seed: int) -> dict[str, float]:
    """Shown word of y against the noise-free word of truth (same nights, y's spread), and NOR on y."""
    sy = shown(y, M)
    t = truth.copy()
    t[np.isnan(y)] = np.nan
    st = shown(t, M)
    k = ~np.isnan(sy["sign"])
    z_true = (st["r7"] - st["med"]) / sy["spread"]
    w_obs = sy["sign"][k]
    w_true = np.where(np.abs(z_true[k]) < CUT[M], 0, np.sign(z_true[k]))
    nt = w_obs != 0
    pool = rolling_pool(y)
    nr = null_rate(y, M, lambda r: r.choice(pool, n), draws=null_draws, seed=seed)
    rate = float(nt.mean())
    sp = split_stats(y, M)
    return {"rate": rate, "true_rate": float(np.mean(w_true != 0)), "nor": nr / rate,
            "fws": float(np.mean(w_true[nt] == 0)), "wrong_side": float(np.mean(w_true[nt] == -w_obs[nt])),
            "miss": float(np.mean(w_obs[w_true != 0] == 0)) if (w_true != 0).any() else float("nan"),
            "split_corr": sp["corr"], "replicate": sp["replicate"]}


# A. real nights, and the frozen null's version of the same statistic
real = split_stats(x, M, in_win)
pool = rolling_pool(x)
rng = np.random.default_rng(21)
level = float(np.nanmedian(x))
nul = []
for _ in range(200):
    y = np.log(np.maximum(np.round(np.exp(level + rng.choice(pool, n))), 1))
    y[~obs] = np.nan
    nul.append(split_stats(y, M))
say(f"A. real held-out HRV: split-half days {real['n']}, corr(zA, zB) {real['corr']:.2f}, A non-typical "
    f"{real['rate_a']:.3f}, B repeats A's side on {real['replicate']:.2f} of them")
say(f"A. frozen null (200 years): corr {np.mean([s['corr'] for s in nul]):.2f}, A non-typical "
    f"{np.mean([s['rate_a'] for s in nul]):.3f}, repeats {np.mean([s['replicate'] for s in nul]):.2f} "
    f"(central 95 % {np.quantile([s['replicate'] for s in nul], 0.025):.2f}-"
    f"{np.quantile([s['replicate'] for s in nul], 0.975):.2f})")

# B. local-level model fitted to the held-out nights, then scaled
fit = UnobservedComponents(x, level="llevel").fit(disp=False)
s_irr, s_lvl = float(np.sqrt(fit.params[0])), float(np.sqrt(fit.params[1]))
(out_dir() / "word_reliability_params.json").write_text(json.dumps({"sigma_irregular_ln": s_irr,
                                                                     "sigma_level_step_ln": s_lvl}))
say("B. local level fitted to the held-out ln HRV (parameters kept privately); 100 synthetic years a scale")
rng = np.random.default_rng(2027)
for scale in (0.5, 1.0, 1.5, 2.0, 3.0):
    rows = []
    for rep in range(100):
        lvl = level + np.cumsum(rng.normal(0, s_lvl * scale, n))
        lvl -= np.mean(lvl) - level
        y = np.log(np.maximum(np.round(np.exp(lvl + rng.normal(0, s_irr, n))), 1))
        y[~obs] = np.nan
        rows.append(judge(y, lvl, 40, rep))
    d = pd.DataFrame(rows)
    say(f"  level step x{scale}: shown rate {d.rate.median():.3f}, noise-free rate {d.true_rate.median():.3f}, "
        f"NOR {d.nor.median():.2f}, FWS {d.fws.median():.2f} (IQR {d.fws.quantile(.25):.2f}-{d.fws.quantile(.75):.2f}),"
        f" wrong side {d.wrong_side.median():.3f}, miss {d.miss.median():.2f}; split corr {d.split_corr.median():.2f},"
        f" repeats {d.replicate.median():.2f}; years with NOR - FWS > 0: {np.mean(d.nor > d.fws):.2f}")
    near = d[(d.rate - 0.577).abs() < 0.06]
    if len(near):
        say(f"     years whose shown rate is within 0.06 of the real 0.577 ({len(near)}): NOR {near.nor.median():.2f}, "
            f"FWS {near.fws.median():.2f}, repeats {near.replicate.median():.2f}")

# C. the smoothed real level as truth plus resampled smoother residuals
lvl = fit.smoothed_state[0]
res = (x - lvl)[obs]
rows = []
rng = np.random.default_rng(31)
for rep in range(100):
    y = np.log(np.maximum(np.round(np.exp(lvl + rng.choice(res, n))), 1))
    y[~obs] = np.nan
    rows.append(judge(y, lvl, 40, 100 + rep))
d = pd.DataFrame(rows)
say(f"C. smoothed real level + resampled residuals (100 years): shown rate {d.rate.median():.3f}, noise-free rate "
    f"{d.true_rate.median():.3f}, NOR {d.nor.median():.2f}, FWS {d.fws.median():.2f} "
    f"(IQR {d.fws.quantile(.25):.2f}-{d.fws.quantile(.75):.2f}), wrong side {d.wrong_side.median():.3f}, "
    f"miss {d.miss.median():.2f}; split corr {d.split_corr.median():.2f}, repeats {d.replicate.median():.2f}")

(out_dir() / "word_reliability.txt").write_text("\n".join(out) + "\n")
