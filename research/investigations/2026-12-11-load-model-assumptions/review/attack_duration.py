"""Reviewer's follow-up: is the duration dependence of hr_load / load (attack_runs.py, section 3) robust?

Same input as attack_runs.py (the private JSON of every pace-scored run). Prints statistics only: the duration
coefficient under a rank test, a robust (Huber) fit, leave-one-run-out, without the wrist-sensor runs, with
temperature beside it, and the ratio implied across the observed duration range; and whether the stored pace load
equals hours x intensity_ratio^2 x 100 (if not, the grade-adjusted speed scored that run).

Usage (from the repository's root):
  uv run --project research python -I \
      research/investigations/2026-12-11-load-model-assumptions/review/attack_duration.py <json> <split day>
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats as ss

sys.path.insert(0, str(Path(__file__).resolve().parent))

from attack_runs import load_runs  # noqa: E402


def main(path: Path, split: str) -> None:
    df = load_runs(path)
    implied = df.hours * df.intensity_ratio ** 2 * 100
    rel = (df.load / implied - 1).abs()
    print(f"stored pace load against hours x intensity_ratio^2 x 100: median |difference| {rel.median():.3%}, "
          f"runs over 3 %: {(rel > 0.03).sum()} of {len(df)} (whole-minute durations round by up to about 3 %)")
    windows = {"explore": df[df.date < split], "held-out": df[df.date >= split], "all": df}
    for name, w in windows.items():
        rho = ss.spearmanr(w.duration_min, w.lr)
        ols = smf.ols("lr ~ lh + lif", data=w).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        hub = sm.RLM(w.lr, sm.add_constant(w[["lh", "lif"]]), M=sm.robust.norms.HuberT()).fit()
        loo = []
        for i in w.index:
            rest = w.drop(index=i)
            loo.append(smf.ols("lr ~ lh + lif", data=rest).fit().params["lh"])
        chest = w[w.hr_source != "wrist_optical"]
        fit_c = smf.ols("lr ~ lh + lif", data=chest).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        t = w.dropna(subset=["temperature_c"])
        fit_t = smf.ols("lr ~ lh + lif + temperature_c", data=t).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
        span = math.log(w.duration_min.max() / w.duration_min.min())
        print(f"{name:<9} n {len(w):>2}: Spearman(duration, log ratio) {rho.statistic:+.3f} (p {rho.pvalue:.2g}); "
              f"OLS lh {ols.params['lh']:+.3f} (p {ols.pvalues['lh']:.2g}); Huber lh {hub.params['lh']:+.3f} "
              f"(p {hub.pvalues['lh']:.2g}); leave-one-out lh {min(loo):+.3f} to {max(loo):+.3f}; "
              f"chest strap only lh {fit_c.params['lh']:+.3f} (p {fit_c.pvalues['lh']:.2g}, n {len(chest)}); "
              f"with temperature lh {fit_t.params['lh']:+.3f} (p {fit_t.pvalues['lh']:.2g}); "
              f"shortest-to-longest run implied factor x{math.exp(ols.params['lh'] * span):.3f}")
    # Median ratio by duration band, all runs.
    bands = pd.cut(df.duration_min, [0, 27, 35, 200], labels=["under 28 min", "28-35 min", "over 35 min"])
    parts = []
    for band, g in df.groupby(bands, observed=True):
        parts.append(f"{band} n {len(g)} median {g.ratio.median():.3f}")
    print("all runs by duration band: " + "; ".join(parts))
    kw = ss.kruskal(*[g.lr for _, g in df.groupby(bands, observed=True)])
    print(f"Kruskal-Wallis across the bands p {kw.pvalue:.3g}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
