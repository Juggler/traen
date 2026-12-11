"""Reviewer's attack on the run claim of finding.md: is hr_load / load one constant, or a function of the run?

Reads a JSON export of `query_training_data` ({"columns": [...], "rows": [...]}) holding every run scored on
pace, with at least date, duration_min, load, hr_load, intensity_ratio, hr_source, temperature_c and flags, kept
in the private folder. Prints only statistics: ratios between the two instruments, coefficients, intervals and
counts; never a run's own values.

Usage (from the repository's root):
  uv run --project research python -I research/investigations/2026-12-11-load-model-assumptions/review/attack_runs.py \
      <json> <first held-out day, the prereg's split>

Tests, in order:
  1. the prereg's primary statistic on each window (exploration, held-out, both), the same bootstrap;
  2. the held-out interval under other reasonable choices (block length, order statistics, effective n) and the
     share of bootstrap medians below the prereg's 0.90 margin;
  3. structure: log(hr_load / load) on log(intensity ratio) and log(hours), HAC errors, per window: the runs
     analogue of the prereg's H1, which the run analysis did not test; with the inter-quartile contrasts and the
     ratio the fit implies across the intensity range the windows hold;
  4. the same relation without mathematical coupling: log(hr_load per hour) on log(load per hour), OLS and
     reduced-major-axis slopes against the slope 1 that one scale implies;
  5. alternative explanations: the heart-rate sensor, air temperature, time since the anchors' test, flags.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats as ss

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from research.lab.stats import block_bootstrap_ci, effective_sample_size  # noqa: E402


def load_runs(path: Path) -> pd.DataFrame:
    data = json.loads(path.read_text())
    df = pd.DataFrame(data["rows"], columns=data["columns"])
    df = df[(df.load_basis == "pace") & (df.hr_load > 0) & (df.load > 0)].copy()
    df = df[~df["flags"].fillna("").str.contains("athlete_flagged")]
    df = df.sort_values(["date", "start_local"] if "start_local" in df else ["date"]).reset_index(drop=True)
    df["ratio"] = df.hr_load / df.load
    df["lr"] = np.log(df.ratio)
    df["hours"] = df.duration_min / 60
    df["lh"] = np.log(df.hours)
    df["lif"] = np.log(df.intensity_ratio)
    df["l_pace_ph"] = np.log(df.load / df.hours)
    df["l_hr_ph"] = np.log(df.hr_load / df.hours)
    df["month"] = df.date.str[:7]
    return df


def median_ci(values, block=None, seed=0):
    return block_bootstrap_ci(list(values), statistics.median, block_length=block, draws=2000, seed=seed)


def order_stat_ci(values, conf=0.95):
    """Distribution-free interval for the median from order statistics (independent runs assumed)."""
    x = sorted(values)
    n = len(x)
    k = int(ss.binom.ppf((1 - conf) / 2, n, 0.5))
    lo, hi = x[max(k - 1, 0)], x[min(n - k, n - 1)]
    cover = ss.binom.cdf(n - k - 1, n, 0.5) - ss.binom.cdf(k - 1, n, 0.5)
    return lo, hi, cover


def section_1(windows: dict[str, pd.DataFrame]) -> None:
    print("1. The prereg's statistic per window: median hr_load/load, moving-block bootstrap 95 %")
    for name, df in windows.items():
        ci = median_ci(df.ratio)
        print(f"   {name:<9} n {len(df):>3}: {ci.estimate:.3f} [{ci.low:.3f}, {ci.high:.3f}] block {ci.block_length}; "
              f"robust SD of log ratio {1.4826 * np.median(np.abs(df.lr - df.lr.median())):.3f}; "
              f"below 0.8: {(df.ratio < 0.8).sum()}, above 1.25: {(df.ratio > 1.25).sum()}")
    ex, ho = windows["explore"], windows["held-out"]
    mw = ss.mannwhitneyu(ex.lr, ho.lr)
    print(f"   exploration against held-out, Mann-Whitney on the log ratio: p {mw.pvalue:.3g}")


def section_2(df: pd.DataFrame) -> None:
    print("\n2. The held-out interval under other reasonable choices")
    for block in (1, 2, 3, 4, 5, 8):
        ci = median_ci(df.ratio, block=block)
        print(f"   block {block}: [{ci.low:.3f}, {ci.high:.3f}]")
    seeds = [median_ci(df.ratio, seed=s) for s in range(20)]
    print(f"   block 3, 20 seeds: low {min(c.low for c in seeds):.3f}-{max(c.low for c in seeds):.3f}, "
          f"high {min(c.high for c in seeds):.3f}-{max(c.high for c in seeds):.3f}")
    lo, hi, cover = order_stat_ci(df.ratio)
    print(f"   order-statistic interval (independent runs): [{lo:.3f}, {hi:.3f}], exact coverage {cover:.3f}")
    print(f"   lag-1 autocorrelation of the log ratio {np.corrcoef(df.lr[:-1], df.lr[1:])[0, 1]:.3f}; "
          f"effective n {effective_sample_size(list(df.lr)):.1f} of {len(df)}")
    # The share of bootstrap medians below the margin: how close the 10 % call is.
    rng = np.random.default_rng(0)
    n, length = len(df), 3
    vals = df.ratio.to_numpy()
    meds = []
    for _ in range(4000):
        idx = []
        while len(idx) < n:
            s = rng.integers(0, n - length + 1)
            idx.extend(range(s, s + length))
        meds.append(np.median(vals[idx[:n]]))
    meds = np.array(meds)
    print(f"   bootstrap medians below 0.90: {np.mean(meds < 0.90):.3f}; below 1: {np.mean(meds < 1):.3f}")
    mean_ci = block_bootstrap_ci(list(df.lr), draws=2000, seed=0)
    print(f"   geometric mean ratio (exp mean log) {math.exp(mean_ci.estimate):.3f} "
          f"[{math.exp(mean_ci.low):.3f}, {math.exp(mean_ci.high):.3f}]")
    load_weighted = df.hr_load.sum() / df.load.sum()
    print(f"   summed hr_load / summed load (what a load sum sees) {load_weighted:.3f}")


def _contrast(fit, name, iqr):
    coef = float(fit.params[name])
    lo, hi = (float(v) for v in fit.conf_int().loc[name])
    return coef, lo, hi, math.exp(coef * iqr), sorted((math.exp(lo * iqr), math.exp(hi * iqr)))


def section_3(windows: dict[str, pd.DataFrame]) -> None:
    print("\n3. Structure: log(hr_load/load) ~ log(intensity ratio) + log(hours), HAC (Newey-West, 3 lags)")
    for name, df in windows.items():
        fit = smf.ols("lr ~ lif + lh", data=df).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        line = [f"   {name:<9} n {len(df):>3}, R2 {fit.rsquared:.3f}"]
        for var in ("lif", "lh"):
            iqr = float(df[var].quantile(0.75) - df[var].quantile(0.25))
            coef, lo, hi, c, (c_lo, c_hi) = _contrast(fit, var, iqr)
            line.append(f"{var} {coef:+.2f} [{lo:+.2f}, {hi:+.2f}] p {fit.pvalues[var]:.2g}, IQR contrast "
                        f"x{c:.3f} [{c_lo:.3f}, {c_hi:.3f}]")
        print("; ".join(line))
        # The ratio the fit implies at the window's 10th and 90th intensity, duration at its median.
        q10, q90 = df.lif.quantile(0.1), df.lif.quantile(0.9)
        pred = fit.get_prediction(pd.DataFrame({"lif": [q10, q90], "lh": [df.lh.median()] * 2})).summary_frame()
        print(f"   {'':<9} implied ratio at the 10th / 90th intensity percentile: "
              f"{math.exp(pred['mean'].iloc[0]):.3f} [{math.exp(pred['mean_ci_lower'].iloc[0]):.3f}, "
              f"{math.exp(pred['mean_ci_upper'].iloc[0]):.3f}] / {math.exp(pred['mean'].iloc[1]):.3f} "
              f"[{math.exp(pred['mean_ci_lower'].iloc[1]):.3f}, {math.exp(pred['mean_ci_upper'].iloc[1]):.3f}]")
        rho = ss.spearmanr(df.intensity_ratio, df.lr)
        print(f"   {'':<9} Spearman log ratio vs intensity ratio {rho.statistic:+.3f} (p {rho.pvalue:.2g})")
    # Tertiles of intensity on all runs: the median ratio in each.
    df = windows["all"].copy()
    df["tertile"] = pd.qcut(df.intensity_ratio, 3, labels=["low", "mid", "high"])
    parts = []
    for t, g in df.groupby("tertile", observed=True):
        ci = median_ci(g.ratio)
        parts.append(f"{t} (n {len(g)}) {ci.estimate:.3f} [{ci.low:.3f}, {ci.high:.3f}]")
    print("   all runs by intensity tertile, median ratio: " + "; ".join(parts))
    kw = ss.kruskal(*[g.lr for _, g in df.groupby("tertile", observed=True)])
    print(f"   Kruskal-Wallis across tertiles p {kw.pvalue:.3g}")


def section_4(windows: dict[str, pd.DataFrame]) -> None:
    print("\n4. One scale means hr_load per hour proportional to load per hour: slope 1 on the log-log scale")
    for name, df in windows.items():
        fit = smf.ols("l_hr_ph ~ l_pace_ph", data=df).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        b = float(fit.params["l_pace_ph"])
        lo, hi = (float(v) for v in fit.conf_int().loc["l_pace_ph"])
        r = np.corrcoef(df.l_pace_ph, df.l_hr_ph)[0, 1]
        rma = np.sign(r) * df.l_hr_ph.std() / df.l_pace_ph.std()
        # Bootstrap the RMA slope by blocks of 3 runs.
        rng = np.random.default_rng(1)
        n, length = len(df), 3
        xs, ys = df.l_pace_ph.to_numpy(), df.l_hr_ph.to_numpy()
        boot = []
        for _ in range(2000):
            idx = []
            while len(idx) < n:
                s = rng.integers(0, n - length + 1)
                idx.extend(range(s, s + length))
            idx = np.array(idx[:n])
            rr = np.corrcoef(xs[idx], ys[idx])[0, 1]
            boot.append(np.sign(rr) * ys[idx].std(ddof=1) / xs[idx].std(ddof=1))
        b_lo, b_hi = np.percentile(boot, [2.5, 97.5])
        print(f"   {name:<9} OLS slope {b:.2f} [{lo:.2f}, {hi:.2f}]; reduced-major-axis slope {rma:.2f} "
              f"[{b_lo:.2f}, {b_hi:.2f}]; r {r:.3f}")


def section_5(windows: dict[str, pd.DataFrame], anchor_day: dt.date) -> None:
    print("\n5. Alternative explanations")
    for name, df in windows.items():
        parts = []
        for src, g in df.groupby("hr_source"):
            parts.append(f"{src} n {len(g)} median {g.ratio.median():.3f}")
        groups = [g.lr for _, g in df.groupby("hr_source")]
        p = ss.mannwhitneyu(*groups).pvalue if len(groups) == 2 and min(map(len, groups)) > 1 else float("nan")
        print(f"   {name:<9} by heart-rate sensor: " + "; ".join(parts) + f"; Mann-Whitney p {p:.3g}")
    for name, df in windows.items():
        t = df.dropna(subset=["temperature_c"])
        rho = ss.spearmanr(t.temperature_c, t.lr)
        fit = smf.ols("lr ~ lif + lh + temperature_c", data=t).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        days = np.array([(dt.date.fromisoformat(d) - anchor_day).days for d in df.date])
        rho_d = ss.spearmanr(days, df.lr)
        print(f"   {name:<9} temperature: Spearman {rho.statistic:+.3f} (p {rho.pvalue:.2g}); in the fit with "
              f"intensity and duration, per 10 degrees x{math.exp(10 * fit.params['temperature_c']):.3f} "
              f"(p {fit.pvalues['temperature_c']:.2g}); days since the anchors' test: Spearman "
              f"{rho_d.statistic:+.3f} (p {rho_d.pvalue:.2g})")
    ho = windows["held-out"]
    for label, keep in (
        ("held-out, chest-strap runs only", ho.hr_source != "wrist_optical"),
        ("held-out, no recording flag", ho["flags"].isna()),
        ("held-out, runs of 30 min or more", ho.duration_min >= 30),
        ("held-out, runs under 30 min", ho.duration_min < 30),
    ):
        g = ho[keep]
        ci = median_ci(g.ratio)
        print(f"   {label}: n {len(g)}, median {ci.estimate:.3f} [{ci.low:.3f}, {ci.high:.3f}]")
    months = []
    for m, g in ho.groupby("month"):
        rest = ho[ho.month != m]
        months.append(rest.ratio.median())
    print(f"   held-out, leaving one calendar month out: median {min(months):.3f} to {max(months):.3f}")


def main(path: Path, split: str) -> None:
    df = load_runs(path)
    anchor_day = dt.date.fromisoformat(df.date.min())  # the rule: the first day a run was scored on pace
    windows = {"explore": df[df.date < split], "held-out": df[df.date >= split], "all": df}
    print(f"runs on pace with an HR load: {len(df)}; sensors {df.hr_source.value_counts().to_dict()}; "
          f"data tiers {df.data_tier.value_counts().to_dict()}; indoor {int(df.indoor.fillna(0).sum())}")
    section_1(windows)
    section_2(windows["held-out"])
    section_3(windows)
    section_4(windows)
    section_5(windows, anchor_day)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
