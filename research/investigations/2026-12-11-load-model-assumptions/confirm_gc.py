"""C1 of prereg.md: power load against HR load on the public athlete's rides, one window.

Usage (from the repository's root):
  uv run --project research python -I research/investigations/2026-12-11-load-model-assumptions/confirm_gc.py \
      <extract dir> <out csv> <first year> <last year>
The confirmatory run is 2012-2016; 2005-2011 is the exploration window the script was tried on.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))

from gc_loads import main as compute_loads  # noqa: E402
from research.lab.stats import block_bootstrap_ci, holm  # noqa: E402


def _fit(df: pd.DataFrame, column: str):
    df = df.assign(lr=np.log(df[column] / df.power_load))
    return smf.ols("lr ~ lh + vi + if_power", data=df).fit(cov_type="cluster", cov_kwds={"groups": df.month})


def main(extract: Path, out_csv: Path, first: int, last: int) -> None:
    compute_loads(extract, out_csv, first, last)
    df = pd.read_csv(out_csv)
    df = df[(df.power_load > 0) & (df.hr_load_lthr > 0)].copy()
    df["lh"] = np.log(df.hours)
    df["month"] = df.date.str[:7]
    print(f"\nC1 rides analysed: {len(df)}; months: {df.month.nunique()}")

    fit = _fit(df, "hr_load_lthr")
    print(fit.summary().tables[1])
    # Two-sided p-values from the clustered fit, then Holm over the two primary coefficients.
    p_vi, p_lh = float(fit.pvalues["vi"]), float(fit.pvalues["lh"])
    adj_vi, adj_lh = holm([p_vi, p_lh])
    iqr = {"vi": df.vi.quantile(0.75) - df.vi.quantile(0.25), "lh": df.lh.quantile(0.75) - df.lh.quantile(0.25)}
    ci = fit.conf_int()
    for name, adj in (("vi", adj_vi), ("lh", adj_lh)):
        coef = float(fit.params[name])
        lo, hi = (float(v) for v in ci.loc[name])
        contrast = np.exp(coef * iqr[name])
        c_lo, c_hi = sorted((np.exp(lo * iqr[name]), np.exp(hi * iqr[name])))
        print(f"PRIMARY {name}: coef {coef:.3f} [{lo:.3f}, {hi:.3f}], p {fit.pvalues[name]:.2e}, Holm p {adj:.2e}; "
              f"inter-quartile contrast x{contrast:.3f} [{c_lo:.3f}, {c_hi:.3f}] (IQR {iqr[name]:.3f})")
    print(f"R2 {fit.rsquared:.3f}")

    # Secondary, descriptive.
    pub = df.dropna(subset=["hr_load_pub"])
    pub = pub[pub.hr_load_pub > 0]
    fit_pub = _fit(pub, "hr_load_pub")
    for name in ("vi", "lh"):
        lo, hi = (float(v) for v in fit_pub.conf_int().loc[name])
        print(f"secondary, published HRmax model {name}: coef {fit_pub.params[name]:.3f} [{lo:.3f}, {hi:.3f}] "
              f"(n {len(pub)})")
    lr = np.log(df.hr_load_lthr / df.power_load)
    print(f"secondary: median ratio x{np.exp(lr.median()):.3f} (anchor-dependent, not claimed); robust SD of the "
          f"log ratio {1.4826 * np.median(np.abs(lr - lr.median())):.3f}")
    dates = pd.to_datetime(df.date)
    weeks = df.assign(wk=dates.dt.to_period("W-SUN")).groupby("wk")[["power_load", "hr_load_lthr"]].sum()
    full = weeks.reindex(pd.period_range(weeks.index.min(), weeks.index.max(), freq="W-SUN"), fill_value=0.0)
    diff = full.diff().dropna()
    moved = diff[(diff.power_load != 0) | (diff.hr_load_lthr != 0)]
    opposite = (np.sign(moved.power_load) != np.sign(moved.hr_load_lthr)).astype(float).tolist()
    share = block_bootstrap_ci(opposite, draws=2000, seed=0)
    print(f"secondary: week-to-week changes of opposite sign under the two instruments: {share.estimate:.3f} "
          f"[{share.low:.3f}, {share.high:.3f}] of {len(opposite)} changes")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
