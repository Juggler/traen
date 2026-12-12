"""Reviewer's own test, extended (review.md): the model-free replication statistics for every metric's 7-day word and
for the 3-night means, on the real held-out nights against the frozen `resample` null.

- 7-day word: common.split_half (two interleaved sets of seven nights, one reference): corr(zA, zB), and of days whose
  A word is non-typical (HRV |z| 0.5, resting HR and sleep 1.0), the share whose B word is on the same side.
- 3-night mean: the shown 3-night mean's difference from the reference median (D-2..D against D-34..D-7, in the
  day's spread) against the next, disjoint three nights' (D+1..D+3) against the same reference: their correlation.
  Under noise alone it comes from the shared reference only.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/replication_all.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from common import METRICS, device_round, heldout, out_dir, shown, split_stats

H = heldout()
in_win = H["in_win"]
out: list[str] = []


def say(line: str) -> None:
    out.append(line)
    print(line, flush=True)


def next3_corr(x: np.ndarray, metric: str, mask: np.ndarray | None) -> float:
    s = shown(x, metric)
    n = len(x)
    a, b = [], []
    for d in range(34, n - 3):
        if mask is not None and not (mask[d] and mask[d + 3]):
            continue
        w0, w1 = x[d - 2:d + 1], x[d + 1:d + 4]
        if np.isnan(w0).any() or np.isnan(w1).any() or np.isnan(s["med"][d]):
            continue
        a.append((w0.mean() - s["med"][d]) / s["spread"][d])
        b.append((w1.mean() - s["med"][d]) / s["spread"][d])
    return float(np.corrcoef(a, b)[0, 1])


for m in METRICS:
    x = H["x"][m]
    obs = ~np.isnan(x)
    sr = pd.Series(x)
    pool = (sr - sr.rolling(29, center=True, min_periods=10).median()).to_numpy()
    pool = pool[~np.isnan(pool)]
    level = float(np.nanmedian(x))
    real = split_stats(x, m, in_win)
    r3 = next3_corr(x, m, in_win)
    rng = np.random.default_rng(41)
    nul, nul3 = [], []
    for _ in range(200):
        y = device_round(level + rng.choice(pool, len(x)), m)
        y[~obs] = np.nan
        nul.append(split_stats(y, m))
        nul3.append(next3_corr(y, m, None))
    rep = [s["replicate"] for s in nul if not np.isnan(s["replicate"])]
    say(f"{m}: 7-day split-half corr real {real['corr']:.2f} vs null {np.mean([s['corr'] for s in nul]):.2f}; "
        f"A non-typical real {real['rate_a']:.3f} vs null {np.mean([s['rate_a'] for s in nul]):.3f}; B repeats A's "
        f"side real {real['replicate']:.2f} vs null {np.mean(rep):.2f} (central 95 % {np.quantile(rep, .025):.2f}-"
        f"{np.quantile(rep, .975):.2f})")
    say(f"   3-night mean vs the next three nights, same reference: corr real {r3:.2f} vs null {np.mean(nul3):.2f} "
        f"(central 95 % {np.quantile(nul3, .025):.2f}-{np.quantile(nul3, .975):.2f})")

(out_dir() / "replication_all.txt").write_text("\n".join(out) + "\n")
