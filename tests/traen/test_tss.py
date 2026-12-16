"""The one TSS formula (``traen/tss.py``): ``hours × IF^exponent × 100``, unrounded.

Every executed scorer and the planned forecast take it, so these cases pin the formula itself:
an hour at threshold is 100, the exponent is 2 unless a swim's pace asks for 3, and the caller
rounds. The flat rates are one hour at their assumed intensity factor.
"""

from __future__ import annotations

import pytest

from traen.enums import SportType
from traen.transformers.swim_report import SWIM_LOAD_EXPONENT
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR, tss


@pytest.mark.parametrize(("hours", "intensity", "exponent", "load"), [
    (1.0, 1.0, 2, 100.0),  # an hour at threshold
    (0.5, 1.0, 2, 50.0),
    (1.0, 0.8, 2, 64.0),
    (2.0, 1.1, 2, 242.0),
    (1.0, 0.8, SWIM_LOAD_EXPONENT, 51.2),  # a swim's pace against CSS weighs to the cube
    (0.0, 0.9, 2, 0.0),
    (1.0, 0.0, 2, 0.0),
    (1 / 3, 1.0, 2, 100 / 3),  # unrounded: the caller rounds
])
def test_the_load_is_hours_times_the_intensity_to_its_exponent_times_100(hours, intensity, exponent, load):
    assert tss(hours, intensity, exponent) == pytest.approx(load, rel=1e-12)


def test_the_exponent_is_two_unless_asked():
    assert tss(1.5, 0.9) == tss(1.5, 0.9, 2)


def test_the_flat_rates_are_one_hour_at_their_assumed_if():
    assert DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN] == tss(1.0, 0.72) == pytest.approx(51.84)
    assert DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE] == tss(1.0, 0.65) == pytest.approx(42.25)
