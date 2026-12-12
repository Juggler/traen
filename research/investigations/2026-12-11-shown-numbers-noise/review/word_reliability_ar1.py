"""Reviewer's robustness check of the own test (review.md): what if the night-only noise is not independent? The
exploration's one-step errors had a positive lag-1 autocorrelation; noise that persists a night or two adds to the
noise-alone word rate and to the agreement of the interleaved halves, so both readings of the own test could move.

1. The lag-1 autocorrelation of the standardised one-step errors of the local level fitted to the held-out ln HRV.
2. Pure AR(1) noise (no level change) at phi 0.17 and 0.30, the fit's night-only SD as its marginal SD, the real
   missing nights and rounding: the interleaved halves' correlation and replication rate, and the shown word's
   non-typical rate (what noise alone gives when it persists).
3. word_reliability.py's part B with that AR(1) noise at level-step scales x0.5 and x1.0: shown rate, NOR (the
   frozen resample null), FWS, the halves' statistics (`judge` is word_reliability.py's, repeated here).

    uv run --project research python \
        research/investigations/2026-12-11-shown-numbers-noise/review/word_reliability_ar1.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from common import CUT, heldout, null_rate, out_dir, shown, split_stats
from statsmodels.tsa.statespace.structural import UnobservedComponents

M = "overnight_hrv"
H = heldout()
x = H["x"][M]
n = len(x)
obs = ~np.isnan(x)
level = float(np.nanmedian(x))
out: list[str] = []


def say(line: str) -> None:
    out.append(line)
    print(line, flush=True)


def rolling_pool(y: np.ndarray) -> np.ndarray:
    s = pd.Series(y)
    d = (s - s.rolling(29, center=True, min_periods=10).median()).to_numpy()
    return d[~np.isnan(d)]


def judge(y: np.ndarray, truth: np.ndarray, null_draws: int, seed: int) -> dict[str, float]:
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
    return {"rate": rate, "nor": nr / rate, "fws": float(np.mean(w_true[nt] == 0)),
            "split_corr": sp["corr"], "replicate": sp["replicate"]}


def ar1(rng: np.random.Generator, phi: float, sd: float) -> np.ndarray:
    e = np.empty(n)
    e[0] = rng.normal(0, sd)
    z = rng.normal(0, sd * np.sqrt(1 - phi ** 2), n)
    for i in range(1, n):
        e[i] = phi * e[i - 1] + z[i]
    return e


def rounded(y: np.ndarray) -> np.ndarray:
    y = np.log(np.maximum(np.round(np.exp(y)), 1))
    y[~obs] = np.nan
    return y


fit = UnobservedComponents(x, level="llevel").fit(disp=False)
s_irr, s_lvl = float(np.sqrt(fit.params[0])), float(np.sqrt(fit.params[1]))
e = fit.filter_results.standardized_forecasts_error[0]
e = e[~np.isnan(e)][20:]
say(f"1. held-out ln HRV, local level: lag-1 autocorrelation of standardised one-step errors "
    f"{np.corrcoef(e[:-1], e[1:])[0, 1]:.2f}")

for phi in (0.17, 0.30):
    rng = np.random.default_rng(51)
    st, rates = [], []
    for _ in range(200):
        y = rounded(level + ar1(rng, phi, s_irr))
        st.append(split_stats(y, M))
        s = shown(y, M)
        k = ~np.isnan(s["sign"])
        rates.append(np.mean(s["sign"][k] != 0))
    rep = [s["replicate"] for s in st if not np.isnan(s["replicate"])]
    say(f"2. AR(1) noise alone, phi {phi}: shown non-typical rate {np.mean(rates):.3f}; halves corr "
        f"{np.mean([s['corr'] for s in st]):.2f}, repeats {np.mean(rep):.2f} "
        f"(central 95 % {np.quantile(rep, .025):.2f}-{np.quantile(rep, .975):.2f})")

for phi in (0.17, 0.30):
    for scale in (0.5, 1.0):
        rng = np.random.default_rng(int(phi * 100) + int(scale * 10))
        rows = []
        for rep in range(60):
            lvl = level + np.cumsum(rng.normal(0, s_lvl * scale, n))
            lvl -= np.mean(lvl) - level
            rows.append(judge(rounded(lvl + ar1(rng, phi, s_irr)), lvl, 40, rep))
        d = pd.DataFrame(rows)
        near = d[(d.rate - 0.577).abs() < 0.06]
        say(f"3. AR(1) phi {phi}, level step x{scale} (60 years): shown rate {d.rate.median():.3f}, NOR "
            f"{d.nor.median():.2f}, FWS {d.fws.median():.2f} (IQR {d.fws.quantile(.25):.2f}-{d.fws.quantile(.75):.2f}),"
            f" halves corr {d.split_corr.median():.2f}, repeats {d.replicate.median():.2f}; NOR > FWS in "
            f"{np.mean(d.nor > d.fws):.2f}; years near the real rate ({len(near)}): NOR {near.nor.median():.2f}, "
            f"FWS {near.fws.median():.2f}")

(out_dir() / "word_reliability_ar1.txt").write_text("\n".join(out) + "\n")
