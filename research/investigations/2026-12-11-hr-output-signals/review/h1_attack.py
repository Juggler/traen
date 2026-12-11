"""REVIEWER'S TESTS (not the researcher's) on H1, the owner's held-out runs. Post hoc on spent data: they probe what
the confirmatory result can and cannot mean, and claim nothing new.

1. The out-of-sample slope. For each held-out target, its HR's departure from the median HR of its 56-day predictor
   runs, against its speed's departure from their median speed; the slope through the origin (beta) with a
   moving-block bootstrap interval. The EF level implies a slope of 1 / EF level (HR proportional to speed), traen's
   reading k, ignoring output 0. Printed as beta / k and beta / (1 / EF level): ratios only.
2. Robustness of the primary RMSE ratio (EF / HR - k*v) to choices it should not depend on: lookback 28, 42, 84 days;
   at least 5 predictor runs; the complement of the prereg's from-the-anchors subset; interval block lengths 8 and 12;
   the three largest |d| dropped; mean absolute error in place of RMSE; k fitted on the exploration runs alone
   (2021-2025, within 28-day blocks as gc_prequential.py's b) in place of the anchors' k.
3. The design's power. Synthetic HR on the held-out runs' own dates and speeds (the speed basis of both readings set
   to raw speed, so only the model form differs): HR = L(t) + beta * v + e with L a 57-day centred median of the
   observed HR - k*v and e normal with the observed short-lag session noise SD; and the ratio model HR = v * R(t) + e.
   Each draw runs the confirmatory comparison and the prereg's decision rule (one-sided sign-flip p, Holm against
   H2's p 0.59, so supported needs p < 0.025 and a ratio >= 1.15).

Usage (from the repository's root): uv run --project research python -I
research/investigations/2026-12-11-hr-output-signals/review/h1_attack.py <runs_confirm.csv> <runs_explore.csv>
<anchors.csv> <anchors_day.txt> [--sims N]. anchors_day.txt is a private one-line file holding the anchors' day (the
first day traen holds a threshold speed, prereg.md), so no such date sits in git. Output: printed, into the private
folder (it carries no value here, only in the output).
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import prequential as pq  # noqa: E402

from research.lab import stats  # noqa: E402

SEED = 20261211
FIRST, LAST = "2026-01-01", "2026-12-11"


def table(df: pd.DataFrame, k: float, first: str, last: str, lookback: int = 56, min_runs: int = 3,
          k_alt: float | None = None) -> pd.DataFrame:
    pool = pq.cohort(df, pq.BAND)
    targets = pool[(pool.date >= first) & (pool.date <= last)]
    rows = []
    for _, r in targets.iterrows():
        ph = pool[(pool.day >= r.day - lookback) & (pool.day <= r.day - 1)]
        if len(ph) < min_runs:
            continue
        lvl_ef = float(np.median(ph.ef))
        row = {
            "day": r.day, "date": r.date,
            "err_hrk": r.hr - (float(np.median(ph.hr - k * ph.v)) + k * r.v),
            "err_ef": r.hr - r.v_ef / lvl_ef,
            "err_naive": r.hr - float(np.median(ph.hr)),
            "dhr": r.hr - float(np.median(ph.hr)), "dv": r.v - float(np.median(ph.v)),
            "dvef": r.v_ef - float(np.median(ph.v_ef)), "s_ef": 1.0 / lvl_ef,
        }
        if k_alt is not None:
            row["err_hrkfit"] = r.hr - (float(np.median(ph.hr - k_alt * ph.v)) + k_alt * r.v)
        rows.append(row)
    return pd.DataFrame(rows).sort_values("day").reset_index(drop=True)


def rmse(x) -> float:
    x = np.asarray(x, float)
    return math.sqrt(float(np.mean(x * x)))


def ratio_line(out: pd.DataFrame, a: str, b: str, label: str, block: int | None = None, mae: bool = False) -> None:
    ea, eb = out[f"err_{a}"].to_numpy(), out[f"err_{b}"].to_numpy()
    d = (np.abs(eb) - np.abs(ea)).tolist()
    t = stats.paired_sign_flip_test(d, draws=20000, seed=SEED, alternative="greater", block_length=block)
    f = (lambda p: np.mean(np.abs([y for _, y in p])) / np.mean(np.abs([x for x, _ in p]))) if mae else \
        (lambda p: rmse([y for _, y in p]) / rmse([x for x, _ in p]))
    ci = stats.block_bootstrap_ci(list(zip(ea.tolist(), eb.tolist())), statistic=f, draws=5000, seed=SEED,
                                  block_length=block)
    print(f"{label}: n {len(d)}; {'MAE' if mae else 'RMSE'} ratio {b}/{a} {ci.estimate:.3f} [{ci.low:.3f}, "
          f"{ci.high:.3f}] (block {ci.block_length}); mean d {np.mean(d):+.3f}; one-sided p {t.p_value:.4f}")


def slope_test(out: pd.DataFrame, k: float, label: str, block: int | None = None) -> None:
    pairs = list(zip(out.dv.tolist(), out.dhr.tolist(), out.dvef.tolist(), out.s_ef.tolist()))

    def beta(p):
        dv = np.array([x[0] for x in p])
        dh = np.array([x[1] for x in p])
        return float((dv * dh).sum() / (dv * dv).sum())

    def beta_ef(p):
        dv = np.array([x[2] for x in p])
        dh = np.array([x[1] for x in p])
        s = np.array([x[3] for x in p])
        return float((dv * dh).sum() / (dv * dv).sum()) / float(np.median(s))

    b = stats.block_bootstrap_ci(pairs, statistic=lambda p: beta(p) / k, draws=5000, seed=SEED, block_length=block)
    be = stats.block_bootstrap_ci(pairs, statistic=beta_ef, draws=5000, seed=SEED, block_length=block)
    s_over_k = float(np.median(out.s_ef)) / k
    print(f"{label}: n {len(out)}; out-of-sample slope / k {b.estimate:.2f} [{b.low:.2f}, {b.high:.2f}]; "
          f"slope (EF's speed) / EF's implied slope {be.estimate:.2f} [{be.low:.2f}, {be.high:.2f}] "
          f"(block {b.block_length}); EF's implied slope / k {s_over_k:.2f}")


def fit_k(explore: pd.DataFrame) -> float:
    d = pq.cohort(explore, pq.BAND).copy()
    d["block"] = d.day // 28
    x = d.v - d.groupby("block").v.transform("mean")
    y = d.hr - d.groupby("block").hr.transform("mean")
    return float((x * y).sum() / (x * x).sum())


def sign_flip_p(d: np.ndarray, block: int, draws: int, rng: np.random.Generator) -> float:
    n = len(d)
    sums = np.array([d[i:i + block].sum() for i in range(0, n, block)])
    signs = rng.choice([-1.0, 1.0], size=(draws, len(sums)))
    flipped = signs @ sums / n
    return float((1 + np.sum(flipped >= d.mean() - 1e-12)) / (1 + draws))


def simulate(df: pd.DataFrame, k: float, noise_sd: float, sims: int) -> None:
    pool = pq.cohort(df, pq.BAND).sort_values("day").reset_index(drop=True)
    days, v = pool.day.to_numpy(), pool.v.to_numpy()
    lvl_obs = (pool.hr - k * pool.v).to_numpy()
    rat_obs = (pool.hr / pool.v).to_numpy()
    L = np.array([np.median(lvl_obs[np.abs(days - d) <= 28]) for d in days])
    R = np.array([np.median(rat_obs[np.abs(days - d) <= 28]) for d in days])
    is_t = ((pool.date >= FIRST) & (pool.date <= LAST)).to_numpy()
    idx = [(i, np.where((days >= days[i] - 56) & (days <= days[i] - 1))[0]) for i in np.where(is_t)[0]]
    idx = [(i, p) for i, p in idx if len(p) >= 3]
    n = len(idx)
    block = stats.default_block_length(n)
    rng = np.random.default_rng(SEED)
    ratio_slope = float(np.median(pool.hr / pool.v))
    scenarios = {"intercept model, slope k": ("lin", k), "intercept model, slope 1.3 k": ("lin", 1.3 * k),
                 "intercept model, slope 0.7 k": ("lin", 0.7 * k),
                 "ratio model (HR proportional to speed)": ("ratio", None)}
    print(f"simulation: {n} targets per draw (the {FIRST}..{LAST} targets), {sims} draws per scenario, block {block}; "
          f"the ratio's slope / k {ratio_slope / k:.2f}")
    for name, (kind, beta) in scenarios.items():
        res = []
        for _ in range(sims):
            e = rng.normal(0.0, noise_sd, len(pool))
            if kind == "lin":
                hr = L + beta * v + e - (beta - k) * float(np.median(v))
            else:
                hr = v * R + e
            ef = v / hr
            eh, ee = [], []
            for i, p in idx:
                eh.append(hr[i] - (np.median(hr[p] - k * v[p]) + k * v[i]))
                ee.append(hr[i] - v[i] / np.median(ef[p]))
            eh, ee = np.array(eh), np.array(ee)
            d = np.abs(ee) - np.abs(eh)
            ratio = rmse(ee) / rmse(eh)
            p = sign_flip_p(d, block, 2000, rng)
            verdict = "supported" if (2 * p < 0.05 and ratio >= 1.15) else \
                "refuted" if (d.mean() <= 0 or ratio < 1.0) else "undecided"
            res.append((ratio, verdict))
        r = np.array([x for x, _ in res])
        v_ = [y for _, y in res]
        print(f"  {name}: median RMSE ratio EF/hrk {np.median(r):.3f} (P5-P95 {np.percentile(r, 5):.3f}-"
              f"{np.percentile(r, 95):.3f}); supported {v_.count('supported') / sims:.2f}, undecided "
              f"{v_.count('undecided') / sims:.2f}, refuted {v_.count('refuted') / sims:.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("explore")
    ap.add_argument("anchors")
    ap.add_argument("anchors_day", help="private one-line file: the anchors' day, ISO")
    ap.add_argument("--sims", type=int, default=400)
    a = ap.parse_args()
    anc = pd.read_csv(a.anchors).iloc[0]
    k = (anc.lthr - (anc.rhr28 + 26.0)) / anc.threshold_speed
    anchor_day = pd.Timestamp(Path(a.anchors_day).read_text().strip())
    from_day, before_day = anchor_day.strftime("%Y-%m-%d"), (anchor_day - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    df = pq.load(a.runs, anc.threshold_speed)
    k_fit = fit_k(pq.load(a.explore, anc.threshold_speed))
    print(f"k fitted on the exploration runs alone / anchors' k: {k_fit / k:.2f}")

    print("== 1. out-of-sample slope")
    out = table(df, k, FIRST, LAST, k_alt=k_fit)
    slope_test(out, k, "held-out year")
    slope_test(out, k, "held-out year, block 8", block=8)
    slope_test(table(df, k, from_day, LAST), k, "from the anchors' day")
    slope_test(table(df, k, FIRST, before_day), k, "before the anchors' day")

    print("== 2. robustness of the primary ratio")
    ratio_line(out, "hrk", "ef", "as confirmed (reproduction)")
    ratio_line(out, "hrk", "ef", "interval block 8", block=8)
    ratio_line(out, "hrk", "ef", "interval block 12", block=12)
    ratio_line(out, "hrk", "ef", "mean absolute error", mae=True)
    keep = out.assign(ad=(out.err_ef.abs() - out.err_hrk.abs()).abs()).sort_values("ad").iloc[:-3].sort_values("day")
    ratio_line(keep, "hrk", "ef", "three largest |d| dropped")
    for lb in (28, 42, 84):
        ratio_line(table(df, k, FIRST, LAST, lookback=lb), "hrk", "ef", f"lookback {lb} d")
    ratio_line(table(df, k, FIRST, LAST, min_runs=5), "hrk", "ef", "at least 5 predictor runs")
    ratio_line(table(df, k, FIRST, before_day), "hrk", "ef", "targets before the anchors' day")
    ratio_line(table(df, k, from_day, LAST), "hrk", "ef", "targets from the anchors' day (prereg secondary)")
    ratio_line(out, "hrkfit", "ef", "k fitted on exploration runs: ef vs HR - k_fit*v")
    ratio_line(out, "hrk", "hrkfit", "k_fit vs anchors' k (hrkfit worse when > 1)")

    print("== 3. power of the confirmatory design")
    win = pq.cohort(df, pq.BAND)
    win = win[(win.date >= FIRST) & (win.date <= LAST)]
    t = win.day.to_numpy()
    y = (win.hr - k * win.v).to_numpy()
    i, j = np.triu_indices(len(t), 1)
    m = np.abs(t[j] - t[i]) <= 7
    noise = math.sqrt(0.5 * float(np.mean((y[j][m] - y[i][m]) ** 2)))
    simulate(df, k, noise, a.sims)
    return 0


if __name__ == "__main__":
    sys.exit(main())
