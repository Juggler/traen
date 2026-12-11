"""Exploratory only (2021-04 to 2025-12; never the held-out year): does what the coach is shown each morning
forecast the day's heart-rate cost anomaly beyond the training log? Prints to stdout; run with the output
redirected into the private folder, since it carries the athlete's own statistics.

    uv run --project research python research/investigations/2026-12-11-decision-information/explore.py \
        > "$PRIVATE/explore.txt"
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from features import HOLDOUT_FROM, build  # noqa: E402
from research.lab import stats  # noqa: E402

LOG = ["tsb", "l1", "l2", "late", "rest_days"]
WELL = ["rhr7", "rhrn", "slp7", "slpn"]


def prequential(rows, cols, start, refit_every=1):
    """Expanding-window OLS forecasts of y for rows with index >= start (rows ordered by day)."""
    preds = []
    for k, r in enumerate(rows):
        if r["i"] < start:
            continue
        past = rows[:k]
        X = np.array([[1.0] + [p[c] for c in cols] for p in past])
        y = np.array([p["y"] for p in past])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        preds.append((r, float(beta @ np.array([1.0] + [r[c] for c in cols]))))
    return preds


def main():
    rows, days, _ = build(["daily_p1.csv", "daily_p2.csv"], ["sess_p1.csv", "sess_p2.csv"])
    rows = [r for r in rows if r["i"] < HOLDOUT_FROM]
    print("rows with an outcome:", len(rows), {c: sum(r["c"] == c for r in rows) for c in "RGP"})
    ys = np.array([r["y"] for r in rows])
    print("outcome SD (log units):", round(float(ys.std()), 4))
    full = [r for r in rows if all(r[c] is not None for c in WELL)]
    print("rows with all four resting-HR and sleep readings:", len(full))
    # Univariate associations (exploratory).
    for c in LOG + WELL:
        v = [(r[c], r["y"]) for r in full]
        x, y = np.array(v).T
        print(f"corr(y, {c}) = {np.corrcoef(x, y)[0, 1]:+.3f}")
    # Lines
    for c in ["line_rhr7", "line_slp7", "line_night"]:
        on = [r["y"] for r in full if r[c] == 1.0]
        off = [r["y"] for r in full if r[c] == 0.0]
        if on:
            print(f"{c}: on {len(on)} mean y {np.mean(on):+.4f}; off {len(off)} mean y {np.mean(off):+.4f}")
    # Prequential comparison from 2023-01-01 (i = 730).
    start = 730
    A = prequential(full, LOG, start)
    B = prequential(full, LOG + WELL, start)
    N = prequential(full, [], start)
    eA = np.array([(r["y"] - p) ** 2 for r, p in A])
    eB = np.array([(r["y"] - p) ** 2 for r, p in B])
    eN = np.array([(r["y"] - p) ** 2 for r, p in N])
    print("prequential n:", len(eA))
    print("MSE naive, log, log+well:", eN.mean(), eA.mean(), eB.mean())
    print("skill log vs naive:", 1 - eA.mean() / eN.mean(), " skill log+well vs log:", 1 - eB.mean() / eA.mean())
    d = [float(x) for x in eA - eB]
    print("paired sign-flip, A loss minus B loss > 0:", stats.paired_sign_flip_test(d, alternative="greater"))
    print("block bootstrap CI of mean(eA - eB):", stats.block_bootstrap_ci(d, statistic=lambda v: sum(v) / len(v)))
    # Each wellness feature alone added to the log.
    for c in WELL:
        Bc = prequential(full, LOG + [c], start)
        e = np.array([(r["y"] - p) ** 2 for r, p in Bc])
        print(f"skill log+{c} vs log: {1 - e.mean() / eA.mean():+.4f}")


if __name__ == "__main__":
    main()
