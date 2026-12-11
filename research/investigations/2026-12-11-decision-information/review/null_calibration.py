"""Reviewer's tests of the frozen H1 procedure on the held-out year's own structure.

A. Circular-shift null: each held-out session keeps its outcome and its training-log features, and takes the
   Overnight readings of the morning k days later (wrapping within the held-out year), 40 <= k <= 304. The readings
   then carry no same-day information, while both series keep their autocorrelation, seasonality and
   heteroscedasticity. Where does the observed F fall among them, and how often does the frozen rule say
   "supported" when the readings are uninformative by construction?
B. Injected signal at the margin: y* = base fit + c * (a random direction of the six readings, residualised on the
   log model) + a moving-block resample of the base model's residuals, c set so that the readings' partial R2 is
   exactly the plan's 4 % (noncentrality as confirm.exact_ci converts it). How often does the frozen rule still
   bound the readings under 4 %? The procedure promises at most 2.5 %.
C. Selection: on held-out mornings with the readings scored, does a steady session (or any training) happen less
   often after a morning with a line? If flagged mornings lose their sessions, the sessions left are selected.
D. Other years: the frozen H1 statistic for resting HR and sleep (the four readings; HRV is absent before late
   2025) in each exploration year and pooled, and the share of years whose exact bound is under 4 %.

    uv run --project research python research/investigations/2026-12-11-decision-information/review/null_calibration.py \
        > "$PRIVATE/review/null_calibration.txt"
"""
from __future__ import annotations

import numpy as np
from scipy.stats import f as fdist
from scipy.stats import ncf

from common import LOG, READ, READ_RS, SEED, build, h1, h3, heldout, line_plan, prepare  # sets sys.path
import features  # noqa: E402
from research.lab import stats  # noqa: E402

H_FROM, H_LEN = 1826, 344


def morning_table(days, curve, lo, hi):
    out = {}
    for d in range(lo, hi + 1):
        f = features.morning_features(days, curve, d)
        out[d] = {c: f[c] for c in READ}
    return out


def part_a(ev, days, curve):
    print("== A. circular-shift null (readings of the morning k days later, wrapped within the held-out year)")
    table = morning_table(days, curve, H_FROM, H_FROM + H_LEN - 1)
    obs = h1(ev)
    Fs, sup, ups, h3_in = [], 0, [], 0
    ks = list(range(40, H_LEN - 39))
    for k in ks:
        rows = []
        for r in ev:
            d2 = H_FROM + ((r["i"] - H_FROM + k) % H_LEN)
            m = table[d2]
            if any(m[c] is None for c in READ_RS):
                continue
            x = dict(r)
            for c in READ:
                x[c] = 0.0 if m[c] is None else m[c]
            rows.append(x)
        res = h1(rows)
        n_on, ci = h3(rows)
        Fs.append(res["F"])
        ups.append(res["hi"])
        inside = -0.025 < ci.low and ci.high < 0.025
        h3_in += inside
        sup += (res["hi"] < 0.04) and inside
    Fs, ups = np.array(Fs), np.array(ups)
    print(f"  shifts {len(ks)}; observed F {obs['F']:.3f} sits at the {np.mean(Fs <= obs['F']):.3f} quantile of the "
          f"shifted F's (theory: {fdist.cdf(obs['F'], obs['q'], obs['dfe']):.3f})")
    print(f"  shifted F: median {np.median(Fs):.3f} (theory {fdist.ppf(0.5, obs['q'], obs['dfe']):.3f}), "
          f"share p<0.05 {np.mean(1 - fdist.cdf(Fs, obs['q'], obs['dfe']) < 0.05):.3f}")
    print(f"  shifted exact upper bound: median {np.median(ups):.4f}; share under 0.04 {np.mean(ups < 0.04):.3f}; "
          f"share with the line contrast inside +-0.025 {h3_in / len(ks):.3f}; share 'supported' {sup / len(ks):.3f}")


def part_b(ev, sims=2000):
    print("\n== B. injected signal at the 4 % margin, block-resampled residuals")
    rng = np.random.default_rng(SEED)
    y = np.array([r["yc"] for r in ev])
    X0 = np.array([[1.0] + [r[c] for c in LOG] for r in ev])
    R = np.array([[r[c] for c in READ] for r in ev])
    Z = (R - R.mean(0)) / R.std(0)
    b0 = np.linalg.lstsq(X0, y, rcond=None)[0]
    yhat0 = X0 @ b0
    e0 = y - yhat0
    n = len(y)
    s2 = float(e0 @ e0) / (n - X0.shape[1])
    P0 = X0 @ np.linalg.pinv(X0)
    q, dfe = len(READ), n - X0.shape[1] - len(READ)
    lam_margin = (0.04 / 0.96) * (q + dfe + 1)
    L = stats.default_block_length(n)
    X1 = np.column_stack([X0, R])
    for lam_label, lam in (("no signal", 0.0), ("4 % margin", lam_margin), ("6 %", (0.06 / 0.94) * (q + dfe + 1))):
        under, Fs = 0, []
        for _ in range(sims):
            w = rng.standard_normal(q)
            s = Z @ w
            s_perp = s - P0 @ s
            c = np.sqrt(lam * s2 / float(s_perp @ s_perp)) if lam > 0 else 0.0
            starts = rng.integers(0, n - L + 1, size=n // L + 1)
            e = np.concatenate([e0[a:a + L] for a in starts])[:n]
            e = e - e.mean()
            ys = yhat0 + c * s_perp + e
            rss0 = float(((ys - X0 @ np.linalg.lstsq(X0, ys, rcond=None)[0]) ** 2).sum())
            rss1 = float(((ys - X1 @ np.linalg.lstsq(X1, ys, rcond=None)[0]) ** 2).sum())
            F = ((rss0 - rss1) / q) / (rss1 / dfe)
            Fs.append(F)
            # the exact upper bound is under the margin iff F sits below the a/2 quantile at the margin's lam
            under += ncf.cdf(F, q, dfe, lam_margin) < 0.025
        print(f"  {lam_label:10s}: share of simulations bounded under 0.04 {under / sims:.3f}; median F "
              f"{np.median(Fs):.3f}; share F <= observed 0.309 {np.mean(np.array(Fs) <= 0.309):.3f}")


def part_c(rows_all, days, curve):
    print("\n== C. selection: does a session happen less often after a morning with a line?")
    steady_days = {r["i"] for r in rows_all}
    for label, lo, hi in (("held-out 2026", 1826, 2169), ("exploration 2022-2025", 365, 1825)):
        recs = []
        for d in range(lo, hi + 1):
            f = features.morning_features(days, curve, d)
            if any(f[c] is None for c in READ_RS):
                continue
            g = dict(f)
            if g["hrv7"] is None:
                g["hrv7"] = 0.0
            recs.append((line_plan(g), float(d in steady_days), float((days[d]["l"] or 0) > 0)))
        recs_a = np.array(recs)
        on, off = recs_a[recs_a[:, 0] == 1], recs_a[recs_a[:, 0] == 0]

        def diff_col(col):
            def stat(ps):
                a = [p[col] for p in ps if p[0] == 1]
                b = [p[col] for p in ps if p[0] == 0]
                return (sum(a) / len(a) - sum(b) / len(b)) if a and b else 0.0
            return stat

        for col, name in ((1, "an evaluated steady session"), (2, "any training load")):
            ci = stats.block_bootstrap_ci([tuple(x) for x in recs], statistic=diff_col(col), seed=SEED)
            print(f"  {label}: mornings {len(recs)} ({len(on)} with a line); {name}: share on line mornings minus "
                  f"others {ci.estimate:+.3f} (95 % block CI {ci.low:+.3f} to {ci.high:+.3f})")


def part_d(rows_prep):
    print("\n== D. resting HR and sleep (four readings) by year, the frozen statistic; HRV absent before late 2025")
    years = [("2022", 365, 729), ("2023", 730, 1094), ("2024", 1095, 1460), ("2025", 1461, 1825),
             ("2026 held-out", 1826, 2169), ("2022-2025 pooled", 365, 1825), ("2022-2026 pooled", 365, 2169)]
    for label, lo, hi in years:
        sel = [r for r in rows_prep if lo <= r["i"] <= hi]
        if len({r["c"] == "P" for r in sel}) < 2:
            base = [c for c in LOG if c != "isP"]
        else:
            base = LOG
        res = h1(sel, base=base, extra=READ_RS)
        n_on, ci = h3(sel)
        print(f"  {label:18s} n {res['n']:4d} pR2 {res['pr2']:.4f} F({res['q']},{res['dfe']}) {res['F']:.3f} p {res['p']:.3f} "
              f"exact95 [{res['lo']:.4f}, {res['hi']:.4f}] | line on {n_on:3d} diff {ci.estimate:+.4f} "
              f"[{ci.low:+.4f}, {ci.high:+.4f}]")


def main():
    rows, days, curve = build()
    prep = prepare(rows)
    ev = heldout(prep)
    part_a(ev, days, curve)
    part_b(ev)
    part_c(prep, days, curve)
    part_d(prep)


if __name__ == "__main__":
    main()
