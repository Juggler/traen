"""Exploration (labelled so in ../log.md): step 0 checks rules_np against traen's functions; step 1 the word rates;
step 2 the noise decomposition; step 3 the noise-only null. Writes its numbers to the private folder only.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/code/explore.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.structural import UnobservedComponents

sys.path.insert(0, str(Path(__file__).parent))
from load import load, private_dir  # noqa: E402
from rules_np import shown  # noqa: E402

rows = load("well_202[2-5]*.txt")
days = pd.to_datetime([d for d, _ in rows])
series = {m: np.array([v[m] if v[m] is not None else np.nan for _, v in rows]) for m in rows[0][1]}
series["overnight_hrv"] = np.log(series["overnight_hrv"])
out = []

# step 0: agreement with traen's own functions
tr = pd.read_csv(private_dir() / "traen_rules_explore.csv")
for m, x in series.items():
    s = shown(x, m)
    t = tr[tr.metric == m].set_index("day")
    mine = pd.DataFrame({"z": s["z"], "sign": s["sign"]}, index=[d.date().isoformat() for d in days])
    j = t.join(mine, rsuffix="_np").dropna(subset=["z", "z_np"])
    word_sign = j.word.map(lambda w: -1 if str(w).startswith("low") else (1 if str(w).startswith("high") else 0))
    out.append(f"step0 {m}: days compared {len(j)}, max |z diff| {np.abs(j.z - j.z_np).max():.2e}, "
               f"sign disagreements {(word_sign != j.sign).sum()}, traen-scored but np-unscored "
               f"{t.z.notna().sum() - len(j)}")

# step 1: word rates on real days (scored days only)
for m, x in series.items():
    s = shown(x, m)
    sc = ~np.isnan(s["sign"])
    out.append(f"step1 {m}: scored days {sc.sum()}, low {np.mean(s['sign'][sc] < 0):.3f}, high {np.mean(s['sign'][sc] > 0):.3f}")

# step 2: decomposition. Local level (random-walk level + night-only noise) per metric; per calendar year too.
for m, x in series.items():
    keep = days >= (pd.Timestamp("2025-09-01") if m == "overnight_hrv" else pd.Timestamp("2022-01-01"))
    y = x[keep]
    res = UnobservedComponents(y, level="llevel").fit(disp=False)
    se, sl = np.sqrt(res.params[0]), np.sqrt(res.params[1])
    d1 = np.diff(y); d1 = d1[~np.isnan(d1)]
    out.append(f"step2 {m}: n {np.sum(~np.isnan(y))}, sigma_night {se:.4f}, sigma_level_step {sl:.4f}, "
               f"total SD {np.nanstd(y):.4f}, SD of successive differences/sqrt2 {np.std(d1)/np.sqrt(2):.4f}")
    if m != "overnight_hrv":
        for yr in (2022, 2023, 2024, 2025):
            k = days.year == yr
            r = UnobservedComponents(x[k], level="llevel").fit(disp=False)
            out.append(f"   {yr}: sigma_night {np.sqrt(r.params[0]):.4f}, sigma_level_step {np.sqrt(r.params[1]):.4f}")
    # lag correlations of the night-only residuals (one-step-ahead standardized forecast errors)
    e = res.filter_results.standardized_forecasts_error[0]
    e = e[~np.isnan(e)][20:]
    ac = [np.corrcoef(e[:-k], e[k:])[0, 1] for k in (1, 2, 3, 7)]
    out.append(f"   standardized one-step errors: lag1,2,3,7 autocorrelation {np.round(ac, 3).tolist()}")
    # variogram: half mean squared difference at lags 1..28 (a plateau means stationary noise around a level)
    vg = [0.5 * np.nanmean((y[k:] - y[:-k]) ** 2) for k in (1, 2, 3, 7, 14, 28, 56)]
    out.append(f"   variogram at lags 1,2,3,7,14,28,56: {np.round(vg, 5).tolist()}")

(private_dir() / "explore_out.txt").write_text("\n".join(out) + "\n")
print("\n".join(out))
