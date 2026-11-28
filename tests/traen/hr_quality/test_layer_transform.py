"""A correction is a layer over the recording, laid at the transform (WP47 PR 1, item 4).

The transform reads the device's heart rate with the active corrections laid over it, each second measured,
estimated or without a reading. Exactly the allowed figures change (the heart-rate load, zone minutes, the
average); the measured-only figures follow the rules (maximum, decoupling, efficiency, lap and bout heart
rates); pace and power figures are identical; and without a correction the transform is what it was, by
construction. Pure: the transformer over made-up recordings, no database.
"""

from __future__ import annotations

import copy

import pytest

from tests.traen.hr_quality import series_factory as sf

METRICS = {"lthr_bike": 162, "lthr_run": 168, "resting_hr": 52, "ftp": 290, "threshold_speed": 3.9}
#: The fields that may change when a heart-rate stretch is estimated or withheld (item 4).
ALLOWED = {
    "hr_load_score",
    "hr_load_model",
    "load_score",
    "load_basis",
    "intensity_ratio",
    "zone_distribution",
    "hr_pace_decoupling",
    "splits",
    "interval_analysis",
    "stream_payload",
    "anomalies",
    "hr_layer",
    # only its `decoupling_basis`, which travels beside the decoupling and leaves with it
    "session_intent",
}
#: Pace and power figures, and the device's own summary: never change.
NEVER = {
    "avg_hr",
    "max_hr",
    "avg_power",
    "weighted_power",
    "avg_pace",
    "distance_km",
    "duration_minutes",
    "peak_power_5s",
    "peak_power_1min",
    "peak_power_5min",
    "peak_power_20min",
    "peak_efforts",
    "intensity_histogram",
    "power_zone_distribution",
}


def _listing(seconds: int, sport: str = "cycling") -> dict:
    key = "cycling" if sport == "cycling" else "running"
    return {
        "activityId": 7300000001,
        "activityName": "Made-up session",
        "startTimeGMT": "2026-02-03 07:15:00",
        "activityType": {"typeKey": key},
        "duration": float(seconds),
        "distance": seconds * (8.4 if sport == "cycling" else 3.1),
        "averageHR": 139.0,
        "maxHR": 171.0,
    }


def _transform(fit, *, corrections=None, sport="cycling", metrics=METRICS, rpe=None):
    from traen.hr_quality.layer import HrLayerInput
    from traen.transformers.garmin import GarminTransformer

    layer = None if corrections is None else HrLayerInput(corrections=corrections, reported_rpe=rpe)
    return GarminTransformer().transform(
        _listing(len(fit.records), sport), dict(metrics), copy.deepcopy(fit), hr_layer=layer
    )


def _fields(result) -> dict:
    return {name: sf.json_safe(getattr(result, name)) for name in result.__dataclass_fields__}


def _estimate(fit, start, end, sport="bike"):
    from traen.enums import SportType
    from traen.hr_quality.estimate import fit_estimate
    from traen.hr_quality.layer import CorrectionMethod, HrCorrectionSpec
    from traen.hr_quality.series import series_from_fit

    params = fit_estimate(series_from_fit(fit, SportType(sport)), start_s=start, end_s=end, structure="continuous")
    return HrCorrectionSpec(start_s=start, end_s=end, method=CorrectionMethod.ESTIMATE_SAME_OUTPUT, params=params)


def _withheld(start, end):
    from traen.hr_quality.layer import CorrectionMethod, HrCorrectionSpec

    return HrCorrectionSpec(start_s=start, end_s=end, method=CorrectionMethod.NO_READING)


def _plateau_ride(seconds=2700, plateau_end=780):
    power, device, _true = sf.dry_strap_start(seconds=seconds, plateau_end=plateau_end)
    return sf.recording(power, hr=device)


def test_no_correction_and_an_empty_layer_change_nothing():
    fit = _plateau_ride()
    base = _fields(_transform(fit))
    assert _fields(_transform(fit, corrections=[])) == base
    assert base["hr_layer"] is None


def test_an_estimate_changes_only_the_allowed_figures():
    fit = _plateau_ride()
    base = _fields(_transform(fit))
    after = _fields(_transform(fit, corrections=[_estimate(fit, 0, 780)]))
    changed = {name for name in base if base[name] != after[name]}
    assert changed <= ALLOWED, changed - ALLOWED
    assert not changed & NEVER
    assert {"zone_distribution", "hr_layer", "anomalies"} <= changed
    assert "hr_not_measured" in after["anomalies"]


def _capture(monkeypatch, name):
    """Record every call of ``traen.transformers.garmin.<name>`` (args, kwargs), passing it through."""
    from traen.transformers import garmin

    real, calls = getattr(garmin, name), []

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(garmin, name, spy)
    return calls


def test_the_classifier_reads_no_decoupling_on_a_recording_with_a_correction(monkeypatch):
    """The science post-review's must before automatic correction: a label must not rest on the device's
    decoupling (an artefact can make it strongly negative). Under any correction the classifier and its features
    receive None, as a non-continuous session's do; without one they receive the device's figure as before."""
    fit = _plateau_ride(seconds=3600)
    classified, featured = _capture(monkeypatch, "classify_session_knn"), _capture(monkeypatch, "extract_features")
    base = _transform(fit)
    assert base.hr_pace_decoupling is not None
    assert classified[-1][1]["hr_pace_decoupling"] == base.hr_pace_decoupling
    assert featured[-1][1]["hr_pace_decoupling"] == base.hr_pace_decoupling
    _transform(fit, corrections=[_withheld(2400, 2500)])  # away from the start; the label still loses it
    assert classified[-1][1]["hr_pace_decoupling"] is None
    assert featured[-1][1]["hr_pace_decoupling"] is None


def test_a_withheld_stretch_creates_no_bout_on_a_heart_rate_detector(monkeypatch):
    """Withheld seconds reach the heart-rate interval detector as 0 and not observed, as a device dropout does:
    a stretch without a reading in the middle of a steady ride makes no recovery and no new bout."""
    from traen.transformers import garmin

    real, results = garmin.detect_bouts, []

    def spy(*args, **kwargs):
        results.append(real(*args, **kwargs))
        return results[-1]

    monkeypatch.setattr(garmin, "detect_bouts", spy)
    fit = sf.recording(sf.steady_power(3600))
    metrics = {**METRICS, "ftp": None}
    base = _transform(fit, metrics=metrics)
    device = results[0]
    results.clear()
    after = _transform(fit, corrections=[_withheld(1500, 1800)], metrics=metrics)
    withheld = results[0]
    assert withheld.structure == device.structure == "continuous"
    assert len(withheld.work_bouts) == len(device.work_bouts)
    assert after.session_intent["structure"] == base.session_intent["structure"]


def test_the_heart_rate_interval_detector_reads_the_corrected_series(monkeypatch):
    """Where heart rate is the interval detector's metric (no FTP, no threshold pace), it reads the layer:
    estimated seconds as estimated, withheld seconds as no reading. Without a correction, the device's."""
    fit = _plateau_ride()
    metrics = {**METRICS, "ftp": None}
    calls = _capture(monkeypatch, "detect_bouts")
    _transform(fit, metrics=metrics)
    device_stream = calls[0][0][0]
    assert device_stream[:780] == [r.hr for r in fit.records[:780]]
    calls.clear()
    _transform(fit, corrections=[_withheld(0, 780)], metrics=metrics)
    stream, observed = calls[0][0][0], calls[0][1]["observed"]
    assert all(v == 0 for v in stream[:780]) and not any(observed[:780])
    assert stream[780:] == device_stream[780:]
    calls.clear()
    estimate = _estimate(fit, 0, 780)
    _transform(fit, corrections=[estimate], metrics=metrics)
    from traen.hr_quality.estimate import estimate_values

    expected = estimate_values(estimate.params, [float(r.power) for r in fit.records])
    stream = calls[0][0][0]
    assert stream[:780] == pytest.approx(expected) and stream[780:] == device_stream[780:]


def test_the_layer_says_how_many_seconds_were_estimated_and_withheld():
    fit = _plateau_ride()
    estimated = _transform(fit, corrections=[_estimate(fit, 0, 780)]).hr_layer
    assert (estimated["estimated_s"], estimated["no_reading_s"]) == (780, 0)
    withheld = _transform(fit, corrections=[_withheld(0, 780)]).hr_layer
    assert (withheld["estimated_s"], withheld["no_reading_s"]) == (0, 780)


def test_the_estimated_stretch_lowers_zone_minutes_load_and_average():
    fit = _plateau_ride()
    base = _transform(fit, metrics={**METRICS, "ftp": None})  # scored on heart rate: no FTP
    after = _transform(fit, corrections=[_estimate(fit, 0, 780)], metrics={**METRICS, "ftp": None})
    assert after.load_score < base.load_score
    assert after.load_basis == base.load_basis
    high = lambda zones: sum(m for z, m in (zones or {}).items() if z in ("Z4", "Z5", "Z5a", "Z5b", "Z5c"))  # noqa: E731
    assert high(after.zone_distribution) <= high(base.zone_distribution)
    # the same seconds, read on (each zone's minutes are rounded to 0.1)
    assert abs(sum(after.zone_distribution.values()) - sum(base.zone_distribution.values())) <= 0.3
    assert after.hr_layer["avg_hr"] < sum(r.hr for r in fit.records) / len(fit.records)


def test_the_maximum_is_measured_only_and_the_device_summary_stays_as_sent():
    fit = _plateau_ride()
    after = _transform(fit, corrections=[_estimate(fit, 0, 780)])
    assert after.hr_layer["measured_max_hr"] == max(r.hr for r in fit.records[780:])
    assert (after.avg_hr, after.max_hr) == (139, 171)  # Garmin's summary, as sent


def test_decoupling_is_none_when_a_correction_touches_its_window():
    fit = _plateau_ride(seconds=3600)
    base = _transform(fit)
    assert base.hr_pace_decoupling is not None
    assert _transform(fit, corrections=[_estimate(fit, 0, 780)]).hr_pace_decoupling is None


def test_efficiency_needs_thirty_measured_minutes_over_most_of_the_steady_part():
    short = _plateau_ride(seconds=2700)  # 45 min, 13 estimated: 32 measured, under 80 % of the steady part
    layer = _transform(short, corrections=[_estimate(short, 0, 780)]).hr_layer
    assert layer["ef_eligible"] is False
    long = _plateau_ride(seconds=4800, plateau_end=420)  # 80 min, 7 withheld
    layer = _transform(long, corrections=[_withheld(0, 420)]).hr_layer
    assert layer["ef_eligible"] is True
    assert layer["ef_measured_minutes"] >= 30
    # output and heart rate from the same measured seconds
    seconds = [r for r in long.records[420:] if r.hr and r.power is not None]
    assert abs(layer["ef_hr"] - sum(r.hr for r in seconds) / len(seconds)) < 1.0


def test_lap_heart_rates_follow_the_eighty_percent_rule():
    fit = _plateau_ride(seconds=2700, plateau_end=780)  # four laps of 675 s: the first all withheld
    base = _transform(fit)
    after = _transform(fit, corrections=[_withheld(0, 780)])
    first, second, third = after.splits[0], after.splits[1], after.splits[2]
    assert (first.avg_hr, first.max_hr, first.zone_hr) == (None, None, None)
    assert second.zone_hr is not None  # 105 s of 675 withheld: 84 % measured
    assert (third.avg_hr, third.zone_hr) == (base.splits[2].avg_hr, base.splits[2].zone_hr)  # untouched lap


def test_pace_and_power_figures_are_identical():
    fit = _plateau_ride()
    base, after = _transform(fit), _transform(fit, corrections=[_withheld(0, 780)])
    for name in NEVER:
        assert sf.json_safe(getattr(after, name)) == sf.json_safe(getattr(base, name)), name


def test_an_hr_only_recording_is_rescored_from_the_series_above_eighty_percent():
    fit = sf.recording([None] * 3000, hr=sf.physiological_hr(sf.steady_power(3000)), speed=[None] * 3000)
    metrics = {**METRICS, "ftp": None}
    base = _transform(fit, metrics=metrics)
    assert base.load_basis.value == "hr"
    after = _transform(fit, corrections=[_withheld(0, 300)], metrics=metrics)  # 90 % measured
    assert after.load_basis.value == "hr" and after.load_score is not None


def test_an_hr_only_recording_below_eighty_percent_takes_the_rpe_then_the_duration_rate():
    fit = sf.recording([None] * 3000, hr=sf.physiological_hr(sf.steady_power(3000)), speed=[None] * 3000)
    metrics = {**METRICS, "ftp": None}
    rated = _transform(fit, corrections=[_withheld(0, 900)], metrics=metrics, rpe=4)  # 70 % measured
    assert rated.load_basis.value == "rpe" and rated.load_score > 0
    unrated = _transform(fit, corrections=[_withheld(0, 900)], metrics=metrics)
    assert unrated.load_basis.value == "duration"


def test_under_a_correction_the_floor_is_a_share_of_the_summarys_longer_clock():
    """E-S177 through the layer: 2700 measured seconds of a 3000 s FIT stand as an HR load and as the
    measured-only load; under a summary stating 3500 s they are under 0.80 of the session, so neither does."""
    from traen.hr_quality.layer import HrLayerInput
    from traen.transformers.garmin import GarminTransformer

    fit = sf.recording([None] * 3000, hr=sf.physiological_hr(sf.steady_power(3000)), speed=[None] * 3000)
    metrics = {**METRICS, "ftp": None}
    layer = HrLayerInput(corrections=[_withheld(0, 300)], reported_rpe=None)

    def transform(summary_s: int):
        return GarminTransformer().transform(_listing(summary_s), dict(metrics), copy.deepcopy(fit), hr_layer=layer)

    recorded = transform(3000)
    assert recorded.load_basis.value == "hr" and recorded.hr_layer["measured_hr_load"] is not None
    edited = transform(3500)
    assert edited.load_basis.value == "duration" and edited.hr_layer["measured_hr_load"] is None


def test_the_stored_stream_carries_measured_seconds_only_under_a_correction():
    fit = _plateau_ride()
    base = _transform(fit)
    after = _transform(fit, corrections=[_withheld(0, 780)])
    base_hr, after_hr = base.stream_payload.channels["hr"], after.stream_payload.channels["hr"]
    step = base.stream_payload.step_s
    assert {k: v for k, v in after.stream_payload.channels.items() if k != "hr"} == {
        k: v for k, v in base.stream_payload.channels.items() if k != "hr"
    }
    assert all(value is None for value in after_hr[: 780 // step])
    assert after_hr[780 // step + 1 :] == base_hr[780 // step + 1 :]


def test_overlapping_corrections_are_refused_by_the_layer():
    import pytest

    from traen.hr_quality.layer import OverlapError, build_layer

    fit = _plateau_ride()
    with pytest.raises(OverlapError):
        build_layer(fit.records, [_withheld(0, 600), _withheld(500, 900)])


def _bouts(node):
    """Every dict in the interval analysis that has a start and a heart rate."""
    if isinstance(node, dict):
        if "start_sec" in node and "avg_hr" in node:
            yield node
        for value in node.values():
            yield from _bouts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _bouts(value)


def test_bout_heart_rates_under_a_correction_read_measured_seconds_only():
    power: list[float] = [150.0 + sf.power_wobble(t) for t in range(600)]
    for _rep in range(5):
        power += [380.0] * 180 + [150.0] * 120
    power += [150.0 + sf.power_wobble(t) for t in range(600)]
    fit = sf.recording(power, laps=12)
    base = _transform(fit)
    first = min((b for b in _bouts(base.interval_analysis) if b["start_sec"] >= 540), key=lambda b: b["start_sec"])
    start, end = first["start_sec"], first["start_sec"] + first["duration_sec"]
    after = _transform(fit, corrections=[_withheld(start, end)])
    bouts = {b["start_sec"]: b for b in _bouts(after.interval_analysis)}
    assert bouts[start]["avg_hr"] is None  # wholly withheld: under the 80 % rule
    later = [b for s, b in bouts.items() if s > end + 60 and b["avg_hr"] is not None]
    assert later  # the other bouts keep theirs
