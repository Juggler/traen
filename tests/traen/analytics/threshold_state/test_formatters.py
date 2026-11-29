"""The threshold display never prints a pace as ``m:60`` (bug hunt WP7, BH-65).

``format_display`` split a pace into whole minutes and then rounded the seconds left over, so a
pace whose seconds rounded up to a whole minute printed 60 of them: a threshold of 3:59.6/km read
"3:60". ``pace_clock`` (once ``view._clock``) was fixed for this; the formatter beside it feeds every candidate's
``display_value``, ``test_review``'s ``display`` and ``declare_threshold``'s echo.
The total seconds round first, then divide.
"""

from __future__ import annotations

import pytest

from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.models import AuthoritativeAnchor, SelectionStatus
from traen.analytics.threshold_state.view import served_zone_rows
from traen.analytics.zones_view import _zones_from_anchor
from traen.clock_text import clock_text as _clock
from traen.db.models import AnchorId, ZoneMetricType, ZoneSport


@pytest.mark.parametrize(
    ("anchor_id", "seconds", "display", "unit"),
    [
        (AnchorId.THRESHOLD_PACE, 239.6, "4:00", "min/km"),
        (AnchorId.THRESHOLD_PACE, 239.4, "3:59", "min/km"),
        (AnchorId.CRITICAL_SPEED, 299.7, "5:00", "min/km"),
        (AnchorId.LT1_PACE, 330.0, "5:30", "min/km"),
    ],
)
def test_a_run_pace_rounds_its_total_seconds_before_splitting_them(anchor_id, seconds, display, unit):
    assert format_display(anchor_id, 1000.0 / seconds, "m/s") == (display, unit)


@pytest.mark.parametrize(
    ("anchor_id", "seconds", "display"),
    [
        (AnchorId.CSS, 99.7, "1:40"),
        (AnchorId.CSS, 119.6, "2:00"),
        (AnchorId.LT1_PACE_SWIM, 179.6, "3:00"),
    ],
)
def test_a_swim_pace_rounds_its_total_seconds_before_splitting_them(anchor_id, seconds, display):
    assert format_display(anchor_id, 100.0 / seconds, "m/s") == (display, "min/100m")


def test_power_anchor_display_is_integer():
    disp, unit = format_display(AnchorId.FTP, 307.69565217391306, "W")
    assert disp == "308" and unit == "W"


def test_hr_anchor_display_is_integer():
    disp, _ = format_display(AnchorId.LTHR_CYCLING, 162.4, "bpm")
    assert disp == "162"


def test_the_formatter_and_the_views_clock_agree():
    for seconds in (239.6, 239.4, 59.6, 299.99, 300.4, 119.7):
        assert format_display(AnchorId.THRESHOLD_PACE, 1000.0 / seconds, "m/s")[0] == _clock(seconds)


def test_a_served_zone_anchor_on_a_whole_minute_reads_as_one():
    """The served zone row ``thresholds`` publishes prints its anchor on the pace clock: a
    threshold of 4:59.6/km reads 5:00."""
    anchor = AuthoritativeAnchor(
        anchor_id=AnchorId.THRESHOLD_PACE, selection_status=SelectionStatus.AUTHORITATIVE,
        value=1000.0 / 299.6, unit="m/s", selection_reason="fixture",
    )
    served = {(ZoneSport.RUN, ZoneMetricType.PACE): _zones_from_anchor("threshold_speed", anchor)}
    (row,) = [r for r in served_zone_rows(served, ["run"]) if r["of"] == "threshold_pace"]
    assert row["anchor"] == "5:00/km"
