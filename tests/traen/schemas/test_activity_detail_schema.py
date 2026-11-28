"""The activity-detail boundary payload round-trips and forbids unknown keys."""
import json

import pytest

from traen.schemas.activity_detail import (
    ActivityDetailPayload,
    ActivityExecution,
    ActivityHeadline,
    ActivityIndexEntry,
    ActivityStreams,
    ActivityZones,
    BoutRow,
)


def test_minimal_payload_defaults_are_honest():
    p = ActivityDetailPayload(
        key="19551234567", sport="run", date="2026-07-01", started_at="2026-07-01T18:32:00+02:00",
        duration_min=32, data_tier="full", headline=ActivityHeadline(),
    )
    assert p.weather is None and p.streams is None and p.execution is None
    assert p.laps == [] and p.peaks == [] and p.dynamics is None
    assert p.zones.hr is None and p.zones.garmin_power is None
    # JSON round-trips (this is exactly what lands in D1).
    again = ActivityDetailPayload.model_validate_json(p.model_dump_json())
    assert again.key == "19551234567" and again.sport == "run"


def test_headline_and_execution_carry_typed_values():
    p = ActivityDetailPayload(
        key="1", sport="run", date="2026-07-01", started_at="2026-07-01T18:32:00+02:00",
        duration_min=32, data_tier="full",
        headline=ActivityHeadline(aerobic_te=2.9, te_label_human="Aerobic base",
                                  vo2max=52.0, feel=50, workout_rpe=20),
        execution=ActivityExecution(
            score=92.5, adherence_verdict="mostly",
            bouts=[BoutRow(order=1, outcome="on_target", planned_name="4 min hard",
                           actual_avg_power_w=248.0)],
        ),
    )
    assert p.headline.te_label_human == "Aerobic base"
    assert p.execution.bouts[0].actual_avg_power_w == 248.0


def test_index_entry_shape():
    e = ActivityIndexEntry(key="1", sport="bike", date="2026-03-31", started_at="2026-03-31T20:54:00+02:00",
                           title="Threshold", duration_min=45, distance_km=22.0,
                           load_score=88.0, data_tier="full", estimated_load=False)
    assert json.loads(e.model_dump_json())["sport"] == "bike"


def test_extra_keys_forbidden():
    with pytest.raises(ValueError):
        ActivityZones(hr={"Z2": 28.7}, bogus={"x": 1})


def test_streams_channels_passthrough():
    from traen.schemas.streams import StreamPayload, stream_coverage

    channels = {"hr": [140.0, None, 141.5], "distance": [10.0, 20.0, 30.0]}
    # The coverage block is REQUIRED beside the arrays (#319): a streams
    # section cannot exist without saying which channels it does not carry.
    coverage = stream_coverage(StreamPayload(step_s=5, channels=channels), hr_source=None)
    s = ActivityStreams(step_s=5, start_ts="2026-07-01T16:32:00+00:00", channels=channels, coverage=coverage)
    assert s.channels["hr"][1] is None
    assert s.coverage.channels["power"].value == "not_carried"
    with pytest.raises(ValueError):  # pydantic's ValidationError is a ValueError
        ActivityStreams(step_s=5, start_ts="2026-07-01T16:32:00+00:00", channels=channels)
