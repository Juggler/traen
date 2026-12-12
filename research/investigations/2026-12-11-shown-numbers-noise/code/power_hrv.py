"""Power of H1 (prereg): synthetic HRV years from the local-level model fitted on the exploration nights
(the night-only SD and the level step SD of explore.py step 2, and a level near the athlete's, read from the private
folder's params.json), the level step scaled x1, x2, x3 for
more real change than the exploration autumn showed; 340 nights, 2 % missing at random. Each year runs the
frozen analysis (resample null, alpha 0.025) and counts how often H1 is supported, refuted or undecided.
Synthetic, known truth: it tests the design, it discovers nothing about the athlete.

    uv run --project research python .../code/power_hrv.py"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[3]))
from analysis import ratio_ci  # noqa: E402
from load import private_dir  # noqa: E402
from nulls import simulate  # noqa: E402
from rules_np import shown  # noqa: E402

import json  # noqa: E402

P = json.loads((private_dir() / "params.json").read_text())
SN, SL = P["sigma_night"]["overnight_hrv"], P["sigma_level_step_hrv"]
rng = np.random.default_rng(2026)
for scale in (1, 2, 3):
    tally = {"supported": 0, "refuted": 0, "undecided": 0}
    nors = []
    for rep in range(40):
        n = 374
        level = np.log(P["hrv_level_ms"]) + np.cumsum(rng.normal(0, SL * scale, n))
        x = np.log(np.round(np.exp(level + rng.normal(0, SN, n))))
        x[rng.random(n) < 0.02] = np.nan
        s = shown(x, "overnight_hrv")
        k = ~np.isnan(s["sign"])
        word = (s["sign"][k] != 0).astype(float)
        r = simulate(x, "overnight_hrv", "resample", 0, np.arange(n) % 7, draws=40, seed=rep, level=float(np.nanmedian(x)))
        est, lo, hi, _ = ratio_ci(word, r["low"] + r["high"], draws=1000, alpha=0.025)
        nors.append(est)
        tally["supported" if lo > 0.5 else "refuted" if hi < 0.5 else "undecided"] += 1
    print(f"level step x{scale}: H1 {tally}; median NOR {np.median(nors):.2f}")
