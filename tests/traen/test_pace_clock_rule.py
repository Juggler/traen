"""One pace-clock rule: round the TOTAL seconds, then split them into minutes and seconds.

The bug hunt found pace strings that truncated (4:59.6 read "4:59") and strings that rounded
the seconds alone (1:59.6 read "1:60"), BH-65, and each package fixed its own formatter: WP2's
Garmin lap pace (``transformers.garmin._pace_label``), WP8's swim clock
(``transformers.swim_report.pace_clock``), WP7's threshold display
(``threshold_state.formatters.format_display``), WP10's benchmarks pace
(``analytics.benchmarks._seconds_to_pace``) and distribution labels
(``analytics.distribution._speed_to_pace``). The seconds formatters are one function now,
``traen.clock_text.clock_text`` (``tests/traen/test_clock_text.py`` holds it to every former
copy); the two speed formatters still compose it with their units, and agree with it over 0 to
6 000 s in 0.1-s steps, given the speed those seconds per km or per 100 m make.
"""

from __future__ import annotations

from traen.analytics.distribution import _speed_to_pace
from traen.analytics.threshold_state.formatters import format_display
from traen.clock_text import clock_text as pace_clock
from traen.db.models import AnchorId

#: 0.0, 0.1, … 6 000.0 seconds: every tenth crosses each rounding edge (x.5) of the range.
TENTHS = [tenths / 10 for tenths in range(60_001)]


def test_every_pace_clock_agrees_with_the_threshold_views_over_0_to_6000_seconds():
    drift: list[str] = []
    for seconds in TENTHS:
        if seconds == 0:
            continue  # a pace of 0 s is no speed: the speed formatters say so their own way
        for per, unit, anchor, display_unit, label in (
            (1000.0, "km", AnchorId.THRESHOLD_PACE, "min/km", "/km"),
            (100.0, "100m", AnchorId.CSS, "min/100m", "/100m"),
        ):
            speed = per / seconds  # m/s
            expected = pace_clock(per / speed)  # the seconds per unit the formatter itself works from
            if (shown := format_display(anchor, speed, "m/s")) != (expected, display_unit):
                drift.append(f"format_display({anchor.value}, {speed}) = {shown!r}, pace_clock = {expected!r}")
            if (shown := _speed_to_pace(speed, unit)) != expected + label:
                drift.append(f"distribution._speed_to_pace({speed}, {unit}) = {shown!r}, pace_clock = {expected!r}")
    assert not drift, f"{len(drift)} disagreements, first: {drift[:5]}"


def test_the_rule_itself_rounds_the_total_first():
    """The reference, at the edges BH-65 named."""
    assert (pace_clock(299.6), pace_clock(299.4), pace_clock(119.6), pace_clock(59.5), pace_clock(0.4)) == (
        "5:00", "4:59", "2:00", "1:00", "0:00",
    )
