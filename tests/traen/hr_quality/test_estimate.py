"""The estimate: heart rate from the same recording's own output, or a refusal (WP47 PR 1, item 3).

Heart rate is fitted against output on the recording's clean steady seconds, the output lagged by the
first-order time constant (about 58 s, E-S63); over a start stretch the estimate rises from the first reading
toward the predicted level. On made-up recordings whose heart follows that model, the estimate lands within
:data:`TOLERANCE_BPM` of the heart that was hidden. It refuses every case the science review rules out.
"""

from __future__ import annotations

import pytest

from tests.traen.hr_quality import series_factory as sf

#: The stated tolerance on a made-up recording whose heart follows the model (mean absolute error, bpm).
TOLERANCE_BPM = 3.0


def _series(fit, sport="bike"):
    from traen.enums import SportType
    from traen.hr_quality.series import series_from_fit

    return series_from_fit(fit, SportType(sport))


def _fit(series, start, end, **kw):
    from traen.hr_quality.estimate import fit_estimate

    kw.setdefault("structure", "continuous")
    return fit_estimate(series, start_s=start, end_s=end, **kw)


def test_the_estimate_lands_within_the_tolerance_of_the_hidden_heart():
    from traen.hr_quality.estimate import EstimateParams, estimate_values

    power, device, true = sf.dry_strap_start(plateau_end=780)
    series = _series(sf.recording(power, hr=device))
    params = _fit(series, 0, 780)
    assert isinstance(params, EstimateParams)
    assert params.output_channel == "power"
    assert params.tau_s == pytest.approx(57.6)
    values = estimate_values(params, series.output)
    assert len(values) == 780
    errors = [abs(values[t] - true[t]) for t in range(780)]
    assert sum(errors) / len(errors) <= TOLERANCE_BPM
    # the start ramp: it begins low and rises toward the level, never above the device's first reading
    assert values[0] < values[400]


def test_the_estimate_is_deterministic_and_stores_only_parameters():
    from traen.hr_quality.estimate import estimate_values

    power, device, _true = sf.dry_strap_start()
    series = _series(sf.recording(power, hr=device))
    params = _fit(series, 0, 780)
    again = type(params).model_validate(params.model_dump(mode="json"))
    assert estimate_values(again, series.output) == estimate_values(params, series.output)


@pytest.mark.parametrize(
    "case, reason",
    [
        ("intervals", "intervals"),
        ("short_reference", "too_little_reference"),
        ("no_output", "no_output"),
        ("away_from_start", "not_at_start"),
        ("far_reference", "reference_too_far"),
        ("low_reading", "low_reading"),
        ("swim", "swim"),
    ],
)
def test_the_estimate_refuses(case, reason):
    from traen.hr_quality.estimate import EstimateRefusal

    power, device, _true = sf.dry_strap_start(seconds=2700, plateau_end=780)
    sport, start, end, kw = "bike", 0, 780, {}
    if case == "intervals":
        kw["structure"] = "intervals"
    elif case == "short_reference":
        power, device = power[:1100], device[:1100]  # five minutes of reference after the stretch
    elif case == "no_output":
        power = [None] * len(power)
    elif case == "away_from_start":
        start, end = 1500, 1800
    elif case == "far_reference":
        # after the stretch the output differs for 35 minutes; the same output comes back only after that
        power = power[:780] + [170.0 + sf.power_wobble(t) for t in range(2100)] + power[780:1800]
        device = device[:780] + sf.physiological_hr(power)[780:]
    elif case == "low_reading":
        kw["low_reading"] = True
    elif case == "swim":
        sport = "swim"
    series = _series(sf.recording(power, hr=device, sport="swimming" if sport == "swim" else "cycling"), sport)
    refusal = _fit(series, start, end, **kw)
    assert isinstance(refusal, EstimateRefusal)
    assert refusal.reason.value == reason


# --- the drift-aware estimate (WP47 PR 2, part 1; the science reviewer's form) ---------------------------


def _drifting_ride(bpm_per_min: float, *, seconds: int = 3600, plateau_end: int = 780, from_s: int = 600):
    """A dry-strap start on a heart that drifts by ``bpm_per_min`` from ``from_s`` on. Returns
    ``(series, true heart rate)``."""
    power = sf.steady_power(seconds)
    true = sf.drifting(sf.physiological_hr(power), bpm_per_min=bpm_per_min, from_s=from_s)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(true)]
    device = sf.with_artefact(ragged, 0, plateau_end, lambda t: 23.0 + (t * 5) % 9 - 4)
    return _series(sf.recording(power, hr=device)), true


def test_the_drift_aware_estimate_reads_the_level_at_the_references_start():
    from traen.hr_quality.estimate import DriftEstimateParams, estimate_values, fit_drift_estimate

    series, true = _drifting_ride(0.25)
    first = _fit(series, 0, 780)
    drift = fit_drift_estimate(series, start_s=0, end_s=780, structure="continuous")
    assert isinstance(drift, DriftEstimateParams) and not drift.flat
    assert drift.drift_bpm_per_min == pytest.approx(0.25, abs=0.06)
    assert drift.drift_from_s == drift.t_ref_s > 780  # the first reference second, after the stretch
    assert drift.drift_ci_bpm_per_min <= 0.3
    bias = lambda values: sum(values[t] - true[t] for t in range(180, 780)) / 600  # noqa: E731
    level_first = estimate_values(first.model_copy(update={"ramp_from_bpm": None}), series.output)
    level_drift = estimate_values(drift.model_copy(update={"ramp_from_bpm": None}), series.output)
    assert bias(level_first) > 3.0  # the first method reads the later, drifted reference: high
    assert abs(bias(level_drift)) < bias(level_first) / 2
    # no extrapolation back into the stretch: at a steady output the level is flat over it
    assert max(level_drift[180:]) - min(level_drift[180:]) < 1.0


def test_the_drift_aware_estimate_refuses_a_negative_drift():
    from traen.hr_quality.estimate import EstimateRefusal, fit_drift_estimate

    series, _true = _drifting_ride(-0.25)
    refusal = fit_drift_estimate(series, start_s=0, end_s=780, structure="continuous")
    assert isinstance(refusal, EstimateRefusal)
    assert (refusal.reason.value, refusal.fallback_method.value) == ("drift_negative", "no_reading")


def _falls_back_to_the_first_method(series):
    from traen.hr_quality.estimate import DriftEstimateParams, estimate_values, fit_drift_estimate

    drift = fit_drift_estimate(series, start_s=0, end_s=780, structure="continuous")
    first = _fit(series, 0, 780)
    assert isinstance(drift, DriftEstimateParams)
    assert drift.flat and drift.drift_bpm_per_min == 0.0
    assert (drift.intercept, drift.slope, drift.ramp_from_bpm) == (first.intercept, first.slope, first.ramp_from_bpm)
    assert estimate_values(drift, series.output) == pytest.approx(estimate_values(first, series.output))
    return drift


def test_the_drift_aware_estimate_falls_back_on_a_drift_it_cannot_pin_down():
    """A slow swing of the heart over the reference, on top of a small drift, leaves the fitted drift positive
    but its interval wider than the reviewer's +/-0.3 bpm per minute: noise, not drift. It falls back to the
    first method's form ("drift-aware (flat)") instead of refusing (the science post-review of #814)."""
    import math

    power = sf.steady_power(2700)
    base = sf.drifting(sf.physiological_hr(power), bpm_per_min=0.25, from_s=0)
    swing = [h + sf.hr_wobble(t) + 15.0 * math.sin(2 * math.pi * t / 1200) for t, h in enumerate(base)]
    device = sf.with_artefact(swing, 0, 780, lambda t: 30.0)
    drift = _falls_back_to_the_first_method(_series(sf.recording(power, hr=device)))
    assert drift.drift_fitted_bpm_per_min > 0 and drift.drift_ci_bpm_per_min > 0.3


def test_the_drift_aware_estimate_falls_back_on_a_flat_drift():
    """No drift: the fitted slope is noise around 0, its interval contains 0, and it falls back rather than
    refusing, so a steady ride is not dropped from the comparison."""
    power, device, _true = sf.dry_strap_start(seconds=3600, plateau_end=780)
    drift = _falls_back_to_the_first_method(_series(sf.recording(power, hr=device)))
    assert abs(drift.drift_fitted_bpm_per_min) <= drift.drift_ci_bpm_per_min


def test_the_drift_aware_estimate_refuses_what_the_first_method_refuses():
    from traen.hr_quality.estimate import EstimateRefusal, fit_drift_estimate

    series, _true = _drifting_ride(0.25)
    refusal = fit_drift_estimate(series, start_s=0, end_s=780, structure="intervals")
    assert isinstance(refusal, EstimateRefusal) and refusal.reason.value == "intervals"


def test_the_fifteen_minute_variant_is_a_sensitivity_and_never_a_method():
    from traen.hr_quality.config import DRIFT_KNOT_S
    from traen.hr_quality.estimate import fit_drift_variant
    from traen.hr_quality.layer import CorrectionMethod, HrCorrectionSpec

    series, _true = _drifting_ride(0.25)
    variant = fit_drift_variant(series, start_s=0, end_s=780)
    assert variant.drift_from_s == DRIFT_KNOT_S == 15 * 60
    assert [m.value for m in CorrectionMethod] == ["estimate_same_output", "estimate_drift_aware", "no_reading"]
    with pytest.raises(ValueError):
        HrCorrectionSpec(start_s=0, end_s=780, method=CorrectionMethod.ESTIMATE_DRIFT_AWARE, params=variant)


def test_the_drift_aware_parameters_go_with_their_method_only():
    from traen.hr_quality.estimate import fit_drift_estimate
    from traen.hr_quality.layer import CorrectionMethod, HrCorrectionSpec

    series, _true = _drifting_ride(0.25)
    drift = fit_drift_estimate(series, start_s=0, end_s=780, structure="continuous")
    first = _fit(series, 0, 780)
    HrCorrectionSpec(start_s=0, end_s=780, method=CorrectionMethod.ESTIMATE_DRIFT_AWARE, params=drift)
    with pytest.raises(ValueError):
        HrCorrectionSpec(start_s=0, end_s=780, method=CorrectionMethod.ESTIMATE_SAME_OUTPUT, params=drift)
    with pytest.raises(ValueError):
        HrCorrectionSpec(start_s=0, end_s=780, method=CorrectionMethod.ESTIMATE_DRIFT_AWARE, params=first)


def test_the_refusal_names_the_method_that_remains():
    from traen.hr_quality.estimate import EstimateRefusal

    power, device, _true = sf.dry_strap_start()
    refusal = _fit(_series(sf.recording(power, hr=device)), 0, 780, structure="intervals")
    assert isinstance(refusal, EstimateRefusal)
    assert refusal.fallback_method.value == "no_reading"
