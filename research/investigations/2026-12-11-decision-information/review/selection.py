"""Reviewer's follow-up on selection (null_calibration.py, part C): flagged mornings have fewer sessions. Is that
explained by the training log (a line after a hard day, and a planned rest day after a hard day), and how large
would the missing sessions' heart-rate cost have to be to move the line contrast past the plan's 2.5 % margin?

1. A linear probability model, per morning with the readings scored: session happened (an evaluated steady
   session; any training load) on the plan's any-line flag, with and without the training log the coach knows that
   morning (TSB, the loads of the two days before, a late finish, days since the last session, weekday); the
   flag's coefficient with a moving-block bootstrap interval over mornings.
2. Each line on its own (7-day resting HR, 7-day sleep, HRV trend, one night).
3. Were the sessions on flagged mornings eased? Their intensity ratio and log duration, line minus no line.
4. Selection sensitivity: with the steady-session deficit on flagged mornings taken as sessions that would have
   happened, the mean heart-rate cost those missing sessions would need for the line contrast to reach +0.025.

    uv run --project research python research/investigations/2026-12-11-decision-information/review/selection.py \
        > "$PRIVATE/review/selection.txt"
"""
from __future__ import annotations

import math

import numpy as np

from common import READ_RS, SEED, build, heldout, line_plan, prepare  # sets sys.path
import features  # noqa: E402
from research.lab import stats  # noqa: E402

LOGM = ["tsb", "l1", "l2", "late", "rest_days"]


def mornings(days, curve, steady_days, lo, hi):
    recs = []
    for d in range(lo, hi + 1):
        f = features.morning_features(days, curve, d)
        if any(f[c] is None for c in READ_RS):
            continue
        g = dict(f)
        if g["hrv7"] is None:
            g["hrv7"] = 0.0
        rec = {c: g[c] for c in LOGM}
        rec.update(
            d=d,
            line=line_plan(g),
            L_rhr7=float(g["rhr7"] >= 1.0),
            L_slp7=float(g["slp7"] <= -1.0),
            L_hrv=float(g["hrv7"] < -0.5),
            L_night=float(g["rhrn"] >= 1.5 or g["slpn"] <= -1.5),
            steady=float(d in steady_days),
            any=float((days[d]["l"] or 0) > 0),
        )
        for wd in range(6):  # weekday dummies (d mod 7; the day index's own phase, no calendar needed)
            rec[f"wd{wd}"] = float(d % 7 == wd)
        recs.append(rec)
    return recs


def lpm_coef(recs, target, flag, controls):
    def coef(rs):
        y = np.array([r[target] for r in rs])
        X = np.array([[1.0, r[flag]] + [r[c] for c in controls] for r in rs])
        return float(np.linalg.lstsq(X, y, rcond=None)[0][1])

    return stats.block_bootstrap_ci(recs, statistic=coef, seed=SEED)


def main():
    rows, days, curve = build()
    prep = prepare(rows)
    steady_days = {r["i"] for r in prep}
    wd = [f"wd{k}" for k in range(6)]
    for label, lo, hi in (("held-out 2026", 1826, 2169), ("exploration 2022-2025", 365, 1825)):
        recs = mornings(days, curve, steady_days, lo, hi)
        print(f"== {label}: {len(recs)} mornings, {int(sum(r['line'] for r in recs))} with a line")
        for target in ("steady", "any"):
            for clabel, controls in (("no controls", []), ("the log", LOGM), ("the log and weekday", LOGM + wd)):
                ci = lpm_coef(recs, target, "line", controls)
                print(f"  P({target} session): any-line coefficient, {clabel:20s} {ci.estimate:+.3f} "
                      f"(95 % block CI {ci.low:+.3f} to {ci.high:+.3f})")
        for flag in ("L_rhr7", "L_slp7", "L_hrv", "L_night"):
            n_on = int(sum(r[flag] for r in recs))
            if n_on >= 5:
                ci = lpm_coef(recs, "any", flag, LOGM + wd)
                print(f"  P(any training) on {flag:8s} ({n_on:3d} mornings), given the log and weekday: "
                      f"{ci.estimate:+.3f} (95 % block CI {ci.low:+.3f} to {ci.high:+.3f})")

    ev = heldout(prep)
    print("\n== were the held-out sessions on flagged mornings eased?")
    for name, fn in (("intensity ratio (percentage points)", lambda r: r["ifr"]),
                     ("log duration", lambda r: math.log(r["du"]))):
        pairs = [(line_plan(r), fn(r)) for r in ev]

        def diff(ps):
            a = [v for f, v in ps if f == 1.0]
            b = [v for f, v in ps if f == 0.0]
            return (sum(a) / len(a) - sum(b) / len(b)) if a and b else 0.0

        ci = stats.block_bootstrap_ci(pairs, statistic=diff, seed=SEED)
        print(f"  {name}: line minus no line {ci.estimate:+.3f} (95 % block CI {ci.low:+.3f} to {ci.high:+.3f})")

    print("\n== selection sensitivity (held-out year)")
    recs = mornings(days, curve, steady_days, 1826, 2169)
    on = [r for r in recs if r["line"] == 1.0]
    off = [r for r in recs if r["line"] == 0.0]
    p_on = sum(r["steady"] for r in on) / len(on)
    p_off = sum(r["steady"] for r in off) / len(off)
    n_on_sess = sum(line_plan(r) for r in ev)
    y_on = np.mean([r["yc"] for r in ev if line_plan(r) == 1.0])
    y_off = np.mean([r["yc"] for r in ev if line_plan(r) == 0.0])
    missing = len(on) * (p_off - p_on)  # flagged mornings that lost a steady session, against the unflagged rate
    total = n_on_sess + missing
    need = (0.025 + y_off) * total - y_on * n_on_sess
    print(f"  steady-session rate ratio, line / no line {p_on / p_off:.2f}; missing sessions on flagged mornings "
          f"{missing:.1f} against {n_on_sess:.0f} observed")
    print(f"  the missing sessions' mean heart-rate cost, relative to unflagged sessions, that moves the line "
          f"contrast to +0.025: {need / missing - y_off:+.4f} log units")


if __name__ == "__main__":
    main()
