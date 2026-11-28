"""Session stimulus W3c, continued (the design session's ruling on W3c's two questions):
an HR-anchored planned bout forecasts on the instrument the executed side will score it
with, judged the way the executed side judges it, and on the resting HR it would use.

- The instrument is chosen from the sync transform's own anchor set,
  ``build_threshold_dict(include_stale=True)``, as of the day the reader runs: a threshold
  pace (or an FTP), fresh or stale-admitted, means the inverse mapping, then IF²; none
  means W3f's HR load model. Only that CHOICE reads the stale pass: no stale value
  reaches a target, an export or the analysis.
- Resting HR has one reader, ``wellness_view.observed_resting_hr``, shared by the
  transform (``SyncService._get_athlete_metrics``) and ``zones_view.resolver_inputs``.

Direct ThresholdAnchorCandidate inserts below are sanctioned test seeding only; every read
goes through the selection pipeline. The dates are fixed and every read passes its own
``as_of``, so nothing here depends on the clock.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.forecast.estimator import estimate_bout_tss, estimate_session_tss
from traen.analytics.forecast.models import EXECUTED_INSTRUMENT_KEY, ExecutedInstrument, anchors_only
from traen.analytics.prescription.analysis import analyse_session
from traen.analytics.response.expected import expected_output_fraction
from traen.analytics.wellness_view import observed_resting_hr
from traen.analytics.zones_view import (
    build_threshold_dict,
    resolver_inputs,
)
from traen.db.models import (
    METRIC_ATTRIBUTES,
    AnchorId,
    AnchorSport,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.enums import HrLoadModel, SportType
from traen.intensity_resolver import IntensityTarget, resolve
from traen.plan.schema import PlannedSession
from traen.sync.service import SyncService
from traen.transformers.garmin import summary_hr_load_score
from traen.transformers.plan_flattener import flatten_plan

AS_OF = date(2026, 6, 15)
FRESH = AS_OF - timedelta(days=10)
STALE = AS_OF - timedelta(days=130)  # threshold bands: fresh <= 42, aging <= 98, stale <= 168


def _anchor(session, sport, anchor_id, value, unit, source_date):
    add_candidate(session, sport, anchor_id, value, unit, source_date)
    session.flush()


def _resting(session, day: date, value: float | None, status: WellnessStatus = WellnessStatus.OBSERVED):
    unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[WellnessMetric.RESTING_HR]
    session.add(
        WellnessObservation(
            date=day,
            metric=WellnessMetric.RESTING_HR,
            value=value,
            unit=unit,
            status=status,
            source_kind=source_kind,
            evidence_tier=evidence_tier,
            quality={"confidence": "high"},
            source_endpoint="test",
        )
    )
    session.flush()


def _bout(sport: str, minutes: float, of: str, percent: float):
    (bout,) = flatten_plan(
        SportType(sport),
        [{
            "type": "segment",
            "intent": "work",
            "name": "steady",
            "prescription": {"mode": "time", "time_minutes": minutes},
            "targets": {"intensity": {"of": of, "percent": percent}},
        }],
    )
    return bout


def _reasons(reason: str | None) -> set[str]:
    return set(reason.split(",")) if reason else set()


# ── the choice: the transform's set, fresh or stale-admitted ────────────────


def test_a_stale_admitted_pace_the_planning_profile_lacks_forecasts_runs_on_pace(db_session):
    """Athlete 76847583's shape: no usable pace in the planning profile, yet its executed
    runs score pace-first on a stale-admitted pace. Its HR-anchored runs forecast on pace."""
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", STALE)
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm", FRESH)

    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)
    assert "threshold_speed" not in profile, "the planning profile has no usable pace"
    assert build_threshold_dict(db_session, as_of=AS_OF, include_stale=True)["threshold_speed"] == 4.0
    assert profile[EXECUTED_INSTRUMENT_KEY].run == "pace"

    tss, reason = estimate_bout_tss(_bout("run", 60, "lthr_run", 85), profile, zone_sets, "run")
    fraction = expected_output_fraction("run", 0.85, zone_sets)
    assert fraction is not None
    assert tss == pytest.approx(fraction**2 * 100.0, abs=0.05)
    assert "hr_mapped_to_pace" in _reasons(reason)


def test_an_athlete_with_no_pace_at_all_forecasts_runs_on_the_hr_model(db_session):
    """Athlete e17b5e96's shape: no threshold pace in any pass, so its runs score on HR,
    and their HR-anchored bouts forecast on the HR model, at the observed resting HR."""
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm", FRESH)
    _resting(db_session, AS_OF - timedelta(days=2), 50.0)

    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)
    assert profile[EXECUTED_INSTRUMENT_KEY].run == "hr"

    tss, reason = estimate_bout_tss(_bout("run", 60, "lthr_run", 80), profile, zone_sets, "run")
    assert tss == pytest.approx(summary_hr_load_score(136.0, 170.0, 50.0, 3600.0), abs=0.05)
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)
    assert "hr_mapped_to_pace" not in _reasons(reason)


@pytest.mark.parametrize(("seeded_on", "expected"), [(FRESH, "power"), (STALE, "power"), (None, "hr")])
def test_a_ride_reads_power_on_a_fresh_or_stale_ftp_and_hr_without_one(db_session, seeded_on, expected):
    if seeded_on is not None:
        _anchor(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", seeded_on)
    profile, _ = resolver_inputs(db_session, as_of=AS_OF)
    assert profile[EXECUTED_INSTRUMENT_KEY].bike == expected


def test_the_choice_is_the_one_build_threshold_dict_include_stale_makes(db_session):
    """resolver_inputs shares its two pipeline passes rather than running a third: the
    choice and the profile must still be exactly the two public answers."""
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", STALE)
    _anchor(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", FRESH)
    profile, _ = resolver_inputs(db_session, as_of=AS_OF)
    default = build_threshold_dict(db_session, as_of=AS_OF)
    transform_set = build_threshold_dict(db_session, as_of=AS_OF, include_stale=True)
    assert anchors_only(profile) == {k: v for k, v in default.items() if v is not None}
    assert profile[EXECUTED_INSTRUMENT_KEY] == ExecutedInstrument.judged_on(transform_set)


# ── no stale value reaches a target, an export, the analysis or the arithmetic ──


def test_exporters_targets_and_the_analysis_read_no_stale_value(db_session):
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", STALE)
    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)

    # The exporters' read, and the profile every target and the analysis resolve against.
    assert build_threshold_dict(db_session, as_of=AS_OF)["threshold_speed"] is None
    assert "threshold_speed" not in profile
    # The choice carries no anchor value at all. (``hr_load_inputs`` is the HR load's
    # weighting input, the stored profile entry: no anchor, and never serialised.)
    assert set(ExecutedInstrument.model_fields) == {
        "run", "bike", "resting_hr", "resting_hr_observed_on", "hr_load_inputs"
    }
    # A device target cannot resolve a pace from it.
    with pytest.raises(ValueError):
        resolve(IntensityTarget(percent=90, of="threshold_pace"), profile, zone_sets)

    session = PlannedSession.model_validate({
        "day": "mon", "sport": "run", "title": "T", "purpose": "test",
        "prescription": {
            "description": "test session",
            "general_info": {"title": "T", "purpose": "test", "workout_type": "easy",
                             "estimated_duration_minutes": 60, "difficulty": 4},
            "session_structure": [{
                "type": "segment", "intent": "work", "name": "steady",
                "prescription": {"mode": "distance", "distance_meters": 8000.0},
                "targets": {"intensity": {"of": "threshold_pace", "percent": 90}},
            }],
        },
    })
    # The analysis and the forecast still find no pace: a pace distance bout cannot be
    # timed, so the analysis leaves it unresolved and the forecast reads low.
    assert analyse_session(session, profile, zone_sets).resolution != "clean"
    assert estimate_session_tss(session, profile, zone_sets).confidence == "low"


def test_a_dashboard_completion_is_costed_as_the_forecast_costs_the_session(db_session):
    """The completion's frozen load (``sync/manual._planned_load``) is the planned session's
    forecast on the one anchor snapshot (the phase-4 review, P4-04). An HR-anchored ride by
    an athlete whose only FTP is stale-admitted is costed on the mapped power, as it is
    forecast everywhere else, not on the HR model the targeting pass alone would pick."""
    from traen.sync.manual import _planned_load

    _anchor(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", STALE)
    _anchor(db_session, AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 160.0, "bpm", FRESH)
    ride = PlannedSession.model_validate({
        "day": "mon", "sport": "bike", "title": "T", "purpose": "test",
        "prescription": {
            "description": "test session",
            "general_info": {"title": "T", "purpose": "test", "workout_type": "endurance",
                             "estimated_duration_minutes": 60, "difficulty": 4},
            "session_structure": [{
                "type": "segment", "intent": "work", "name": "steady",
                "prescription": {"mode": "time", "time_minutes": 60},
                "targets": {"intensity": {"of": "lthr_bike", "percent": 80}},
            }],
        },
    })
    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)
    forecast = estimate_session_tss(ride, profile, zone_sets)
    assert "hr_mapped_to_power" in _reasons(forecast.reason)
    assert _planned_load(db_session, ride, AS_OF) == round(forecast.tss, 1)
    # What the completion read before: the targeting pass's own choice, the HR model.
    targeting = {k: v for k, v in build_threshold_dict(db_session, as_of=AS_OF).items() if v is not None}
    assert "hr_mapped_to_power" not in _reasons(estimate_session_tss(ride, targeting, zone_sets).reason)


@pytest.mark.parametrize("stale_speed", [4.0, 3.2])
def test_the_stale_value_never_enters_the_forecast_arithmetic(db_session, stale_speed):
    """Only the CHOICE reads the stale pass: whatever the stale pace, the HR-anchored run
    forecasts the same, because the IF comes from fractions."""
    _anchor(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, stale_speed, "m/s", STALE)
    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)
    tss, _ = estimate_bout_tss(_bout("run", 45, "lthr_run", 88), profile, zone_sets, "run")
    assert tss == pytest.approx(0.75 * expected_output_fraction("run", 0.88, zone_sets) ** 2 * 100.0, abs=1e-9)


# ── resting HR: one reader for both sides ───────────────────────────────────


def test_p6c_with_a_real_resting_hr_of_50_reads_41_6_on_both_sides(db_session):
    """P6c: 80 % of LTHR 170 for an hour on a ride with no power meter, resting HR 50.
    The transform's profile and the forecast's read the same resting HR, so both read 41.6
    (the forecast read 27.8 on the 0.5 x LTHR fallback before resting HR was shared)."""
    _anchor(db_session, AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 170.0, "bpm", FRESH)
    _resting(db_session, AS_OF - timedelta(days=1), 50.0)

    metrics = SyncService(db_session)._get_athlete_metrics(as_of=AS_OF)
    executed = summary_hr_load_score(0.8 * metrics["lthr_bike"], metrics["lthr_bike"], metrics["resting_hr"], 3600.0)

    profile, zone_sets = resolver_inputs(db_session, as_of=AS_OF)
    planned, reason = estimate_bout_tss(_bout("bike", 60, "lthr_bike", 80), profile, zone_sets, "bike")

    assert metrics["resting_hr"] == 50
    assert profile[EXECUTED_INSTRUMENT_KEY].resting_hr == 50.0
    assert profile[EXECUTED_INSTRUMENT_KEY].resting_hr_observed_on == AS_OF - timedelta(days=1)
    assert executed == pytest.approx(41.6, abs=0.05)
    assert planned == pytest.approx(41.6, abs=0.05)
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)


def _old_transform_resting_hr(db, as_of: date) -> int | None:
    """``SyncService._resting_hr`` as it stood before the move, verbatim in its query."""
    observed = select(WellnessObservation.value).where(
        WellnessObservation.metric == WellnessMetric.RESTING_HR,
        WellnessObservation.status == WellnessStatus.OBSERVED,
    )
    rhr = db.execute(
        observed.where(WellnessObservation.date <= as_of).order_by(WellnessObservation.date.desc()).limit(1)
    ).scalar_one_or_none()
    if rhr is None:
        rhr = db.execute(observed.order_by(WellnessObservation.date.asc()).limit(1)).scalar_one_or_none()
    return int(rhr) if rhr is not None else None


def test_the_transforms_resting_hr_is_unchanged_by_the_move(db_session):
    days = [AS_OF - timedelta(days=d) for d in (0, 1, 5, 30, 31, 60, 200)]
    assert SyncService(db_session)._get_athlete_metrics(as_of=AS_OF).get("resting_hr") is None
    assert observed_resting_hr(db_session, AS_OF) is None

    _resting(db_session, AS_OF - timedelta(days=30), 52.4)
    _resting(db_session, AS_OF - timedelta(days=5), 48.0)
    _resting(db_session, AS_OF - timedelta(days=1), 70.0, status=WellnessStatus.MISSING_VENDOR_GAP)
    _resting(db_session, AS_OF + timedelta(days=3), 46.0)

    for day in days:
        expected = _old_transform_resting_hr(db_session, day)
        assert SyncService(db_session)._get_athlete_metrics(as_of=day).get("resting_hr") == expected, day
        shared = observed_resting_hr(db_session, day)
        assert (shared.value if shared else None) == expected, day
    # A stored 52.4: the transform has always scored the whole bpm, and the forecast now
    # reads that same number rather than the stored one (the phase-4 review, P4-03).
    thirty = AS_OF - timedelta(days=30)
    assert SyncService(db_session)._get_athlete_metrics(as_of=thirty)["resting_hr"] == 52
    assert observed_resting_hr(db_session, thirty).value == 52.0
    assert resolver_inputs(db_session, as_of=thirty)[0][EXECUTED_INSTRUMENT_KEY].resting_hr == 52.0
    # The cases the loop walks: the latest observed on or before the day (never a
    # non-observed row), and the earliest one for a day before every observation.
    assert observed_resting_hr(db_session, AS_OF).value == 48.0
    assert observed_resting_hr(db_session, AS_OF - timedelta(days=200)).observed_on == AS_OF - timedelta(days=30)


def test_a_planned_session_reads_resting_hr_as_of_today(db_session, monkeypatch):
    """With no ``as_of`` the read is the athlete's today, and the resting HR is today's."""
    import traen.analytics.zones_view as zv

    monkeypatch.setattr(zv, "athlete_today", lambda: AS_OF)
    _resting(db_session, AS_OF - timedelta(days=3), 51.0)
    _resting(db_session, AS_OF + timedelta(days=3), 44.0)
    profile, _ = resolver_inputs(db_session)
    assert profile[EXECUTED_INSTRUMENT_KEY].resting_hr == 51.0
    later, _ = resolver_inputs(db_session, as_of=datetime(2026, 6, 18, 12))  # an instant reads its day
    assert later[EXECUTED_INSTRUMENT_KEY].resting_hr == 44.0
