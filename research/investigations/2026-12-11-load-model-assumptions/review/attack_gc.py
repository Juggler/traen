"""Reviewer's check of C1 (rides, public cyclist): is "undecided" a power problem made by the per-year anchors?

Refits the prereg's model on the researcher's per-ride loads (gc_loads.py's CSV, private folder) with a fixed
effect per anchor year, which absorbs a year's anchor error (a misplaced LTHR or FTP scales every ride of that year
alike) and leaves the within-year structure the hypothesis is about. Prints statistics only.

Usage (from the repository's root):
  uv run --project research python -I \
      research/investigations/2026-12-11-load-model-assumptions/review/attack_gc.py <csv> [<csv> ...]
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf


def main(paths: list[str]) -> None:
    for path in paths:
        df = pd.read_csv(path)
        df = df[(df.power_load > 0) & (df.hr_load_lthr > 0)].copy()
        df["lr"] = np.log(df.hr_load_lthr / df.power_load)
        df["lh"] = np.log(df.hours)
        df["month"] = df.date.str[:7]
        df["year"] = df.year.astype(str)
        print(f"{path.rsplit('/', 1)[-1]}: rides {len(df)}, years {df.year.nunique()}, months {df.month.nunique()}")
        for label, formula in (("as frozen", "lr ~ lh + vi + if_power"),
                               ("year fixed effect", "lr ~ lh + vi + if_power + C(year)")):
            fit = smf.ols(formula, data=df).fit(cov_type="cluster", cov_kwds={"groups": df.month})
            parts = []
            for name in ("vi", "lh"):
                lo, hi = fit.conf_int().loc[name]
                iqr = df[name].quantile(0.75) - df[name].quantile(0.25)
                parts.append(f"{name} {fit.params[name]:+.2f} [{lo:+.2f}, {hi:+.2f}] p {fit.pvalues[name]:.2g} "
                             f"IQR contrast x{np.exp(fit.params[name] * iqr):.3f}")
            resid = fit.resid
            robust_sd = 1.4826 * np.median(np.abs(resid - resid.median()))
            print(f"  {label:<18} R2 {fit.rsquared:.3f}; residual robust SD {robust_sd:.3f}; " + "; ".join(parts))


if __name__ == "__main__":
    main(sys.argv[1:])
