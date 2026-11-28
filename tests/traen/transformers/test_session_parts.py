"""Session parts: a run's or ride's structure from the watch's steps, the laps pressed, or none.

Survey finding H2 (2026-11-23): an easy run's 1 km auto-laps were titled as reps, because the
title read each lap's zone guess. These tests hold the source order (``session_parts``' docstring)
and the title it gives, on synthetic lap and step shapes.
"""

from __future__ import annotations

from dataclasses import replace

from tests.traen.transformers.test_interval_detector import HR_ZONES, PACE_ZONES, POWER_ZONES
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import WatchStep
from traen.transformers.interval_detector import classify_splits
from traen.transformers.session_parts import (
    label_laps,
    parts_from_pressed_laps,
    parts_from_watch_steps,
    session_parts,
)
from traen.transformers.title_generator import generate_title
from traen.zone_defaults import RUN_HR_DEFAULTS

RUN_ZONES = [HR_ZONES, PACE_ZONES]
#: Friel's run heart-rate table (Z2 0.85-0.90 of LTHR), threshold 165 bpm.
RUN_HR = replace(HR_ZONES, zones=[dict(z) for z in RUN_HR_DEFAULTS])


def _lap(order: int, seconds: int, metres: float, pace: str, hr: int, trigger: str, *,
         power: int | None = None, offset: int | None = None) -> SplitResult:
    return SplitResult(split_order=order, duration_seconds=seconds, distance_meters=metres, avg_pace=pace,
                       avg_hr=hr, avg_power=power, lap_trigger=trigger, stream_offset_s=offset)


def _easy_auto_lap_run() -> list[SplitResult]:
    """25 min easy with 1 km auto-laps, HR drifting from 138 to 150 (LTHR 165), pace 5:05-6:16:
    the zone rule types these laps warm-up, work and recovery."""
    shape = [(347, "5:47", 138), (305, "5:05", 146), (327, "5:27", 139), (337, "5:37", 150)]
    laps = [_lap(i, s, 1000.0, pace, hr, "distance") for i, (s, pace, hr) in enumerate(shape)]
    return laps + [_lap(4, 193, 513.0, "6:16", 152, "session_end")]


def _title(sport: SportType, minutes: int, laps: list[SplitResult], parts, **summary) -> str:
    return generate_title(sport_type=sport, duration_minutes=minutes, splits=laps, session_intent=None,
                          parts=parts, **summary)


class TestNoRecordedStructure:
    def test_an_easy_run_with_auto_laps_is_one_steady_part(self):
        laps = _easy_auto_lap_run()
        classify_splits(laps, SportType.RUN, RUN_ZONES)
        assert "work" in {lap.split_type for lap in laps}  # the guess the title read before
        parts = session_parts(SportType.RUN, laps, [], RUN_ZONES)
        assert parts.source == "steady"
        title = _title(SportType.RUN, 25, laps, parts, avg_pace="5:37")
        assert title == "Run: 25 min @5:37/km"

    def test_the_zone_labels_of_a_lap_without_steps_stand(self):
        """The threshold-test lap match and the benchmarks read ``work`` laps; without steps the
        stored labels stay the zone rule's (the design review)."""
        laps = _easy_auto_lap_run()
        classify_splits(laps, SportType.RUN, RUN_ZONES)
        before = [lap.split_type for lap in laps]
        label_laps(laps, session_parts(SportType.RUN, laps, [], RUN_ZONES))
        assert [lap.split_type for lap in laps] == before

    def test_laps_that_do_not_say_how_they_ended_keep_the_lap_path(self):
        laps = [_lap(i, 360, 1000.0, "6:00", 140, None) for i in range(5)]
        assert session_parts(SportType.RUN, laps, [], RUN_ZONES) is None


class TestPressedLaps:
    def test_auto_laps_merge_into_the_lap_the_athlete_closed(self):
        """A lap's trigger says how it ended: the warm-up's auto-laps and its pressed end are one part."""
        laps = [_lap(0, 360, 1000.0, "6:00", 135, "distance"), _lap(1, 240, 667.0, "6:00", 137, "manual"),
                _lap(2, 240, 1000.0, "4:00", 170, "manual"), _lap(3, 120, 300.0, "6:40", 150, "manual"),
                _lap(4, 240, 1000.0, "4:00", 172, "manual"), _lap(5, 300, 800.0, "6:15", 145, "session_end")]
        parts = parts_from_pressed_laps(laps)
        assert [p.duration_seconds for p in parts] == [600, 240, 120, 240, 300]
        assert parts[0].distance_meters == 1667.0 and parts[0].avg_pace == "6:00"
        title = _title(SportType.RUN, 25, laps, session_parts(SportType.RUN, laps, [], RUN_ZONES))
        assert title == "Run: 10 min WU, 2x1km @4:00/km, P. 2:00, 5 min CD"

    def test_only_the_last_lap_pressed_is_no_structure(self):
        laps = [_lap(0, 360, 1000.0, "6:00", 140, "distance"), _lap(1, 200, 600.0, "5:33", 141, "manual")]
        assert parts_from_pressed_laps(laps) is None

    def test_heart_rate_zone_two_is_no_work(self):
        """A pressed easy run in HR Z2 (0.85-0.89 of LTHR) at easy pace has no work part: heart
        rate calls work from Friel's Z3 (E-S119)."""
        hr_only = [RUN_HR]
        laps = [_lap(i, 600, 1700.0, "5:53", 145 + i, "manual") for i in range(3)]
        laps.append(_lap(3, 300, 850.0, "5:53", 146, "session_end"))
        parts = session_parts(SportType.RUN, laps, [], hr_only)
        assert "work" not in {p.split_type for p in parts.parts}
        assert _title(SportType.RUN, 35, laps, parts, avg_pace="5:53") == "Run: 35 min @5:53/km"

    def test_pressed_strides_are_read_by_pace(self):
        """20 s pressed strides: too short for heart rate (E-S63), fast enough by pace."""
        laps = [_lap(0, 1200, 3500.0, "5:43", 140, "manual")]
        for rep in range(4):
            laps.append(_lap(1 + 2 * rep, 20, 92.0, "3:37", 141, "manual"))
            laps.append(_lap(2 + 2 * rep, 60, 150.0, "6:40", 146, "manual"))
        laps[-1] = _lap(8, 300, 810.0, "6:10", 142, "session_end")
        parts = session_parts(SportType.RUN, laps, [], RUN_ZONES)
        assert [p.split_type for p in parts.parts].count("work") == 4

    def test_a_zwift_workout_reads_as_it_did(self):
        """Zwift closes one manual lap per workout step."""
        power = [POWER_ZONES]
        shape = [(600, 170), (1080, 264), (300, 165), (1080, 264), (600, 160)]
        laps = [_lap(i, s, s * 9.0, None, 140, "manual", power=w) for i, (s, w) in enumerate(shape)]
        laps[-1].lap_trigger = "session_end"
        parts = session_parts(SportType.BIKE, laps, [], power)
        before = generate_title(SportType.BIKE, 61, classify_splits(laps, SportType.BIKE, power), None)
        assert _title(SportType.BIKE, 61, laps, parts) == before
        assert before == "Bike: 10 min WU, 18 min @264w, 5 min @165w, 18 min @264w, 10 min CD"


def _stride_steps(reps: int = 6) -> list[WatchStep]:
    steps = [WatchStep("warmup", 0, 2040, 2040, 6040.0)]
    t = 2040
    for rep in range(reps):
        steps.append(WatchStep("active", t, t + 21, 21 if rep % 2 else 22, 85.0 + 4 * rep))
        t += 21
        if rep < reps - 1:
            steps.append(WatchStep("recovery", t, t + 60, 60, 170.0))
            t += 60
    steps.append(WatchStep("cooldown", t, t + 232, 232, 658.0))
    return steps


class TestTheWatchsSteps:
    def test_strides_are_reps_by_time_and_the_auto_laps_are_the_warm_up(self):
        steps = _stride_steps()
        laps = [_lap(i, 340, 1000.0, "5:40", 150, "distance", offset=i * 340) for i in range(6)]
        laps.append(_lap(6, 0, 40.0, "6:10", 148, "manual", offset=2040))
        for i, step in enumerate(steps[1:], start=7):
            laps.append(_lap(i, step.duration_seconds, step.distance_m, "4:00", 150, "manual", offset=step.start_sec))
        parts = session_parts(SportType.RUN, laps, steps, RUN_ZONES)
        assert parts.source == "watch_steps"
        title = _title(SportType.RUN, 45, laps, parts)
        assert title.startswith("Run: 34 min WU, 6x22s @")
        assert title.endswith(", P. 1:00, 3:52 CD")  # the 232 s cool-down as measured (D-3)
        label_laps(laps, parts)
        assert [lap.split_type for lap in laps[:6]] == ["warmup"] * 6
        assert [lap.split_type for lap in laps[7:9]] == ["work", "recovery"]
        assert laps[-1].split_type == "cooldown"

    def test_a_lone_active_step_claims_no_work(self):
        """An interval session repeats work with recovery between (E-S120): warm-up, one 40-min
        active step and a cool-down is a steady run, and its laps keep their zone labels."""
        steps = [WatchStep("warmup", 0, 600, 600, 1700.0), WatchStep("active", 600, 3000, 2400, 7000.0),
                 WatchStep("cooldown", 3000, 3300, 300, 850.0)]
        parts = parts_from_watch_steps(steps)
        assert "work" not in {p.split_type for p in parts}
        laps = [_lap(0, 600, 1700.0, "5:53", 140, "manual", offset=0),
                _lap(1, 2400, 7000.0, "5:43", 160, "manual", offset=600),
                _lap(2, 300, 850.0, "5:53", 140, "session_end", offset=3000)]
        laps[1].split_type = "work"
        label_laps(laps, session_parts(SportType.RUN, laps, steps, RUN_ZONES))
        assert laps[1].split_type == "work"
        assert _title(SportType.RUN, 55, laps, session_parts(SportType.RUN, laps, steps, RUN_ZONES),
                      avg_pace="5:45") == "Run: 55 min @5:45/km"

    def test_a_skipped_step_names_no_rep_set(self):
        """Pressing through the workout's last steps writes active steps of a second or so that
        covered 0 m: no rep was run there, so the title names none ("2x0m" before)."""
        steps = [WatchStep("warmup", 0, 600, 600, 1600.0)]
        t = 600
        for _ in range(3):
            steps += [WatchStep("active", t, t + 90, 90, 400.0), WatchStep("recovery", t + 90, t + 150, 60, 100.0)]
            t += 150
        for seconds in (1, 2):  # skipped: under 2 s, and 2 s covering no ground
            steps += [WatchStep("active", t, t + seconds, seconds, 0.0),
                      WatchStep("recovery", t + seconds, t + seconds + 1, 1, 0.0)]
            t += seconds + 1
        steps.append(WatchStep("cooldown", t, t + 300, 300, 800.0))
        laps = [_lap(i, step.duration_seconds, step.distance_m, "4:00", 150, "manual", offset=step.start_sec)
                for i, step in enumerate(steps)]
        parts = session_parts(SportType.RUN, laps, steps, RUN_ZONES)
        assert _title(SportType.RUN, 30, laps, parts) == "Run: 10 min WU, 3x400m @3:45/km, P. 1:00, 5 min CD"

    def test_an_other_step_claims_no_work(self):
        steps = [WatchStep("other", 0, 300, 300), WatchStep("recovery", 300, 360, 60)]
        assert [p.split_type for p in parts_from_watch_steps(steps)] == ["unclassified", "recovery"]

    def test_a_ride_step_takes_the_stream_power(self):
        steps = [WatchStep("active", 0, 3, 3), WatchStep("rest", 3, 5, 2), WatchStep("active", 5, 8, 3)]
        parts = parts_from_watch_steps(steps, power=[300, 310, None, 100, 0, 290, 300, 310])
        assert [p.avg_power for p in parts] == [305, 50, 300]  # a coast's 0 W counts, a gap does not


class TestTheRepUnit:
    def _reps(self, shape: list[tuple[int, float]]) -> list[SplitResult]:
        laps: list[SplitResult] = []
        for i, (seconds, metres) in enumerate(shape):
            laps.append(SplitResult(split_order=2 * i, duration_seconds=seconds, distance_meters=metres,
                                    avg_pace="3:50", split_type="work", lap_trigger="manual"))
            laps.append(SplitResult(split_order=2 * i + 1, duration_seconds=60, distance_meters=150.0,
                                    avg_pace="6:40", split_type="recovery", lap_trigger="manual"))
        return laps[:-1]

    def test_timed_reps_read_by_time(self):
        laps = self._reps([(20, 85.0), (21, 94.0), (22, 101.0)])
        assert "3x21s" in generate_title(SportType.RUN, 10, laps, None)

    def test_measured_reps_read_by_distance(self):
        laps = self._reps([(238, 1000.0), (245, 1000.0), (251, 1000.0)])
        assert "3x1km" in generate_title(SportType.RUN, 20, laps, None)


def _pressed(hr: int, seconds: int, zones: list) -> list[str]:
    """The part types of a pressed run of three laps whose middle lap is at ``hr``, by heart rate alone."""
    laps = [_lap(0, 600, 1700.0, None, 130, "manual"), _lap(1, seconds, 300.0, None, hr, "manual"),
            _lap(2, 600, 1700.0, None, 130, "session_end")]
    return [p.split_type for p in session_parts(SportType.RUN, laps, [], zones).parts]


class TestTheHeartRateLine:
    def test_zone_three_is_work_and_zone_two_is_not(self):
        assert _pressed(151, 300, [RUN_HR])[1] == "work"  # 0.915 of LTHR
        assert _pressed(146, 300, [RUN_HR])[1] != "work"  # 0.885 of LTHR

    def test_heart_rate_types_a_part_from_a_minute(self):
        assert _pressed(155, 59, [RUN_HR])[1] == "unclassified"
        assert _pressed(155, 60, [RUN_HR])[1] == "work"


class TestTheRepUnitOnATrack:
    def test_gps_noisy_track_reps_read_by_distance(self):
        laps: list[SplitResult] = []
        for i, (seconds, metres) in enumerate([(90, 392.0), (90, 412.0), (91, 401.0), (89, 405.0)]):
            laps.append(SplitResult(split_order=2 * i, duration_seconds=seconds, distance_meters=metres,
                                    avg_pace="3:45", split_type="work", lap_trigger="manual"))
            laps.append(SplitResult(split_order=2 * i + 1, duration_seconds=90, distance_meters=200.0,
                                    avg_pace="7:30", split_type="recovery", lap_trigger="manual"))
        assert "4x402m" in generate_title(SportType.RUN, 20, laps[:-1], None)  # by distance, not "4x90s"


class TestNoZones:
    def test_pressed_strides_are_not_typed_without_zones(self):
        """Without a zone set of its own no part is typed (E-S169): the median rule that typed
        the faster half of the parts work is gone."""
        laps = [_lap(0, 1200, 3500.0, "5:43", 140, "manual")]
        for rep in range(4):
            laps.append(_lap(1 + 2 * rep, 20, 92.0, "3:37", 141, "manual"))
            laps.append(_lap(2 + 2 * rep, 60, 150.0, "6:40", 146, "manual"))
        laps[-1] = _lap(8, 300, 810.0, "6:10", 142, "session_end")
        parts = session_parts(SportType.RUN, laps, [], [])
        assert {p.split_type for p in parts.parts} == {"unclassified"}


class TestAfterTheWorkout:
    def test_laps_after_the_last_step_keep_their_labels(self):
        steps = [WatchStep("warmup", 0, 600, 600, 1700.0), WatchStep("active", 600, 620, 20, 90.0),
                 WatchStep("recovery", 620, 680, 60, 150.0), WatchStep("active", 680, 700, 20, 90.0),
                 WatchStep("cooldown", 700, 1000, 300, 850.0)]
        laps = [_lap(i, s.duration_seconds, s.distance_m, "5:00", 140, "manual", offset=s.start_sec)
                for i, s in enumerate(steps)]
        after = _lap(5, 2400, 7000.0, "5:43", 140, "session_end", offset=1000)
        after.split_type = "unclassified"
        label_laps(laps + [after], session_parts(SportType.RUN, laps + [after], steps, RUN_ZONES))
        assert laps[-1].split_type == "cooldown"
        assert after.split_type == "unclassified"
