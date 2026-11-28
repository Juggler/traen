"""The shared card wording: which period a card speaks for, and how it prints a number."""
import datetime as dt

import pytest

from traen.pages.dashboard._text import (
    anchor_words,
    day_label,
    duration_parts,
    duration_text,
    latest_caption,
    lead_order,
    measure_parts,
    pace_parts,
    signed,
)


def test_lead_order_tries_whole_periods_first_and_the_running_one_last():
    assert lead_order(4) == [(2, False), (1, False), (0, False), (3, True)]
    assert lead_order(0) == []


def test_a_date_reads_as_the_copy_rules_write_it():
    assert day_label(dt.date(2026, 10, 10)) == "Sat 10 Oct"
    assert latest_caption(dt.date(2026, 10, 10), dt.date(2026, 10, 12)) == "Latest reading, Sat 10 Oct"
    assert latest_caption(dt.date(2026, 10, 12), dt.date(2026, 10, 12)) == "Latest reading, today"


def test_signed_uses_a_true_minus_and_a_bare_zero():
    assert signed(2.44, 1) == "+2.4"
    assert signed(-1.1, 1) == "−1.1"
    assert signed(0.04, 1) == "0.0"
    assert signed(-0.3) == "0"


@pytest.mark.parametrize(("minutes", "parts", "text"), [
    (45, ("45", "min"), "45 min"),
    (59.6, ("1:00", "h"), "1:00 h"),
    (60, ("1:00", "h"), "1:00 h"),
    (486, ("8:06", "h"), "8:06 h"),
    (0, ("0", "min"), "0 min"),
])
def test_a_duration_is_minutes_under_an_hour_and_hours_from_one(minutes, parts, text):
    assert duration_parts(minutes) == parts
    assert duration_text(minutes) == text


def test_a_speed_reads_as_its_pace():
    assert pace_parts(4.0, "run") == ("4:10", "/km")
    assert pace_parts(1.25, "swim") == ("1:20", "/100 m")
    assert measure_parts(1280.4, "W", "bike") == ("1,280", "W")
    assert measure_parts(4.0, "m/s", "run") == ("4:10", "/km")


def test_an_anchor_reads_in_words():
    assert anchor_words("5km") == "5 km"
    assert anchor_words("20min") == "20 min"
    assert anchor_words("1mile") == "1 mile"
    assert anchor_words("400m") == "400 m"
    assert anchor_words("tempo") == "tempo"
