"""POST HOC, EXPLORATORY (run after the confirmatory verdicts, a second look at the held-out data, log.md 21:36): why
did the advantage shrink? The intercept matters in proportion to how far a target's output sits from its predictors'
outputs, so this compares that spread across the four data sets. It cannot change a verdict.

Run from the repository's root: uv run --project research python
research/investigations/2026-12-11-hr-output-signals/posthoc_spread.py (the private folder as in explore_variogram.py).
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import explore_variogram as ev  # noqa: E402
import prequential as pq  # noqa: E402
from gc_prequential import load as gc_load  # noqa: E402

PRIVATE_DATA = os.path.join(ev.PRIVATE, "data")
RUN_SETS = (("owner explore 2025", "runs_explore.csv", "2025-01-01", "2025-12-31"),
            ("owner held-out 2026", "runs_confirm.csv", "2026-01-01", "2026-12-11"))
RIDE_SETS = (("cyclist explore 2008-2012", "2008-01-01", "2012-12-31"),
             ("cyclist held-out 2013+", "2013-01-01", "2017-12-31"))


def main() -> None:
    anc = pd.read_csv(os.path.join(PRIVATE_DATA, "anchors.csv")).iloc[0]
    k = (anc.lthr - (anc.rhr28 + 26.0)) / anc.threshold_speed
    for name, path, first, last in RUN_SETS:
        df = pq.load(os.path.join(PRIVATE_DATA, path), anc.threshold_speed)
        pool = pq.cohort(df, pq.BAND)
        targets = pool[(pool.date >= first) & (pool.date <= last)]
        gaps = []
        for _, r in targets.iterrows():
            prior = pool[(pool.day >= r.day - 56) & (pool.day <= r.day - 1)]
            if len(prior) >= 3:
                gaps.append(r.v - float(np.median(prior.v)))
        sd = float(np.std(gaps))
        print(f"{name}: targets {len(gaps)}; SD of (target speed - predictors' median speed) as share of threshold "
              f"speed {sd / anc.threshold_speed:.3f}; implied pace-mix error SD k*gap {k * sd:.2f} bpm")
    explore = gc_load(os.path.join(PRIVATE_DATA, "gc_rides_explore.csv"))
    holdout = gc_load(os.path.join(PRIVATE_DATA, "gc_rides_holdout.csv"))
    lo, hi = np.percentile(explore[explore.minutes >= 30].np, [10, 90])
    rides = pd.concat([explore, holdout]).sort_values("day")
    pool = rides[(rides.minutes >= 30) & (rides.np >= lo) & (rides.np <= hi)]
    for name, first, last in RIDE_SETS:
        targets = pool[(pool.date >= first) & (pool.date <= last)]
        gap_ap, vi = [], []
        for _, r in targets.iterrows():
            prior = pool[(pool.day >= r.day - 56) & (pool.day <= r.day - 1)]
            if len(prior) >= 3:
                gap_ap.append((r.ap - np.median(prior.ap)) / np.median(prior.ap))
                vi.append(r.np / r.ap)
        print(f"{name}: targets {len(gap_ap)}; SD of relative AP gap to predictors {np.std(gap_ap):.3f}; "
              f"median VI (NP/AP) {np.median(vi):.3f}, SD {np.std(vi):.3f}")


if __name__ == "__main__":
    main()
