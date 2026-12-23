"""The bout detector: which source a session's reps come from, what a session without reps reads as,
the masks, and the label's own reading. How reps are found in a stream is ``test_rep_finder``."""

from __future__ import annotations

import pytest

from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import (
    Output,
    WatchStep,
    bouts_from_typed_laps,
    detect_bouts,
)
from traen.transformers.domain_classifier import classify_session
from traen.transformers.rep_finder import level_speed
from traen.transformers.threshold_resolver import ResolvedThresholds

LT1, FTP = 195, 260


def _thresholds(lower: float, upper: float, metric: str = "power", sport: str = "bike") -> ResolvedThresholds:
    return ResolvedThresholds(
        lower_boundary=lower,
        upper_boundary=upper,
        metric=metric,
        sport=sport,
        upper_source="ftp",
        lower_source="test_fraction_proxy",
        lower_basis="fixed_fraction_proxy",
    )


RIDE = _thresholds(LT1, FTP)
RUN = _thresholds(3.12, 4.0, "speed", "run")
SWIM = _thresholds(1.0, 1.18, "speed", "swim")


def _detect(stream, thresholds=RIDE, *, output=None, paused=None, observed=None, **sources):
    """``detect_bouts`` the way the transform calls it: the output is the recording's own power or
    speed, 0 on a pause and None on a second without a reading."""
    if output is None and thresholds.metric != "heart_rate":
        output = stream
    values = None if output is None else Output([
        0.0 if paused and paused[i] else None if observed and not observed[i] else value
        for i, value in enumerate(output)
    ], "power" if thresholds.sport == "bike" else "speed")
    return detect_bouts(stream, thresholds, output=values, paused=paused, observed=observed, **sources)


def _blocks(*blocks: tuple[int, float]) -> list[float]:
    return [value for seconds, value in blocks for _ in range(seconds)]


def _bounds(result) -> list[tuple[int, int]]:
    return [(bout.start_sec, bout.end_sec) for bout in result.work_bouts]


def _laps(*laps: tuple[str, int], placed: bool = True, distance: float | None = None) -> list[SplitResult]:
    offset, out = 0, []
    for order, (kind, seconds) in enumerate(laps):
        out.append(SplitResult(split_order=order, duration_seconds=seconds, split_type=kind, lap_trigger="manual",
                               stream_offset_s=offset if placed else None, distance_meters=distance))
        offset += seconds
    return out


class TestReps:
    @pytest.mark.parametrize(("reps", "rep", "rest", "structure", "band"), [
        (8, (120, 300), (120, 120), "short_intervals", "above_threshold"),
        (4, (300, 258), (120, 120), "long_intervals", "near_threshold"),
        (10, (20, 286), (40, 120), "micro_intervals", "above_threshold"),
        (10, (10, 400), (120, 100), "sprint_repeats", "sprint"),
        # The recovery is ridden at 200 W, above LT1.
        (3, (600, 232), (180, 200), "long_intervals", "tempo"),
    ])
    def test_a_set_is_its_reps_and_is_named_by_their_length(self, reps, rep, rest, structure, band):
        stream = _blocks((600, 150), *([rep, rest] * reps), (300, 130))
        result = _detect(stream)
        period = rep[0] + rest[0]
        assert _bounds(result) == [(600 + i * period, 600 + i * period + rep[0]) for i in range(reps)]
        assert result.structure == structure
        assert {bout.dominant_band for bout in result.work_bouts} == {band}
        # The work window runs from the first stretch at LT1 to the last, whatever the reps are.
        assert (result.warmup_seconds, result.cooldown_seconds) == (600, 300 + (rest[0] if rest[1] < LT1 else 0))

    def test_reps_of_several_lengths_are_still_reps(self):
        stream = _blocks((300, 150), *(b for s in (420, 300, 600, 300) for b in ((s, 255), (180, 120))), (300, 130))
        result = _detect(stream)
        assert [bout.duration_seconds for bout in result.work_bouts] == [420, 300, 600, 300]
        assert result.structure == "long_intervals"

    @pytest.mark.parametrize("reps", [
        [(60, 325), (120, 300), (240, 280), (120, 300), (60, 325)],  # a pyramid
        [(600, 260), (300, 280), (120, 312)],  # a ladder
        [(300, 300), (1200, 262)],  # a 5 min and a 20 min test
        [(1200, 250), *[(60, 330)] * 6],  # a long block before six short reps
        [(240, 290), (110, 290), (105, 290), (240, 290)],  # a rep a corner cut in two
    ])
    def test_hard_efforts_are_reps_whatever_their_lengths(self, reps):
        result = _detect(_blocks((900, 150), *(block for rep in reps for block in (rep, (150, 130))), (600, 130)))
        assert [bout.duration_seconds for bout in result.work_bouts] == [seconds for seconds, _ in reps]
        assert result.structure.endswith("_intervals")

    def test_three_climbs_of_an_endurance_ride_leave_it_steady(self):
        """Hard efforts that do not repeat, in a ride held at one level for nine tenths of its time."""
        climbs = [(2700, 170), (180, 275), (2700, 170), (300, 262), (1800, 170), (100, 290), (1800, 170)]
        result = _detect(_blocks(*climbs))
        assert (len(result.work_bouts), result.structure) == (1, "continuous")

    @pytest.mark.parametrize("seconds", [[26, 31, 29, 33, 30, 28, 31, 29], [30] * 8])
    def test_thirty_second_reps_stay_a_set_when_an_edge_is_a_few_seconds_off(self, seconds):
        stream = _blocks((900, 150), *(block for s in seconds for block in ((s, 250), (60 - s, 120))), (600, 130))
        result = _detect(stream)
        assert (len(result.work_bouts), result.structure) == (8, "short_intervals")

    def test_strides_beside_a_main_set_do_not_name_the_session(self):
        strides, main = [(20, 390), (60, 150)] * 4, [(600, 250), (180, 130)] * 2
        result = _detect(_blocks((600, 150), *strides, (120, 150), *main, (300, 130)))
        assert [bout.duration_seconds for bout in result.work_bouts] == [20] * 4 + [600] * 2
        assert result.structure == "long_intervals"

    def test_a_short_surge_at_tempo_is_no_rep(self):
        """Twenty seconds at tempo is traffic; the same twenty seconds above threshold is a stride."""
        surges = _blocks((900, 150), *([(20, 230), (100, 150)] * 6), (600, 150))
        assert len(_detect(surges).work_bouts) == 1
        strides = _blocks((900, 150), *([(20, 330), (100, 150)] * 6), (600, 150))
        assert len(_detect(strides).work_bouts) == 6

    def test_the_reps_are_read_on_the_output_when_the_only_threshold_is_a_heart_rate(self):
        """Before the first FTP a ride's thresholds are heart-rate ones; heart rate lags the work and
        never falls to easy in a short recovery. Its power still shows the reps."""
        power = _blocks((600, 130), *([(180, 280), (90, 120)] * 6), (300, 110))
        heart = _blocks((600, 120), (6 * 270, 162), (300, 120))
        result = _detect(heart, _thresholds(145, 170, "heart_rate"), output=power)
        assert _bounds(result) == [(600 + i * 270, 780 + i * 270) for i in range(6)]
        assert {bout.avg_intensity for bout in result.work_bouts} == {162}  # banded on the threshold's metric

    def test_a_ride_with_no_output_is_unread(self):
        heart = _blocks((600, 120), *([(300, 168), (180, 125)] * 5), (300, 115))
        result = _detect(heart, _thresholds(145, 170, "heart_rate"))
        assert (len(result.work_bouts), result.structure) == (1, "unread")


class TestTwoReps:
    """Two efforts are two reps when they are alike and the athlete rode or ran between them (D163);
    two halves of one effort either side of a stop are one."""

    @pytest.mark.parametrize(("rep", "rest"), [
        ((1080, 230), (300, 145)),
        ((1200, 260), (120, 130)),
        ((1200, 230), (120, 130)),  # a tenth of the rep: two reps at any band
    ])
    def test_two_with_a_ridden_recovery_are_reps(self, rep, rest):
        result = _detect(_blocks((720, 140), rep, rest, rep, (300, 130)))
        assert _bounds(result) == [(720, 720 + rep[0]), (720 + rep[0] + rest[0], 720 + 2 * rep[0] + rest[0])]
        assert result.structure == "long_intervals"

    @pytest.mark.parametrize("blocks", [
        [(720, 140), (1200, 222), (45, 0), (1200, 222), (300, 130)],  # a traffic light
        [(720, 140), (1200, 222), (180, 0), (1200, 222), (300, 130)],  # a puncture
        [(720, 140), (600, 260), (45, 0), (600, 260), (300, 130)],  # a 20 min test with a stop
        [(3600, 200), (900, 0), (2700, 200)],  # a cafe
        [(600, 140), (1800, 222), (90, 0), (1710, 222), (300, 130)],  # a coasted descent
    ])
    def test_a_stop_leaves_one_effort(self, blocks):
        result = _detect(_blocks(*blocks))
        assert (len(result.work_bouts), result.structure) == (1, "continuous")

    def test_a_standing_stop_in_gps_jitter_leaves_one_effort(self):
        """An unpaused stop still carries 0.1 to 0.5 m/s."""
        stream = _blocks((600, 2.8), (1200, 3.9)) + [0.1, 0.3, 0.5, 0.2] * 30 + _blocks((1200, 3.9), (300, 2.8))
        result = _detect(stream, RUN)
        assert (len(result.work_bouts), result.structure) == (1, "continuous")

    def test_two_reps_after_a_warm_up_effort_are_still_two(self):
        """A 5 min opener at tempo before 2 x 20 min: the pair repeats, and most of the work is in it."""
        result = _detect(_blocks((900, 150), (300, 215), (300, 140), (1200, 240), (300, 140), (1200, 240), (300, 130)))
        assert [bout.duration_seconds for bout in result.work_bouts] == [300, 1200, 1200]

    @pytest.mark.parametrize("efforts", [
        [(480, 265), (2400, 160), (480, 265)],  # 2 x 8 min, 40 min apart
        [(180, 330), (1800, 150), (720, 275)],  # a 3 and a 12 min test, half an hour apart
        [(300, 320), (1200, 150), (1200, 262)],  # a 5 and a 20 min test, 20 min apart
    ])
    def test_two_hard_efforts_are_reps_however_far_apart(self, efforts):
        result = _detect(_blocks((1500, 150), *efforts, (900, 140)))
        assert [bout.duration_seconds for bout in result.work_bouts] == [efforts[0][0], efforts[2][0]]

    def test_the_longer_of_two_alike_is_not_what_the_session_was_about(self):
        """Two tempo climbs 40 min apart are no set, and neither of them is one steady effort."""
        result = _detect(_blocks((1500, 150), (480, 220), (2400, 160), (500, 220), (900, 140)))
        assert (len(result.work_bouts), result.structure) == (1, "stochastic")

    def test_a_standing_stop_in_a_tempo_effort_leaves_it_one_after_a_long_warm_up(self):
        result = _detect(_blocks((2400, 150), (480, 247), (60, 0), (480, 247), (1800, 140)))
        assert (_bounds(result), result.structure) == ([(2400, 3420)], "continuous")

    @pytest.mark.parametrize("thresholds", [RIDE, None])
    def test_two_cafe_stops_leave_an_endurance_ride_one_effort(self, thresholds):
        stream = _blocks((2400, 172), (1500, 0), (2400, 175), (1500, 0), (2400, 170))
        result = detect_bouts(stream, thresholds, output=Output(stream, "power"))
        assert (len(result.work_bouts), result.structure) == (1, "continuous")

    def test_a_lopsided_pair_is_no_set(self):
        result = _detect(_blocks((600, 140), (2400, 230), (300, 130), (300, 230), (300, 130)))
        assert len(result.work_bouts) == 1


class TestWithoutReps:
    @pytest.mark.parametrize(("stream", "thresholds"), [
        ([150] * 3600, RIDE),
        # Easy running whose pace straddles LT1 every four minutes (D239), and a ride that does.
        (_blocks(*([(200, 3.2), (40, 3.0)] * 17), (200, 3.2)), RUN),
        (_blocks(*([(300, 205), (60, 180)] * 15), (300, 205)), RIDE),
    ])
    def test_one_level_is_one_effort(self, stream, thresholds):
        result = _detect(stream, thresholds)
        assert _bounds(result) == [(0, len(stream))]
        assert result.structure == "continuous"

    @pytest.mark.parametrize("edges", [((600, 110), (600, 105)), ((300, 90), (300, 130), (400, 110))])
    def test_an_easy_ride_is_steady_without_its_warm_up_and_cool_down(self, edges):
        """It never crosses LT1, so only its level says where the steady part begins."""
        *opening, closing = edges
        result = _detect(_blocks(*opening, (2400, 165), closing))
        start = sum(seconds for seconds, _ in opening)
        assert (_bounds(result), result.structure) == ([(start, start + 2400)], "continuous")
        assert (result.warmup_seconds, result.cooldown_seconds) == (start, closing[0])

    def test_a_ride_that_neither_repeats_nor_holds_a_level_is_stochastic(self):
        climbs = [(400, 235), (900, 140), (900, 240), (300, 60), (150, 300), (1100, 150), (700, 215), (600, 120)]
        result = _detect(_blocks((900, 150), *climbs))
        assert (len(result.work_bouts), result.structure) == (1, "stochastic")

    @pytest.mark.parametrize(("easy", "effort"), [
        ((1500, 150), (1200, 255)),
        ((1800, 200), (1100, 255)),  # a 20 min test whose edges came out short, after riding above LT1
        ((1800, 200), (660, 290)),  # all else was steady: an 11 min time trial in an easy hour
    ])
    def test_one_long_effort_is_the_bout(self, easy, effort):
        result = _detect(_blocks(easy, effort, (600, easy[1] - 10)))
        assert _bounds(result) == [(easy[0], easy[0] + effort[0])]
        assert result.structure == "continuous"

    def test_a_run_that_steps_up_through_its_paces_is_one_effort(self):
        """Each pace is within 13 % of the typical one. Whether decoupling can be read on it is the
        figure's own rule (``DECOUPLING_MAX_CHANGE``)."""
        result = _detect(_blocks((1800, 3.04), (1800, 3.40), (900, 3.70)), RUN)
        assert result.structure == "continuous"

    @pytest.mark.parametrize(("rep_s", "reps"), [(60, 6), (90, 8), (45, 10)])
    def test_hill_reps_run_slower_than_the_flat_are_reps_on_their_level_speed(self, rep_s, reps):
        """3.0 m/s up 6 % costs what 4.1 costs on the flat, and the jog down 3.25 costs less than an
        easy run: on raw speed the rep is the slowest stretch of the session."""
        run = [(900, 3.2, 0.0), *([(rep_s, 3.0, 6.0), (120, 3.25, -6.0)] * reps), (600, 3.2, 0.0)]
        stream = _blocks(*((s, speed) for s, speed, _ in run))
        level = [level_speed(speed, grade) for s, speed, grade in run for _ in range(s)]
        result = _detect(stream, RUN, output=level)
        assert _bounds(result) == [(900 + i * (rep_s + 120), 900 + i * (rep_s + 120) + rep_s) for i in range(reps)]
        assert len(_detect(stream, RUN).work_bouts) == 1


class TestWithoutAThreshold:
    """The years before a first FTP, and a day whose only threshold is a heart rate: nothing says which
    output is work, so only reps that come back count."""

    @staticmethod
    def _found(*blocks, metric="power"):
        stream = _blocks(*blocks)
        return detect_bouts(stream, None, output=Output(stream, metric))

    def test_a_set_is_found_and_its_bouts_name_no_band(self):
        result = self._found((900, 150), *([(300, 240), (180, 130)] * 4), (600, 130))
        assert _bounds(result) == [(900 + i * 480, 1200 + i * 480) for i in range(4)]
        assert result.structure == "long_intervals"
        assert {bout.dominant_band for bout in result.work_bouts} == {"unknown"}

    def test_the_set_is_the_line_its_other_reps_are_held_to(self):
        """The last rep all out is no longer alike, and is a rep; an opener below the set is none."""
        result = self._found((900, 3.0), (100, 3.6), (120, 2.6), *([(90, 4.5), (90, 2.4)] * 7), (75, 5.5), (900, 2.9),
                             metric="speed")
        assert [bout.duration_seconds for bout in result.work_bouts] == [90] * 7 + [75]

    @pytest.mark.parametrize("blocks", [
        [(3600, 170)],
        [(1200, 170), (240, 230), (1500, 165), (500, 215), (1300, 170)],  # two climbs, not alike
        [(1200, 170), (300, 230), (1500, 165), (300, 230), (1200, 170)],  # two alike, 25 min apart
        # A hilly ride with one alike pair among its climbs.
        [(900, 150), (720, 240), (400, 90), (200, 270), (500, 120), (240, 260), (400, 100), (840, 215), (900, 120)],
    ])
    def test_a_ride_without_a_set_has_no_reps(self, blocks):
        assert len(self._found(*blocks).work_bouts) == 1

    def test_an_easy_run_cut_by_lights_and_descents_has_no_reps(self):
        stretches = [(560, 3.0), (310, 3.2), (270, 3.0), (440, 3.1), (390, 3.0)]
        breaks = [(70, 0), (60, 2.4), (55, 0), (125, 2.4), (300, 2.5)]
        blocks = [block for pair in zip(stretches, breaks) for block in pair]
        assert len(self._found(*blocks, metric="speed").work_bouts) == 1

    @pytest.mark.parametrize(("lengths", "rest"), [
        ((480, 480, 470, 490), (60, 0)),  # stood between, and the reps hold their length
        ((900, 1200, 840, 1200), (120, 150)),  # blocks of several lengths, ridden between
    ])
    def test_three_and_more_are_a_set_when_they_hold_their_length_or_the_break_was_ridden(self, lengths, rest):
        blocks = [(900, 150), *(block for seconds in lengths for block in ((seconds, 205), rest)), (600, 130)]
        assert [bout.duration_seconds for bout in self._found(*blocks).work_bouts] == list(lengths)


class TestWorkWindow:
    """The warm-up ends at the first sustained crossing of the lower boundary and the cool-down begins
    after the last: one spike at second 3 once cancelled a 15-minute warm-up (audit 2.15)."""

    @pytest.mark.parametrize(("at", "watts"), [(3, [420, 390]), (200, [230] * 20), (2396, [300])])
    def test_a_spike_moves_neither_edge(self, at, watts):
        stream = _blocks((900, 150), (1200, 255), (300, 130))
        stream[at:at + len(watts)] = watts
        result = _detect(stream)
        assert (result.warmup_seconds, result.cooldown_seconds) == (900, 300)
        assert _bounds(result) == [(900, 2100)]

    def test_spikes_alone_leave_the_whole_easy_ride(self):
        stream = [150] * 5400
        for at in (500, 1500, 2500, 3500, 4500):
            stream[at:at + 20] = [230] * 20
        result = _detect(stream)
        assert _bounds(result) == [(0, 5400)]
        assert (result.structure, result.work_bouts[0].dominant_band) == ("continuous", "easy")

    def test_at_most_twenty_minutes_are_warm_up_when_no_rep_says_otherwise(self):
        """A tempo hour ridden from minute 25: too steady to be two parts, too late to strip."""
        result = _detect([190] * 1500 + [200] * 3600)
        assert result.warmup_seconds == 0


class TestPressedLaps:
    def test_the_reps_are_the_laps_that_stand_out(self):
        laps = _laps(("work", 600), ("work", 300), ("work", 120), ("work", 300), ("work", 120), ("work", 300))
        stream = _blocks((600, 150), (300, 255), (120, 130), (300, 255), (120, 130), (300, 150))
        result = _detect(stream, pressed=laps)
        assert _bounds(result) == [(600, 900), (1020, 1320)]
        assert result.structure == "long_intervals"

    def test_two_reps_with_a_standing_rest_are_reps_when_the_athlete_pressed_lap(self):
        """What the stream alone reads as one effort with a stop, the pressed laps state as two."""
        stream = _blocks((600, 150), (1080, 230), (300, 0), (1080, 230), (300, 150))
        laps = _laps(("warmup", 600), ("work", 1080), ("recovery", 300), ("work", 1080), ("cooldown", 300))
        assert len(_detect(stream).work_bouts) == 1
        assert len(_detect(stream, pressed=laps).work_bouts) == 2

    def test_a_rep_over_several_laps_keeps_their_duration_and_distance(self):
        """A pause inside a rep: the bout spans the wall clock and carries the laps' timer time (BH-19)."""
        laps = _laps(("work", 600), ("work", 240), ("work", 260), ("work", 180), ("work", 500), ("work", 300),
                     distance=1000.0)
        laps[2].duration_seconds = 240  # 20 s of it paused
        stream = _blocks((600, 150), (240, 255), (260, 252), (180, 120), (500, 255), (300, 140))
        paused = [700 + 240 <= i < 720 + 240 for i in range(len(stream))]
        result = _detect(stream, pressed=laps, paused=paused, observed=[not p for p in paused])
        assert _bounds(result) == [(600, 1100), (1280, 1780)]
        assert [bout.duration_seconds for bout in result.work_bouts] == [480, 500]
        assert [bout.lap_distance_m for bout in result.work_bouts] == [2000.0, 1000.0]

    def test_laps_that_hold_their_rests_leave_the_stream_to_find_the_reps(self):
        """Two sets of three reps with 35 s standing, lap pressed once a rep: each set's laps run
        together, and the stream shows where the reps ended."""
        group = [(235, 4.15), (35, 0.0)] * 3
        stream = _blocks((750, 3.2), *group, (180, 2.6), *group, (800, 3.1))
        laps = _laps(("work", 750), *[("work", 270)] * 3, ("recovery", 180), *[("work", 270)] * 3, ("work", 800))
        result = _detect(stream, RUN, pressed=laps)
        starts = [750 + i * 270 for i in range(3)] + [1740 + i * 270 for i in range(3)]
        assert _bounds(result) == [(start, start + 235) for start in starts]

    def test_a_lap_pressed_for_another_reason_leaves_the_stream_to_find_the_reps(self):
        stream = _blocks((600, 150), *([(180, 290), (120, 120)] * 5), (300, 130))
        result = _detect(stream, pressed=_laps(("work", 1000), ("work", 1400)))
        assert len(result.work_bouts) == 5


class TestTypedLaps:
    """A swim's laps, a rendered plan's steps, and the pressed laps of a session with no output."""

    CSS_TEST = [("warmup", 390), *([("work", 45), ("rest", 15)] * 4), ("work", 120), ("work", 330),
                ("work", 270), ("work", 160), ("cooldown", 360)]

    def test_a_swim_is_its_laps_whatever_its_speed_says(self):
        """A watch counts lengths and rest reliably, and per-second swim speed is the least
        trustworthy stream there is: both maximal efforts of a CSS test are laps of their own."""
        laps = _laps(*self.CSS_TEST, placed=False)
        result = bouts_from_typed_laps([1.05] * sum(lap.duration_seconds for lap in laps), SWIM, laps)
        assert [bout.duration_seconds for bout in result.work_bouts] == [45] * 4 + [120, 330, 270, 160]

    def test_a_swim_without_laps_invents_nothing(self):
        result = bouts_from_typed_laps(_blocks((600, 1.05), (120, 1.3), (600, 1.05)), SWIM, [])
        assert (result.work_bouts, result.structure) == ([], "continuous")
        assert result.label_reading().seconds == 0

    @pytest.mark.parametrize(("swum", "structure"), [(80, "short_intervals"), (100, "continuous")])
    def test_a_pool_lap_that_holds_its_rest_leaves_the_rest(self, swum, structure):
        """Ten 100 m laps, each starting 100 s after the one before: 80 s of timer time leaves 20 s."""
        laps = _laps(*[("work", 100)] * 10)
        for lap in laps:
            lap.duration_seconds = swum
        assert bouts_from_typed_laps([1.2] * 1000, SWIM, laps).structure == structure

    def test_a_plan_with_two_work_parts_back_to_back_is_one_effort(self):
        laps = _laps(("work", 600), ("work", 600), ("recovery", 300))
        assert bouts_from_typed_laps([255] * 1500, RIDE, laps).structure == "continuous"
        laps = _laps(("work", 600), ("recovery", 60), ("work", 600))
        assert bouts_from_typed_laps([255] * 1260, RIDE, laps).structure == "long_intervals"

    def test_laps_are_placed_by_the_wall_clock_when_they_carry_it(self):
        """A paused ride: lap durations are timer time, the stream is wall clock."""
        laps = _laps(("warmup", 900), ("work", 300), ("recovery", 120), ("work", 300))
        laps[0].duration_seconds = 600
        stream = _blocks((900, 150), (300, 255), (120, 120), (300, 255))
        result = bouts_from_typed_laps(stream, RIDE, laps)
        assert _bounds(result) == [(900, 1200), (1320, 1620)]
        assert {bout.avg_intensity for bout in result.work_bouts} == {255}
        assert result.warmup_seconds == 900


class TestWatchSteps:
    STEPS = [WatchStep("warmup", 0, 600, 600), WatchStep("active", 600, 900, 290, 1000.0),
             WatchStep("recovery", 900, 1020, 120), WatchStep("active", 1020, 1320, 300, 1000.0),
             WatchStep("cooldown", 1320, 1620, 300)]

    def test_every_active_step_is_a_bout_however_it_was_ridden(self):
        result = _detect([150] * 1620, steps=self.STEPS)
        assert _bounds(result) == [(600, 900), (1020, 1320)]
        assert [bout.duration_seconds for bout in result.work_bouts] == [290, 300]
        assert result.structure == "long_intervals"

    def test_the_steps_stand_without_any_output(self):
        """A strap and no power meter: the watch still says which stretch was which."""
        result = _detect([150] * 1620, _thresholds(145, 170, "heart_rate"), steps=self.STEPS)
        assert (_bounds(result), result.structure) == ([(600, 900), (1020, 1320)], "long_intervals")

    def test_a_long_run_cut_into_active_steps_is_no_interval_session(self):
        steps = [WatchStep("active", 0, 1800, 1800), WatchStep("active", 1800, 3600, 1800)]
        result = _detect([150] * 3600, steps=steps)
        assert (len(result.work_bouts), result.structure) == (2, "continuous")


class TestMasks:
    def test_paused_standing_rests_part_the_reps(self):
        """Five 60 s reps, the watch paused at each rest: the pause is a stop, 0 on the output."""
        stream = _blocks((600, 2.8), *([(60, 4.6), (45, 0.0)] * 5), (300, 2.8))
        paused = [value == 0.0 for value in stream]
        result = _detect(stream, RUN, paused=paused, observed=[not p for p in paused])
        assert [bout.duration_seconds for bout in result.work_bouts] == [60] * 5

    def test_a_short_pause_inside_a_rep_is_no_sample_and_no_timer_time(self):
        stream = _blocks((300, 150), (300, 300), (20, 0), (300, 300), (300, 130))
        paused = [600 <= i < 620 for i in range(len(stream))]
        (bout,) = _detect(stream, paused=paused, observed=[not p for p in paused]).work_bouts
        assert (bout.start_sec, bout.end_sec, bout.duration_seconds) == (300, 920, 600)
        assert (bout.band_time["easy"], bout.avg_intensity) == (0, 300)

    def test_a_dropout_is_unknown_and_not_a_rest(self):
        """A power-meter dropout inside a steady effort neither splits it nor reads as easy."""
        stream = _blocks((300, 150), (1500, 230), (120, 0), (1500, 230), (300, 140))
        observed = [not 1800 <= i < 1920 for i in range(len(stream))]
        (bout,) = _detect(stream, observed=observed).work_bouts
        assert (bout.start_sec, bout.end_sec, bout.duration_seconds) == (300, 3420, 3120)
        assert (sum(bout.band_time.values()), bout.avg_intensity) == (3000, 230)

    def test_a_dropout_inside_a_rest_leaves_the_rest(self):
        rest = [(40, 120), (40, 0), (40, 120)]
        stream = _blocks((300, 150), *([(180, 300), *rest] * 5), (300, 130))
        result = _detect(stream, observed=[value > 0 for value in stream])
        assert [bout.duration_seconds for bout in result.work_bouts] == [180] * 5

    @pytest.mark.parametrize("level", [230, 150])
    def test_a_bout_begins_at_its_first_reading(self, level):
        stream = _blocks((1500, 0), (1200, level))
        (bout,) = _detect(stream, observed=[value > 0 for value in stream]).work_bouts
        assert (bout.start_sec, bout.end_sec, bout.duration_seconds) == (1500, 2700, 1200)

    def test_nothing_recorded_has_no_bout(self):
        result = _detect([0] * 600, observed=[False] * 600)
        assert (result.work_bouts, result.structure) == ([], "unread")

    @pytest.mark.parametrize("mask", ["paused", "observed"])
    def test_a_mask_must_match_the_stream(self, mask):
        with pytest.raises(ValueError, match=mask):
            detect_bouts([200] * 100, RIDE, **{mask: [True] * 99})


class TestLabelReading:
    """What the session label reads is apart from the reps: splitting or joining them moves nothing."""

    def test_reps_found_in_the_stream_leave_the_label_every_stretch_at_lt1(self):
        stream = _blocks((600, 150), *([(600, 232), (180, 200)] * 3), (300, 130))
        reading = _detect(stream).label_reading()
        assert (reading.seconds, reading.band_seconds["tempo"], reading.band_seconds["easy"]) == (2340, 2340, 0)

    def test_pressed_reps_are_read_without_the_warm_up_around_them(self):
        stream = _blocks((600, 200), (300, 255), (120, 200), (300, 255), (300, 130))
        laps = _laps(("work", 600), ("work", 300), ("work", 120), ("work", 300), ("work", 300))
        assert _detect(stream, pressed=laps).label_reading().seconds == 600
        assert _detect(stream).label_reading().seconds == 1320

    def test_strides_do_not_take_the_label_of_the_run_before_them(self):
        """Ten 20 s strides as watch steps reach three minutes above threshold after 50 easy minutes."""
        stream = _blocks((3000, 3.3), *([(20, 5.0), (60, 2.4)] * 10))
        steps = [WatchStep("warmup", 0, 3000, 3000)]
        for start in range(3000, 3800, 80):
            steps += [WatchStep("active", start, start + 20, 20), WatchStep("recovery", start + 20, start + 80, 60)]
        result = _detect(stream, RUN, steps=steps)
        assert (len(result.work_bouts), result.structure) == (10, "micro_intervals")
        assert classify_session(result, total_duration_s=3800).primary == "endurance"

    def test_heart_rate_does_not_label_reps_it_cannot_follow(self):
        """Ten 30 s reps with 60 s easy on a day with a heart-rate threshold only: inside a rep heart rate
        is the recovery's, so the label reads the stretches; reps of 3 min are read as they are."""
        hr = _thresholds(145, 170, "heart_rate", "run")
        for rep, rest, inside, read in ((30, 60, 138, 600), (180, 60, 172, 1800)):
            stream = _blocks((600, 130), *([(rep, inside), (rest, 160)] * 10), (300, 130))
            speed = _blocks((600, 2.6), *([(rep, 5.0), (rest, 2.4)] * 10), (300, 2.6))
            steps = [WatchStep("warmup", 0, 600, 600)]
            for start in range(600, 600 + 10 * (rep + rest), rep + rest):
                steps += [WatchStep("active", start, start + rep, rep),
                          WatchStep("recovery", start + rep, start + rep + rest, rest)]
            result = _detect(stream, hr, output=speed, steps=steps)
            assert (len(result.work_bouts), result.label_reading().seconds) == (10, read)

    def test_an_easy_session_reads_every_second(self):
        reading = _detect([150] * 3600).label_reading()
        assert (reading.seconds, reading.band_seconds["easy"]) == (3600, 3600)

    def test_an_endurance_ride_in_traffic_reads_endurance(self):
        """65 % of FTP on the road crosses LT1 at every rise: the seconds under it count too."""
        stream = _blocks(*([(10, 205), (20, 150)] * 60 + [(35, 205), (20, 150)]) * 5)
        assert _detect(stream).label_reading().band_seconds["easy"] > 6000
        assert classify_session(_detect(stream), total_duration_s=len(stream)).primary == "endurance"

    def test_reps_parted_by_a_pause_are_efforts_of_their_own(self):
        """Five 3 min reps, the watch paused at each rest: one 15 min effort would read threshold
        (``domain_classifier.VO2MAX_MAX_EFFORT_MINUTES``)."""
        stream = _blocks((600, 150), *([(180, 290), (120, 0)] * 5), (300, 130))
        paused = [value == 0 for value in stream]
        result = _detect(stream, paused=paused, observed=[not p for p in paused])
        assert [effort.seconds for effort in result.label_reading().efforts] == [180] * 5
        assert classify_session(result, total_duration_s=1800).primary == "vo2max"

    def test_sprints_found_in_the_stream_are_sprints_to_the_label(self):
        stream = _blocks((900, 150), *([(12, 360), (48, 100)] * 20), (600, 130))
        result = _detect(stream)
        assert result.structure == "sprint_repeats"
        assert classify_session(result, total_duration_s=len(stream)).primary == "sprint"
