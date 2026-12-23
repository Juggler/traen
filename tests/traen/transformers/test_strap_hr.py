"""The heart rate a chest strap measured well (``traen.transformers.strap_hr``, WORKLOG D309), on FIT bytes with the
strap's fields and its stored beats, through ``parse_fit`` and ``GarminTransformer``. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.traen.transformers import fit_factory as ff
from traen.enums import LoadBasis
from traen.transformers import strap_hr
from traen.transformers.fit_parser import FitRecord, parse_fit
from traen.transformers.garmin import GarminTransformer

METRICS = {"threshold_speed": 3.7, "lthr_run": 172, "resting_hr": 50}
RUN_S = 3000
TRUE_HR, WRONG_HR = 140, 171


def _good(t: int) -> int:
    return 100


def _run(bad: range = range(0), *, contact: Callable[[int], int | None] | None = None, **kw) -> ff.CensusFit:
    """A steady run whose strap reads :data:`TRUE_HR`; over ``bad`` it has no contact and the watch records
    :data:`WRONG_HR`."""
    shape = dict(
        timer_s=RUN_S, hr=lambda t: WRONG_HR if t in bad else TRUE_HR, strap=lambda t: TRUE_HR,
        contact=contact or (lambda t: 0 if t in bad else 100),
    )
    return ff.run_with_strap_record(**(shape | kw))


def _seconds(shape: ff.CensusFit) -> list[int | None]:
    return [r.hr for r in parse_fit(shape.fit_bytes).records]


def _transform(shape: ff.CensusFit, metrics: dict = METRICS):
    return GarminTransformer().transform(shape.listing, metrics, parse_fit(shape.fit_bytes))


def _beats(end_s: float, rate: float, *, stated: float | None = None, start_s: float = 0) -> list[tuple[float, float]]:
    """Stored beats at ``rate``, each stating ``stated`` (the rate itself by default)."""
    count = int((end_s - start_s) * rate / 60)
    return [(start_s + i * 60 / rate, stated or rate) for i in range(count)]


class TestContact:
    """Which seconds stand, on contact alone."""

    def test_nothing_stands_until_contact_has_held(self):
        hr = _seconds(_run())
        assert hr[:strap_hr.SETTLE_S] == [None] * strap_hr.SETTLE_S
        assert set(hr[strap_hr.SETTLE_S:]) == {TRUE_HR}

    def test_a_dry_start_is_discarded_and_the_run_after_it_stands(self):
        hr = _seconds(_run(range(900)))
        assert set(hr[:900 + strap_hr.SETTLE_S]) == {None} and set(hr[900 + strap_hr.SETTLE_S:]) == {TRUE_HR}

    @pytest.mark.parametrize(("loss_s", "bridged"), [(strap_hr.LONG_LOSS_S, True), (strap_hr.LONG_LOSS_S + 1, False)])
    def test_a_short_loss_is_bridged_and_a_long_one_ends_contact(self, loss_s, bridged):
        """The recorded value is the strap's own through the loss, as a watch writes it."""
        hr = _seconds(_run(contact=lambda t: 0 if 1000 <= t < 1000 + loss_s else 100))
        end = 1000 + loss_s
        assert set(hr[1000:end]) == ({TRUE_HR} if bridged else {None})
        assert set(hr[end:end + strap_hr.SETTLE_S]) == ({TRUE_HR} if bridged else {None})
        assert set(hr[end + strap_hr.SETTLE_S:]) == {TRUE_HR}

    def test_a_contact_that_comes_and_goes_is_one_long_loss(self):
        flicker = _run(contact=lambda t: 0 if 1000 <= t < 1200 and t % 20 < 10 else 100)
        assert set(_seconds(flicker)[1000:1190]) == {None}

    def test_the_wrists_reading_goes_where_the_strap_has_contact_too(self):
        """The watch may record its wrist sensor beside a strap that reads."""
        shape = _run(contact=_good, hr=lambda t: WRONG_HR if 1000 <= t < 1300 else TRUE_HR)
        hr = _seconds(shape)
        assert set(hr[1000:1300]) == {None} and set(hr[1300:]) == {TRUE_HR}

    def test_a_jump_the_strap_measured_with_contact_stays(self):
        """Contact is judged, never the value (E-S67): a sudden 60 bpm is the detector's to raise, not the parser's
        to take away."""
        def jump(t: int) -> int:
            return 200 if 1500 <= t < 1800 else 140
        assert set(_seconds(_run(hr=jump, strap=jump))[1500:1800]) == {200}


class TestOnlyWhereTheFileSays:
    def test_a_run_whose_file_lacks_the_fields_reads_as_before(self):
        bare = _run(range(900), contact=lambda t: None, strap=lambda t: None)
        data = parse_fit(bare.fit_bytes)
        assert not data.strap_hr_only and not any(r.hr_discarded for r in data.records)
        assert data.records[0].hr == WRONG_HR
        tr = _transform(bare)
        assert tr.strap_hr is None and tr.avg_hr == pytest.approx(bare.listing["averageHR"], abs=1)

    def test_a_ride_reads_as_before(self):
        ride = _run(range(900), sport="cycling")
        assert not parse_fit(ride.fit_bytes).strap_hr_only
        assert _seconds(ride)[0] == WRONG_HR and _transform(ride).strap_hr is None

    def test_fields_with_another_meaning_cost_no_heart_rate(self):
        """Good contact that does not go with the strap's own rate: not the fields this reads."""
        shape = _run(contact=_good, strap=lambda t: 55)
        assert not parse_fit(shape.fit_bytes).strap_hr_only and set(_seconds(shape)) == {TRUE_HR}

    @pytest.mark.parametrize("wrist_s", [1650, 2400])
    def test_a_watch_that_recorded_its_wrist_through_most_of_the_run_keeps_the_straps_seconds_alone(self, wrist_s):
        """The strap read all along, and the watch took its rate for less than half the run: the fields still mean
        what they say."""
        hr = _seconds(_run(contact=_good, hr=lambda t: WRONG_HR if t < wrist_s else TRUE_HR))
        assert set(hr[:wrist_s]) == {None} and set(hr[wrist_s:]) == {TRUE_HR}

    def test_a_file_of_several_sports_reads_as_before(self):
        brick = _run(range(900), then="cycling")
        assert not parse_fit(brick.fit_bytes).strap_hr_only and _seconds(brick)[0] == WRONG_HR

    def test_a_strap_that_never_made_contact_leaves_no_heart_rate(self):
        tr = _transform(_run(range(RUN_S)))
        assert tr.strap_hr["measured_s"] == 0 and tr.avg_hr is None and tr.zone_distribution is None
        assert "missing_hr_data" in tr.anomalies


class TestStoredBeats:
    """The strap stored its own beats before the watch had linked to it."""

    LINK_S = 900

    def _late_link(self, beats: list[tuple[float, float]]) -> list[int | None]:
        """A run whose strap linked after :data:`LINK_S`; before it the watch recorded the wrist."""
        return _seconds(_run(
            range(self.LINK_S), beats=beats, contact=lambda t: 100 if t >= self.LINK_S else None,
            strap=lambda t: TRUE_HR if t >= self.LINK_S else None,
        ))

    def test_they_stand_in_for_the_minutes_before_the_link(self):
        hr = self._late_link(_beats(self.LINK_S + 120, TRUE_HR))
        assert hr[0] is None  # no beats behind it yet
        assert set(hr[strap_hr.BEAT_WINDOW_S + 1:]) == {TRUE_HR}

    def test_one_premature_beat_costs_nothing(self):
        beats = _beats(self.LINK_S + 120, TRUE_HR)
        at, rate = beats[1000]
        beats[1000] = (at - 0.15, rate)
        assert set(self._late_link(beats)[strap_hr.BEAT_WINDOW_S + 1:]) == {TRUE_HR}

    def test_beats_that_do_not_bear_out_their_rate_are_not_used(self):
        """A dry strap: the rate it states and the beats it counts are two things."""
        beats = _beats(400, 95, stated=TRUE_HR) + _beats(self.LINK_S + 120, TRUE_HR, start_s=400)
        hr = self._late_link(beats)
        assert set(hr[:400]) == {None} and set(hr[440:]) == {TRUE_HR}

    def test_every_second_beat_missed_agrees_with_itself_and_is_still_not_used(self):
        """E-S285: half the beats, each stating half the rate, are consistent and wrong; the live strap says so."""
        assert set(self._late_link(_beats(self.LINK_S + 120, TRUE_HR / 2))[:self.LINK_S]) == {None}

    def test_beats_missed_for_the_first_minutes_alone_are_not_used_either(self):
        """The later beats match the live strap; that says nothing of the half rate before them."""
        hr = self._late_link(_beats(700, TRUE_HR / 2) + _beats(self.LINK_S + 120, TRUE_HR, start_s=700))
        assert set(hr[:700]) == {None} and set(hr[740:]) == {TRUE_HR}

    @pytest.mark.parametrize(("hole_s", "before"), [(25, TRUE_HR), (100, None)])
    def test_a_hole_in_them_is_no_heart_rate_and_a_long_one_parts_what_the_live_strap_bears_out(self, hole_s, before):
        hr = self._late_link(_beats(400, TRUE_HR) + _beats(self.LINK_S + 120, TRUE_HR, start_s=400 + hole_s))
        assert set(hr[strap_hr.BEAT_WINDOW_S + 1:398]) == {before}
        assert set(hr[405:400 + hole_s]) == {None} and set(hr[440 + hole_s:]) == {TRUE_HR}

    def test_beats_never_seen_beside_the_live_strap_are_not_used(self):
        assert set(self._late_link(_beats(self.LINK_S, TRUE_HR))[:self.LINK_S]) == {None}


class TestGapsAndDropouts:
    def test_no_heart_rate_is_made_up_beside_a_discarded_second(self):
        """Smart recording left out 890-920, between a wrong second and a right one."""
        data = parse_fit(_run(range(300, 900), skip=range(891, 920)).fit_bytes)
        assert data.records[890].hr is None and data.records[890].hr_discarded
        assert {r.hr for r in data.records[891:920]} == {None}
        assert len(data.records) == RUN_S

    def test_a_discarded_stretch_is_no_dropout_and_the_sensors_own_gap_is(self):
        assert "hr_dropouts" not in (_transform(_run(range(600))).anomalies or [])

        def lost(t: int) -> int | None:
            return None if 1000 <= t < 1100 else TRUE_HR
        assert "hr_dropouts" in _transform(_run(hr=lost, strap=lost)).anomalies


class TestTheRunsFigures:
    """What counts the heart rate: the run's own figures, each lap's, the load."""

    #: Discarded seconds of :data:`RUN_S`: the bad ones and the settling after them.
    @staticmethod
    def _discarding(seconds: int) -> ff.CensusFit:
        return _run(range(seconds - strap_hr.SETTLE_S))

    def test_four_fifths_measured_is_the_runs_heart_rate(self):
        shape = self._discarding(RUN_S // 5)
        tr = _transform(shape)
        assert shape.listing["averageHR"] > TRUE_HR + 5  # what the watch says of it
        assert (tr.avg_hr, tr.max_hr) == (TRUE_HR, TRUE_HR)
        assert tr.strap_hr == {"measured_s": 2400, "timer_s": RUN_S, "avg": TRUE_HR, "max": TRUE_HR, "speed_ratio": 1.0}
        assert tr.hr_load_score is not None

    def test_one_second_less_is_only_a_part_of_it(self):
        tr = _transform(self._discarding(RUN_S // 5 + 1))
        assert tr.avg_hr is None and tr.max_hr is None and tr.hr_load_score is None
        assert (tr.strap_hr["avg"], tr.strap_hr["measured_s"]) == (TRUE_HR, 2399)
        assert "missing_hr_data" not in (tr.anomalies or [])

    def test_the_pace_load_does_not_move(self):
        shape = _run(range(900))
        tr, bare = _transform(shape), _transform(_run(range(900), contact=lambda t: None, strap=lambda t: None))
        assert tr.load_basis == bare.load_basis == LoadBasis.PACE and tr.load_score == bare.load_score

    def test_without_a_threshold_pace_part_of_a_heart_rate_rates_no_run(self):
        metrics = {"lthr_run": 172, "resting_hr": 50}
        assert _transform(self._discarding(RUN_S // 5), metrics).load_basis == LoadBasis.HR
        tr = _transform(self._discarding(RUN_S // 5 + 1), metrics)
        assert tr.load_basis == LoadBasis.DURATION and tr.intensity_ratio is None

    def test_a_lap_never_falls_back_to_the_watchs_average(self):
        """The first lap is wrong for half its seconds, so its average, which counts them, lies inside what the rest
        of it read; the second is wrong for a tenth; the third is clean."""
        shape = _run(contact=lambda t: 0 if t < 500 or 1000 <= t < 1070 else 100, lap_s=1000,
                     hr=lambda t: WRONG_HR if t < 500 or 1000 <= t < 1070 else TRUE_HR + (40 if t == 999 else 0),
                     strap=lambda t: TRUE_HR + (40 if t == 999 else 0))
        laps = [(s.avg_hr, s.max_hr) for s in _transform(shape).splits]
        assert laps == [(None, None), (TRUE_HR, TRUE_HR), (TRUE_HR, TRUE_HR)]

    def test_the_speed_is_read_beside_the_heart_rate_it_goes_with(self):
        """A slow start the strap did not measure: the run's speed is not the speed its heart rate goes with."""
        tr = _transform(_run(range(570), speed=lambda t: 2.0 if t < 600 else 3.0))
        assert tr.strap_hr["speed_ratio"] == pytest.approx(3.0 / 2.8, abs=0.002)

    def test_standing_is_no_speed_beside_it(self):
        """Five minutes at a crossing with the strap reading: the run's own speed leaves them out."""
        tr = _transform(_run(range(570), speed=lambda t: 2.0 if t < 600 else 0.0 if t < 900 else 3.0))
        assert tr.strap_hr["speed_ratio"] == pytest.approx(3.0 / ((600 * 2.0 + 2100 * 3.0) / 2700), abs=0.002)

    def test_part_of_a_heart_rate_labels_no_run(self):
        """Without a threshold pace the label reads the heart rate: an easy half is not an easy run."""
        metrics = {"lthr_run": 172, "resting_hr": 50}
        whole, part = (_transform(self._discarding(s), metrics) for s in (RUN_S // 5, RUN_S // 5 + 1))
        assert (whole.session_intent["primary"], part.session_intent["primary"]) == ("recovery", "unclassified")

    def test_a_kilometre_with_too_little_of_it_has_no_average(self):
        """A watch without laps: the kilometres traen cuts itself."""
        splits = _transform(_run(range(400), laps=False)).splits
        assert [s.avg_hr for s in splits] == [None, None, *[TRUE_HR] * 7]

    def test_zones_count_only_what_was_measured(self):
        zones = _transform(_run(range(900))).zone_distribution
        assert sum(zones.values()) == pytest.approx((RUN_S - 900 - strap_hr.SETTLE_S) / 60, abs=0.2)


class TestDecoupling:
    """A half that kept under four fifths of its heart rate gives no drift (E-S288)."""

    @staticmethod
    def _drifting(kept_share: float) -> float | None:
        """Steady pace, heart rate rising 0.12 bpm a minute; the end of the first half lost its strap."""
        def hr(t: int) -> int:
            return round(140 + 0.12 * t / 60)
        half = (600, 3300)  # the work after ten minutes, halved
        lost = range(half[1] - round((1 - kept_share) * (half[1] - half[0])) + strap_hr.SETTLE_S, half[1])
        shape = ff.run_with_strap_record(timer_s=6000, hr=lambda t: WRONG_HR if t in lost else hr(t), strap=hr,
                                         contact=lambda t: 0 if t in lost else 100)
        return _transform(shape).hr_pace_decoupling

    def test_a_fifth_lost_leaves_the_drift_and_more_takes_it(self):
        whole = self._drifting(1.02)
        assert whole is not None and self._drifting(0.85) == pytest.approx(whole, rel=0.2)
        assert self._drifting(0.75) is None


def test_the_clock_of_a_pause_settles_the_strap():
    """Contact is counted on the watch's clock: a strap settles on the skin while the runner stands."""
    start = ff.FIT_T0
    records = [FitRecord(timestamp=start + ff.timedelta(seconds=s), hr=TRUE_HR, power=None, speed=3.0, cadence=86,
                         altitude=None, position=None) for s in (*range(5), *range(65, 80))]
    strap = [strap_hr.StrapSecond(100, TRUE_HR)] * len(records)
    assert strap_hr.keep_strap_hr(records, strap, strap_hr.StoredBeats())
    assert [r.hr for r in records] == [None] * 5 + [TRUE_HR] * 15
