"""A summary-only session's label (round 2 item 29b, D-1; E-S153).

A Garmin row without a FIT stream is labelled from its summary alone. A run or ride reads its
average heart rate's zone against the sport's LTHR through the one intensity table
(``traen/intensity_domains.py``): below the lower boundary (0.85 of LTHR on a run, 0.81 on a
ride) the average is easy, Friel's Z1-Z2 read endurance, Z3 tempo, Z4-Z5a threshold, Z5b-c
vo2max, and recovery comes only from the volume gate (at most 60 min, load at most 40, under 5
min above the lower boundary). Without a zone a run or ride is unclassified, whatever its output
load, and so is a swim without a CSS: a label never rests on duration alone (E-S107).

Before, the summary path had a second, shifted rule of its own: a Z3 average read threshold, a Z4
or Z5a average vo2max, any Z1 average recovery with no gate (a 4 h ride included), and a row with
no anchor was labelled by its duration.
"""

from __future__ import annotations

import pytest

from traen.transformers.garmin import GarminTransformer


def _raw(type_key: str, *, minutes: float, avg_hr: float | None, distance_m: float | None = None) -> dict:
    return {
        "activityType": {"typeKey": type_key},
        "startTimeGMT": "2026-03-19T06:00:00.0",
        "duration": minutes * 60.0,
        "distance": distance_m,
        "averageHR": avg_hr,
    }


def _intent(raw: dict, metrics: dict) -> dict:
    transformer = GarminTransformer()
    return transformer.compute(transformer.normalize(raw), metrics, fit_data=None)["session_intent"]


_RUN = {"lthr_run": 200, "resting_hr": 50}
_BIKE = {"lthr_bike": 200, "resting_hr": 50}


def _assert_the_estimate(intent: dict) -> None:
    assert intent["confidence"] == 0.35
    assert intent["secondary"] is None
    assert intent["intensity_band_summary"] == {}
    assert intent["label_source"] == "zone_distribution"


@pytest.mark.parametrize(
    ("avg_hr", "primary"),
    [
        (169, "recovery"),  # 0.845: below the lower boundary, and the gate passes (30 min, HR load 26.6)
        (170, "endurance"),  # 0.85: Z2, above the boundary, so never recovery
        (180, "tempo"),  # 0.90: Z3
        (190, "threshold"),  # 0.95: Z4
        (200, "threshold"),  # 1.00: Z5a
        (206, "vo2max"),  # 1.03: Z5b
        (212, "vo2max"),  # 1.06: Z5c
    ],
)
def test_a_summary_run_reads_its_average_in_the_one_table(avg_hr, primary):
    intent = _intent(_raw("running", minutes=30, avg_hr=avg_hr, distance_m=6000.0), _RUN)
    assert intent["primary"] == primary
    _assert_the_estimate(intent)


@pytest.mark.parametrize(
    ("avg_hr", "primary"),
    [
        (161, "recovery"),  # 0.805: below the ride's 0.81
        (162, "endurance"),  # 0.81: Z2
        (180, "tempo"),  # 0.90: Z3
        (188, "threshold"),  # 0.94: Z4
    ],
)
def test_a_summary_ride_reads_its_average_in_the_one_table(avg_hr, primary):
    intent = _intent(_raw("cycling", minutes=30, avg_hr=avg_hr, distance_m=15000.0), _BIKE)
    assert intent["primary"] == primary
    _assert_the_estimate(intent)


def test_a_four_hour_easy_ride_is_endurance_not_recovery():
    """Z1 average, but 240 min: the gate's 60 min cap keeps it endurance."""
    intent = _intent(_raw("cycling", minutes=240, avg_hr=150, distance_m=100000.0), _BIKE)
    assert intent["primary"] == "endurance"
    _assert_the_estimate(intent)


@pytest.mark.parametrize("minutes", [40, 50])
def test_a_summary_run_without_an_lthr_is_unclassified(minutes):
    """HR but no LTHR: the gate read the 51.8/h fallback, so 40 min read recovery and 50 endurance."""
    intent = _intent(_raw("running", minutes=minutes, avg_hr=150, distance_m=8000.0), {"resting_hr": 50})
    assert intent["primary"] == "unclassified"


def test_a_summary_run_with_a_pace_load_but_no_hr_zone_is_unclassified():
    """Should 3: a whole-session pace load is no zone reading; a 30 min threshold run scores 50."""
    metrics = {"threshold_speed": 4.0, "resting_hr": 50}
    intent = _intent(_raw("running", minutes=30, avg_hr=150, distance_m=7200.0), metrics)
    assert intent["primary"] == "unclassified"


@pytest.mark.parametrize("minutes", [45, 70])
def test_a_summary_swim_without_a_css_is_unclassified(minutes):
    """No CSS, no pace reading: the 60 min cap alone read recovery at 45 min and endurance at 70."""
    intent = _intent(_raw("lap_swimming", minutes=minutes, avg_hr=130, distance_m=2000.0), {"resting_hr": 50})
    assert intent["primary"] == "unclassified"


def test_a_summary_session_on_the_duration_fallback_is_unclassified():
    """D-6, E-S156: a strength session's load is the fallback, rate times the clock; the gate used to
    read it as a load, so 45 min read recovery and 90 min endurance."""
    for minutes in (45, 90):
        intent = _intent(_raw("strength_training", minutes=minutes, avg_hr=110), _RUN)
        assert intent["primary"] == "unclassified"


def test_the_title_carries_the_label():
    raw = _raw("running", minutes=30, avg_hr=180, distance_m=6000.0)
    transformer = GarminTransformer()
    computed = transformer.compute(transformer.normalize(raw), _RUN, fit_data=None)
    assert "tempo" in computed["interval_summary"]
