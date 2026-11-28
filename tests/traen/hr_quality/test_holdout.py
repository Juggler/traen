"""The holdout, on made-up series (WP47 PR 1, the science post-review; PR 2 part 1, the archive reading).

The holdout reports where the estimate errs most, not only where it is easiest: the onset of a hidden start, a
no-ramp worst case, each recording's 95th-percentile error, and the bias by session length and temperature. It
says why it leaves each recording out, admits a pause outside the hidden stretch and a steady first part of a
session that later turns to intervals, and reports the stored method, the drift-aware method and the 15-minute
sensitivity variant side by side on the same hidden stretches, with confidence intervals and a warning under
30 usable recordings. The scan compares the low reading found on 1 s records with the same check on 5 s bins.
"""

from __future__ import annotations

import pytest

from tests.traen.hr_quality import series_factory as sf


def _series(power, hr=None, speed=None, paused=None, sport="cycling"):
    from traen.enums import SportType
    from traen.hr_quality.series import series_from_fit

    kind = SportType.BIKE if sport == "cycling" else SportType.RUN
    return series_from_fit(sf.recording(power, hr=hr, speed=speed, paused=paused, sport=sport), kind)


def _consider(series, structure="continuous", hidden_s=900):
    from traen.hr_quality.holdout import consider

    return consider(series, sport="bike", structure=structure, hidden_s=hidden_s, temp_c=None)


def _intervals(reps: int = 5) -> list[float]:
    power: list[float] = []
    for _rep in range(reps):
        power += [385.0] * 180 + [135.0] * 120
    return power


def test_a_holdout_reads_the_onset_the_no_ramp_worst_case_and_the_95th_percentile():
    from traen.hr_quality.config import ONSET_SKIP_S
    from traen.hr_quality.holdout import HoldoutCase

    case = _consider(_series(sf.steady_power(3000)))
    assert isinstance(case, HoldoutCase)
    first = case.methods["same_output"]
    assert len(first.onset) == ONSET_SKIP_S and len(first.after_onset) == 900 - ONSET_SKIP_S
    assert len(first.no_ramp) == 900
    mae = lambda diffs: sum(abs(d) for d in diffs) / len(diffs)  # noqa: E731
    assert mae(first.after_onset) < 3.0  # the made-up heart follows the model: the level is close
    assert mae(first.no_ramp) > mae(first.onset + first.after_onset)  # no ramp is the worst case
    assert first.p95_abs >= mae(first.onset + first.after_onset)
    assert "drift_from_15_min" in case.methods  # the sensitivity variant is always read beside it


def test_the_drift_aware_method_reads_closer_on_a_drifting_heart():
    from traen.hr_quality.holdout import HoldoutCase

    power = sf.steady_power(3600)
    true = sf.drifting(sf.physiological_hr(power), bpm_per_min=0.25, from_s=600)
    case = _consider(_series(power, hr=[h + sf.hr_wobble(t) for t, h in enumerate(true)]))
    assert isinstance(case, HoldoutCase)
    bias = lambda diffs: sum(diffs) / len(diffs)  # noqa: E731
    first, drift = case.methods["same_output"].after_onset, case.methods["drift_aware"].after_onset
    assert bias(first) > 3.0
    assert abs(bias(drift)) < bias(first) / 2


# --- why a recording is left out, and what the widening admits ------------------------------------------


def test_a_pause_outside_the_hidden_stretch_is_admitted_and_counted():
    from traen.hr_quality.holdout import HoldoutCase

    power, ragged, paused = sf.paused_ride(3600, (2000, 2120))
    case = _consider(_series(power, hr=ragged, paused=paused))
    assert isinstance(case, HoldoutCase)
    assert case.pause_outside and not case.steady_first_part
    # the restart after the pause is no reference (a new onset): it would pull the level low
    after = case.methods["same_output"].after_onset
    assert abs(sum(after) / len(after)) < 1.5


def test_a_pause_inside_the_hidden_stretch_leaves_the_recording_out():
    power, ragged, paused = sf.paused_ride(3600, (400, 500))
    assert _consider(_series(power, hr=ragged, paused=paused)).reason == "a pause in the hidden stretch"


def test_a_steady_first_part_of_an_interval_session_is_admitted_with_steady_reference_only():
    from traen.hr_quality.holdout import HoldoutCase

    power = sf.steady_power(2700) + _intervals()
    case = _consider(_series(power), structure="intervals")
    assert isinstance(case, HoldoutCase)
    assert case.steady_first_part and not case.pause_outside
    after = case.methods["same_output"].after_onset
    assert sum(abs(d) for d in after) / len(after) < 3.0  # the reps' heart rate did not enter the reference


def test_an_interval_session_without_a_steady_first_part_stays_out():
    power = _intervals() + sf.steady_power(2400)
    assert _consider(_series(power), structure="intervals").reason == "not continuous by the session's classification"


@pytest.mark.parametrize(
    "case, reason",
    [
        ("no_power", "no power"),
        ("finding", "a finding on it"),
        ("too_short", "too short"),
        ("too_little_reference", "too little reference at the same output"),
    ],
)
def test_each_exclusion_is_named(case, reason):
    if case == "no_power":
        series = _series([None] * 3000)
    elif case == "finding":
        power, device, _true = sf.dry_strap_start()
        series = _series(power, hr=device)
    elif case == "too_short":
        series = _series(sf.steady_power(800))
    else:
        series = _series(sf.steady_power(1300))
    assert _consider(series).reason == reason


# --- the report ------------------------------------------------------------------------------------------


def _case(minutes, temp_c, bias, *, drift=True, flat=False):
    from traen.hr_quality.holdout import HoldoutCase, MethodDiffs

    def diffs(b):
        return MethodDiffs(after_onset=[b] * 10, onset=[2 * b] * 5, no_ramp=[3 * b] * 15)

    methods = {"same_output": diffs(bias), "drift_from_15_min": diffs(bias / 2)}
    if drift:
        methods["drift_aware"] = diffs(bias if flat else bias - 1.0)
    return HoldoutCase(sport="run", minutes=minutes, temp_c=temp_c, pause_outside=False, steady_first_part=False,
                       methods=methods, drift_refusal=None if drift else "drift_negative", drift_flat=flat)


def test_a_ride_with_no_drift_stays_in_the_comparison():
    """The fair comparison (the science post-review of #814): a flat drift falls back, so a steady ride is
    compared too, the drift-aware method reading it as the stored method does."""
    from traen.hr_quality.holdout import HoldoutCase, summarize

    cases = [_consider(_series(sf.steady_power(3600))), _consider(_series(sf.steady_power(3600, 210.0)))]
    assert all(isinstance(case, HoldoutCase) for case in cases)
    assert all(case.drift_flat and "drift_aware" in case.methods for case in cases)
    for case in cases:
        assert case.methods["drift_aware"].no_ramp == pytest.approx(case.methods["same_output"].no_ramp)
    report = summarize(cases, hidden_s=900, excluded={})
    assert (report.usable, report.compared, report.drift_fell_back, report.drift_refusals) == (2, 2, 2, {})
    assert "fell back to the first method's form (drift-aware, flat)\t2" in report.render()


def test_the_interval_takes_students_t_under_thirty_recordings():
    from traen.hr_quality.holdout import _ci

    assert _ci([1.0, 2.0, 3.0]) == pytest.approx(round(4.303 * 1.0 / 3 ** 0.5, 2))
    many = [float(i % 5) for i in range(40)]
    mean = sum(many) / 40
    sd = (sum((v - mean) ** 2 for v in many) / 39) ** 0.5
    assert _ci(many) == pytest.approx(round(1.96 * sd / 40 ** 0.5, 2))


def test_the_report_puts_the_methods_side_by_side_on_the_same_recordings():
    from traen.hr_quality.holdout import summarize

    report = summarize(
        [_case(40, 5.0, 1.0), _case(100, 24.0, 4.0), _case(60, None, -2.0), _case(50, 12.0, 9.0, drift=False)],
        hidden_s=900, excluded={"too little reference at the same output": 2, "no power": 3},
    )
    assert report.usable == 4 and report.compared == 3
    assert report.drift_refusals == {"drift_negative": 1} and report.drift_fell_back == 0
    first, drift = report.methods["same_output"], report.methods["drift_aware"]
    assert first.after_onset.recordings == drift.after_onset.recordings == 3  # the same hidden stretches
    assert first.after_onset.bias_bpm == pytest.approx(1.0)
    assert drift.after_onset.bias_bpm == pytest.approx(0.0)
    assert first.onset.bias_bpm == pytest.approx(2.0)
    assert first.no_ramp.mean_abs_error_bpm == pytest.approx(7.0, rel=0.01)
    assert first.after_onset.bias_ci_bpm is not None and first.after_onset.bias_ci_bpm > 0
    assert {band: f.bias_bpm for band, f in first.bias_by_length.items()} == {
        "<45 min": 1.0, "45-90 min": -2.0, ">=90 min": 4.0,
    }
    assert {band: f.recordings for band, f in first.bias_by_temperature.items()} == {
        "<10 C": 1, "10-20 C": 0, ">=20 C": 1, "unknown": 1,
    }
    assert first.p95_abs_worst_bpm == pytest.approx(8.0)
    assert {view: f.recordings for view, f in report.same_output_all.items()} == {
        "after_onset": 4, "onset": 4, "no_ramp": 4,
    }
    text = report.render()
    assert "fewer than 30 recordings compared side by side (3)" in text
    for heading in ("## excluded, by reason", "## usable recordings, by how they were admitted",
                    "## same output (the stored method), every usable recording",
                    "## methods side by side (the same 3 recordings)", "## 95th percentile",
                    "## bias by session length", "## bias by temperature", "## by sport"):
        assert heading in text
    assert "no power\t3" in text and "too little reference at the same output\t2" in text
    assert "refused: drift_negative\t1" in text
    assert "fewer than 30 usable recordings" in text
    assert "drift from 15 min (sensitivity only, never a method)" in text


def test_no_warning_from_thirty_usable_recordings():
    from traen.hr_quality.holdout import MIN_USABLE_RECORDINGS, summarize

    assert MIN_USABLE_RECORDINGS == 30
    report = summarize([_case(40, 5.0, 1.0 + i % 3) for i in range(30)], hidden_s=900, excluded={})
    assert "fewer than 30" not in report.render()


# --- the scan's low reading at 1 s against 5 s bins ------------------------------------------------------


def test_a_low_reading_at_1_s_is_compared_with_5_s_bins():
    from traen.hr_quality.detector import detect, low_reading_on_bins

    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    long_low = _series(power, hr=[44.0 if 1200 <= t < 1380 else h for t, h in enumerate(ragged)])
    assert [f.shape.value for f in detect(long_low)] == ["low_reading"] and low_reading_on_bins(long_low)
    # 61 s, off the bin grid: 1 s records reach the 60 s floor, 5 s bins hold only 55 s of it
    short_low = _series(power, hr=[44.0 if 1203 <= t < 1264 else h for t, h in enumerate(ragged)])
    assert [f.shape.value for f in detect(short_low)] == ["low_reading"]
    assert not low_reading_on_bins(short_low)


def test_a_low_reading_the_5_s_bins_find_and_the_1_s_read_misses():
    """90 s low with a stray reading of 70 bpm every 30 s: no unbroken minute at 1 s, but each bin's mean
    stays under 60, so the 5 s bins find it."""
    from traen.hr_quality.detector import detect, low_reading_on_bins

    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    hr = [(70.0 if t % 30 == 0 else 44.0) if 1200 <= t < 1290 else h for t, h in enumerate(ragged)]
    series = _series(power, hr=hr)
    assert "low_reading" not in [f.shape.value for f in detect(series)]
    assert low_reading_on_bins(series)
