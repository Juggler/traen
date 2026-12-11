"""Summarise the public cyclist's rides (GoldenCheetah OpenData example athlete, research/README.md "Data") to one row
per ride: day, minutes, mean HR over samples holding one, mean power (zeros kept: a coast is a genuine 0 W),
normalised power (30 s rolling mean, 4th-power mean, on the 5 s stream: a 6-sample window), and the shares of
samples with HR and with power. Written to two private files, split by date so the exploration never reads the
held-out years: rides before 2013-01-01 (explore) and from 2013-01-01 (holdout).

Usage: gc_summarise.py <unzipped dir> <out dir>
"""

from __future__ import annotations

import glob
import os
import sys

import numpy as np
import pandas as pd


def summarise(path: str) -> dict | None:
    try:
        df = pd.read_csv(path)
    except Exception:
        return None
    if not {"secs", "hr", "power"} <= set(df.columns) or len(df) < 12:
        return None
    hr, pw = df["hr"].to_numpy(float), df["power"].to_numpy(float)
    hr_ok = hr > 0
    pw_share = float((pw > 0).mean())
    if hr_ok.mean() < 0.8 or pw_share < 0.5:
        return None
    rolling = pd.Series(pw).rolling(6, min_periods=6).mean().dropna().to_numpy()
    name = os.path.basename(path)[:-4]
    return {
        "date": f"{name[0:4]}-{name[5:7]}-{name[8:10]}",
        "start": name[11:16].replace("_", ":"),
        "minutes": round(len(df) * 5 / 60.0, 1),
        "hr": round(float(hr[hr_ok].mean()), 2),
        "ap": round(float(pw.mean()), 2),
        "np": round(float(np.mean(rolling ** 4) ** 0.25), 2),
        "hr_share": round(float(hr_ok.mean()), 3),
        "pw_share": round(pw_share, 3),
    }


def main() -> int:
    src, out = sys.argv[1], sys.argv[2]
    rows = [r for f in sorted(glob.glob(os.path.join(src, "*.csv"))) if (r := summarise(f))]
    df = pd.DataFrame(rows).sort_values(["date", "start"])
    os.makedirs(out, exist_ok=True)
    df[df.date < "2013-01-01"].to_csv(os.path.join(out, "gc_rides_explore.csv"), index=False)
    df[df.date >= "2013-01-01"].to_csv(os.path.join(out, "gc_rides_holdout.csv"), index=False)
    print(f"rides with HR and power: {len(df)}; explore {int((df.date < '2013-01-01').sum())}, "
          f"holdout {int((df.date >= '2013-01-01').sum())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
