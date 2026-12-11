"""Small, tested statistics for the traps a training-data analysis falls into most: time order, autocorrelation,
many comparisons and optional stopping.

Standard library only, so the repository's gate tests it and both environments import it. For anything larger
use the research environment (`research/pyproject.toml`: numpy, scipy, pandas, statsmodels, scikit-learn).

- `temporal_split`, `rolling_origin`: explore and fit only on the past of what is evaluated. A random split of
  days leaks tomorrow into today's model.
- `effective_sample_size`: a series of days is not that many independent observations; the AR(1)
  approximation n(1 - r)/(1 + r), r the lag-1 autocorrelation, never above n.
- `block_bootstrap_ci`: a percentile interval from the moving-block bootstrap (Künsch 1989), which keeps the
  short-range dependence an ordinary bootstrap destroys and so would read too narrow.
- `paired_sign_flip_test`: is method A's out-of-sample loss lower than method B's on the same days? Under the
  null the paired differences are symmetric about zero; whole blocks of consecutive differences flip sign
  together, and p is (1 + as extreme) / (1 + draws), never 0.
- `holm`, `benjamini_hochberg`: adjust a family of p-values (family-wise error; false discovery rate).
- `p_to_e`, `e_product`: e-values for sequential falsification. A calibrator turns a valid p-value into an
  e-value (e = k p^(k - 1), 0 < k < 1; Vovk & Wang 2021); e-values of tests each valid given the earlier ones
  multiply, and rejecting once the product reaches 1/alpha keeps the error at alpha however many tests are run
  and whenever one stops (the POPPER agent, Huang et al. 2025).

Each function is a heuristic's honest default, not a substitute for thinking: a block length from n^(1/3) is a
rule of thumb, and a test is only as valid as the independence its blocks assume.
"""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Callable, Sequence
from typing import NamedTuple, TypeVar

T = TypeVar("T")


class Interval(NamedTuple):
    estimate: float
    low: float
    high: float
    block_length: int
    draws: int


class TestResult(NamedTuple):
    statistic: float
    p_value: float
    block_length: int
    draws: int


def temporal_split(rows: Sequence[T], key: Callable[[T], object], holdout_from: object) -> tuple[list[T], list[T]]:
    """Rows before `holdout_from` (explore and fit on these) and from it on (confirm on these), by `key`."""
    explore = [r for r in rows if key(r) < holdout_from]  # type: ignore[operator]
    confirm = [r for r in rows if not key(r) < holdout_from]  # type: ignore[operator]
    return explore, confirm


def rolling_origin(n: int, initial: int, horizon: int = 1, step: int = 1) -> list[tuple[range, range]]:
    """Expanding-window folds over n time-ordered items: fit on range(0, t), test on range(t, t + horizon),
    t from `initial` by `step`. The last fold ends at or before n."""
    if initial < 1 or horizon < 1 or step < 1:
        raise ValueError("initial, horizon and step are at least 1")
    folds = []
    start = initial
    while start + horizon <= n:
        folds.append((range(0, start), range(start, start + horizon)))
        start += step
    return folds


def lag1_autocorrelation(values: Sequence[float]) -> float:
    n = len(values)
    if n < 3:
        return 0.0
    mean = statistics.fmean(values)
    c0 = sum((v - mean) ** 2 for v in values)
    if c0 == 0:
        return 0.0
    c1 = sum((values[i] - mean) * (values[i + 1] - mean) for i in range(n - 1))
    return c1 / c0


def effective_sample_size(values: Sequence[float]) -> float:
    """n(1 - r)/(1 + r) with r the lag-1 autocorrelation clamped to [0, 0.99]: never more than n."""
    n = len(values)
    if n < 3:
        return float(n)
    r = min(max(lag1_autocorrelation(values), 0.0), 0.99)
    return n * (1 - r) / (1 + r)


def default_block_length(n: int) -> int:
    """n^(1/3), at least 1: a common rule of thumb for the moving-block bootstrap, not an optimum."""
    return max(1, round(n ** (1 / 3)))


def _quantile(sorted_values: Sequence[float], q: float) -> float:
    position = q * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def block_bootstrap_ci(values: Sequence[float], statistic: Callable[[Sequence[float]], float] = statistics.fmean,
                       *, block_length: int | None = None, draws: int = 2000, alpha: float = 0.05,
                       seed: int = 0) -> Interval:
    """The statistic of a time-ordered series with a (1 - alpha) moving-block bootstrap percentile interval."""
    n = len(values)
    if n < 2:
        raise ValueError("a bootstrap needs at least two values")
    length = min(block_length or default_block_length(n), n)
    rng = random.Random(seed)
    starts = n - length + 1
    estimates = []
    for _ in range(draws):
        sample: list[float] = []
        while len(sample) < n:
            s = rng.randrange(starts)
            sample.extend(values[s:s + length])
        estimates.append(statistic(sample[:n]))
    estimates.sort()
    return Interval(statistic(values), _quantile(estimates, alpha / 2), _quantile(estimates, 1 - alpha / 2),
                    length, draws)


def paired_sign_flip_test(differences: Sequence[float], *, block_length: int | None = None, draws: int = 10000,
                          alternative: str = "two-sided", seed: int = 0) -> TestResult:
    """Randomisation test that time-ordered paired differences (loss of A minus loss of B) centre on zero.

    The statistic is the mean difference. `alternative` "less" asks whether A's loss is lower (mean < 0),
    "greater" the reverse. Consecutive blocks of `block_length` differences flip sign together."""
    if alternative not in ("two-sided", "less", "greater"):
        raise ValueError("alternative is two-sided, less or greater")
    n = len(differences)
    if n < 2:
        raise ValueError("a test needs at least two differences")
    length = min(block_length or default_block_length(n), n)
    blocks = [differences[i:i + length] for i in range(0, n, length)]
    observed = statistics.fmean(differences)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(draws):
        total = 0.0
        for block in blocks:
            sign = 1.0 if rng.random() < 0.5 else -1.0
            total += sign * sum(block)
        flipped = total / n
        if alternative == "two-sided":
            extreme += abs(flipped) >= abs(observed) - 1e-12
        elif alternative == "less":
            extreme += flipped <= observed + 1e-12
        else:
            extreme += flipped >= observed - 1e-12
    return TestResult(observed, (1 + extreme) / (1 + draws), length, draws)


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm's step-down adjusted p-values, in the input's order (family-wise error control)."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def benjamini_hochberg(p_values: Sequence[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q-values), in the input's order (false discovery rate control)."""
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i], reverse=True)
    adjusted = [0.0] * m
    running = 1.0
    for position, i in enumerate(order):
        rank = m - position
        running = min(running, p_values[i] * m / rank)
        adjusted[i] = min(1.0, running)
    return adjusted


def p_to_e(p_value: float, kappa: float = 0.5) -> float:
    """The calibrator e = kappa * p^(kappa - 1) (Vovk & Wang 2021): an e-value from a valid p-value."""
    if not 0 < kappa < 1:
        raise ValueError("kappa lies strictly between 0 and 1")
    if not 0 <= p_value <= 1:
        raise ValueError("a p-value lies in [0, 1]")
    return math.inf if p_value == 0 else kappa * p_value ** (kappa - 1)


def e_product(e_values: Sequence[float]) -> float:
    """The product of e-values of tests each valid given the earlier ones; reject at 1/alpha."""
    product = 1.0
    for e in e_values:
        if e < 0:
            raise ValueError("an e-value is non-negative")
        product *= e
    return product
