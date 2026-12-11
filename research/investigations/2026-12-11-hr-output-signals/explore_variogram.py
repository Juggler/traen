"""EXPLORATORY. How much of a run-to-run difference in traen's run efficiency readings is session noise, and how
much is change that builds with time? The semivariogram of a reading against the days between two runs: its value
at short lags (the nugget) is session noise, its rise with lag the change a window could detect.

Readings (one per easy run, traen's definitions; research/investigations/2026-12-11-hr-output-signals/log.md):
- hrk: HR - k * raw speed (traen.analytics.hr_at_pace), in bpm.
- ef: log of the stored efficiency_factor (speed per beat, grade-adjusted where stored: the EF trend's figure),
  expressed in bpm-equivalent at the cohort's median HR (a fall of x in log EF at a fixed speed is a rise of about
  x * HR in HR), so the two share a scale.

Input: the private export (PRIVATE/data/runs_explore.csv, columns date,dur,mov,km,hr,ef,eb,tc,hs,el,h). Output:
printed, to be kept in the private folder; only ratios and counts go to the log.
Run: uv run --project research python research/investigations/2026-12-11-hr-output-signals/explore_variogram.py
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

# The lab's private folder for this investigation: LAB_PRIVATE inside a confirmatory run, else the lab's root
# (TRAEN_RESEARCH_PRIVATE, else ~/traen-research-private) joined with the id.
PRIVATE = os.environ.get("LAB_PRIVATE") or os.path.join(
    os.environ.get("TRAEN_RESEARCH_PRIVATE", os.path.expanduser("~/traen-research-private")),
    "2026-12-11-hr-output-signals")
# traen's anchors on 2026-04-15 (the thresholds table): k = (LTHR - (RHR28 + 26)) / threshold speed. Read from the
# private folder so no anchor value sits in git.
ANCHORS = pd.read_csv(os.path.join(PRIVATE, "data", "anchors.csv")).iloc[0]
K = (ANCHORS.lthr - (ANCHORS.rhr28 + 26.0)) / ANCHORS.threshold_speed
TS = ANCHORS.threshold_speed
BAND = (0.70, 0.88)
LAG_BINS = [(0, 3), (4, 7), (8, 14), (15, 28), (29, 56), (57, 112), (113, 224), (225, 448), (449, 900)]


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"])
    secs = np.where(df.mov.notna() & (df.mov > 0), df.mov * 60.0, df.dur * 60.0)
    df["v"] = df.km * 1000.0 / secs
    df["ratio"] = df.v / TS
    df["t"] = (df.date - pd.Timestamp("2021-01-01")).dt.days
    return df


def cohort(df: pd.DataFrame, *, strap_only: bool) -> pd.DataFrame:
    c = df[(df.dur >= 30) & (df.ratio >= BAND[0]) & (df.ratio <= BAND[1])].copy()
    if strap_only:
        c = c[c.hs != "w"]
    return c.sort_values("t").reset_index(drop=True)


def semivariogram(t: np.ndarray, y: np.ndarray) -> list[tuple[str, int, float]]:
    i, j = np.triu_indices(len(t), k=1)
    lag = np.abs(t[j] - t[i])
    d2 = (y[j] - y[i]) ** 2
    out = []
    for lo, hi in LAG_BINS:
        m = (lag >= lo) & (lag <= hi)
        if m.sum() >= 10:
            out.append((f"{lo}-{hi}", int(m.sum()), float(0.5 * d2[m].mean())))
    return out


def main() -> None:
    df = load(os.path.join(PRIVATE, "data", "runs_explore.csv"))
    for label, strap in (("strap only", True), ("all HR sources", False)):
        c = cohort(df, strap_only=strap)
        hr_med = float(c.hr.median())
        hrk = (c.hr - K * c.v).to_numpy()
        ef_bpm = -np.log(c.ef.to_numpy()) * hr_med  # bpm-equivalent: higher = worse, like hrk
        print(f"\n== {label}: {len(c)} easy runs ==")
        vh = semivariogram(c.t.to_numpy(), hrk)
        ve = semivariogram(c.t.to_numpy(), ef_bpm)
        print(f"{'lag d':>10} {'pairs':>6} {'hrk SD':>8} {'ef SD':>8} {'ef/hrk':>7}")
        for (lag, n, g_h), (_, _, g_e) in zip(vh, ve):
            print(f"{lag:>10} {n:>6} {np.sqrt(g_h):8.2f} {np.sqrt(g_e):8.2f} {np.sqrt(g_e / g_h):7.2f}")


if __name__ == "__main__":
    sys.exit(main())
