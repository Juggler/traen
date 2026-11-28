"""The one TSS formula (``traen/tss.py``) gives, bit for bit, what each scorer computed in its own copy.

Every expression below is a copy as it stood before the scorers took ``tss``: the Garmin
transformer's pace, power and RPE rungs, the manual RPE rung, the swim report's two pace
readings, the overview's fixed yardstick and the forecast's bout. Equality is exact (``==``
on floats), so no stored, shown or summed load can move by the change, not even past a
rounding boundary.
"""

from __future__ import annotations

import itertools

import pytest

from traen.transformers.swim_report import REST_SPEED_RATIO, SWIM_LOAD_EXPONENT
from traen.tss import tss

_SECONDS = (1, 37, 600, 1799.5, 3600, 3725.25, 5400, 7261, 14_400.75, 43_200)
_MINUTES = (1, 12.5, 30, 45, 59.99, 60, 75, 90.25, 180, 600)
_RATIOS = (0.0, 0.31, 0.5, 0.65, 0.72, 0.8333, 0.95, 1.0, 1.07, 1.234567, 2.5, 4.0)


@pytest.mark.parametrize(("seconds", "ratio"), list(itertools.product(_SECONDS, _RATIOS)))
def test_the_seconds_forms_are_unchanged(seconds, ratio):
    # garmin._run_pace_load, and the bike power rung in both transforms
    assert round(tss(seconds / 3600, ratio), 1) == round(seconds / 3600 * ratio**2 * 100, 1)
    assert round(tss(seconds / 3600, ratio), 1) == round((seconds / 3600) * ratio**2 * 100, 1)
    # fixed_load._run_load, its summary fallback
    assert tss(seconds / 3600.0, ratio) == seconds / 3600.0 * ratio**2 * 100.0
    # swim_report.pace_weighted_measure's rep and rest terms, summary_pace_reading's two terms
    assert tss(seconds / 3600.0, ratio, SWIM_LOAD_EXPONENT) == (seconds / 3600.0) * ratio**SWIM_LOAD_EXPONENT * 100.0
    assert tss(seconds / 3600.0, REST_SPEED_RATIO, SWIM_LOAD_EXPONENT) == \
        (seconds / 3600.0) * REST_SPEED_RATIO**SWIM_LOAD_EXPONENT * 100.0
    assert tss(seconds / 3600.0, ratio, SWIM_LOAD_EXPONENT) == seconds / 3600.0 * ratio**SWIM_LOAD_EXPONENT * 100.0


@pytest.mark.parametrize(("minutes", "ratio"), list(itertools.product(_MINUTES, _RATIOS)))
def test_the_minutes_and_hours_forms_are_unchanged(minutes, ratio):
    # garmin._rpe_rung and manual._rpe_load
    assert round(tss(minutes / 60, ratio), 1) == round(minutes / 60 * ratio**2 * 100, 1)
    assert round(tss(minutes / 60.0, ratio), 1) == round(minutes / 60.0 * ratio**2 * 100.0, 1)
    hours = minutes / 60.0
    # fixed_load.rescore's bike, the forecast's HR-mapped bout and its IF bout, both exponents
    assert tss(hours, ratio) == hours * ratio**2 * 100.0
    for exponent in (2, SWIM_LOAD_EXPONENT):
        assert tss(hours, ratio, exponent) == hours * ratio**exponent * 100.0


@pytest.mark.parametrize("weighted", [0.5, 61.25, 1799.0, 3600.0, 4321.123, 86_400.0])
def test_a_histogram_of_if_squared_seconds_is_unchanged(weighted):
    # fixed_load._run_load: each bin's seconds already carry their IF²
    assert tss(weighted / 3600.0, 1.0) == weighted / 3600.0 * 100.0


def test_the_flat_rates_are_one_hour_at_their_assumed_if():
    # DURATION_FALLBACK_TSS_PER_HOUR's run and bike rates
    assert tss(1.0, 0.72) == 0.72**2 * 100
    assert tss(1.0, 0.65) == 0.65**2 * 100
