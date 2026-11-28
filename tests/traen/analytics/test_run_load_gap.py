"""Session stimulus W3b (D3): a run's HR load against its pace load, reported, never averaged.

The pace figure scores the run (external load); the HR figure stands beside it as the
internal load. A large gap between them is itself the fitness or fatigue signal
(Impellizzeri et al. 2019), so it is reported. On a run Garmin records as a trail run the
gap is expected (pace degrades on trails), and it is labelled so rather than reported as
a signal.
"""

from __future__ import annotations

import pytest

from traen.analytics.load_basis import RUN_LOAD_GAP_BAND, run_load_gap
from traen.db.session import open_session
from traen.enums import LoadBasis, SportType


def _gap(external=50.0, internal=50.0, *, basis=LoadBasis.PACE, sport=SportType.RUN, trail=False):
    return run_load_gap(
        sport_type=sport, load_basis=basis, load_score=external, hr_load_score=internal, trail=trail
    )


def test_the_band_is_symmetric_in_ratio():
    low, high = RUN_LOAD_GAP_BAND
    assert low == pytest.approx(1 / high)


def test_a_close_pair_reads_within():
    gap = _gap(50.0, 55.0)
    assert gap is not None
    assert gap.reading == "within"
    assert gap.ratio == pytest.approx(1.1)
    assert gap.pace_load == 50.0 and gap.hr_load == 55.0


def test_internal_well_above_external_is_reported():
    gap = _gap(40.0, 60.0)
    assert gap.reading == "internal_above_external"
    assert "internal" in gap.statement


def test_the_above_reading_names_the_pace_instruments_blind_spots_first():
    """Phase 1 review P1-13: most runs' pace load reads raw speed (Garmin's grade-adjusted
    speed is on a few percent of them), so a hilly run reads "HR above pace" with nothing
    physiological behind it. The statement names hills, wind and the sensor, as the
    "below" one names a downhill course and a sensor reading low."""
    statement = _gap(40.0, 60.0).statement
    assert all(cause in statement for cause in ("hills", "wind", "sensor", "grade-adjusted"))


def test_the_figures_are_named_by_instrument_not_internal_load():
    """Phase 1 review P1-12: `activity_detail` already serves an `internal_load` (Foster's
    session-RPE load, not on load_score's scale), so the gap never uses that name."""
    fields = set(_gap(50.0, 55.0).model_dump())
    assert {"pace_load", "hr_load"} <= fields
    assert not {"internal_load", "external_load"} & fields


def test_internal_well_below_external_is_reported():
    gap = _gap(60.0, 40.0)
    assert gap.reading == "internal_below_external"


@pytest.mark.parametrize("internal", [70.0, 35.0])
def test_on_a_trail_run_a_large_gap_is_expected_not_a_signal(internal):
    gap = _gap(50.0, internal, trail=True)
    assert gap.reading == "trail_expected"
    assert "trail" in gap.statement
    assert _gap(50.0, 52.0, trail=True).reading == "within"


def test_the_band_edges_are_within():
    low, high = RUN_LOAD_GAP_BAND
    assert _gap(100.0, 100.0 * high).reading == "within"
    assert _gap(100.0, 100.0 * low).reading == "within"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"basis": LoadBasis.HR},  # HR scored the run: one instrument, no gap
        {"basis": LoadBasis.DURATION},
        {"basis": None},
        {"sport": SportType.BIKE},
        {"internal": None},
        {"external": None},
        {"external": 0.0},
        {"internal": 0.0},
    ],
)
def test_no_reading_without_two_instruments(kwargs):
    args = {"external": 50.0, "internal": 60.0} | {k: v for k, v in kwargs.items() if k in ("external", "internal")}
    options = {k: v for k, v in kwargs.items() if k in ("basis", "sport")}
    assert _gap(args["external"], args["internal"], **options) is None


# ── the activity_detail read reports it ──────────────────────────────────────


@pytest.mark.parametrize(
    "type_key, hr_load, expected",
    [
        ("running", 70.0, "internal_above_external"),
        ("trail_running", 70.0, "trail_expected"),
        ("running", 52.0, "within"),
        ("running", None, None),
    ],
)
def test_activity_detail_serves_the_hr_load_and_the_gap(type_key, hr_load, expected):
    import uuid
    from datetime import UTC, datetime

    from traen.analytics.activity_view import activity_detail_view
    from traen.db.models import ActivityResult, RawActivity

    with open_session() as s:
        raw = RawActivity(
            provider="garmin", provider_activity_id=str(uuid.uuid4()),
            raw_data={"activityType": {"typeKey": type_key}}, generated_by="test",
        )
        s.add(raw)
        s.flush()
        activity = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.RUN, started_at=datetime(2026, 6, 8, 7, tzinfo=UTC),
            duration_minutes=50, load_score=50.0, load_basis=LoadBasis.PACE, hr_load_score=hr_load,
            data_tier="full", generated_by="test",
        )
        s.add(activity)
        s.flush()
        detail = activity_detail_view(activity, s)
    assert detail["hr_load_score"] == hr_load
    if expected is None:
        assert detail["run_load_gap"] is None
    else:
        assert detail["run_load_gap"]["reading"] == expected
        assert detail["run_load_gap"]["pace_load"] == 50.0
