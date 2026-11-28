"""Pace and clock text has one writer and one reader (``traen/clock_text.py``).

The writer prints what every former copy printed: each copy, as it stood, is kept below and
compared with ``clock_text`` over a grid of seconds that holds the halves Python rounds to
even, the 59.5 that once read "0:60", the hour's edge and paces past 60 minutes. The reader
reads what every former parser read, and an ``h:mm:ss`` as its hours (``benchmarks`` read
"1:02:03" as 62 s).
"""

from __future__ import annotations

import pytest

from traen.analytics.benchmarks import _work_pace_seconds
from traen.clock_text import clock_seconds, clock_text, duration_text, pace_per_km
from traen.db.models import ActivitySplit


# ── the former writers, verbatim ─────────────────────────────────────────────
def _pace_clock(seconds):  # swim_report.pace_clock, profile._mmss, swim_report_gate._fmt_time
    whole = int(round(seconds))
    return f"{whole // 60}:{whole % 60:02d}"


def _divmod_round(seconds):  # garmin._pace_label, session_parts._pace, benchmarks, distribution, duration_curve
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes}:{secs:02d}"


def _overview_mmss(seconds):  # overview.fmt.mmss past its None guard, duration_curve._format_time
    total = int(round(seconds))
    if total >= 3600:
        h, rest = divmod(total, 3600)
        m, s = divmod(rest, 60)
        return f"{h}:{m:02d}:{s:02d}"
    m, s = divmod(total, 60)
    return f"{m}:{s:02d}"


def _plan_measures_clock(seconds):  # plan_measures._clock
    whole = int(seconds)
    tenth = round(seconds - whole, 1)
    if tenth >= 1.0:
        whole, tenth = whole + 1, 0.0
    h, rest = divmod(whole, 3600)
    m, s = divmod(rest, 60)
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return f"{text}.{int(round(tenth * 10))}" if tenth else text


def _title_clock(seconds: int):  # title_generator's three, on the int seconds a split holds
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}:{s:02d}"


_SECONDS = sorted({
    *(n / 4 for n in range(0, 4 * 400)),
    *(n + 0.5 for n in range(0, 7300, 7)),
    0.04, 0.05, 0.06, 0.94, 0.95, 0.96, 59.4, 59.5, 59.6, 59.94, 59.95, 59.96, 119.6, 299.9,
    3599.4, 3599.5, 3599.6, 3599.94, 3599.96, 3600.0, 3600.05, 3661.25, 4500.7, 7199.5, 36_000.45,
    *(1000 / v for v in (0.5, 1.1, 2.25, 3.0, 3.3333, 4.12, 5.0, 6.2)),
    *(100 / v for v in (0.6, 0.83, 1.0, 1.3, 1.65, 2.1)),
})


@pytest.mark.parametrize("seconds", _SECONDS)
def test_every_former_writer_prints_what_it_printed(seconds):
    assert clock_text(seconds) == _pace_clock(seconds) == _divmod_round(seconds)
    assert clock_text(seconds, hours=True) == _overview_mmss(seconds)
    assert clock_text(seconds, hours=True, tenths=True) == _plan_measures_clock(seconds)


@pytest.mark.parametrize("seconds", range(0, 7300, 13))
def test_the_title_writers_print_what_they_printed_on_whole_seconds(seconds):
    assert clock_text(seconds) == _title_clock(seconds)


def test_the_minutes_pass_59_unless_hours_are_asked_for():
    assert clock_text(3725) == "62:05"
    assert clock_text(3725, hours=True) == "1:02:05"
    assert clock_text(119.6) == "2:00"
    assert clock_text(59.96, tenths=True) == "1:00"
    assert clock_text(59.94, hours=True, tenths=True) == "0:59.9"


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
