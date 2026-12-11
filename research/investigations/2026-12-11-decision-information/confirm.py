"""The confirmatory analysis frozen in prereg.md: do the Overnight readings forecast how the day's session goes
beyond what the training log already tells the coach? Run once on the held-out year with
`python -m research.lab confirm 2026-12-11-decision-information --name heldout-2026 -- <this command>`.

    uv run --project research python research/investigations/2026-12-11-decision-information/confirm.py \
        --eval-from 1826 --eval-to 2169 --holdout

Without --holdout it reads the exploration files alone (a dry run of the code on 2021-2025, never the
held-out year). Prints test statistics and comparisons only (no athlete values beyond counts).
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
from features import build  # noqa: E402
from research.lab import stats  # noqa: E402

CLIP = 0.15  # the outcome is clipped at +-0.15 log units (about +-16 % heart rate), fixed before the held-out look
LOG = ["isP", "lvl", "tsb", "l1", "l2", "late", "rest_days"]
READ_RS = ["rhr7", "rhrn", "slp7", "slpn"]
READ_HRV = ["hrv7", "hrvn"]
READ = READ_RS + READ_HRV
MARGIN_SKILL = 0.04  # decision-relevant skill (prereg.md, "Hypothesis")
MARGIN_LINE = 0.025  # decision-relevant difference in heart-rate cost, log units
RIDGE = 5.0  # RPE models only: ridge penalty on past-standardised features, intercept free
SEED = 20261211


def prepare(rows):
    hist: dict[str, list[float]] = {}
    for r in rows:
        r["yc"] = max(-CLIP, min(CLIP, r["y"]))
        h = hist.setdefault(r["c"], [])
        r["lvl"] = float(np.mean(h[-5:])) if len(h) >= 5 else 0.0
        r["isP"] = 1.0 if r["c"] == "P" else 0.0
        h.append(r["yc"])
        for c in READ_HRV:  # no HRV before late 2025: a neutral z, the same as no information
            if r[c] is None:
                r[c] = 0.0
        r["anyline"] = float(
            (r["rhr7"] is not None and r["rhr7"] >= 1.0)
            or (r["slp7"] is not None and r["slp7"] <= -1.0)
            or (r["hrv7"] < -0.5)
            or (r["rhrn"] is not None and r["rhrn"] >= 1.5)
            or (r["slpn"] is not None and r["slpn"] <= -1.5)
        )
    return rows


def preq_ols(rows, cols, target, lo, hi):
    """Expanding-window OLS: each row in [lo, hi] forecast from every earlier row."""
    errs = []
    for k, r in enumerate(rows):
        if not lo <= r["i"] <= hi:
            continue
        X = np.array([[1.0] + [p[c] for c in cols] for p in rows[:k]])
        y = np.array([p[target] for p in rows[:k]])
        b, *_ = np.linalg.lstsq(X, y, rcond=None)
        errs.append((r[target] - float(b @ np.array([1.0] + [r[c] for c in cols]))) ** 2)
    return np.array(errs)


def preq_ridge(rows, cols, target, lo, hi, lam=RIDGE):
    errs = []
    for k, r in enumerate(rows):
        if not lo <= r["i"] <= hi:
            continue
        past = rows[:k]
        X = np.array([[p[c] for c in cols] for p in past])
        mu, sd = X.mean(0), X.std(0)
        sd[sd == 0] = 1.0
        Z = (X - mu) / sd
        y = np.array([p[target] for p in past])
        ym = y.mean()
        b = np.linalg.solve(Z.T @ Z + lam * np.eye(len(cols)), Z.T @ (y - ym))
        z = (np.array([r[c] for c in cols]) - mu) / sd
        errs.append((r[target] - (ym + float(z @ b))) ** 2)
    return np.array(errs)


def partial_r2(rows, base, extra, target):
    """In-year nested OLS: the share of the residual variance after `base` that `extra` explains, with its
    F-test and a moving-block bootstrap interval (each draw refits both models). Fitted and judged on the same
    rows, so optimistic: an upper bound on what a forecast built on `extra` could gain."""
    from scipy.stats import f as fdist

    def fit(rs):
        y = np.array([r[target] for r in rs])
        X0 = np.array([[1.0] + [r[c] for c in base] for r in rs])
        X1 = np.array([[1.0] + [r[c] for c in base + extra] for r in rs])
        rss0 = float(((y - X0 @ np.linalg.lstsq(X0, y, rcond=None)[0]) ** 2).sum())
        rss1 = float(((y - X1 @ np.linalg.lstsq(X1, y, rcond=None)[0]) ** 2).sum())
        return rss0, rss1, X1.shape[1]

    rss0, rss1, k1 = fit(rows)
    q, dfe = len(extra), len(rows) - k1
    F = ((rss0 - rss1) / q) / (rss1 / dfe)
    p = 1 - fdist.cdf(F, q, dfe)

    def stat(rs):
        a, b, _ = fit(list(rs))
        return 1 - b / a if a > 0 else 0.0

    ci = stats.block_bootstrap_ci(rows, statistic=stat, draws=1000, seed=SEED)
    return ci, F, (q, dfe), p, exact_ci(F, q, dfe)


def exact_ci(F, q, dfe, level=0.95):
    """Exact interval for the partial R2 by inverting the noncentral F (Steiger & Fouladi 1997): the
    noncentrality lam with ncf.cdf(F) = 1 - a/2 and a/2, then f2 = lam / (q + dfe + 1), R2 = f2 / (1 + f2).
    Assumes independent normal errors (the residuals' lag-1 autocorrelation is printed beside it)."""
    from scipy.optimize import brentq
    from scipy.stats import ncf

    a = 1 - level

    def lam_for(target):
        g = lambda lam: ncf.cdf(F, q, dfe, lam) - target  # decreasing in lam
        if g(0.0) <= 0:
            return 0.0
        hi = 1.0
        while g(hi) > 0:
            hi *= 2
        return brentq(g, 0.0, hi)

    to_r2 = lambda lam: (lam / (q + dfe + 1)) / (1 + lam / (q + dfe + 1))
    return to_r2(lam_for(1 - a / 2)), to_r2(lam_for(a / 2))


def skill_ci(eA, eB):
    pairs = list(zip(eA.tolist(), eB.tolist()))

    def skill(ps):
        return 1.0 - sum(b for _, b in ps) / sum(a for a, _ in ps)

    ci = stats.block_bootstrap_ci(pairs, statistic=skill, seed=SEED)
    test = stats.paired_sign_flip_test([a - b for a, b in pairs], alternative="greater", seed=SEED)
    return ci, test


def contrast_ci(rows, flag, target):
    pairs = [(r[flag], r[target]) for r in rows]

    def diff(ps):
        on = [y for f, y in ps if f == 1.0]
        off = [y for f, y in ps if f == 0.0]
        if not on or not off:
            return 0.0
        return sum(on) / len(on) - sum(off) / len(off)

    return sum(f for f, _ in pairs), stats.block_bootstrap_ci(pairs, statistic=diff, seed=SEED)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-from", type=int, required=True)
    ap.add_argument("--eval-to", type=int, required=True)
    ap.add_argument("--holdout", action="store_true", help="also read the held-out files")
    a = ap.parse_args()
    daily = ["daily_p1.csv", "daily_p2.csv"] + (["daily_h.csv"] if a.holdout else [])
    sess = ["sess_p1.csv", "sess_p2.csv"] + (["sess_h.csv"] if a.holdout else [])
    rows, _, _ = build(daily, sess)
    rows = prepare([r for r in rows if r["i"] <= a.eval_to])
    rows = [r for r in rows if all(r[c] is not None for c in READ_RS)]
    ev = [r for r in rows if a.eval_from <= r["i"] <= a.eval_to]
    print(f"evaluated sessions: {len(ev)} (runs {sum(r['c'] != 'P' for r in ev)}, rides {sum(r['c'] == 'P' for r in ev)})")
    print(f"sessions with any Overnight line: {int(sum(r['anyline'] for r in ev))}")

    # H1 (primary): the readings' in-year partial R2 for the heart-rate cost anomaly, beyond the log.
    ci1, F1, df1, p1, ex1 = partial_r2(ev, LOG, READ, "yc")
    print(f"H1 partial R2 of the six readings beyond the log: {ci1.estimate:.4f}; exact 95% CI {ex1[0]:.4f} to "
          f"{ex1[1]:.4f}; F{df1} = {F1:.3f}, p {p1:.4f} (block-bootstrap interval {ci1.low:.4f} to {ci1.high:.4f}, "
          f"in-sample, inflated; null expectation about {len(READ) / len(ev):.4f})")
    y = np.array([r["yc"] for r in ev])
    X = np.array([[1.0] + [r[c] for c in LOG + READ] for r in ev])
    res = y - X @ np.linalg.lstsq(X, y, rcond=None)[0]
    print(f"   residual lag-1 autocorrelation (session order): {stats.lag1_autocorrelation(res.tolist()):+.3f}")
    for name, cols in (("resting HR and sleep", READ_RS), ("HRV", READ_HRV)):
        ci, F, df, p, ex = partial_r2(ev, LOG, cols, "yc")
        print(f"   secondary, {name}: partial R2 {ci.estimate:.4f} (exact 95% CI {ex[0]:.4f} to {ex[1]:.4f}); p {p:.4f}")
    # H1 (secondary): prequential forecast skill, expanding-window OLS over every earlier session.
    eA = preq_ols(rows, LOG, "yc", a.eval_from, a.eval_to)
    eN = preq_ols(rows, ["isP"], "yc", a.eval_from, a.eval_to)
    print(f"   prequential skill of the log over the stratum mean: {1 - eA.mean() / eN.mean():+.4f}")
    for name, cols in (("all six readings", READ), ("resting HR and sleep", READ_RS)):
        e = preq_ols(rows, LOG + cols, "yc", a.eval_from, a.eval_to)
        ci, t = skill_ci(eA, e)
        print(f"   prequential skill of log+{name} over log: {ci.estimate:+.4f} (95% CI {ci.low:+.4f} to "
              f"{ci.high:+.4f}); sign-flip one-sided p {t.p_value:.4f}")
    for c in ("R", "G", "P"):
        sel = [r for r in ev if r["c"] == c]
        if len(sel) >= 30:
            ci, F, df, p, ex = partial_r2(sel, [x for x in LOG if x != "isP"], READ, "yc")
            print(f"   by stratum {c}: n {len(sel)}, partial R2 {ci.estimate:.4f} (exact 95% CI {ex[0]:.4f} to {ex[1]:.4f}); p {p:.4f}")

    # H3: the panel's lines.
    n_on, ci3 = contrast_ci(ev, "anyline", "yc")
    print(f"H3 any-line contrast in heart-rate cost (log units): {ci3.estimate:+.4f} "
          f"(95% CI {ci3.low:+.4f} to {ci3.high:+.4f}; {int(n_on)} of {len(ev)} sessions with a line)")

    # H2: RPE residual of runs with an RPE.
    rr = [r for r in rows if r["rpe"] is not None and r["c"] in "RG"]
    for r in rr:
        r["lndu"] = math.log(r["du"])
    base = ["ifr", "lndu", "tsb", "l1"]
    evr = [r for r in rr if a.eval_from <= r["i"] <= a.eval_to]
    p2 = None
    if len(evr) >= 20:
        ci2, F2, df2, p2, ex2 = partial_r2(evr, base, READ, "rpe")
        print(f"H2 RPE (runs, n {len(evr)}): partial R2 of the six readings beyond intensity, duration and the log "
              f"{ci2.estimate:.4f} (exact 95% CI {ex2[0]:.4f} to {ex2[1]:.4f}); F{df2} = {F2:.3f}, p {p2:.4f}")
        eAr = preq_ridge(rr, base, "rpe", a.eval_from, a.eval_to)
        eBr = preq_ridge(rr, base + READ, "rpe", a.eval_from, a.eval_to)
        ci, t = skill_ci(eAr, eBr)
        print(f"   H2 secondary, prequential ridge skill ({len(rr) - len(evr)} earlier runs to learn from): "
              f"{ci.estimate:+.4f} (95% CI {ci.low:+.4f} to {ci.high:+.4f}); p {t.p_value:.4f}")
    else:
        print(f"H2 RPE: too few evaluated runs ({len(evr)})")
    ps = [p1] + ([p2] if p2 is not None else [])
    print("Holm-adjusted p (H1, H2):", [round(float(p), 4) for p in stats.holm(ps)])


if __name__ == "__main__":
    main()
