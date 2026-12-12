"""Noise-only nulls for the shown overnight numbers (exploration; ../log.md).

A null keeps the athlete's own missing nights and replaces each observed night with a constant level plus noise:
- gauss: independent Gaussian nights at the night-only SD of a local-level fit (explore.py, step 2);
- resample: the athlete's own night deviations from a slow level (the centred 29-night rolling median), drawn with
  replacement: their skew and tails kept, their autocorrelation and weekday pattern destroyed;
- weekly: the same deviations, but each drawn night keeps its weekday (resampled within weekday), so a weekday
  pattern stays in the noise.
Device rounding is applied (whole bpm, whole minutes, whole ms before ln).
Returns, per null, the word rate on each side and the 2.5 / 97.5 % quantiles of the shown differences
r7 - med and r3 - med, in the athlete's nightly-spread units (the reference spread of the day)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from rules_np import shown


def deviations(x: np.ndarray) -> np.ndarray:
    s = pd.Series(x)
    lvl = s.rolling(29, center=True, min_periods=10).median()
    return (s - lvl).to_numpy()


def simulate(x: np.ndarray, metric: str, kind: str, sigma: float, weekday: np.ndarray, draws: int, seed: int,
             level: float) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    obs = ~np.isnan(x)
    dev = deviations(x)
    ok = ~np.isnan(dev)
    pool = dev[ok]
    by_wd = {w: dev[ok & (weekday == w)] for w in range(7)}
    signs, d7, d3 = [], [], []
    for _ in range(draws):
        if kind == "gauss":
            e = rng.normal(0, sigma, len(x))
        elif kind == "resample":
            e = rng.choice(pool, len(x))
        else:
            e = np.array([rng.choice(by_wd[w]) for w in weekday])
        y = level + e
        if metric == "overnight_hrv":
            y = np.log(np.maximum(np.round(np.exp(y)), 1))
        else:
            y = np.round(y)
        y[~obs] = np.nan
        s = shown(y, metric)
        k = ~np.isnan(s["sign"])
        signs.append(s["sign"][k])
        d7.append(((s["r7"] - s["med"]) / s["spread"])[k])
        k3 = ~np.isnan(s["med"]) & (s["n3"] == 3)
        d3.append(((s["r3"] - s["med"]) / s["spread"])[k3])
    signs, d7, d3 = map(np.concatenate, (signs, d7, d3))
    return {"low": np.mean(signs < 0), "high": np.mean(signs > 0),
            "d7_q": np.quantile(d7, [0.025, 0.975]), "d3_q": np.quantile(d3, [0.025, 0.975])}
