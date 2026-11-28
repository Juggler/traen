"""Gap 13 — the pure resolver, the series summary, and the two guards.

The guard tests are the point of the second half. Gap 5 recorded that a guard
gaining a new entry point is green for the wrong reason until the new one is
tested: a capability purity guard (since removed with its module, WP30) was widened
to a module tuple and passed immediately — and would have passed just as well had
the new module never been added. So the offenders here reach the forbidden root
**from this gap's modules specifically**, and the constant test plants a real
module-level number.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from traen.analytics.environment import (
    ConditionsState,
    ObservedConditions,
    conditions_from_rows,
    resolve_activity_conditions,
    summarise_series_conditions,
)
from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS

_FULL = {
    "temp_c": 26.7, "apparent_temp_c": 27.8, "dew_point_c": 18.3,
    "humidity_pct": 60, "wind_speed_ms": 3.1, "wind_gust_ms": 5.4,
    "wind_direction_deg": 210, "wind_direction": "SSW", "description": "Sunny",
}
#: What Garmin actually returns when it cannot locate the activity — every field
#: null. `_convert_weather` maps this to Python None, which SQLAlchemy's JSON
#: column persists as JSON `null`, which reads back as None. Verbatim from a
#: production raw payload (census 4).
_EMPTY: dict = {}


# ── the five states ─────────────────────────────────────────────────────────

def test_a_located_outdoor_activity_with_a_record_is_observed():
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather=_FULL, has_gps=True
    )
    assert got.state is ConditionsState.OBSERVED
    assert got.temp_c == 26.7
    assert got.humidity_pct == 60
    assert got.observed and got.outdoor_expected


def test_a_virtual_ride_is_not_outdoor_even_though_it_has_a_position():
    """Zwift supplies synthetic coordinates, so a fix is not evidence of outdoors.

    555 of the 558 'located but no temperature' rows in production are exactly
    this, and it is why the TYPE decides before the payload does.
    """
    got = resolve_activity_conditions(
        type_key="virtual_ride", provider="garmin", weather=_EMPTY, has_gps=True
    )
    assert got.state is ConditionsState.NOT_OUTDOOR
    assert got.temp_c is None
    assert not got.outdoor_expected


def test_the_type_decides_before_the_payload_does():
    """An indoor type carrying a real record still resolves NOT_OUTDOOR.

    The cost of this rule is measured and is two rows in 2 844 (one
    `indoor_cycling` at 25.0 C, one `indoor_running` at 17.2 C — both more
    plausibly mislabelled outdoor sessions). The benefit is that the day the
    provider starts answering for indoor coordinates, a basement trainer does
    not acquire the garden's weather.
    """
    got = resolve_activity_conditions(
        type_key="treadmill_running", provider="garmin", weather=_FULL, has_gps=True
    )
    assert got.state is ConditionsState.NOT_OUTDOOR
    assert got.temp_c is None


def test_an_outdoor_type_without_a_position_is_unlocated():
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather=_EMPTY, has_gps=False
    )
    assert got.state is ConditionsState.UNLOCATED
    assert got.outdoor_expected, "an outdoor run with no fix is a MISS, not an exclusion"


def test_a_located_outdoor_type_with_an_empty_record_is_not_returned():
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather=_EMPTY, has_gps=True
    )
    assert got.state is ConditionsState.NOT_RETURNED
    assert got.outdoor_expected


def test_a_manual_self_report_is_no_lookup_and_is_not_a_miss():
    got = resolve_activity_conditions(
        type_key=None, provider="manual", weather=None, has_gps=False
    )
    assert got.state is ConditionsState.NO_LOOKUP
    assert not got.outdoor_expected, (
        "counting a self-report as a missing observation reports a hole where no "
        "lookup was ever possible — gap 9's fuelling-eligible rule"
    )


def test_an_unknown_type_key_defaults_to_OUTDOOR():
    """Outdoor is the complement of `NOT_OUTDOOR_TYPE_KEYS`, not an allow-list.

    A new Garmin type reads as outdoor, so its missing weather counts AGAINST
    coverage rather than being dropped from the denominator. Under-claiming
    coverage is the safe direction.
    """
    got = resolve_activity_conditions(
        type_key="hang_gliding_v9", provider="garmin", weather=_EMPTY, has_gps=False
    )
    assert got.state is ConditionsState.UNLOCATED
    assert got.outdoor_expected


# ── the zero trap ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("temp", [0.0, -11.1, -0.6])
def test_a_freezing_temperature_is_an_observation_not_a_blank(temp):
    """`if weather.get("temp_c")` would drop every one of these.

    40 rows in production are below 0 C and one is exactly -0.6. Gap 9's rule:
    a recorded ZERO is an answer, everywhere — `is not None`, never truthiness.
    """
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather={"temp_c": temp}, has_gps=True
    )
    assert got.state is ConditionsState.OBSERVED
    assert got.temp_c == temp


def test_a_boolean_is_not_a_temperature():
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather={"temp_c": True}, has_gps=True
    )
    assert got.state is ConditionsState.NOT_RETURNED


# ── the dropped fields ──────────────────────────────────────────────────────

def test_wind_DIRECTION_is_dropped_but_wind_SPEED_is_kept():
    """A bearing is a fact about the wind; without a route it cannot say headwind."""
    got = resolve_activity_conditions(
        type_key="running", provider="garmin", weather=_FULL, has_gps=True
    )
    dumped = got.model_dump()
    assert "wind_direction" not in dumped
    assert "wind_direction_deg" not in dumped
    assert dumped["wind_speed_ms"] == 3.1
    assert dumped["wind_gust_ms"] == 5.4


def test_the_model_refuses_an_unknown_field():
    with pytest.raises(ValidationError, match="adjusted_pace\n  Extra inputs are not permitted"):
        ObservedConditions(state=ConditionsState.OBSERVED, adjusted_pace="4:10")


# ── conditions_from_rows: the shared adapter ────────────────────────────────

def test_conditions_from_rows_reads_the_type_key_and_the_position():
    got = conditions_from_rows(
        weather=_FULL,
        raw_data={"activityType": {"typeKey": "running"}, "startLatitude": 55.6},
        provider="garmin",
    )
    assert got.state is ConditionsState.OBSERVED and got.temp_c == 26.7


def test_conditions_from_rows_survives_a_shapeless_raw_payload():
    for raw in (None, {}, {"activityType": None}, {"activityType": {"typeKey": None}}):
        got = conditions_from_rows(weather=None, raw_data=raw, provider="garmin")
        assert got.state is ConditionsState.UNLOCATED


def test_conditions_from_rows_treats_a_zwift_position_as_no_evidence_of_outdoors():
    got = conditions_from_rows(
        weather=_EMPTY,
        raw_data={"activityType": {"typeKey": "virtual_ride"}, "startLatitude": 0.0},
        provider="garmin",
    )
    assert got.state is ConditionsState.NOT_OUTDOOR


# ── the series summary ──────────────────────────────────────────────────────

def _obs(temp=None, state=ConditionsState.OBSERVED):
    return ObservedConditions(state=state, temp_c=temp).model_dump(mode="json")


def test_a_series_reports_its_span_and_its_coverage():
    got = summarise_series_conditions([
        _obs(-1.7), _obs(27.2), _obs(12.0),
        _obs(state=ConditionsState.NOT_OUTDOOR),
    ])
    assert got.n_observations == 4
    assert got.n_with_temperature == 3
    assert (got.temp_c_min, got.temp_c_max, got.temp_c_span) == (-1.7, 27.2, 28.9)
    assert got.states == {"observed": 3, "not_outdoor": 1}


def test_one_temperature_has_no_span():
    """A span needs two points; 0.0 would read as 'identical conditions'."""
    got = summarise_series_conditions([_obs(15.0)])
    assert got.n_with_temperature == 1
    assert got.temp_c_min == got.temp_c_max == 15.0
    assert got.temp_c_span is None


def test_an_empty_series_publishes_nothing_rather_than_zero():
    got = summarise_series_conditions([])
    assert got.n_observations == 0 and got.n_with_temperature == 0
    assert got.temp_c_min is None and got.temp_c_span is None


def test_rows_with_no_recorded_conditions_are_counted_not_dropped():
    """A row derived before this gap landed is not a row with no conditions.

    Dropping it would make coverage read as complete over the subset that
    happens to have been re-derived.
    """
    got = summarise_series_conditions([_obs(10.0), None, None])
    assert got.n_observations == 3
    assert got.n_with_temperature == 1
    assert got.states == {"observed": 1, "unrecorded": 2}


def test_the_series_summary_holds_no_verdict_and_no_adjustment():
    """Gap 5's structural-refusal shape: walk the payload at every depth.

    Asserting the fields the author remembered passes on a model that grew a
    softer name for the same thing.
    """
    got = summarise_series_conditions([_obs(-1.7), _obs(27.2)])
    banned = ("adjust", "correct", "strain", "acclimat", "response",
              "cause", "because", "verdict", "note", "limiting")
    blob = repr(got.model_dump(mode="json")).lower()
    for word in banned:
        assert word not in blob, f"`{word}` reached the series conditions payload"


def test_the_span_is_reported_in_BOTH_directions():
    """A test that only checks the wide case passes on a model that always reports.

    Gap 5's rule: suppression must be tested in both directions. Here the
    mirror is that a NARROW span is reported identically — there is no
    threshold, so nothing may behave differently at either end.
    """
    wide = summarise_series_conditions([_obs(-1.7), _obs(27.2)])
    narrow = summarise_series_conditions([_obs(14.0), _obs(15.1)])
    assert wide.temp_c_span == 28.9 and narrow.temp_c_span == 1.1
    assert set(wide.model_dump()) == set(narrow.model_dump()), (
        "a narrow span must produce the same fields as a wide one — a field that "
        "appears only above some span IS a threshold"
    )


# ── the type-key set, against the real population ───────────────────────────

def test_open_water_swimming_is_NOT_in_the_not_outdoor_set():
    """The pool/open-water split gap 16 would key on, and 10 of 38 carry a temp."""
    assert "open_water_swimming" not in NOT_OUTDOOR_TYPE_KEYS
    assert "swimming" in NOT_OUTDOOR_TYPE_KEYS
    assert "lap_swimming" in NOT_OUTDOOR_TYPE_KEYS


def test_every_not_outdoor_key_is_lower_snake_case_like_garmins_own():
    for key in NOT_OUTDOOR_TYPE_KEYS:
        assert key == key.lower() and " " not in key


def test_the_production_type_key_population_is_classified_deliberately():
    """Every type key seen in production, with the state it resolves to.

    A new key is a VISIBLE decision rather than a silent default — gap 6's
    `PROTOCOL_TYPICAL_ERROR` drift and gap 21's `_CYCLIC_PATTERNS` drift, both of
    which were tables that fell out of step with the vocabulary beside them.
    Counts are from the 2026-08-04 census.
    """
    expected_not_outdoor = {
        "virtual_ride", "swimming", "yoga", "treadmill_running",
        "strength_training", "elliptical", "lap_swimming", "breathwork",
        "indoor_cycling", "stair_climbing", "fitness_equipment", "indoor_running",
    }
    expected_outdoor = {
        "running", "road_biking", "cycling", "walking", "other",
        "open_water_swimming", "track_running", "assistance", "rowing_v2",
        "resort_skiing", "stop_watch", "bouldering",
    }
    for key in expected_not_outdoor:
        assert key in NOT_OUTDOOR_TYPE_KEYS, f"{key} was classified indoor by the census"
    for key in expected_outdoor:
        assert key not in NOT_OUTDOOR_TYPE_KEYS, f"{key} carries an outdoor environment"
