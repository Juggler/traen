"""How precise the exact interval of a partial R² is when the readings carry nothing (no athlete data read).

The confirmatory run (ledger 'heldout-2026') gave F(6, 142) = 0.309 for the six readings and an exact 95 %
upper bound of 0.0171 for their partial R². An F that low sits in the lower tail of its null distribution, which
shortens the interval. This script puts the bound in context from the degrees of freedom alone: the bound the
same procedure gives at the null's median F, the share of null samples whose bound falls under the 4 % margin,
and how many sessions make the median null bound fall under it.

    uv run --project research python research/investigations/2026-12-11-decision-information/null_precision.py
"""

from __future__ import annotations

import numpy as np
from scipy import optimize, stats

MARGIN = 0.04
OBSERVED_F = 0.309
LOG_PARAMS = 8  # the training-log model: seven features and an intercept (confirm.py, LOG)


def upper_r2(f_value: float, q: int, dfe: int, alpha: float = 0.05) -> float:
    """Upper end of the exact (Steiger & Fouladi) interval: the noncentrality at which F is the alpha/2 quantile."""
    target = alpha / 2
    if stats.f.cdf(f_value, q, dfe) < target:
        return 0.0
    def gap(lam: float) -> float:
        return stats.ncf.cdf(f_value, q, dfe, lam) - target
    hi = 1.0
    while gap(hi) > 0:
        hi *= 2
    lam = optimize.brentq(gap, 0.0, hi)
    f2 = lam / (q + dfe + 1)
    return f2 / (1 + f2)


def main() -> None:
    q, dfe = 6, 142
    print(f"observed F {OBSERVED_F}: null lower-tail probability {stats.f.cdf(OBSERVED_F, q, dfe):.4f}, "
          f"exact upper bound {upper_r2(OBSERVED_F, q, dfe):.4f}")
    for label, qq, dd in (("six readings", 6, 142), ("resting HR and sleep", 4, 144), ("HRV", 2, 146)):
        median_f = stats.f.ppf(0.5, qq, dd)
        draws = stats.f.rvs(qq, dd, size=4000, random_state=np.random.default_rng(1))
        bounds = np.array([upper_r2(x, qq, dd) for x in draws])
        print(f"{label}: bound at the null median F {upper_r2(median_f, qq, dd):.4f}; null samples with a bound "
              f"under {MARGIN}: {(bounds < MARGIN).mean():.3f}")
    for n in (156, 200, 250, 300, 350, 400, 500):
        d = n - LOG_PARAMS - q
        print(f"n {n}: bound at the null median F {upper_r2(stats.f.ppf(0.5, q, d), q, d):.4f}")


if __name__ == "__main__":
    main()
