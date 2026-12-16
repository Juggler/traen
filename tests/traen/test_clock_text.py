"""Pace and clock text has one writer and one reader (``traen/clock_text.py``).

The writer rounds the total before it splits it: the halves Python rounds to even, the 59.5
that once read "0:60", the hour's edge and paces past 60 minutes are its boundary cases. The
reader reads ``m:ss`` and ``h:mm:ss``, the latter as its hours (``benchmarks`` read "1:02:03"
as 62 s).
"""

from __future__ import annotations

import pytest

from traen.analytics.benchmarks import _work_pace_seconds
from traen.clock_text import clock_seconds, clock_text, duration_text, pace_per_km
from traen.db.models import ActivitySplit


@pytest.mark.parametrize(("seconds", "kwargs", "text"), [
    (0, {}, "0:00"),
    (0.5, {}, "0:00"),  # a half rounds to even
    (1.5, {}, "0:02"),
    (2.5, {}, "0:02"),
    (59.4, {}, "0:59"),
    (59.5, {}, "1:00"),  # rounded before it is split: once "0:60"
    (59.6, {}, "1:00"),
    (119.6, {}, "2:00"),  # never "1:60"
    (299.9, {}, "5:00"),  # never truncated to "4:59"
    (3599.5, {}, "60:00"),
    (3599.5, {"hours": True}, "1:00:00"),
    (3600, {"hours": True}, "1:00:00"),
    (3725, {}, "62:05"),  # the minutes pass 59 unless hours are asked for
    (3725, {"hours": True}, "1:02:05"),
    (59.94, {"tenths": True}, "0:59.9"),
    (59.96, {"tenths": True}, "1:00"),  # the tenth carries into the seconds and is left off
    (3661.25, {"hours": True, "tenths": True}, "1:01:01.2"),
    (65, {}, "1:05"),  # the whole seconds a split holds, as the lap titles print them
    (7199, {}, "119:59"),
])
def test_the_writer_rounds_the_total_first(seconds, kwargs, text):
    assert clock_text(seconds, **kwargs) == text


@pytest.mark.parametrize(("text", "seconds"), [
    ("4:15", 255), ("0:59", 59), ("62:05", 3725), ("5:3", 303), ("1:02:03", 3723), ("0:00", 0),
    ("10:00:00", 36_000),
])
def test_the_reader_reads_m_ss_and_h_mm_ss(text, seconds):
    assert clock_seconds(text) == seconds


@pytest.mark.parametrize("text", [
    None, "", "5", "4:15/km", "-4:15", " 4:15", "4:15 ", "4.5:00", "1:2:3:4", "a:bc", "４:１５", ":15", "4:",
])
def test_the_reader_reads_nothing_else(text):
    assert clock_seconds(text) is None


def test_the_benchmarks_read_an_hours_pace_as_its_hours():
    """``benchmarks._pace_to_seconds`` split on ":" and read two parts: "1:02:03" per km was 62 s, a
    pace faster than any human, where it is 62 min 3 s. One work split, so the pace is its own."""
    split = ActivitySplit(split_type="work", duration_seconds=3723, distance_meters=None, avg_pace="1:02:03")
    assert _work_pace_seconds([split]) == pytest.approx(3723)


def test_a_stored_pace_is_per_km_and_none_without_a_distance_or_a_time():
    """``pace_per_km`` is the Garmin transform's laps, lengths, stream splits and summary and a
    session part's former formula, ``seconds / metres * 1000``, with their guards."""
    assert pace_per_km(337, 1000) == "5:37"
    assert pace_per_km(100.0, 100.0) == "16:40"  # a 1:40 per 100 m swim, per km
    assert pace_per_km(203, 400) == clock_text(203 / 400 * 1000) == "8:27"  # the half second, this order
    for seconds, metres in ((300, None), (300, 0), (300, -5), (0, 1000), (-1, 1000)):
        assert pace_per_km(seconds, metres) is None


@pytest.mark.parametrize(("seconds", "text"), [
    (0.3333 * 60, "20 s"),  # a 20 s stride as a run's step authors it; it read "0.3333 min"
    (45, "45 s"),
    (59.6, "1 min"),  # rounded first, never "60 s"
    (60, "1 min"),
    (80, "1:20 min"),
    (90, "1:30 min"),  # never "1.5 min"
    (630, "10:30 min"),
    (3599.6, "1:00 h"),
    (3600, "1:00 h"),
    (275 * 60, "4:35 h"),
])
def test_a_duration_reads_in_seconds_minutes_and_seconds_or_hours_never_a_decimal_minute(seconds, text):
    assert duration_text(seconds) == text
