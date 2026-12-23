"""The watch's own steps through the parser and the transform (WP15).

A watch that runs a structured session writes one FIT ``split`` message (global 312) per step,
while its laps say nothing of the kind: every lap carries one intensity and no step index, a long
step is cut into its auto-laps, and today's lap typing reads the strides as unclassified and the
jogs as work (the matching review). Each test here runs FIT bytes shaped like the watch's
(``fit_factory.run_with_watch_steps`` / ``ride_with_watch_steps``, synthetic values) through
``parse_fit`` and ``GarminTransformer`` and measures the result against the steps the file states.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.traen.transformers import fit_encoder as sim_fit
from tests.traen.transformers import fit_factory as ff
from traen.analytics.adherence import classify
from traen.enums import SportType
from traen.schemas.interval_adherence import AdherenceVerdict, BoutOutcome
from traen.transformers import garmin
from traen.transformers.bout_detector import WatchStep, WorkBout
from traen.transformers.fit_parser import (
    LAP_TRIGGERS,
    FitData,
    FitRecord,
    FitSession,
    FitSplit,
    parse_fit,
    watch_steps,
)
from traen.transformers.garmin import GarminTransformer
from traen.transformers.interval_analytics import _comparable_sets, _watch_sets

RUN_METRICS = {"threshold_speed": 3.7, "lthr_run": 172, "resting_hr": 50}
RIDE_METRICS = {"ftp": 280, "lthr_bike": 165, "resting_hr": 50}

def _timed(name: str, intent: str, minutes: float, **extra) -> dict:
    return {"type": "segment", "name": name, "intent": intent,
            "prescription": {"mode": "time", "time_minutes": minutes}, **extra}


#: The plan the easy run with strides was done from: the easy block authored as WORK (the review's
#: authoring), four 20 s strides with 60 s jogs, and a 5 min cool-down.
STRIDES_PLAN = [
    _timed("Easy", "work", 20.0, targets={"rpe": {"min": 2, "max": 3}}),
    {"type": "repeat", "name": "Strides", "repeat": {"count": 4}, "children": [
        _timed("Stride", "work", 0.3333), _timed("Jog", "recovery", 1.0, recovery={"style": "jog"}),
    ]},
    _timed("Easy finish", "cooldown", 5.0),
]


def _transform(shape: ff.WatchStepsFit, metrics: dict):
    return GarminTransformer().transform(shape.listing, metrics, parse_fit(shape.fit_bytes))


def _bout_seconds(analysis: dict | None) -> list[int]:
    return [b["duration_sec"] for s in (analysis or {}).get("sets", []) for b in s["bouts"]]


class TestTheSplitMessages:
    def test_the_parser_reads_every_split_by_number(self):
        shape = ff.run_with_watch_steps()
        fit = parse_fit(shape.fit_bytes)
        kinds = [s.split_type for s in fit.splits]
        # The nine steps, then run/walk detection's run, which the profile numbers 17.
        assert kinds == [f"interval_{k}" for k, *_ in shape.steps] + ["17"]
        warmup = fit.splits[0]
        kind, start_s, timer_s, metres = shape.steps[0]
        assert warmup.start == (ff.FIT_T0 + timedelta(seconds=start_s)).replace(tzinfo=None)
        assert warmup.end == warmup.start + timedelta(seconds=timer_s - 1)
        assert (warmup.timer_s, warmup.elapsed_s, warmup.distance_m) == (timer_s, timer_s, pytest.approx(metres))

    def test_the_watch_steps_are_the_interval_splits_alone(self):
        shape = ff.run_with_watch_steps()
        steps = watch_steps(parse_fit(shape.fit_bytes))
        assert [s.split_type.removeprefix("interval_") for s in steps] == [k for k, *_ in shape.steps]

    def test_a_free_runs_one_whole_run_split_is_no_step_data(self):
        """53 free runs carry one ``interval_active`` split for the whole run: not a structure."""
        fit = parse_fit(ff.run_with_watch_steps(steps=False, free_run_split=True).fit_bytes)
        assert [s.split_type for s in fit.splits] == ["interval_active"]
        assert watch_steps(fit) == []

    def test_a_file_without_split_messages_has_none(self):
        fit = parse_fit(ff.run_with_watch_steps(steps=False).fit_bytes)
        assert fit.splits == [] and watch_steps(fit) == []

    def test_a_clock_jump_moves_the_steps_with_the_records(self):
        """A watch clock that jumped forward is cut out of the timeline (BH-07), and the steps after
        the jump move back with the records, so they keep their place on the stream."""
        jump = 6 * 3600
        messages = ff.garmin_watch_header()
        for k, t in enumerate([*range(600), *(t + 600 + jump for t in range(600))]):
            messages.append(ff.fit_record(t, heart_rate=150, enhanced_speed=3.0, distance=round(3.0 * (k + 1), 2)))
        messages.append(ff.fit_split("interval_warmup", 0, 600, distance_m=1800.0, index=0))
        messages.append(ff.fit_split("interval_active", 600 + jump, 600, distance_m=1800.0, index=1))
        messages.append(ff.fit_session("running", timer_s=1200, elapsed_s=1200, distance_m=3600.0))
        fit = parse_fit(sim_fit.encode_fit(messages))
        assert fit.clock_jump_s == jump
        warmup, active = watch_steps(fit)
        assert active.start - warmup.start == timedelta(seconds=600)
        assert active.end - active.start == timedelta(seconds=599)


class TestLapTriggers:
    def test_a_lap_keeps_its_own_trigger(self):
        """``distance`` and ``session_end`` used to read ``unknown``."""
        laps = parse_fit(ff.run_with_watch_steps().fit_bytes).laps
        assert [lap.trigger for lap in laps[:4]] == ["distance", "distance", "distance", "manual"]
        assert laps[-1].trigger == "session_end"
        assert {lap.trigger for lap in laps} <= LAP_TRIGGERS

    def test_a_trigger_outside_the_profile_reads_unknown(self):
        messages = [*ff.garmin_watch_header(), ff.fit_record(0, heart_rate=140, enhanced_speed=3.0),
                    ff.fit_lap(0, 1, lap_trigger=9),
                    ff.fit_session("running", timer_s=1, elapsed_s=1)]
        (lap,) = parse_fit(sim_fit.encode_fit(messages)).laps
        assert lap.trigger == "unknown"


class TestStepsBecomeBouts:
    def test_every_active_step_is_a_bout_whatever_its_length(self):
        tr = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        assert _bout_seconds(tr.interval_analysis) == [ff.STRIDES_REP_S] * ff.STRIDES_REPS

    def test_the_recoveries_between_them_are_the_watch_recovery_steps(self):
        tr = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        recoveries = [r["duration_sec"] for s in tr.interval_analysis["sets"] for r in s["recoveries"]]
        assert recoveries == [ff.STRIDES_JOG_S] * (ff.STRIDES_REPS - 1)

    def test_the_analysis_stores_every_step_and_a_step_is_one_whatever_its_laps(self):
        shape = ff.run_with_watch_steps()
        tr = _transform(shape, RUN_METRICS)
        stored = tr.interval_analysis["watch_steps"]
        assert [(s["kind"], s["start_sec"], s["duration_sec"]) for s in stored] == [
            (k, start, timer) for k, start, timer, _ in shape.steps
        ]
        # The warm-up is one step over its three 1 km auto-laps and the lap that ended it.
        assert sum(1 for lap in tr.splits if lap.stream_offset_s < stored[0]["end_sec"]) == 4
        assert stored[0]["end_sec"] == stored[1]["start_sec"] == ff.STRIDES_WARMUP_S
        assert stored[0]["distance_m"] == pytest.approx(shape.steps[0][3])
        assert stored[1]["avg_speed"] == pytest.approx(ff.STRIDES_REP_SPEED, abs=0.01)

    def test_a_pause_inside_a_step_leaves_it_its_timer_time(self):
        tr = _transform(ff.run_with_watch_steps(pause_s=30), RUN_METRICS)
        warmup = tr.interval_analysis["watch_steps"][0]
        assert warmup["duration_sec"] == ff.STRIDES_WARMUP_S
        assert warmup["end_sec"] - warmup["start_sec"] == ff.STRIDES_WARMUP_S + 30

    def test_step_data_changes_no_load_and_no_label(self):
        """The steps change no load and no session label: those are the same as for the same
        file without its split messages. They do make the title and the lap labels
        (``session_parts``), and nothing else about a lap."""
        with_steps = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        without = _transform(ff.run_with_watch_steps(steps=False), RUN_METRICS)
        for name in ("load_score", "load_basis", "hr_load_score", "intensity_ratio", "zone_distribution",
                     "session_intent", "hr_pace_decoupling", "peak_efforts"):
            assert getattr(with_steps, name) == getattr(without, name), name
        for lap_with, lap_without in zip(with_steps.splits, without.splits, strict=True):
            lap_without.split_type = lap_with.split_type
            assert lap_with == lap_without

    def test_the_title_and_the_lap_labels_are_the_steps(self):
        """Survey finding H2: the auto-laps inside the warm-up step are no reps, and the strides
        are there, by time, however short."""
        tr = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        assert tr.interval_summary == "Run: 20 min WU, 4x20s @3:37/km, P. 1:00, 5 min CD"
        assert [s.split_type for s in tr.splits] == (
            ["warmup"] * 4 + ["work", "recovery"] * 3 + ["work", "cooldown"]
        )

    def test_a_ride_reads_its_steps(self):
        shape = ff.ride_with_watch_steps()
        tr = _transform(shape, RIDE_METRICS)
        assert [s["kind"] for s in tr.interval_analysis["watch_steps"]] == [k for k, *_ in shape.steps]
        bouts = [b for s in tr.interval_analysis["sets"] for b in s["bouts"]]
        assert [b["duration_sec"] for b in bouts] == [360, 360, 360]
        assert all(b["avg_power"] == pytest.approx(265, abs=1) for b in bouts)
        # The warm-up's two time-triggered auto-laps are one step.
        assert tr.interval_analysis["watch_steps"][0]["end_sec"] == 600
        assert tr.interval_summary == "Bike: 10 min WU, 3x6 min @265w, P. 3:00, 10 min CD"

    @pytest.mark.parametrize(("shape", "metrics", "bouts"), [
        (ff.run_with_watch_steps, RUN_METRICS, [ff.STRIDES_REP_S] * ff.STRIDES_REPS),
        (ff.ride_with_watch_steps, RIDE_METRICS, [360, 360, 360]),
    ])
    def test_the_steps_are_read_with_a_heart_rate_alone(self, shape, metrics, bouts):
        """No speed and no power: the watch closes each step's lap as a pressed one, and the laps typed
        on heart rate are no better a reading of the session than the steps."""
        recording = shape()
        fit = parse_fit(recording.fit_bytes)
        for record in fit.records:
            record.speed = record.power = None
        tr = GarminTransformer().transform(recording.listing, metrics, fit)
        assert _bout_seconds(tr.interval_analysis) == bouts
        assert len(tr.interval_analysis["watch_steps"]) == len(recording.steps)


def _work_bout(start: int, seconds: int, band: str) -> WorkBout:
    return WorkBout(start_sec=start, end_sec=start + seconds, duration_seconds=seconds, avg_intensity=1.0,
                    peak_intensity=1.0, dominant_band=band)


class TestTheWatchsSets:
    """A set of the analysis is a run the watch made: its heuristics do not split a repeat."""

    def test_a_repeat_is_one_set_whatever_the_length_of_its_reps(self):
        steps, start = [WatchStep("warmup", 0, 600, 600)], 600
        for seconds in (60, 60, 120, 120):
            steps += [WatchStep("active", start, start + seconds, seconds),
                      WatchStep("recovery", start + seconds, start + seconds + 60, 60)]
            start += seconds + 60
        steps[-1] = WatchStep("cooldown", start - 60, start + 240, 300)  # the watch skips the last jog
        bouts = [_work_bout(s.start_sec, s.duration_seconds, "above_threshold") for s in steps if s.kind == "active"]
        assert len(_comparable_sets(bouts, [1.0] * start)) == 2  # the change of length splits a detector's bouts
        assert _watch_sets(bouts, steps) == [bouts]

    def test_a_step_that_is_no_recovery_between_two_efforts_ends_a_set(self):
        steps = [WatchStep("active", 0, 300, 300), WatchStep("rest", 300, 360, 60), WatchStep("active", 360, 660, 300),
                 WatchStep("other", 660, 960, 300), WatchStep("active", 960, 1260, 300),
                 WatchStep("recovery", 1260, 1320, 60), WatchStep("active", 1320, 1620, 300)]
        bouts = [_work_bout(s.start_sec, 300, "tempo") for s in steps if s.kind == "active"]
        assert _watch_sets(bouts, steps) == [bouts[:2], bouts[2:]]


class TestWhichRecordingsReadSteps:
    """``garmin._watch_step_windows``: the steps on the stream, or none for a recording that
    keeps today's rules."""

    @staticmethod
    def _fit(*, session_count: int = 1, starts: tuple = (0, 600)) -> FitData:
        t0 = datetime(2026, 10, 14, 8, 0)
        records = [FitRecord(timestamp=t0 + timedelta(seconds=i), hr=140, power=None, speed=3.0, cadence=85,
                             position=None, altitude=None) for i in range(1200)]
        splits = [
            FitSplit(split_type=kind, start=None if start is None else t0 + timedelta(seconds=start),
                     end=None if start is None else t0 + timedelta(seconds=start + 599),
                     timer_s=600.0, elapsed_s=600.0, distance_m=1800.0)
            for kind, start in zip(("interval_warmup", "interval_active"), starts, strict=True)
        ]
        return FitData(records=records, laps=[], session=FitSession(sport="running", total_time_s=1200,
                                                                       total_distance_m=3600.0),
                       session_count=session_count, splits=splits)

    def test_a_run_reads_its_steps_back_to_back(self):
        windows = garmin._watch_step_windows(self._fit(), SportType.RUN)
        assert [(w.kind, w.start_sec, w.end_sec, w.duration_seconds) for w in windows] == [
            ("warmup", 0, 600, 600), ("active", 600, 1200, 600),
        ]

    @pytest.mark.parametrize("sport", [SportType.SWIM, SportType.STRENGTH, SportType.OTHER])
    def test_only_a_run_or_a_ride_reads_steps(self, sport):
        assert garmin._watch_step_windows(self._fit(), sport) == []

    def test_a_multisport_file_keeps_todays_rules(self):
        assert garmin._watch_step_windows(self._fit(session_count=3), SportType.RUN) == []

    def test_a_step_with_no_wall_clock_start_keeps_todays_rules(self):
        assert garmin._watch_step_windows(self._fit(starts=(0, None)), SportType.RUN) == []


class TestNoStepData:
    def test_a_free_run_reads_as_no_step_data(self):
        free = _transform(ff.run_with_watch_steps(steps=False, free_run_split=True), RUN_METRICS)
        none = _transform(ff.run_with_watch_steps(steps=False), RUN_METRICS)
        assert free == none

    def test_a_recording_without_split_messages_keeps_the_detectors_bouts(self):
        """The detector's bouts, and its 20 s strides are the watch's."""
        tr = _transform(ff.run_with_watch_steps(steps=False), RUN_METRICS)
        assert "watch_steps" not in tr.interval_analysis
        assert _bout_seconds(tr.interval_analysis) == [ff.STRIDES_REP_S] * 4


class TestTheComparisonReadsTheSteps:
    def test_the_easy_run_with_strides_was_done_as_planned(self):
        """The review's run: the easy block authored as work is the warm-up, no rep (M2), and the
        strides pair with the watch's active steps, so the reps are the four strides, all found."""
        tr = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        result = classify(SportType.RUN, STRIDES_PLAN, tr.interval_analysis, RUN_METRICS)
        assert [(s.set_id, s.planned_count, s.actual_count, s.missed_count, s.extra_count) for s in result.sets] == [
            (1, 4, 4, 0, 0),
        ]
        assert result.summary_notes[0] == "Completed 4/4 planned reps"
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED

    def test_without_the_steps_the_strides_still_read_as_planned(self):
        """The same run with the steps' bouts but no step sequence (what reading only the active
        steps gives): the 20 min block has no active step its size, and being no rep it is not
        missed either."""
        tr = _transform(ff.run_with_watch_steps(), RUN_METRICS)
        bouts_only = {"sets": tr.interval_analysis["sets"]}
        result = classify(SportType.RUN, STRIDES_PLAN, bouts_only, RUN_METRICS)
        assert all(c.planned is None or c.planned.set_id == 1 for c in result.bout_comparisons)
        assert not any(c.outcome == BoutOutcome.MISSED for c in result.bout_comparisons)
