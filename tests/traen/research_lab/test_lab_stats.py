"""The lab's statistics (`research/lab/stats.py`): known values where a method defines them, and the property each
function exists for where it does not (a block interval wider than a naive one on an autocorrelated series)."""

from __future__ import annotations

import datetime as dt
import random
import statistics

import pytest

from research.lab import stats


def _ar1(n: int, phi: float, seed: int) -> list[float]:
    rng = random.Random(seed)
    values, x = [], 0.0
    for _ in range(n):
        x = phi * x + rng.gauss(0, 1)
        values.append(x)
    return values


def test_holm_matches_the_step_down_by_hand():
    # sorted 0.005, 0.01, 0.03, 0.04 times 4, 3, 2, 1 = 0.02, 0.03, 0.06, 0.04 -> running max 0.02, 0.03, 0.06, 0.06
    assert stats.holm([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.03, 0.06, 0.06, 0.02])


def test_benjamini_hochberg_matches_the_step_up_by_hand():
    # m p / rank: 0.02, 0.02, 0.04, 0.04; each the minimum over itself and every larger p
    assert stats.benjamini_hochberg([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_adjustments_cap_at_one():
    assert max(stats.holm([0.5, 0.9, 0.7])) == 1.0
    assert max(stats.benjamini_hochberg([0.9, 0.95])) <= 1.0


def test_the_calibrator_gives_its_closed_form_and_falls_with_p():
    assert stats.p_to_e(0.25) == pytest.approx(1.0)  # 0.5 * 0.25 ** -0.5
    assert stats.p_to_e(0.01) == pytest.approx(5.0)
    assert stats.p_to_e(0.0) == float("inf")
    assert stats.p_to_e(0.001) > stats.p_to_e(0.01) > stats.p_to_e(0.5)
    with pytest.raises(ValueError):
        stats.p_to_e(0.5, kappa=1.0)


def test_the_calibrator_is_an_e_value_its_mean_under_a_uniform_p_is_one():
    # the integral of k p^(k-1) over [0, 1] is 1; a fine midpoint grid comes close
    grid = 200_000
    mean = statistics.fmean(stats.p_to_e((i + 0.5) / grid) for i in range(grid))
    assert mean == pytest.approx(1.0, abs=0.01)


def test_e_values_multiply_and_reject_at_one_over_alpha():
    assert stats.e_product([2.0, 3.0, 0.5]) == pytest.approx(3.0)
    assert stats.e_product([5.0, 5.0]) >= 1 / 0.05
    with pytest.raises(ValueError):
        stats.e_product([-1.0])


def test_effective_sample_size_shrinks_with_autocorrelation_and_never_exceeds_n():
    iid = _ar1(400, 0.0, seed=1)
    sticky = _ar1(400, 0.8, seed=1)
    assert stats.effective_sample_size(sticky) < 400 / 3 < stats.effective_sample_size(iid)
    alternating = [(-1.0) ** i for i in range(50)]
    assert stats.effective_sample_size(alternating) == 50


def test_a_block_interval_is_wider_than_a_naive_one_on_an_autocorrelated_series():
    series = _ar1(300, 0.8, seed=3)
    naive = stats.block_bootstrap_ci(series, block_length=1, seed=5)
    blocked = stats.block_bootstrap_ci(series, block_length=15, seed=5)
    assert naive.estimate == blocked.estimate == pytest.approx(statistics.fmean(series))
    assert (blocked.high - blocked.low) > 1.5 * (naive.high - naive.low)
    assert blocked.low <= blocked.estimate <= blocked.high


def test_the_default_block_length_is_the_cube_root_rule():
    assert stats.default_block_length(1000) == 10
    assert stats.default_block_length(1) == 1
    assert stats.block_bootstrap_ci([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0], draws=50).block_length == 2


def test_the_sign_flip_test_finds_a_consistent_advantage_and_not_noise():
    rng = random.Random(7)
    better = [-0.5 + rng.gauss(0, 0.3) for _ in range(120)]  # method A's loss lower on nearly every day
    noise = [rng.gauss(0, 1) for _ in range(120)]
    assert stats.paired_sign_flip_test(better, alternative="less", draws=2000).p_value < 0.01
    assert stats.paired_sign_flip_test(noise, draws=2000).p_value > 0.05


def test_the_sign_flip_p_value_is_never_zero():
    result = stats.paired_sign_flip_test([-1.0] * 40, alternative="less", draws=999, block_length=1)
    assert result.p_value >= 1 / 1000


def test_the_temporal_split_puts_the_boundary_in_the_held_out_part():
    days = [dt.date(2026, 1, 1) + dt.timedelta(days=i) for i in range(10)]
    explore, confirm = stats.temporal_split(days, key=lambda d: d, holdout_from=dt.date(2026, 1, 8))
    assert explore == days[:7] and confirm == days[7:]
    assert max(explore) < min(confirm)


def test_rolling_origin_never_tests_on_what_it_fits():
    folds = stats.rolling_origin(10, initial=7, horizon=2)
    assert [(list(f), list(t)) for f, t in folds] == [
        (list(range(7)), [7, 8]),
        (list(range(8)), [8, 9]),
    ]
    for fit, test in folds:
        assert max(fit) < min(test)
    with pytest.raises(ValueError):
        stats.rolling_origin(10, initial=0)
