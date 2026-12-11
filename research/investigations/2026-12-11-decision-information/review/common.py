"""Reviewer's helpers (2026-12-11 review of the decision-information finding). Re-uses the researcher's
`features.build` and `confirm.exact_ci` unchanged, and adds the variants the frozen plan did not need: the clip,
the HRV handling, the base model, the Overnight panel's lines as traen draws them, the steady filter, the
conditions window. Prints test statistics and comparisons only; run with output redirected into the private
folder all the same.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
INV = HERE.parent
sys.path.insert(0, str(INV))
sys.path.insert(0, str(INV.parents[2]))
import features  # noqa: E402
from confirm import exact_ci  # noqa: E402
from research.lab import stats  # noqa: E402

DAILY = ["daily_p1.csv", "daily_p2.csv", "daily_h.csv"]
SESS = ["sess_p1.csv", "sess_p2.csv", "sess_h.csv"]
LOG = ["isP", "lvl", "tsb", "l1", "l2", "late", "rest_days"]
READ_RS = ["rhr7", "rhrn", "slp7", "slpn"]
READ_HRV = ["hrv7", "hrvn"]
READ = READ_RS + READ_HRV
SEED = 20261211
H_FROM, H_TO = 1826, 2169


def build(window=365, min_n=25, steady=None):
    """features.build with an optional steady filter swapped in (restored after)."""
    orig = features.steady
    if steady is not None:
        features.steady = steady
    try:
        rows, days, curve = features.build(DAILY, SESS, window=window, min_n=min_n)
    finally:
        features.steady = orig
    return rows, days, curve


def prepare(rows, clip=0.15, lvl_n=5, hrv="zero", to=H_TO):
    """confirm.prepare with options. hrv: 'zero' (the plan), 'drop' (complete cases only)."""
    rows = [dict(r) for r in rows if r["i"] <= to]
    hist: dict[str, list[float]] = {}
    for r in rows:
        r["yc"] = r["y"] if clip is None else max(-clip, min(clip, r["y"]))
        h = hist.setdefault(r["c"], [])
        r["lvl"] = float(np.mean(h[-lvl_n:])) if len(h) >= lvl_n else 0.0
        r["isP"] = 1.0 if r["c"] == "P" else 0.0
        h.append(r["yc"])
        r["hrv_missing"] = r["hrv7"] is None or r["hrvn"] is None
        if hrv == "zero":
            for c in READ_HRV:
                if r[c] is None:
                    r[c] = 0.0
    out = [r for r in rows if all(r[c] is not None for c in READ_RS)]
    if hrv == "drop":
        out = [r for r in out if not r["hrv_missing"]]
    return out


def line_plan(r):
    """The any-line flag as the frozen plan defines it (adverse side only)."""
    return float(
        (r["rhr7"] is not None and r["rhr7"] >= 1.0)
        or (r["slp7"] is not None and r["slp7"] <= -1.0)
        or (r["hrv7"] is not None and r["hrv7"] < -0.5)
        or (r["rhrn"] is not None and r["rhrn"] >= 1.5)
        or (r["slpn"] is not None and r["slpn"] <= -1.5)
    )


def line_panel(r):
    """The Overnight panel's lines as traen/pages/dashboard/readiness.py draws them: a resting-HR or sleep 7-day
    mean beyond MILD on either side, the HRV trend outside its band on either side (watch_low or watch_high), one
    night of resting HR or sleep strong in its adverse direction."""
    return float(
        (r["rhr7"] is not None and abs(r["rhr7"]) >= 1.0)
        or (r["slp7"] is not None and abs(r["slp7"]) >= 1.0)
        or (r["hrv7"] is not None and r["hrv7"] != 0.0 and abs(r["hrv7"]) > 0.5)
        or (r["rhrn"] is not None and r["rhrn"] >= 1.5)
        or (r["slpn"] is not None and r["slpn"] <= -1.5)
    )


def _rss(X, y):
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    e = y - X @ b
    return float(e @ e), b, e


def h1(rows, base=LOG, extra=READ, target="yc"):
    """The frozen H1 statistic: nested OLS, partial R2, F, p and the exact 95 % interval."""
    from scipy.stats import f as fdist

    y = np.array([r[target] for r in rows], float)
    X0 = np.array([[1.0] + [r[c] for c in base] for r in rows], float)
    X1 = np.array([[1.0] + [r[c] for c in base + extra] for r in rows], float)
    rss0, _, _ = _rss(X0, y)
    rss1, _, _ = _rss(X1, y)
    q, dfe = len(extra), len(rows) - np.linalg.matrix_rank(X1)
    F = ((rss0 - rss1) / q) / (rss1 / dfe)
    p = 1 - fdist.cdf(F, q, dfe)
    lo, hi = exact_ci(F, q, dfe)
    return {"n": len(rows), "pr2": 1 - rss1 / rss0, "F": F, "q": q, "dfe": dfe, "p": p, "lo": lo, "hi": hi,
            "s2_base": rss0 / (len(rows) - np.linalg.matrix_rank(X0))}


def hc3_wald(rows, base=LOG, extra=READ, target="yc"):
    """Heteroscedasticity-robust (HC3) Wald test of the extra block, as F = W / q."""
    from scipy.stats import f as fdist

    y = np.array([r[target] for r in rows], float)
    X = np.array([[1.0] + [r[c] for c in base + extra] for r in rows], float)
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    h = np.einsum("ij,jk,ik->i", X, XtX_inv, X)
    w = (e / (1 - h)) ** 2
    V = XtX_inv @ (X.T * w) @ X @ XtX_inv
    k0 = 1 + len(base)
    idx = list(range(k0, X.shape[1]))
    bb = b[idx]
    W = float(bb @ np.linalg.pinv(V[np.ix_(idx, idx)]) @ bb)
    q = len(idx)
    dfe = len(rows) - X.shape[1]
    return W / q, 1 - fdist.cdf(W / q, q, dfe)


def h3(rows, flag=line_plan, target="yc"):
    pairs = [(flag(r), r[target]) for r in rows]

    def diff(ps):
        on = [y for f, y in ps if f == 1.0]
        off = [y for f, y in ps if f == 0.0]
        if not on or not off:
            return 0.0
        return sum(on) / len(on) - sum(off) / len(off)

    ci = stats.block_bootstrap_ci(pairs, statistic=diff, seed=SEED)
    return int(sum(f for f, _ in pairs)), ci


def verdict(res, h3ci, margin=0.04, line_margin=0.025):
    if res["hi"] < margin and -line_margin < h3ci.low and h3ci.high < line_margin:
        return "supported"
    if res["p"] < 0.05 and res["pr2"] >= margin:
        return "reversed"
    return "undecided"


def fmt(label, res, n_on, ci, extra=""):
    return (f"{label:58s} n {res['n']:4d} pR2 {res['pr2']:.4f} F({res['q']},{res['dfe']}) {res['F']:.3f} "
            f"p {res['p']:.3f} exact95 [{res['lo']:.4f}, {res['hi']:.4f}] | line on {n_on:3d} "
            f"diff {ci.estimate:+.4f} [{ci.low:+.4f}, {ci.high:+.4f}] -> {verdict(res, ci)}{extra}")


def heldout(rows):
    return [r for r in rows if H_FROM <= r["i"] <= H_TO]


def log1p_safe(x):
    return math.log(x) if x and x > 0 else float("nan")
