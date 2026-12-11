"""Which of traen's two run efficiency readings better describes the athlete's HR at a given speed, out of sample?

For each target run (an easy run on a chest strap or other paired sensor, `cohort`), predict its average HR from
its speed with a level estimated on the easy strap runs of the 56 days before its day (same-day runs left out;
at least 3, traen's MIN_RUNS), three ways:

- hrk (traen's easy runs' HR at pace, `traen.analytics.hr_at_pace`): level = median(HR - k*v), prediction
  level + k*v_target, v the raw speed (distance over moving time), k from traen's anchors (anchors.csv).
- ef (traen's EF trend's figure, `traen.analytics.efficiency.trend_efficiency_factor`): level = median(EF), EF the
  stored figure (grade-adjusted speed per beat where stored, else raw); prediction v_ef_target / level, v_ef the
  speed that run's EF divides (EF * HR, the stored figure's own speed).
- naive: level = median(HR); prediction the level (speed ignored).

The errors are paired on the same targets. Primary: d = |err_ef| - |err_hrk| per target, time-ordered, the lab's
paired sign-flip test (research/lab/stats.py, blocks of consecutive targets flip together), one-sided (ef worse),
and the RMSE ratio ef/hrk with a moving-block bootstrap interval. Secondaries (prereg.md): the same against naive;
targets and EF levels restricted to the EF trend's speed band; the session noise from short-lag pairs.

Usage: prequential.py <runs.csv> <anchors.csv> <first target date> <last target date> [--seed N]
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from research.lab import stats  # noqa: E402

BAND = (0.70, 0.88)  # traen's hr_at_pace.SPEED_BAND
EF_TREND_BAND = (0.78, 0.88)  # Friel run-pace Z2, the EF trend's window on a speed ratio (RUN_PACE_DEFAULTS)
LOOKBACK_DAYS = 56  # traen's REFERENCE_DAYS
MIN_RUNS = 3
MIN_MINUTES = 30


def load(path: str, ts: float) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"])
    secs = np.where(df.mov.notna() & (df.mov > 0), df.mov * 60.0, df.dur * 60.0)
    df["v"] = df.km * 1000.0 / secs
    df["ratio"] = df.v / ts
    df["v_ef"] = df.ef * df.hr  # the speed the stored EF divides: grade-adjusted where stored, else raw
    df["day"] = (df.date - pd.Timestamp("2016-01-01")).dt.days
    return df.sort_values(["day"]).reset_index(drop=True)


def cohort(df: pd.DataFrame, band: tuple[float, float]) -> pd.DataFrame:
    return df[(df.dur >= MIN_MINUTES) & (df.ratio >= band[0]) & (df.ratio <= band[1]) & (df.hs != "w")]


def predict(df: pd.DataFrame, k: float, first: str, last: str, *, target_band, ef_band) -> pd.DataFrame:
    pool_hrk = cohort(df, BAND)
    pool_ef = cohort(df, ef_band)
    targets = cohort(df, target_band)
    targets = targets[(targets.date >= first) & (targets.date <= last)]
    rows = []
    for _, r in targets.iterrows():
        lo, hi = r.day - LOOKBACK_DAYS, r.day - 1
        ph = pool_hrk[(pool_hrk.day >= lo) & (pool_hrk.day <= hi)]
        pe = pool_ef[(pool_ef.day >= lo) & (pool_ef.day <= hi)]
        if len(ph) < MIN_RUNS or len(pe) < MIN_RUNS:
            continue
        lvl_hrk = float(np.median(ph.hr - k * ph.v))
        lvl_ef = float(np.median(pe.ef))
        lvl_hrk_ef = float(np.median(ph.hr - k * ph.v_ef))
        rows.append({
            "date": r.date, "day": r.day, "hr": r.hr, "hs": r.hs, "n_hrk": len(ph), "n_ef": len(pe),
            "err_hrk": r.hr - (lvl_hrk + k * r.v),
            "err_ef": r.hr - r.v_ef / lvl_ef,
            "err_naive": r.hr - float(np.median(ph.hr)),
            # HR - k*v on the speed the EF divides (grade-adjusted where stored): the ratio against the intercept
            # with the speed basis held equal.
            "err_hrkef": r.hr - (lvl_hrk_ef + k * r.v_ef),
        })
    return pd.DataFrame(rows)


def wrist_targets(df: pd.DataFrame, k: float, first: str, last: str) -> pd.DataFrame:
    """Easy runs on the wrist sensor in the window, predicted with the strap pool's hrk level: what a wrist run
    adds to a median of the EF trend, which admits it (hr_at_pace leaves it out)."""
    pool = cohort(df, BAND)
    c = df[(df.dur >= MIN_MINUTES) & (df.ratio >= BAND[0]) & (df.ratio <= BAND[1]) & (df.hs == "w")]
    c = c[(c.date >= first) & (c.date <= last)]
    rows = []
    for _, r in c.iterrows():
        ph = pool[(pool.day >= r.day - LOOKBACK_DAYS) & (pool.day <= r.day - 1)]
        if len(ph) >= MIN_RUNS:
            rows.append({"day": r.day, "err_hrk": r.hr - (float(np.median(ph.hr - k * ph.v)) + k * r.v)})
    return pd.DataFrame(rows)


def permutation_greater(x: np.ndarray, y: np.ndarray, seed: int, draws: int = 20000) -> float:
    """One-sided p that mean(x) > mean(y) by chance, labels permuted (unpaired, no time blocks: a secondary)."""
    rng = np.random.default_rng(seed)
    obs = x.mean() - y.mean()
    z = np.concatenate([x, y])
    hits = 0
    for _ in range(draws):
        rng.shuffle(z)
        hits += (z[:len(x)].mean() - z[len(x):].mean()) >= obs - 1e-12
    return (1 + hits) / (1 + draws)


def detection_bands(noise_sd: float, ef_noise_sd: float, hr_median: float, n_current: float,
                    n_reference: float) -> None:
    """Normal-theory reading of a median-difference figure under no change: SD of a median of n draws of SD s is
    about s * sqrt(pi / (2n)). Prints the 95 % noise band and the chance a true change of a given size reads
    outside it, for the HR-at-pace figure (bpm) and the run EF trend (its +-5 % band, 3 sessions against 10)."""
    from statistics import NormalDist

    nd = NormalDist()

    def sd_median_diff(s, n1, n2):
        return s * math.sqrt(math.pi / 2) * math.sqrt(1 / n1 + 1 / n2)

    se = sd_median_diff(noise_sd, n_current, n_reference)
    band = 1.96 * se
    print(f"HR at pace, {n_current:.0f} vs {n_reference:.0f} runs: noise SD of the figure {se:.2f} bpm, 95 % band "
          f"+-{band:.1f} bpm; chance a true change reads outside it: "
          + ", ".join(f"{d} bpm {1 - (nd.cdf((band - d) / se) - nd.cdf((-band - d) / se)):.2f}" for d in (2, 3, 5, 8)))
    se_ef = sd_median_diff(ef_noise_sd / hr_median, 3, 10) * 100
    print(f"run EF trend (3 vs 10 sessions, this noise): noise SD {se_ef:.2f} %, the +-5 % band is {5 / se_ef:.1f} SD; "
          f"+-5 % is {0.05 * hr_median:.1f} bpm at a fixed pace; chance a true change reads outside it: "
          + ", ".join(f"{d} % {1 - (nd.cdf((5 - d) / se_ef) - nd.cdf((-5 - d) / se_ef)):.2f}" for d in (2, 3, 5)))


def rmse(x) -> float:
    return math.sqrt(statistics.fmean([v * v for v in x]))


def compare(out: pd.DataFrame, a: str, b: str, seed: int, label: str) -> None:
    """b against a: d = |err_b| - |err_a| (positive: b worse)."""
    ea, eb = out[f"err_{a}"].to_numpy(), out[f"err_{b}"].to_numpy()
    d = (np.abs(eb) - np.abs(ea)).tolist()
    test = stats.paired_sign_flip_test(d, draws=20000, seed=seed, alternative="greater")
    pairs = list(zip(ea.tolist(), eb.tolist()))
    ratio = stats.block_bootstrap_ci(pairs, statistic=lambda p: rmse([y for _, y in p]) / rmse([x for x, _ in p]),
                                     draws=5000, seed=seed)
    print(f"{label}: n {len(d)}; mean |err| {a} {np.mean(np.abs(ea)):.3f} {b} {np.mean(np.abs(eb)):.3f}; "
          f"mean d {np.mean(d):+.3f}; sign-flip one-sided p {test.p_value:.4f} (block {test.block_length}); "
          f"RMSE ratio {b}/{a} {ratio.estimate:.3f} [{ratio.low:.3f}, {ratio.high:.3f}] (block {ratio.block_length})")


def short_lag_noise(df: pd.DataFrame, k: float, first: str, last: str, seed: int, max_lag: int = 7) -> None:
    """Session noise: the semivariance of pairs of easy strap runs at most `max_lag` days apart, in the target
    window, per reading on a bpm scale (EF as -log(EF) times the cohort's median HR). Interval: moving-block
    bootstrap over runs in time order (pairs rebuilt within each resample)."""
    c = cohort(df, BAND)
    c = c[(c.date >= first) & (c.date <= last)].reset_index(drop=True)
    hm = float(c.hr.median())
    ys = {"hrk": (c.hr - k * c.v).to_numpy(), "ef": (-np.log(c.ef) * hm).to_numpy()}
    days = c.day.to_numpy()

    def nugget(idx, y):
        idx = sorted(idx)
        t, v = days[idx], y[idx]
        i, j = np.triu_indices(len(t), 1)
        m = (np.abs(t[j] - t[i]) <= max_lag) & (i != j)
        m &= np.array([idx[a] != idx[b] for a, b in zip(i, j)], dtype=bool)
        return math.sqrt(0.5 * float(np.mean((v[j][m] - v[i][m]) ** 2))) if m.any() else float("nan")

    n = len(c)
    for name, y in ys.items():
        ci = stats.block_bootstrap_ci(list(range(n)), statistic=lambda idx, y=y: nugget(list(idx), y),
                                      draws=2000, seed=seed)
        print(f"session noise SD (pairs <= {max_lag} d) {name}: {ci.estimate:.2f} [{ci.low:.2f}, {ci.high:.2f}] "
              f"bpm(-equiv), runs {n}")
    ratio = stats.block_bootstrap_ci(
        list(range(n)), statistic=lambda idx: nugget(list(idx), ys["ef"]) / nugget(list(idx), ys["hrk"]),
        draws=2000, seed=seed)
    print(f"session noise SD ratio ef/hrk: {ratio.estimate:.2f} [{ratio.low:.2f}, {ratio.high:.2f}]")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("runs")
    p.add_argument("anchors")
    p.add_argument("first")
    p.add_argument("last")
    p.add_argument("--seed", type=int, default=20261211)
    a = p.parse_args()
    anc = pd.read_csv(a.anchors).iloc[0]
    k = (anc.lthr - (anc.rhr28 + 26.0)) / anc.threshold_speed
    df = load(a.runs, anc.threshold_speed)
    out = predict(df, k, a.first, a.last, target_band=BAND, ef_band=BAND)
    print(f"targets {a.first}..{a.last}: {len(out)} easy strap runs with >= {MIN_RUNS} prior runs; "
          f"median prior runs hrk {out.n_hrk.median():.0f}, ef {out.n_ef.median():.0f}")
    print("PRIMARY")
    compare(out, "hrk", "ef", a.seed, "ef vs hrk, same cohort (0.70-0.88)")
    print("SECONDARY")
    compare(out, "hrk", "naive", a.seed, "naive vs hrk")
    compare(out, "ef", "naive", a.seed, "naive vs ef")
    compare(out, "hrkef", "ef", a.seed, "ef vs hrk on the EF's own speed (speed basis held equal)")
    out2 = predict(df, k, a.first, a.last, target_band=EF_TREND_BAND, ef_band=EF_TREND_BAND)
    compare(out2, "hrk", "ef", a.seed, "ef (own band 0.78-0.88) vs hrk, targets 0.78-0.88")
    w = wrist_targets(df, k, a.first, a.last)
    if len(w) >= 6:
        xw, xs = np.abs(w.err_hrk.to_numpy()), np.abs(out.err_hrk.to_numpy())
        print(f"wrist-sensor easy runs: n {len(w)}; mean |err_hrk| wrist {xw.mean():.2f} vs strap {xs.mean():.2f}; "
              f"ratio {xw.mean() / xs.mean():.2f}; one-sided permutation p {permutation_greater(xw, xs, a.seed):.4f}")
    else:
        print(f"wrist-sensor easy runs: n {len(w)} (< 6): not tested")
    short_lag_noise(df, k, a.first, a.last, a.seed)
    # The figure's run counts: the median, over the window's days with a figure, of the strap easy runs in the 21
    # days to that day and in the 56 before them (traen's CURRENT_DAYS, REFERENCE_DAYS).
    c = cohort(df, BAND)
    days = c.day.to_numpy()
    first_day = int((pd.Timestamp(a.first) - pd.Timestamp("2016-01-01")).days)
    last_day = int((pd.Timestamp(a.last) - pd.Timestamp("2016-01-01")).days)
    counts = [(int(((days > d - 21) & (days <= d)).sum()), int(((days > d - 77) & (days <= d - 21)).sum()))
              for d in range(first_day, last_day + 1)]
    counts = [(n1, n2) for n1, n2 in counts if n1 >= MIN_RUNS and n2 >= MIN_RUNS]
    n1 = float(np.median([n for n, _ in counts])) if counts else float("nan")
    n2 = float(np.median([n for _, n in counts])) if counts else float("nan")
    def nugget_sd(frame: pd.DataFrame, y: np.ndarray) -> float:
        t = frame.day.to_numpy()
        i, j = np.triu_indices(len(t), 1)
        m = np.abs(t[j] - t[i]) <= 7
        return math.sqrt(0.5 * float(np.mean((y[j][m] - y[i][m]) ** 2)))

    win = c[(c.date >= a.first) & (c.date <= a.last)]
    hm = float(win.hr.median())
    sd = nugget_sd(win, (win.hr - k * win.v).to_numpy())
    wef = cohort(df, EF_TREND_BAND)
    wef = wef[(wef.date >= a.first) & (wef.date <= a.last)]
    sd_ef = nugget_sd(wef, (-np.log(wef.ef) * hm).to_numpy())
    print(f"days with a figure: {len(counts)}; median runs current {n1:.0f}, reference {n2:.0f}; "
          f"EF-trend-band runs {len(wef)}")
    detection_bands(sd, sd_ef, hm, n1, n2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
