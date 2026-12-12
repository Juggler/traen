"""How far noise alone moves the HRV trend's 7-day mean from its reference (E-S253, WORKLOG D279).

:data:`NOISE_95_MULTIPLIER` holds, for every pair of night counts the trend is scored on (5 to 7 nights in the
week, 14 to 28 in the reference: ``wellness_view._compute_hrv_endpoint``), the half-width of the central 95 % of
(7-day mean of ln HRV - reference median), in the reference's robust sigmas, for an unchanged athlete whose nights
are independent and Gaussian in ln. The textbook interval, 1.96 x s x sqrt(1/n7 + pi/(2 x n28)), covers only about
0.91 to 0.92 of such weeks, because s is itself estimated from the reference (E-S253), so each cell is simulated:
:func:`simulate_multiplier` scores :data:`DRAWS` draws with traen's own estimator (``statistics.fmean`` of the
week's ln nights; ``wellness_view._robust_stats`` and ``_spread`` of the reference's), seeded by its cell, and
keeps two decimals. The draws are scale-free while HRV's 0.05 ln spread floor does not bind; where it binds, the
range is wider than the noise. Correlated nights move a week further than independent ones (E-S253). Reprint the
table (about three minutes)::

    python -m traen.analytics.hrv_noise
"""

from __future__ import annotations

import math
import random
import statistics

#: The share of an unchanged athlete's 7-day means the range holds.
COVERAGE = 0.95
#: Draws per cell: a multiplier's Monte Carlo error is then about 0.002.
DRAWS = 200_000
#: The fewest reference nights a trend is scored on (``HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES``), where a row starts.
_FIRST_REFERENCE_N = 14

#: Nights in the week -> the multiplier at 14, 15, ..., 28 reference nights.
_ROWS: dict[int, tuple[float, ...]] = {
    7: (1.26, 1.24, 1.18, 1.17, 1.13, 1.12, 1.09, 1.08, 1.06, 1.05, 1.03, 1.02, 1.00, 1.00, 0.99),
    6: (1.32, 1.31, 1.24, 1.23, 1.18, 1.19, 1.14, 1.15, 1.11, 1.11, 1.08, 1.08, 1.06, 1.06, 1.04),
    5: (1.40, 1.38, 1.32, 1.32, 1.27, 1.26, 1.22, 1.21, 1.18, 1.18, 1.16, 1.16, 1.14, 1.13, 1.12),
}

NOISE_95_MULTIPLIER: dict[tuple[int, int], float] = {
    (week_n, _FIRST_REFERENCE_N + offset): multiplier
    for week_n, row in _ROWS.items()
    for offset, multiplier in enumerate(row)
}


def noise_95_range_ms(median_ln: float, spread_ln: float, week_n: int, reference_n: int) -> tuple[float, float]:
    """The range, in ms, around the reference median that holds an unchanged athlete's 7-day mean 95 % of the
    time: exp(median_ln -/+ the cell's multiplier x spread_ln), where spread_ln is the robust spread the band is
    measured in, rounded to 0.1 ms like the trend's other ms fields."""
    half = NOISE_95_MULTIPLIER[(week_n, reference_n)] * spread_ln
    return round(math.exp(median_ln - half), 1), round(math.exp(median_ln + half), 1)


def simulate_multiplier(week_n: int, reference_n: int, *, draws: int = DRAWS) -> float:
    """One cell of :data:`NOISE_95_MULTIPLIER`: the :data:`COVERAGE` quantile of |7-day mean - reference median|
    / robust sigma over ``draws`` draws of independent standard-normal ln nights, seeded by the cell."""
    from traen.analytics.wellness_view import (
        HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES,
        SPREAD_FLOORS,
        _robust_stats,
        _spread,
    )
    from traen.db.models import WellnessMetric

    floor = SPREAD_FLOORS[WellnessMetric.OVERNIGHT_HRV]
    rng = random.Random(1000 * week_n + reference_n)
    ratios: list[float] = []
    for _ in range(draws):
        week = statistics.fmean([rng.gauss(0.0, 1.0) for _ in range(week_n)])
        median, robust, _ = _robust_stats(
            [rng.gauss(0.0, 1.0) for _ in range(reference_n)], HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES
        )
        ratios.append(abs(week - median) / _spread(robust, floor))
    ratios.sort()
    return round(ratios[math.ceil(COVERAGE * draws) - 1], 2)


def _print_rows() -> None:
    """Print :data:`_ROWS` as it is written above."""
    from traen.analytics.wellness_view import (
        HRV_REFERENCE_DAYS,
        HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES,
        HRV_TREND_DAYS,
        HRV_TREND_MIN_SAMPLES,
    )

    references = range(HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES, HRV_REFERENCE_DAYS + 1)
    for week_n in range(HRV_TREND_DAYS, HRV_TREND_MIN_SAMPLES - 1, -1):
        cells = ", ".join(f"{simulate_multiplier(week_n, reference_n):.2f}" for reference_n in references)
        print(f"    {week_n}: ({cells}),", flush=True)


if __name__ == "__main__":
    _print_rows()
