"""The analysis the prereg freezes (../prereg.md), runnable on any window of days.

For each overnight metric and each day of the window with a scored reading (rules_np.shown, checked against traen's
own functions), on the athlete's real nights:
- word: the 7-day word's sign as traen prints it (HRV: its band at 0.5 spreads; resting HR and sleep: MILD or beyond);
- d7, d3: the shown 7-day mean and 3-night mean (three nights observed) minus the reference median, in the day's
  reference spreads.
And under the noise-only null `resample` (nulls.py: a constant level plus the window's own night deviations from
the centred 29-night rolling median, drawn independently, the real missing nights kept, device rounding), on the
same window (`draws` simulated years):
- null_rate: the share of scored days with a non-typical word;
- the central 95 % interval of d7 and d3.
Estimands, each with a moving-block bootstrap 95 % interval over the window's days (block 28 days; the null's rate
and band are held fixed, their Monte-Carlo error reported):
- NOR = null_rate / real word rate: the rate noise alone produces as a share of the rate shown;
- E7, E3 = the share of real days whose d7 (d3) lies outside the null's central 95 % interval (5 % from noise alone).

    uv run --project research python .../code/analysis.py <file pattern> <first day> <last day> [draws] [null]

The window's first day needs 34 nights of history before it in the files; the null is fitted on the window's own
deviations plus that history."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[3]))  # the repository root, for research.lab.stats
from load import load  # noqa: E402
from nulls import simulate  # noqa: E402
from rules_np import shown  # noqa: E402

from research.lab.stats import block_bootstrap_ci  # noqa: E402

SIGMA_FIT = None  # the gauss null fits its own sigma (local level) when asked


def ratio_ci(ind: np.ndarray, null_rate: float, block: int = 28, draws: int = 4000, seed: int = 0,
             alpha: float = 0.05):
    """NOR and its interval: null_rate over the block-bootstrapped mean of the word indicator."""
    iv = block_bootstrap_ci(list(map(float, ind)), block_length=block, draws=draws, seed=seed, alpha=alpha)
    est = null_rate / iv.estimate if iv.estimate > 0 else float("inf")
    lo = null_rate / iv.high if iv.high > 0 else float("inf")
    hi = null_rate / iv.low if iv.low > 0 else float("inf")
    return est, lo, hi, iv


def run(pattern: str, first: str, last: str, draws: int = 200, null: str = "resample", alpha: float = 0.05,
        ill: frozenset = frozenset()) -> tuple[list[str], dict]:
    rows = load(pattern)
    day_list = [d for d, _ in rows]
    days = pd.to_datetime(day_list)
    f, l = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    i0 = max(0, day_list.index(f) - 34)
    i1 = day_list.index(l) + 1
    win = slice(i0, i1)
    # a day whose 34 nights before it, or itself, hold a recorded illness day is left out (prereg, "Data")
    touched = {d + dt.timedelta(days=k) for d in ill for k in range(35)}
    in_win = np.array([(f <= d <= l) and d not in touched for d in day_list[win]])
    wd = days[win].weekday.to_numpy()
    out = [f"window {first}..{last}, null {null}, draws {draws}, alpha {alpha:.4f}, days left out for illness "
           f"{sum(1 for d in day_list[win] if f <= d <= l and d in touched)}"]
    res: dict = {}
    for m in ("overnight_hrv", "resting_hr", "sleep_duration"):
        x = np.array([v[m] if v[m] is not None else np.nan for _, v in rows])[win]
        if m == "overnight_hrv":
            x = np.log(x)
        s = shown(x, m)
        k = in_win & ~np.isnan(s["sign"])
        k3 = in_win & ~np.isnan(s["med"]) & (s["n3"] == 3)
        if k.sum() < 30:
            out.append(f"{m}: {k.sum()} scored days, too few")
            continue
        sigma = None
        if null == "gauss":
            from statsmodels.tsa.statespace.structural import UnobservedComponents
            sigma = float(np.sqrt(UnobservedComponents(x, level="llevel").fit(disp=False).params[0]))
        # the null on the window only: mask the history days out of the null's scoring by simulating on the
        # whole slice and keeping the window's days (simulate scores every day; rates are over its scored days,
        # which the history's 34 days barely enter)
        r = simulate(x, m, null, sigma or 0.0, wd, draws=draws, seed=11, level=float(np.nanmedian(x)))
        # Monte-Carlo error of the null rate: two halves
        r2 = simulate(x, m, null, sigma or 0.0, wd, draws=max(draws // 4, 10), seed=12, level=float(np.nanmedian(x)))
        word = (s["sign"][k] != 0).astype(float)
        null_rate = r["low"] + r["high"]
        est, lo, hi, iv = ratio_ci(word, null_rate, alpha=alpha)
        d7 = ((s["r7"] - s["med"]) / s["spread"])[k]
        d3 = ((s["r3"] - s["med"]) / s["spread"])[k3]
        e7 = ((d7 < r["d7_q"][0]) | (d7 > r["d7_q"][1])).astype(float)
        e3 = ((d3 < r["d3_q"][0]) | (d3 > r["d3_q"][1])).astype(float)
        i7 = block_bootstrap_ci(list(e7), block_length=28, draws=4000, seed=1, alpha=alpha)
        i3 = block_bootstrap_ci(list(e3), block_length=28, draws=4000, seed=2, alpha=alpha)
        res[m] = dict(nor=(est, lo, hi), e7=(i7.estimate, i7.low, i7.high), e3=(i3.estimate, i3.low, i3.high),
                      real=iv.estimate, null=null_rate, scored=int(k.sum()))
        out.append(
            f"{m}: scored {k.sum()} (3-night {k3.sum()}); real word rate {iv.estimate:.3f} [{iv.low:.3f},{iv.high:.3f}] "
            f"(low {np.mean(s['sign'][k] < 0):.3f}, high {np.mean(s['sign'][k] > 0):.3f}); null rate {null_rate:.3f} "
            f"(low {r['low']:.3f}, high {r['high']:.3f}; check run {r2['low'] + r2['high']:.3f}); "
            f"NOR {est:.2f} [{lo:.2f},{hi:.2f}]; E7 {i7.estimate:.3f} [{i7.low:.3f},{i7.high:.3f}]; "
            f"E3 {i3.estimate:.3f} [{i3.low:.3f},{i3.high:.3f}]")
    return out, res


if __name__ == "__main__":
    a = sys.argv[1:]
    print("\n".join(run(a[0], a[1], a[2], int(a[3]) if len(a) > 3 else 200, a[4] if len(a) > 4 else "resample")[0]))
