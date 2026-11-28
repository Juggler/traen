"""The census shapes through the whole transform (pipeline bug hunt 2026-10, WP1).

The read-only production census found FIT layouts the suite never modelled, and on each one a
number Claude reads came out wrong: a run's load counted on its moving seconds only (BH-01), a
no-strap Zwift ride scored zero load from a stream of "0 bpm" (BH-05), a watch-clock jump became
hours of invented running (BH-07), pause seconds stored as zeros in the stream (BH-17), and
duplicate stamps and long holes inflated the stream's peaks (BH-67). Each test here runs FIT
bytes in the census shape (``fit_factory``) through ``parse_fit`` and ``GarminTransformer``, and
measures the result against the session's own truth.
"""

from __future__ import annotations

import math

import pytest

from tests.traen.transformers import fit_factory as ff
from traen.analytics.load_basis import run_load_gap
from traen.enums import HrSource, LoadBasis, SportType
from traen.transformers import garmin
from traen.transformers.fit_parser import parse_fit
from traen.transformers.garmin import GarminTransformer
from traen.transformers.peak_calculator import compute_peak_powers
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

THRESHOLD_SPEED = 3.7
RUN_METRICS = {"threshold_speed": THRESHOLD_SPEED, "lthr_run": 172, "resting_hr": 50}


def _transform(shape: ff.CensusFit, metrics: dict):
    return GarminTransformer().transform(shape.listing, metrics, parse_fit(shape.fit_bytes))


def _rtss(distance_m: float, timer_s: float, threshold_speed: float) -> float:
    """rTSS on the session's own speed: distance over the timer."""
    return timer_s / 3600 * (distance_m / timer_s / threshold_speed) ** 2 * 100


class TestStandingTimeOnTheTimer:
    """BH-01: the pace load multiplies a speed by the whole timer, so the speed must be the
    timer's too. With standing seconds parsed as None, it was the moving seconds' alone."""

    def test_the_pace_load_reads_distance_over_the_timer(self):
        shape = ff.track_session_with_standing_rests()
        tr = _transform(shape, RUN_METRICS)
        assert tr.load_basis == LoadBasis.PACE
        assert tr.load_score == pytest.approx(_rtss(shape.distance_m, shape.timer_s, THRESHOLD_SPEED), rel=0.01)
        assert tr.intensity_ratio == pytest.approx(shape.distance_m / shape.timer_s / THRESHOLD_SPEED, rel=0.01)

    def test_the_device_field_layout_does_not_change_the_load(self):
        enhanced = _transform(ff.track_session_with_standing_rests(), RUN_METRICS)
        legacy = _transform(ff.track_session_with_standing_rests(legacy_record_fields=True), RUN_METRICS)
        assert (enhanced.load_score, enhanced.intensity_ratio) == (legacy.load_score, legacy.intensity_ratio)


class TestZwiftWithoutAStrap:
    """BH-05: with an LTHR on file and no FTP, the ride scored load 0 on the HR basis from a
    stream of zeros, and the duration fallback never ran; it also stored false Z1 minutes, lap
    HR 0 and a paired-sensor label."""

    METRICS = {"lthr_bike": 160, "resting_hr": 50}  # an LTHR on file, no FTP

    def test_the_ride_scores_the_duration_fallback(self):
        shape = ff.zwift_ride_without_hr_strap()
        tr = _transform(shape, self.METRICS)
        assert tr.load_basis == LoadBasis.DURATION
        hours = shape.listing["duration"] / 3600
        assert tr.load_score == pytest.approx(round(hours * DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE], 1))

    def test_the_ride_stores_no_heart_rate_it_never_had(self):
        tr = _transform(ff.zwift_ride_without_hr_strap(), self.METRICS)
        assert tr.zone_distribution is None
        assert tr.hr_source == HrSource.UNKNOWN
        assert tr.splits and all(s.avg_hr is None and s.max_hr is None for s in tr.splits)
        assert "hr" not in tr.stream_payload.channels  # not carried: a stated absence, never a zero series

    def test_with_an_ftp_the_power_basis_scores_it_and_no_zone_is_invented(self):
        tr = _transform(ff.zwift_ride_without_hr_strap(), {**self.METRICS, "ftp": 250})
        assert tr.load_basis == LoadBasis.POWER
        assert tr.zone_distribution is None and tr.power_zone_distribution


class TestClockJump:
    """BH-07: the jump was filled with hours of interpolated samples; the census's worst run
    carried several times its real load and zone minutes far beyond its duration."""

    METRICS = {"lthr_run": 172, "resting_hr": 50}  # no threshold speed: the HR basis

    def test_the_jump_adds_no_load_and_no_zone_minutes(self):
        jumped = _transform(ff.run_with_a_clock_jump(), self.METRICS)
        twin = _transform(ff.run_with_a_clock_jump(jump_s=0), self.METRICS)
        assert jumped.load_basis == twin.load_basis == LoadBasis.HR
        assert jumped.load_score == pytest.approx(twin.load_score, rel=0.005)
        assert jumped.hr_load_score == pytest.approx(twin.hr_load_score, rel=0.005)
        assert sum(jumped.zone_distribution.values()) == pytest.approx(2 * ff.JUMP_HALF_S / 60, abs=0.5)

    def test_laps_after_the_jump_keep_in_stream_offsets(self):
        tr = _transform(ff.run_with_a_clock_jump(), self.METRICS)
        assert [s.stream_offset_s for s in tr.splits] == [0, ff.JUMP_HALF_S]
        stream = tr.stream_payload
        assert stream.samples * stream.step_s <= 2 * ff.JUMP_HALF_S + 60


class TestDuplicateStampsAndLongHoles:
    """BH-67: duplicate stamps and interpolated holes inflated the stream's peaks."""

    METRICS = {"ftp": 250, "lthr_bike": 160, "resting_hr": 50}

    def test_the_20_min_power_is_the_real_samples_figure(self):
        shape, truth = ff.zwift_ride_with_duplicate_stamps()
        tr = _transform(shape, self.METRICS)
        real = compute_peak_powers(truth)["peak_power_20min"]
        assert tr.peak_power_20min == real.value
        assert tr.stream_payload.samples * tr.stream_payload.step_s == ff.DUPLICATE_RIDE_S

    def test_a_long_hole_invents_no_power(self):
        """Every 20-min window of this ride holds minutes with no reading, so it has no 20-min
        peak at all (a gap over 60 s breaks the peak series, bug hunt WP2); a line across a
        hole held its 320 W edges, and a zero-fill read a best 20 min below the 200 W ridden."""
        tr = _transform(ff.zwift_ride_with_long_holes(), self.METRICS)
        assert tr.peak_power_20min is None
        power = tr.stream_payload.channels["power"]
        for start, end in ff.LONG_HOLES:
            assert power[start // 5 + 1 : end // 5 - 1] == [None] * (end // 5 - start // 5 - 2)


class TestAutoPause:
    """BH-17: the stored stream is the one the session toolkit reads."""

    METRICS = {"ftp": 250, "lthr_bike": 160, "resting_hr": 50}

    def test_the_stored_stream_has_no_zero_reading_in_the_pause(self):
        tr = _transform(ff.ride_with_an_auto_pause(), self.METRICS)
        stream = tr.stream_payload
        assert stream.pause_masked is True
        first, last = ff.PAUSE_BEFORE_S // 5 + 1, (ff.PAUSE_BEFORE_S + ff.PAUSE_S) // 5
        for name in ("hr", "power", "speed", "cadence"):
            assert stream.channels[name][first:last] == [None] * (last - first), name
            assert 0 not in stream.channels[name], name
        # The bin straddling the pause start holds three recorded seconds (600, 601, 602).
        straddle = ff.PAUSE_BEFORE_S // 5
        recorded = [ff.paused_ride_hr(t) for t in range(straddle * 5, ff.PAUSE_BEFORE_S)]
        assert stream.channels["hr"][straddle] == pytest.approx(sum(recorded) / len(recorded), abs=0.01)

    def test_every_fresh_payload_is_marked(self):
        assert _transform(ff.track_session_with_standing_rests(), RUN_METRICS).stream_payload.pause_masked is True


def test_a_connect_manual_entry_stays_volume_only():
    """No record message at all: the summary path, volume only, no stream."""
    shape = ff.connect_manual_activity()
    data = parse_fit(shape.fit_bytes)
    assert data.records == [] and data.clock_jump_s == 0
    tr = GarminTransformer().transform(shape.listing, {"css": 1.2}, data)
    assert tr.data_tier == "volume_only"
    assert tr.stream_payload is None


class TestHrCoverageFloor:
    """BH-126: the observed-seconds TRIMP (BH-02) scaled ANY share of HR seconds up to the timer, so
    the census's 4.9 h run with HR on an eighth of its seconds stored an HR load extrapolated from
    that eighth. Below ``MIN_HR_COVERAGE`` of the timer's seconds the HR load is None and the load
    ladder's next rung scores the session (power, a run's pace, else the duration fallback); at or
    above it the scaled load stands."""

    RUN_HR = {"lthr_run": 172, "resting_hr": 50}  # no threshold pace: the HR load scores the run
    RUN_PACE = {**RUN_HR, "threshold_speed": THRESHOLD_SPEED}
    RIDE_HR = {"lthr_bike": 160, "resting_hr": 50}  # no power meter on the ride, so no power load

    LONG_RUN_S = 17_640  # 4 h 54 min
    BOUNDARY_RUN_S = 3000
    #: A tenth of the ride lost in three strap dropouts of 90, 150 and 120 s.
    RIDE_DROPOUTS = ((600, 90), (1800, 150), (2700, 120))

    def _long_run(self) -> ff.CensusFit:
        """The census's shape: smart recording, the strap read the first eighth and stopped."""
        return ff.run_with_partial_hr(timer_s=self.LONG_RUN_S, hr_s=round(0.12 * self.LONG_RUN_S), every_s=4)

    def test_a_long_run_with_hr_on_an_eighth_of_it_takes_the_duration_load(self, monkeypatch):
        shape = self._long_run()
        tr = _transform(shape, self.RUN_HR)
        assert tr.load_basis == LoadBasis.DURATION
        hours = shape.timer_s / 3600
        assert tr.load_score == pytest.approx(round(hours * DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN], 1))
        assert tr.hr_load_score is None and tr.hr_load_model is None
        assert "hr_dropouts" in tr.anomalies  # the dropout is still named

        monkeypatch.setattr(garmin, "MIN_HR_COVERAGE", 0.0)  # what BH-02 alone stored: the eighth, scaled up
        assert _transform(shape, self.RUN_HR).load_basis == LoadBasis.HR

    def test_with_a_threshold_pace_the_run_keeps_its_pace_load_and_no_hr_load_beside_it(self):
        shape = self._long_run()
        tr = _transform(shape, self.RUN_PACE)
        assert tr.load_basis == LoadBasis.PACE
        assert tr.load_score == pytest.approx(_rtss(shape.distance_m, shape.timer_s, THRESHOLD_SPEED), rel=0.01)
        assert tr.hr_load_score is None  # so no internal-external reading rests on an extrapolation
        gap = run_load_gap(sport_type=tr.sport_type, load_basis=tr.load_basis, load_score=tr.load_score,
                           hr_load_score=tr.hr_load_score, trail=False)
        assert gap is None

    def test_a_ride_with_hr_on_nine_tenths_keeps_its_scaled_hr_load(self, monkeypatch):
        dropped_shape = ff.ride_with_strap_dropouts(timer_s=3600, dropouts=self.RIDE_DROPOUTS)
        dropped = _transform(dropped_shape, self.RIDE_HR)
        whole = _transform(ff.ride_with_strap_dropouts(timer_s=3600, dropouts=()), self.RIDE_HR)
        assert dropped.load_basis == whole.load_basis == LoadBasis.HR
        assert dropped.load_score == pytest.approx(whole.load_score, rel=0.01)
        assert dropped.hr_load_model == whole.hr_load_model
        assert "hr_dropouts" in dropped.anomalies

        monkeypatch.setattr(garmin, "MIN_HR_COVERAGE", 0.0)  # the floor changes nothing here
        assert _transform(dropped_shape, self.RIDE_HR).load_score == dropped.load_score

    @pytest.mark.parametrize(
        ("hr_seconds_past_the_floor", "stands"),
        [(60, True), (0, True), (-1, False), (-60, False)],
        ids=["two_percent_above", "at_the_floor", "one_second_below", "two_percent_below"],
    )
    def test_a_run_at_the_floor_keeps_its_hr_load_and_one_below_it_falls_back(
        self, hr_seconds_past_the_floor, stands
    ):
        """1 Hz, and the strap stops reading for good: each second is read or not, so the coverage
        is exact, and the floor is a share of the timer's seconds."""
        floor_s = math.ceil(garmin.MIN_HR_COVERAGE * self.BOUNDARY_RUN_S)
        shape = ff.run_with_partial_hr(timer_s=self.BOUNDARY_RUN_S, hr_s=floor_s + hr_seconds_past_the_floor)
        tr = _transform(shape, self.RUN_HR)
        whole = _transform(ff.run_with_partial_hr(timer_s=self.BOUNDARY_RUN_S, hr_s=self.BOUNDARY_RUN_S), self.RUN_HR)
        if stands:
            assert tr.load_basis == LoadBasis.HR
            assert tr.load_score == tr.hr_load_score == pytest.approx(whole.load_score, rel=0.01)
        else:
            assert tr.load_basis == LoadBasis.DURATION
            assert tr.hr_load_score is None

    def test_a_summary_far_longer_than_its_fit_falls_under_the_floor_to_the_duration_load(self):
        """E-S177: the summary's timer was edited to 85 min over a FIT that recorded 25 of them, every
        second with a reading. The stream covers under a third of the session the summary states, so
        its HR is no load for the whole: the duration fallback scores the summary's timer."""
        shape = ff.run_with_partial_hr(timer_s=1500, hr_s=1500)
        recorded = _transform(shape, self.RUN_HR)
        assert recorded.load_basis == LoadBasis.HR  # the summary as recorded: the HR load stands
        edited = ff.CensusFit(shape.fit_bytes, {**shape.listing, "duration": 5100.0}, 5100.0, 5100.0,
                              shape.distance_m)
        tr = _transform(edited, self.RUN_HR)
        assert tr.load_basis == LoadBasis.DURATION and tr.hr_load_score is None
        assert tr.load_score == pytest.approx(round(5100 / 3600 * DURATION_FALLBACK_TSS_PER_HOUR[SportType.RUN], 1))

    def test_a_summary_somewhat_longer_than_its_fit_scales_the_hr_load_to_the_summarys_clock(self):
        """E-S177 and BH-126: a 2200 s FIT with HR on every second under a summary stating 2500 s
        covers 0.88 of the session, above the floor, so the HR load stands, and it is scaled to the
        whole session the summary states, as the dropout bound assumes, not to the FIT's seconds.
        A summary shorter than its FIT leaves the load as the FIT scores it."""
        shape = ff.run_with_partial_hr(timer_s=2200, hr_s=2200)
        whole = _transform(shape, self.RUN_HR)
        assert whole.load_basis == LoadBasis.HR
        longer = ff.CensusFit(shape.fit_bytes, {**shape.listing, "duration": 2500.0}, 2500.0, 2500.0,
                              shape.distance_m)
        tr = _transform(longer, self.RUN_HR)
        assert tr.load_basis == LoadBasis.HR
        assert tr.load_score == tr.hr_load_score == pytest.approx(whole.load_score * 2500 / 2200, abs=0.1)
        shorter = ff.CensusFit(shape.fit_bytes, {**shape.listing, "duration": 1900.0}, 1900.0, 1900.0,
                               shape.distance_m)
        assert _transform(shorter, self.RUN_HR).hr_load_score == whole.hr_load_score

    @pytest.mark.parametrize(("summary_s", "stands"), [(2000.0 / garmin.MIN_HR_COVERAGE, True),
                                                       (2000.0 / garmin.MIN_HR_COVERAGE + 1, False)])
    def test_the_floor_is_a_share_of_the_summarys_clock_when_that_is_longer(self, summary_s, stands):
        """E-S177's boundary: a 2000 s FIT with HR on every second is exactly the floor of a summary
        2000 / 0.80 s long, so the HR load stands; one second longer and the duration rung scores it."""
        shape = ff.run_with_partial_hr(timer_s=2000, hr_s=2000)
        edited = ff.CensusFit(shape.fit_bytes, {**shape.listing, "duration": summary_s}, summary_s, summary_s,
                              shape.distance_m)
        tr = _transform(edited, self.RUN_HR)
        assert tr.load_basis == (LoadBasis.HR if stands else LoadBasis.DURATION)
        assert (tr.hr_load_score is not None) is stands

    def test_a_powerless_rides_floor_is_a_share_of_the_summarys_longer_clock(self):
        """E-S177 on a ride: nine tenths of a 3600 s FIT read stand as an HR load; under a summary
        stating 4300 s the same seconds are under 0.80 of the session, so the duration rung scores it."""
        shape = ff.ride_with_strap_dropouts(timer_s=3600, dropouts=self.RIDE_DROPOUTS)
        assert _transform(shape, self.RIDE_HR).load_basis == LoadBasis.HR
        edited = ff.CensusFit(shape.fit_bytes, {**shape.listing, "duration": 4300.0}, 4300.0, 4300.0,
                              shape.distance_m)
        tr = _transform(edited, self.RIDE_HR)
        assert tr.load_basis == LoadBasis.DURATION
        assert tr.load_score == pytest.approx(round(4300 / 3600 * DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE], 1))

    def test_an_elapsed_time_longer_than_the_timer_changes_no_coverage(self):
        """Timer against timer, never elapsed (E-S105): a 2580 s timer with 2080 s of heart rate covers
        0.806 of it, above the floor, and the 60 s the watch stood paused do not count against it."""
        shape = ff.run_with_partial_hr(timer_s=2580, hr_s=2080)
        plain = _transform(shape, self.RUN_HR)
        paused = ff.CensusFit(shape.fit_bytes, {**shape.listing, "elapsedDuration": 2640.0}, 2580.0, 2640.0,
                              shape.distance_m)
        tr = _transform(paused, self.RUN_HR)
        assert tr.load_basis == plain.load_basis == LoadBasis.HR
        assert tr.load_score == plain.load_score

    @pytest.mark.parametrize(
        ("metrics", "basis"),
        [({"lthr_bike": 160, "resting_hr": 50}, LoadBasis.DURATION),
         ({"lthr_bike": 160, "resting_hr": 50, "ftp": 250}, LoadBasis.POWER)],
        ids=["no_ftp", "ftp"],
    )
    def test_a_zwift_ride_without_a_strap_is_unchanged(self, monkeypatch, metrics, basis):
        """HR 0 on every record is no reading at all (BH-05): no HR load for the floor to stop."""
        shape = ff.zwift_ride_without_hr_strap()
        floored = _transform(shape, metrics)
        monkeypatch.setattr(garmin, "MIN_HR_COVERAGE", 0.0)
        unfloored = _transform(shape, metrics)
        assert floored.load_basis == unfloored.load_basis == basis
        assert floored.load_score == unfloored.load_score

    def test_a_zwift_ride_whose_strap_read_a_quarter_keeps_its_power_load_and_scales_no_hr(self):
        """The census's Zwift rides with HR on about a quarter of the seconds and 0 on the rest."""
        shape = ff.zwift_ride_with_a_late_strap(hr_s=900)
        assert _transform(shape, {**self.RIDE_HR, "ftp": 250}).load_basis == LoadBasis.POWER
        tr = _transform(shape, self.RIDE_HR)
        assert tr.load_basis == LoadBasis.DURATION
        hours = shape.listing["duration"] / 3600
        assert tr.load_score == pytest.approx(round(hours * DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE], 1))

    @pytest.mark.parametrize(
        ("stream", "share"),
        [([150] * 80 + [None] * 20, 0.8), ([150] * 79 + [None] * 21, 0.79), ([150] * 79 + [0] * 21, 0.79),
         ([None] * 100, 0.0), ([], None)],
        ids=["four_fifths", "under_four_fifths", "zero_bpm_is_no_reading", "nothing_read", "no_second"],
    )
    def test_the_coverage_is_the_share_of_timer_seconds_with_a_reading(self, stream, share):
        if share is None:
            assert garmin.hr_coverage(stream) is None
        else:
            assert garmin.hr_coverage(stream) == pytest.approx(share)
        scored = garmin._compute_hr_load_score(stream, 170, 50)
        if share is not None and share >= garmin.MIN_HR_COVERAGE:
            assert scored == garmin._compute_hr_load_score([150] * 100, 170, 50)
        else:
            assert scored is None
