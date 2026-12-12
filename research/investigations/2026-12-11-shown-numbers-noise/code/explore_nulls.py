"""Exploration step 3: the nulls against the real exploration nights (../log.md). Private output only."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from load import load, private_dir  # noqa: E402
from nulls import simulate  # noqa: E402
from rules_np import shown  # noqa: E402

import json  # noqa: E402

# explore.py step 2's night-only SDs, kept privately (they are the athlete's own figures)
SIGMA_NIGHT = json.loads((private_dir() / "params.json").read_text())["sigma_night"]
rows = load("well_202[2-5]*.txt")
days = pd.to_datetime([d for d, _ in rows])
wd = days.weekday.to_numpy()
out = []
for m in ("resting_hr", "sleep_duration", "overnight_hrv"):
    x = np.array([v[m] if v[m] is not None else np.nan for _, v in rows])
    if m == "overnight_hrv":
        x = np.log(x)
    s = shown(x, m)
    k = ~np.isnan(s["sign"])
    real_d7 = ((s["r7"] - s["med"]) / s["spread"])[k]
    k3 = ~np.isnan(s["med"]) & (s["n3"] == 3)
    real_d3 = ((s["r3"] - s["med"]) / s["spread"])[k3]
    skew = pd.Series(x).skew()
    dev = pd.Series(x) - pd.Series(x).rolling(29, center=True, min_periods=10).median()
    out.append(f"{m}: real low {np.mean(s['sign'][k] < 0):.3f} high {np.mean(s['sign'][k] > 0):.3f} "
               f"(scored {k.sum()}); skew {skew:.2f}; mean of night deviations from the rolling median "
               f"{dev.mean() / np.nanmedian(s['spread']):+.3f} spreads")
    for kind in ("gauss", "resample", "weekly"):
        r = simulate(x, m, kind, SIGMA_NIGHT[m], wd, draws=40 if m != "overnight_hrv" else 300, seed=7,
                     level=float(np.nanmedian(x)))
        lo7, hi7 = r["d7_q"]; lo3, hi3 = r["d3_q"]
        out.append(f"  null {kind}: low {r['low']:.3f} high {r['high']:.3f}; r7-med 95% [{lo7:+.2f},{hi7:+.2f}]; "
                   f"r3-med 95% [{lo3:+.2f},{hi3:+.2f}]; real r7 outside {np.mean((real_d7 < lo7) | (real_d7 > hi7)):.3f}, "
                   f"real r3 outside {np.mean((real_d3 < lo3) | (real_d3 > hi3)):.3f}")
(private_dir() / "explore_nulls_out.txt").write_text("\n".join(out) + "\n")
print("\n".join(out))
