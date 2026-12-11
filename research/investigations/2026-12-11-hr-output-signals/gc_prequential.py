"""The runs' comparison (prequential.py) on a second athlete and sport: the public cyclist's rides.

Each target ride's mean HR is predicted from its power with a level from the cohort rides of the 56 days before
its day (same-day rides left out, at least 3):

- hrb: level = median(HR - b*AP), prediction level + b*AP_target; AP the mean power (zeros kept), b the athlete's
  HR per watt, the within-block slope of HR on AP over the exploration rides (28-day blocks, each block's mean
  removed), fixed before any held-out ride is read. The cyclist has no anchors, so b is fitted, not traen's k.
- ef: traen's bike EF, NP / mean HR; level = median(EF), prediction NP_target / level.
- naive: level = median(HR).
- efap (secondary): the ratio on mean power, AP / mean HR, so the output basis equals hrb's.

Cohort: rides of at least 30 min with HR and power (gc_summarise.py's gates) whose NP lies inside the exploration
rides' 10th-90th percentile, a fixed stand-in for traen's aerobic window (the cyclist has no FTP). The test and
interval are prequential.py's `compare`.

Usage: gc_prequential.py <explore.csv> <targets.csv> <first target date> <last target date> [--seed N]
(the explore file gives b and the band, and the lookback for early targets; targets come from the second file).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prequential import compare  # noqa: E402

LOOKBACK_DAYS = 56
MIN_RIDES = 3
MIN_MINUTES = 30
BLOCK_DAYS = 28


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"])
    df["day"] = (df.date - pd.Timestamp("2005-01-01")).dt.days
    return df


def fit_b(explore: pd.DataFrame) -> float:
    d = explore[explore.minutes >= MIN_MINUTES].copy()
    d["block"] = d.day // BLOCK_DAYS
    x = d.ap - d.groupby("block").ap.transform("mean")
    y = d.hr - d.groupby("block").hr.transform("mean")
    return float((x * y).sum() / (x * x).sum())


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("explore")
    p.add_argument("targets")
    p.add_argument("first")
    p.add_argument("last")
    p.add_argument("--seed", type=int, default=20261211)
    a = p.parse_args()
    explore = load(a.explore)
    b = fit_b(explore)
    lo_np, hi_np = np.percentile(explore[explore.minutes >= MIN_MINUTES].np, [10, 90])
    allr = pd.concat([explore, load(a.targets)]).drop_duplicates(["date", "start"]).sort_values("day")
    pool = allr[(allr.minutes >= MIN_MINUTES) & (allr.np >= lo_np) & (allr.np <= hi_np)]
    targets = pool[(pool.date >= a.first) & (pool.date <= a.last)]
    rows = []
    for _, r in targets.iterrows():
        prior = pool[(pool.day >= r.day - LOOKBACK_DAYS) & (pool.day <= r.day - 1)]
        if len(prior) < MIN_RIDES:
            continue
        rows.append({
            "day": r.day,
            "err_hrb": r.hr - (float(np.median(prior.hr - b * prior.ap)) + b * r.ap),
            "err_ef": r.hr - r.np / float(np.median(prior.np / prior.hr)),
            "err_naive": r.hr - float(np.median(prior.hr)),
            # the ratio on mean power, the output hrb uses: the ratio against the intercept, output held equal
            "err_efap": r.hr - r.ap / float(np.median(prior.ap / prior.hr)),
        })
    out = pd.DataFrame(rows)
    print(f"b fitted on exploration rides (bpm per W, kept private): computed; cohort band = exploration NP "
          f"P10-P90; targets {a.first}..{a.last}: {len(out)} rides with >= {MIN_RIDES} prior rides")
    print("PRIMARY")
    compare(out, "hrb", "ef", a.seed, "ef vs hrb")
    print("SECONDARY")
    compare(out, "hrb", "naive", a.seed, "naive vs hrb")
    compare(out, "ef", "naive", a.seed, "naive vs ef")
    compare(out, "hrb", "efap", a.seed, "ef on mean power vs hrb (output held equal)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
