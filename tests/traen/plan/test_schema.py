"""Tests for traen/plan/schema.py — WeekFile, PlannedSession (the season models left in plan-store package 5)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from traen.plan.prescriptions.bike import BikeSession
from traen.plan.schema import PlannedSession, WeekFile

# ─── WeekFile ─────────────────────────────────────────────────────────────────


def test_weekfile_valid():
    """WeekFile with valid iso_week and no sessions constructs cleanly."""
    wf = WeekFile(iso_week="2026-W25")
    assert wf.iso_week == "2026-W25"
    assert wf.sessions == []


def test_weekfile_bad_format_raises():
    """WeekFile with malformed iso_week raises ValidationError."""
    with pytest.raises(ValidationError, match="not a valid ISO week string"):
        WeekFile(iso_week="2026-25")


def test_weekfile_bad_format_raises_wwithout_leading_zero():
    """WeekFile with single-digit week number without W raises ValidationError."""
    with pytest.raises(ValidationError, match="not a valid ISO week string"):
        WeekFile(iso_week="2026-W5")  # must be W05


def test_weekfile_invalid_week_number_raises():
    """WeekFile with week 54 (never real) raises ValidationError."""
    with pytest.raises(ValidationError, match="not a real ISO week"):
        WeekFile(iso_week="2026-W54")


def test_weekfile_week_53_valid_year():
    """2020-W53 is a real ISO week (2020 has 53 weeks)."""
    wf = WeekFile(iso_week="2020-W53")
    assert wf.iso_week == "2020-W53"


def test_weekfile_week_54_always_invalid():
    """Week 54 never exists in any year."""
    with pytest.raises(ValidationError, match="not a real ISO week"):
        WeekFile(iso_week="2024-W54")


def test_weekfile_w53_in_52_week_year_raises():
    """2025-W53 raises ValidationError: 2025 only has 52 ISO weeks."""
    with pytest.raises(ValidationError, match="not a real ISO week"):
        WeekFile(iso_week="2025-W53")


def test_weekfile_unknown_key_raises():
    """WeekFile with extra key raises ValidationError."""
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        WeekFile(iso_week="2026-W25", unknown_key="bad")


def test_weekfile_structure_optional_and_accepts_all_documented_values():
    """`structure` defaults to None and accepts the four declared shapes."""
    assert WeekFile(iso_week="2026-W25").structure is None
    for value in ("alternating", "clustered", "double_day", "shock"):
        wf = WeekFile(iso_week="2026-W25", structure=value)
        assert wf.structure == value
        assert wf.model_dump()["structure"] == value  # round-trips through dump


def test_weekfile_invalid_structure_raises_naming_valid_values():
    """An unknown structure fails closed with the hint naming the vocabulary."""
    with pytest.raises(ValidationError, match="alternating.*clustered.*double_day.*shock"):
        WeekFile(iso_week="2026-W25", structure="pyramidal")


def _bike_session_on_day(day: str) -> PlannedSession:
    return PlannedSession(
        day=day,
        sport="bike",
        title="Z2 Ride",
        purpose="aerobic base",
        prescription=_minimal_bike_prescription(),
    )


def test_weekfile_iso_date_day_within_week_ok():
    """An ISO-date day that lands inside iso_week (2026-W25 = Jun 15–21) is accepted."""
    wf = WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("2026-06-16")])
    assert wf.sessions[0].day == "2026-06-16"


def test_weekfile_iso_date_day_monday_boundary_ok():
    """The Monday boundary (inclusive) of the week is in-range."""
    wf = WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("2026-06-15")])
    assert wf.sessions[0].day == "2026-06-15"


def test_weekfile_iso_date_day_sunday_boundary_ok():
    """The Sunday boundary (inclusive) of the week is in-range."""
    wf = WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("2026-06-21")])
    assert wf.sessions[0].day == "2026-06-21"


def test_weekfile_iso_date_day_outside_week_raises():
    """MINOR #2: an ISO-date day outside iso_week (2030-01-01 on 2026-W25) raises
    instead of silently scheduling the workout years away."""
    with pytest.raises(ValidationError, match="is outside iso_week 2026-W25"):
        WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("2030-01-01")])


def test_weekfile_iso_date_day_one_day_after_week_raises():
    """The day after Sunday (Mon of next week) is rejected."""
    with pytest.raises(ValidationError, match="is outside iso_week"):
        WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("2026-06-22")])


def test_weekfile_weekday_name_day_always_in_week():
    """Weekday-name days never trigger the membership check (in-week by construction)."""
    wf = WeekFile(iso_week="2026-W25", sessions=[_bike_session_on_day("sun")])
    assert wf.sessions[0].day == "sun"


# ─── PlannedSession ───────────────────────────────────────────────────────────


def _minimal_bike_prescription() -> dict:
    return {
        "description": "Easy Z2 ride.",
        "general_info": {
            "title": "Z2 Ride",
            "purpose": "aerobic base",
            "workout_type": "endurance",
            "estimated_duration_minutes": 60.0,
            "difficulty": 3,
        },
        "session_structure": [],
    }


def test_planned_session_bike_valid():
    """PlannedSession with sport=bike and BikeSession prescription constructs."""
    session = PlannedSession(
        day="tue",
        sport="bike",
        title="Z2 Ride",
        purpose="aerobic base",
        prescription=_minimal_bike_prescription(),
    )
    assert session.sport == "bike"
    assert isinstance(session.prescription, BikeSession)
    assert session.export_to_garmin is True
    assert session.export_zwo is False


def test_planned_session_sport_prescription_mismatch_raises():
    """PlannedSession with sport=run but a bike-shaped prescription errors AGAINST
    the declared sport's model (run is authoritative — one sport's errors, no
    five-arm union fan-out)."""
    with pytest.raises(ValidationError, match="invalid RunSession"):
        PlannedSession(
            day="tue",
            sport="run",  # run, but prescription is bike structure
            title="Mismatch",
            purpose="test",
            prescription=_minimal_bike_prescription(),
        )


def test_planned_session_invalid_day_raises():
    """PlannedSession with invalid day raises ValidationError."""
    with pytest.raises(ValidationError, match="not a valid day"):
        PlannedSession(
            day="monday",  # must be "mon"
            sport="bike",
            title="Ride",
            purpose="base",
            prescription=_minimal_bike_prescription(),
        )


def test_planned_session_day_as_iso_date():
    """PlannedSession.day can be an ISO date string."""
    session = PlannedSession(
        day="2026-06-16",
        sport="bike",
        title="Z2 Ride",
        purpose="aerobic base",
        prescription=_minimal_bike_prescription(),
    )
    assert session.day == "2026-06-16"


def test_planned_session_extra_key_raises():
    """PlannedSession with unrecognised key raises ValidationError."""
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PlannedSession(
            day="tue",
            sport="bike",
            title="Z2 Ride",
            purpose="aerobic base",
            prescription=_minimal_bike_prescription(),
            unexpected_key="bad",
        )


# ─── BikeSession prescription round-trip ─────────────────────────────────────


def test_bike_session_round_trip_snake_case():
    """BikeSession serialises to snake_case YAML-friendly dict and reloads equal.

    This is the key contract for plan files: snake_case in → model → dict → model again.
    """
    import yaml

    from traen.plan.prescriptions.bike import BikeSession

    original = BikeSession(
        description="Threshold intervals",
        general_info={
            "title": "4x8 Threshold",
            "purpose": "raise FTP",
            "workout_type": "threshold",
            "estimated_duration_minutes": 75.0,
            "difficulty": 7,
        },
        session_structure=[
            {
                "type": "segment",
                "name": "Warmup",
                "intent": "warmup",
                "activity": "easy_spin",
                "prescription": {"mode": "time", "time_minutes": 15.0},
            },
            {
                "type": "repeat",
                "name": "4x8 @ threshold",
                "intent": "work",
                "activity": "ride",
                "prescription": {"mode": "time", "time_minutes": 8.0},
                "targets": {
                    "intensity": {"percent": 100.0, "of": "ftp"},
                    "cadence_rpm": {"min": 88.0, "max": 95.0},
                },
                "repeat": {"count": 4, "label": "4x8"},
                "recovery": {"style": "easy_spin", "guidance": "3 min recovery"},
            },
        ],
    )

    # Dump to snake_case dict (no by_alias needed — there are no aliases)
    dumped = original.model_dump()

    # Verify snake_case keys
    assert "general_info" in dumped
    assert "session_structure" in dumped
    assert "estimated_duration_minutes" in dumped["general_info"]
    assert "time_minutes" in dumped["session_structure"][0]["prescription"]

    # Round-trip through YAML
    yaml_str = yaml.dump(dumped, allow_unicode=True)
    reloaded_dict = yaml.safe_load(yaml_str)
    reloaded = BikeSession.model_validate(reloaded_dict)

    assert reloaded == original
    assert reloaded.general_info.estimated_duration_minutes == 75.0
    assert reloaded.session_structure[1].repeat.count == 4


def test_planned_session_id_field_optional_and_roundtrips():
    from traen.plan.schema import PlannedSession
    base = {
        "day": "tue", "sport": "run", "title": "Easy Run", "purpose": "aerobic",
        "prescription": {
            "description": "easy",
            "general_info": {"title": "Easy Run", "purpose": "aerobic",
                             "workout_type": "easy", "estimated_duration_minutes": 30.0,
                             "difficulty": 3},
            "session_structure": [
                {"type": "segment", "name": "Run", "intent": "work", "activity": "run",
                 "description": "z2", "prescription": {"mode": "time", "time_minutes": 30.0}}
            ],
        },
    }
    assert PlannedSession.model_validate(base).id is None
    with_id = PlannedSession.model_validate({**base, "id": "s_0123abcd45"})
    assert with_id.id == "s_0123abcd45"


def test_planned_session_id_format_is_validated():
    import pytest
    from pydantic import ValidationError

    from traen.plan.schema import PlannedSession
    base = {
        "day": "tue", "sport": "run", "title": "Easy Run", "purpose": "aerobic",
        "prescription": {
            "description": "easy",
            "general_info": {"title": "Easy Run", "purpose": "aerobic",
                             "workout_type": "easy", "estimated_duration_minutes": 30.0,
                             "difficulty": 3},
            "session_structure": [
                {"type": "segment", "name": "Run", "intent": "work", "activity": "run",
                 "description": "z2", "prescription": {"mode": "time", "time_minutes": 30.0}}
            ],
        },
    }
    # canonical id and absent id both validate
    assert PlannedSession.model_validate({**base, "id": "s_0123abcd45"}).id == "s_0123abcd45"
    assert PlannedSession.model_validate(base).id is None
    # malformed ids are rejected: wrong prefix, uppercase, too short/long, symbol, junk
    for bad in ("x_0123456789", "s_0123ABCD45", "s_0123abcd4", "s_0123abcd456", "s_with-dash1", "nope"):
        with pytest.raises(ValidationError):
            PlannedSession.model_validate({**base, "id": bad})


def test_run_session_round_trip():
    """RunSession snake_case YAML round-trip."""
    import yaml

    from traen.plan.prescriptions.run import RunSession

    original = RunSession(
        description="Easy run",
        general_info={
            "title": "Easy Run",
            "purpose": "recovery",
            "workout_type": "easy",
            "estimated_duration_minutes": 30.0,
            "estimated_distance_km": 5.0,
            "difficulty": 2,
        },
        session_structure=[
            {
                "type": "segment",
                "name": "Run",
                "intent": "work",
                "activity": "run",
                "prescription": {"mode": "time", "time_minutes": 30.0},
                "targets": {
                    "intensity": {"zone": "Z2", "of": "lthr_run"},
                    "cadence_spm": {"min": 170.0, "max": 180.0},
                },
            }
        ],
    )
    yaml_str = yaml.dump(original.model_dump(), allow_unicode=True)
    reloaded = RunSession.model_validate(yaml.safe_load(yaml_str))
    assert reloaded == original
    assert reloaded.general_info.estimated_distance_km == 5.0
