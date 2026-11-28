"""Session stimulus W3c (decision D3; problem P6c): an HR-anchored planned bout is forecast
on the instrument the executed side will score it with.

- The instrument is the ``ExecutedInstrument`` the profile carries (``resolver_inputs``
  chooses it from the transform's own stale-inclusive set; ``test_executed_instrument.py``
  tests that choice), else the one judged on the profile's own anchors.
- Pace (a run) or power (a ride): W2b's inverse mapping
  (``response.expected.expected_output_fraction``) turns the %LTHR into an expected
  fraction of threshold speed or FTP, then IF².
- HR (no threshold pace or FTP: the executed ladders score on HR) forecasts on W3f's HR
  load model, the very function the executed summary path scores a session with, so one
  hour at a held HR forecasts what it would score, at the resting HR the transform reads.

Production today has no observed HRmax for anyone and a usable LTHR only for one athlete's
bikes, so the no-anchor and no-HRmax paths are the main paths here, not edge cases. The
phase-1 review's P1-02 is the no-anchor one: since W3a made percent targets anchor-free, an
HR bout without an LTHR forecast at its %LTHR squared, as if it were %FTP.
"""

from __future__ import annotations

import pytest

from traen.analytics.forecast.estimator import estimate_bout_tss, estimate_session_tss
from traen.analytics.forecast.models import EXECUTED_INSTRUMENT_KEY, ExecutedInstrument
from traen.analytics.response.expected import expected_output_fraction
from traen.enums import HrLoadModel, SportType
from traen.plan.schema import PlannedSession
from traen.transformers.garmin import (
    RESTING_HR_FALLBACK_RATIO,
    _compute_hr_load_score,
    summary_hr_load_score,
)
from traen.transformers.plan_flattener import flatten_plan


def _session(sport: str, structure: list[dict]) -> PlannedSession:
    return PlannedSession.model_validate(
        {
            "day": "mon",
            "sport": sport,
            "title": "T",
            "purpose": "test",
            "prescription": {
                "description": "test session",
                "general_info": {
                    "title": "T",
                    "purpose": "test",
                    "workout_type": "endurance",
                    "estimated_duration_minutes": 60,
                    "difficulty": 4,
                },
                "session_structure": structure,
            },
        }
    )


def _segment(minutes: float, *, of: str, percent: float | None = None, zone: str | None = None) -> dict:
    intensity: dict = {"of": of}
    if percent is not None:
        intensity["percent"] = percent
    if zone is not None:
        intensity["zone"] = zone
    return {
        "type": "segment",
        "intent": "work",
        "name": "steady",
        "prescription": {"mode": "time", "time_minutes": minutes},
        "targets": {"intensity": intensity},
    }


def _bout(sport: str, minutes: float, **kw):
    (bout,) = flatten_plan(SportType(sport), [_segment(minutes, **kw)])
    return bout


def _reasons(reason: str | None) -> set[str]:
    return set(reason.split(",")) if reason else set()


def _on(anchors: dict, *, run: str = "hr", bike: str = "hr", resting_hr: float | None = None) -> dict:
    """``anchors`` as ``resolver_inputs`` hands them over: with the executed instrument."""
    instrument = ExecutedInstrument(run=run, bike=bike, resting_hr=resting_hr)
    return {**anchors, EXECUTED_INSTRUMENT_KEY: instrument}


# ── on HR: the HR load model ─────────────────────────────────────────────────


def test_p6c_an_hr_only_ride_forecasts_what_the_executed_side_scores():
    """P6c's worked case: 80 % of LTHR 170 for an hour, resting HR 50. The executed side
    measures about 42 for it; the forecast read 64 (0.8² × 100). Now it is the HR model."""
    profile = _on({"lthr_bike": 170.0}, resting_hr=50.0)
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    executed = summary_hr_load_score(136.0, 170.0, 50.0, 3600.0)
    assert executed == pytest.approx(41.6, abs=0.1)
    assert tss == pytest.approx(executed, abs=0.05)
    assert tss != pytest.approx(64.0, abs=1.0)
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)
    assert "anchor_unusable" not in _reasons(reason)


def test_the_hr_model_forecast_matches_the_stream_path_for_a_held_hr():
    """A steady HR held for the bout: the stream scorer, second by second, agrees."""
    profile = _on({"lthr_bike": 160.0}, resting_hr=55.0)
    tss, _ = estimate_bout_tss(_bout("bike", 45, of="lthr_bike", percent=85), profile, {}, "bike")
    executed = _compute_hr_load_score([136] * 2700, 160, 55)
    assert tss == pytest.approx(executed, abs=0.15)


def test_without_a_resting_hr_the_forecast_takes_the_executed_sides_own_fallback():
    profile = {"lthr_bike": 170.0}
    tss, _ = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    executed = summary_hr_load_score(136.0, 170.0, int(170 * RESTING_HR_FALLBACK_RATIO), 3600.0)
    assert tss == pytest.approx(executed, abs=0.15)


def test_main_path_no_anchor_at_all_an_hr_ride_forecasts_on_the_named_variant_anchor_free():
    """P1-02: no LTHR, no FTP, no HRmax — production's main path. The bout forecasts on
    trimp_lthr, which needs only the fraction of LTHR (resting HR at the executed side's
    fallback ratio), marked anchor_unusable; never the %LTHR squared."""
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), {}, {}, "bike")
    executed_at_any_lthr = summary_hr_load_score(0.8 * 150.0, 150.0, 150.0 * RESTING_HR_FALLBACK_RATIO, 3600.0)
    assert tss == pytest.approx(executed_at_any_lthr, abs=0.05)
    assert tss != pytest.approx(64.0, abs=1.0)
    assert {"anchor_unusable", f"hr_load_{HrLoadModel.TRIMP_LTHR.value}"} <= _reasons(reason)


def test_an_observed_resting_hr_without_an_lthr_cannot_be_placed():
    """The variant reads resting HR as a fraction of LTHR; with no LTHR in the planning
    profile there is nothing to place an observed 50 against (a stale LTHR never enters
    the arithmetic), so the bout stays at the fallback ratio."""
    bout = _bout("bike", 60, of="lthr_bike", percent=80)
    with_rest, _ = estimate_bout_tss(bout, _on({}, resting_hr=50.0), {}, "bike")
    without, _ = estimate_bout_tss(bout, {}, {}, "bike")
    assert with_rest == without


def test_main_path_no_observed_hrmax_names_the_lthr_variant():
    profile = _on({"lthr_bike": 170.0}, resting_hr=50.0)
    _, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=75), profile, {}, "bike")
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)
    assert not any("hrmax" in r for r in _reasons(reason))


def test_an_observed_hrmax_forecasts_on_the_published_convention():
    profile = _on({"lthr_bike": 170.0, "max_hr_bike": 190.0}, resting_hr=50.0)
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    executed = summary_hr_load_score(
        136.0, 170.0, 50.0, 3600.0, model=HrLoadModel.TRIMP_HRMAX_MEN, hr_max=190.0
    )
    assert tss == pytest.approx(executed, abs=0.05)
    assert f"hr_load_{HrLoadModel.TRIMP_HRMAX_MEN.value}" in _reasons(reason)


def test_an_hrmax_without_an_lthr_cannot_be_placed_and_stays_on_the_variant():
    profile = {"max_hr_bike": 190.0}
    _, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)


def test_an_hr_zone_bout_on_an_hr_only_ride_reads_the_hr_model_at_its_zone_fraction():
    from traen.intensity_resolver import IntensityTarget, intensity_fraction

    profile = _on({"lthr_bike": 170.0}, resting_hr=50.0)
    p = intensity_fraction(IntensityTarget(zone="Z2", of="lthr_bike"), profile, {})
    tss, _ = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", zone="Z2"), profile, {}, "bike")
    assert tss == pytest.approx(summary_hr_load_score(p * 170.0, 170.0, 50.0, 3600.0), abs=0.05)


# ── a ride with power and a run on pace: the inverse mapping, then IF² ─────


def test_a_ride_with_power_forecasts_on_the_inverse_mapping():
    profile = {"ftp": 250.0, "lthr_bike": 170.0}
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    fraction = expected_output_fraction("bike", 0.80)
    assert fraction is not None and fraction < 0.80
    assert tss == pytest.approx(fraction**2 * 100.0, abs=0.05)
    assert "hr_mapped_to_power" in _reasons(reason)
    assert "anchor_unusable" not in _reasons(reason)


def test_a_ride_with_power_but_no_lthr_still_maps_anchor_free():
    profile = {"ftp": 250.0}
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="lthr_bike", percent=80), profile, {}, "bike")
    assert tss == pytest.approx(expected_output_fraction("bike", 0.80) ** 2 * 100.0, abs=0.05)
    assert {"anchor_unusable", "hr_mapped_to_power"} <= _reasons(reason)


@pytest.mark.parametrize("anchors", [{}, {"lthr_run": 165.0}, {"lthr_run": 165.0, "threshold_speed": 4.0}])
def test_a_run_scored_on_pace_forecasts_on_the_inverse_mapping(anchors):
    """D3: a run whose executed side has a threshold pace (fresh or stale-admitted) is
    scored pace-first, so an HR-anchored run bout forecasts at its expected fraction of
    threshold speed, squared — whatever the planning profile itself holds."""
    profile = _on(anchors, run="pace")
    tss, reason = estimate_bout_tss(_bout("run", 60, of="lthr_run", percent=85), profile, {}, "run")
    fraction = expected_output_fraction("run", 0.85)
    assert fraction is not None
    assert tss == pytest.approx(fraction**2 * 100.0, abs=0.05)
    assert tss != pytest.approx(0.85**2 * 100.0, abs=0.5)
    assert "hr_mapped_to_pace" in _reasons(reason)
    assert ("anchor_unusable" in _reasons(reason)) == ("lthr_run" not in anchors)


def test_a_run_scored_on_hr_forecasts_on_the_hr_model():
    """No threshold pace in any pass: the executed run ladder scores on HR, so the bout
    forecasts on the HR load model, at the observed resting HR."""
    profile = _on({"lthr_run": 170.0}, run="hr", resting_hr=50.0)
    tss, reason = estimate_bout_tss(_bout("run", 60, of="lthr_run", percent=80), profile, {}, "run")
    assert tss == pytest.approx(summary_hr_load_score(136.0, 170.0, 50.0, 3600.0), abs=0.05)
    assert f"hr_load_{HrLoadModel.TRIMP_LTHR.value}" in _reasons(reason)


@pytest.mark.parametrize(("anchors", "token"), [
    ({"lthr_run": 165.0, "threshold_speed": 4.0}, "hr_mapped_to_pace"),
    ({"lthr_run": 165.0}, f"hr_load_{HrLoadModel.TRIMP_LTHR.value}"),
])
def test_a_hand_built_profile_is_judged_on_its_own_anchors(anchors, token):
    """A profile that did not come from ``resolver_inputs`` carries no instrument: the
    choice is made on its own anchors, by the same rule."""
    _, reason = estimate_bout_tss(_bout("run", 60, of="lthr_run", percent=85), anchors, {}, "run")
    assert token in _reasons(reason)


def test_an_hr_zone_run_bout_maps_the_zones_hr_fraction():
    from traen.intensity_resolver import IntensityTarget, intensity_fraction

    p = intensity_fraction(IntensityTarget(zone="Z2", of="lthr_run"), {}, {})
    tss, _ = estimate_bout_tss(_bout("run", 40, of="lthr_run", zone="Z2"), _on({}, run="pace"), {}, "run")
    assert tss == pytest.approx(40 / 60 * expected_output_fraction("run", p) ** 2 * 100.0, abs=0.05)


# ── what does not change ────────────────────────────────────────────────────


def test_power_and_pace_bouts_are_untouched():
    tss, reason = estimate_bout_tss(_bout("bike", 60, of="ftp", percent=80), {"ftp": 250.0}, {}, "bike")
    assert tss == pytest.approx(64.0, abs=0.05) and reason is None
    tss, reason = estimate_bout_tss(
        _bout("run", 60, of="threshold_pace", percent=80), {"threshold_speed": 4.0}, {}, "run"
    )
    assert tss == pytest.approx(64.0, abs=0.05) and reason is None


def test_a_session_names_the_instrument_and_reads_low_confidence():
    session = _session(
        "bike",
        [_segment(30, of="ftp", percent=70), _segment(30, of="lthr_bike", percent=80)],
    )
    est = estimate_session_tss(session, _on({"lthr_bike": 170.0, "ftp": 250.0}, bike="power", resting_hr=50.0), {})
    mapped = 0.5 * expected_output_fraction("bike", 0.80) ** 2 * 100.0
    assert est.tss == pytest.approx(0.5 * 0.7**2 * 100.0 + mapped, abs=0.1)
    assert est.confidence == "low"
    assert "hr_mapped_to_power" in _reasons(est.reason)

    hr_only = estimate_session_tss(session, _on({"lthr_bike": 170.0}, resting_hr=50.0), {})
    assert {"anchor_unusable", f"hr_load_{HrLoadModel.TRIMP_LTHR.value}"} <= _reasons(hr_only.reason)
