"""The heart-rate detector finds the three shapes and nothing else (WP47 PR 1; the science pre-reviews' tests).

Pure code over one recording's seconds, on made-up recordings (``series_factory``): it finds a start plateau, a
sudden rise and a low reading, and finds NOTHING on late drift, a whole-session shift, a real change of output
with its heart-rate response, the heart rate after an interval, and a recording with no power and no pace.
Imports sit inside the tests, so a missing module fails each test on its own.
"""

from __future__ import annotations

from tests.traen.hr_quality import series_factory as sf


def _detect(fit, sport="bike"):
    from traen.enums import SportType
    from traen.hr_quality.detector import detect
    from traen.hr_quality.series import series_from_fit

    return detect(series_from_fit(fit, SportType(sport)))


def _shapes(findings):
    return [finding.shape.value for finding in findings]


def test_a_start_plateau_ending_in_a_fall_at_steady_output_is_found():
    power, device, _true = sf.dry_strap_start(plateau_end=780)
    [finding] = _detect(sf.recording(power, hr=device))
    assert finding.shape.value == "start_plateau"
    assert finding.start_s == 0  # it reaches back into the onset, so it covers the start
    assert abs(finding.end_s - 780) <= 10
    assert finding.output_channel == "power"
    assert finding.numbers["excess_bpm"] >= 10
    assert finding.numbers["fall_bpm"] >= 15


def test_the_detector_is_versioned_and_deterministic():
    from traen.hr_quality.detector import DETECTOR_VERSION

    power, device, _true = sf.dry_strap_start()
    fit = sf.recording(power, hr=device)
    first, second = _detect(fit), _detect(fit)
    assert [f.model_dump() for f in first] == [f.model_dump() for f in second]
    assert first[0].detector_version == DETECTOR_VERSION >= 1


def test_a_sudden_rise_at_steady_output_is_found():
    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 1500, 2400, 27.0)  # a jump that holds, power unchanged
    findings = _detect(sf.recording(power, hr=device))
    assert _shapes(findings) == ["sudden_change"]
    assert abs(findings[0].start_s - 1500) <= 10
    assert findings[0].numbers["change_bpm"] >= 15  # a rise


def test_a_sudden_fall_late_in_a_ride_is_a_sudden_change_not_a_start_plateau():
    power = sf.steady_power(3600)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 1800, 2700, 22.0)  # starts at 30 min: not a start
    shapes = _shapes(_detect(sf.recording(power, hr=device)))
    assert "start_plateau" not in shapes
    assert shapes.count("sudden_change") == 2  # the rise at 30 min and the fall at 45 min


def test_a_low_reading_is_reported_as_a_finding():
    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = [44.0 if 1200 <= t < 1380 else h for t, h in enumerate(ragged)]
    findings = _detect(sf.recording(power, hr=device))
    assert _shapes(findings) == ["low_reading"]
    assert (findings[0].start_s, findings[0].end_s) == (1200, 1380)


def test_late_drift_is_not_a_finding():
    power = sf.steady_power(9000, 210.0)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    drift = sf.with_artefact(ragged, 3600, 9000, lambda t: 13.0 * (t - 3600) / 5400)
    assert _detect(sf.recording(power, hr=drift)) == []


def test_a_whole_session_shift_is_not_a_finding():
    power = sf.steady_power(3000)
    shifted = [h + sf.hr_wobble(t) + 8 for t, h in enumerate(sf.physiological_hr(power))]
    assert _detect(sf.recording(power, hr=shifted)) == []


def test_a_real_change_of_output_with_its_heart_rate_response_is_not_a_finding():
    power = [200.0 + sf.power_wobble(t) if t < 1500 else 290.0 + sf.power_wobble(t) for t in range(3000)]
    assert _detect(sf.recording(power)) == []  # the heart follows with the model's time constant


def test_the_heart_rate_after_an_interval_is_not_a_finding():
    power: list[float] = []
    for _rep in range(5):
        power += [385.0] * 180 + [135.0] * 120
    power += [230.0 + sf.power_wobble(t) for t in range(1500)]
    assert _detect(sf.recording(power)) == []


def test_a_recording_with_no_power_and_no_pace_has_no_finding():
    power, device, _true = sf.dry_strap_start()
    fit = sf.recording([None] * len(power), hr=device, speed=[None] * len(power))
    assert _detect(fit) == []


def test_a_run_with_raw_speed_only_has_no_plateau_finding():
    """Raw speed is not output: a hill moves the heart at constant speed (no per-second grade-adjusted speed)."""
    power, device, _true = sf.dry_strap_start()
    fit = sf.recording([None] * len(power), hr=device, speed=[3.2] * len(power), sport="running")
    assert _detect(fit, "run") == []


def test_every_quantity_is_a_named_constant_in_one_place():
    from traen.hr_quality import config

    assert config.PLATEAU_EXCESS_BPM == 10
    assert config.PLATEAU_MIN_S == 180
    assert config.PLATEAU_START_WITHIN_S == 20 * 60
    assert config.PLATEAU_MAX_DIP_S == 120
    assert config.STEP_BPM == 15
    assert config.STEP_WITHIN_S == 10
    assert config.STEADY_TOLERANCE == 0.05
    assert config.STEADY_WINDOW_S == 60
    assert config.STEP_HOLD_S == 60
    assert config.CADENCE_MATCH_BPM == 5


def test_the_stretch_rule_raised_the_detectors_version():
    from traen.hr_quality.config import DETECTOR_VERSION

    assert DETECTOR_VERSION == 2


# --- the start plateau's stretch (WP47 PR 2, part 1): from the fall back to the first second it is high ---


def test_a_plateau_from_the_first_second_with_a_pause_inside_covers_the_whole_stretch():
    """Standing still for two minutes inside the high stretch: the stretch spans the pause, and the heart's
    restart after it (read low against the later reference) is skipped, not taken as the end of the plateau."""
    power, ragged, paused = sf.paused_ride(2700, (480, 600))
    device = sf.with_artefact(ragged, 0, 1140, lambda t: 23.0 + (t * 5) % 9 - 4)
    findings = _detect(sf.recording(power, hr=device, paused=paused))
    [plateau] = [f for f in findings if f.shape.value == "start_plateau"]
    assert plateau.start_s == 0
    assert abs(plateau.end_s - 1140) <= 10


def test_a_plateau_with_a_brief_dip_covers_the_whole_stretch():
    power = sf.steady_power(2700)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    # high from the first second to 19 min, but reading right for one minute at 8 min
    device = sf.with_artefact(ragged, 0, 1140, lambda t: 0.0 if 480 <= t < 540 else 23.0 + (t * 5) % 9 - 4)
    findings = _detect(sf.recording(power, hr=device))
    [plateau] = [f for f in findings if f.shape.value == "start_plateau"]
    assert plateau.start_s == 0
    assert abs(plateau.end_s - 1140) <= 10
    # what the stretch rests on: mostly high seconds, the right ones (the dip's, and the onset's before the
    # first high second, which the stretch covers from 0), and the rest unread
    numbers = plateau.numbers
    assert numbers["high_s"] >= 900 and 20 <= numbers["right_s"] <= 240
    assert numbers["high_s"] + numbers["right_s"] + numbers["unread_s"] == plateau.end_s - plateau.start_s


def test_a_long_span_without_a_same_output_reference_ends_the_stretch():
    """Five minutes at another output inside the high reading: no reference there, so no evidence either way.
    Such seconds count toward the 2-minute dip limit (pauses and restarts excepted), so the stretch does not
    reach across them."""
    power = [330.0 + sf.power_wobble(t) if 300 <= t < 600 else 245.0 + sf.power_wobble(t) for t in range(2700)]
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 0, 1140, lambda t: 23.0 + (t * 5) % 9 - 4)
    [plateau] = [f for f in _detect(sf.recording(power, hr=device)) if f.shape.value == "start_plateau"]
    assert 560 <= plateau.start_s <= 720
    assert abs(plateau.end_s - 1140) <= 10


def test_an_easy_warm_up_before_a_plateau_is_not_part_of_the_stretch():
    """Ten minutes easy at a lower output read right, then the sensor reads high: the stretch starts at the
    high reading, not at the recording's start."""
    power = [150.0 + sf.power_wobble(t) if t < 600 else 245.0 + sf.power_wobble(t) for t in range(2700)]
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 600, 1260, lambda t: 23.0 + (t * 5) % 9 - 4)
    [plateau] = [f for f in _detect(sf.recording(power, hr=device)) if f.shape.value == "start_plateau"]
    assert 600 <= plateau.start_s <= 720
    assert abs(plateau.end_s - 1260) <= 10


def test_a_start_hill_with_no_same_output_reference_is_not_swallowed():
    """A hard first seven minutes at an output the rest of the ride never holds again, read right, then the
    sensor reads high: the hill is not part of the stretch."""
    power = [330.0 + sf.power_wobble(t) if t < 420 else 245.0 + sf.power_wobble(t) for t in range(2700)]
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 420, 1140, lambda t: 23.0 + (t * 5) % 9 - 4)
    [plateau] = [f for f in _detect(sf.recording(power, hr=device)) if f.shape.value == "start_plateau"]
    assert plateau.start_s >= 380
    assert abs(plateau.end_s - 1140) <= 10


def test_a_stretch_that_steps_down_twice_is_one_plateau():
    """Two falls at steady output inside one high stretch: the later fall's stretch crosses the earlier, and
    the two become one plateau, from the first second to the later fall."""
    power = sf.steady_power(2700)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 0, 1140, lambda t: 44.0 if t < 600 else 22.0)
    findings = _detect(sf.recording(power, hr=device))
    [plateau] = [f for f in findings if f.shape.value == "start_plateau"]
    assert plateau.start_s == 0
    assert abs(plateau.end_s - 1140) <= 10


def test_a_plateau_that_starts_a_few_minutes_in_starts_there():
    """Six minutes of a right reading, then high: the stretch starts at the rise, not at the recording's start,
    and the rise at steady output is also a sudden change (a rise is never read as a sensor fault alone)."""
    power = sf.steady_power(2700)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 360, 1140, lambda t: 23.0 + (t * 5) % 9 - 4)
    findings = _detect(sf.recording(power, hr=device))
    [plateau] = [f for f in findings if f.shape.value == "start_plateau"]
    assert abs(plateau.start_s - 360) <= 40
    assert abs(plateau.end_s - 1140) <= 10
    assert any(f.shape.value == "sudden_change" and abs(f.start_s - 360) <= 10 for f in findings)


def test_a_pause_and_the_restart_after_it_are_not_a_finding():
    power, ragged, paused = sf.paused_ride(2700, (900, 1080))
    assert _detect(sf.recording(power, hr=ragged, paused=paused)) == []


def test_a_plateau_on_a_wrist_sensor_locked_onto_cadence_carries_the_cadence_comparison():
    """The heart rate reads the running cadence until the fall: the finding's numbers say how closely it
    tracked the cadence over the stretch and that it let go at the fall. Numbers only: no rule reads them."""
    power = sf.steady_power(2700)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    cadence = [174 + (t * 3) % 5 for t in range(2700)]  # steps per minute
    device = [cadence[t] + (t % 3) - 1 if t < 780 else h for t, h in enumerate(ragged)]
    fit = sf.recording(power, hr=device, sport="running", cadence=cadence)
    [plateau] = [f for f in _detect(fit, "run") if f.shape.value == "start_plateau"]
    assert plateau.numbers["cadence_match_share"] >= 0.9
    assert plateau.numbers["cadence_match_share_after"] <= 0.1
    assert plateau.numbers["cadence_gap_bpm"] <= 3.0


def test_a_dry_strap_plateau_does_not_track_the_cadence():
    power, device, _true = sf.dry_strap_start(plateau_end=780)
    [plateau] = _detect(sf.recording(power, hr=device))
    assert plateau.numbers["cadence_match_share"] <= 0.1
    assert plateau.numbers["cadence_gap_bpm"] >= 10.0


def test_a_jump_in_the_onset_is_not_a_sudden_change():
    """The first 3 minutes are skipped (about 3 time constants, the first pre-review's section 4)."""
    power = sf.steady_power(2400)
    ragged = [h + sf.hr_wobble(t) for t, h in enumerate(sf.physiological_hr(power))]
    device = sf.with_artefact(ragged, 0, 110, -24.0)  # a sensor locking on at 110 s, at steady power
    assert "sudden_change" not in _shapes(_detect(sf.recording(power, hr=device)))
