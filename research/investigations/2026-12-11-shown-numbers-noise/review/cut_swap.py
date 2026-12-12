"""Reviewer's attack on the control's contrast (review.md, attack "Alternative explanations"): is resting HR's word
above its noise and HRV's not because of the metric, or because of the cut? Each metric's 7-day z (rules_np, the
frozen slice) is cut at |z| 0.5, 1.0 and 1.5 on the real held-out nights and under the frozen `resample` null
(200 years, seed 11); NOR = null rate / real rate at each cut.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/cut_swap.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from common import METRICS, device_round, heldout, out_dir, shown

H = heldout()
in_win = H["in_win"]
CUTS = (0.5, 1.0, 1.5)
out: list[str] = []
for m in METRICS:
    x = H["x"][m]
    obs = ~np.isnan(x)
    s = shown(x, m)
    k = ~np.isnan(s["z"]) & in_win
    z = s["z"][k]
    sr = pd.Series(x)
    pool = (sr - sr.rolling(29, center=True, min_periods=10).median()).to_numpy()
    pool = pool[~np.isnan(pool)]
    level = float(np.nanmedian(x))
    rng = np.random.default_rng(11)
    zs = []
    for _ in range(200):
        y = device_round(level + rng.choice(pool, len(x)), m)
        y[~obs] = np.nan
        sy = shown(y, m)
        zs.append(sy["z"][~np.isnan(sy["z"])])
    zn = np.concatenate(zs)
    cells = []
    for c in CUTS:
        real, null = np.mean(np.abs(z) >= c), np.mean(np.abs(zn) >= c)
        cells.append(f"|z| {c}: real {real:.3f}, null {null:.3f}, NOR {null / real:.2f}")
    line = f"{m} ({k.sum()} scored days): " + "; ".join(cells)
    out.append(line)
    print(line)
(out_dir() / "cut_swap.txt").write_text("\n".join(out) + "\n")
