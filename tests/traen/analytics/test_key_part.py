"""What was measured of a session's key part (``analytics.key_part``), on invented sessions.

Each case is one a wrong figure would mislead a coach on; the numbers behind the first two are the published
group means the rule was chosen on (E-S310, Schoenmakers 2019), and the rest are made up.
"""

from __future__ import annotations

import datetime as dt
from itertools import accumulate
from types import SimpleNamespace

import pytest

from traen.analytics.adherence import adherence_to_dict, classify, declares_test
from traen.analytics.efficiency import ResolvedEffort
from traen.analytics.key_part import KeyPartInputs, ZoneMinutes, hold_changes, key_part_facts
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload
from traen.transformers.plan_flattener import flatten_plan

PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "lthr_run": 170.0, "css": 1.25}
ZONES = {
    ("bike", "power"): [{"name": "Z1", "lower": None, "upper": 0.55}, {"name": "Z2", "lower": 0.55, "upper": 0.75},
                        {"name": "Z3", "lower": 0.75, "upper": 0.9}, {"name": "Z4", "lower": 0.9, "upper": 1.05},
                        {"name": "Z5", "lower": 1.05, "upper": None}],
    ("run", "heart_rate"): [{"name": "Z2", "lower": 0.8, "upper": 0.9}, {"name": "Z4", "lower": 0.95, "upper": 1.0}],
}


def _step(minutes=None, *, metres=None, intent="work", percent=None, zone=None, of=None, rpe=None, name="Step"):
    prescription = {"mode": "time", "time_minutes": minutes} if minutes else {"mode": "distance",
                                                                             "distance_meters": metres}
    targets: dict = {}
    if percent or zone:
        targets["intensity"] = {k: v for k, v in (("percent", percent), ("zone", zone), ("of", of)) if v}
    if rpe:
        targets["rpe"] = {"min": rpe, "max": rpe}
    return {"type": "segment", "name": name, "intent": intent, "activity": "run", "prescription": prescription,
            "targets": targets}


def _repeat(count, *children):
    return {"type": "repeat", "name": "Set", "repeat": {"count": count}, "children": list(children)}


def _bouts(spans, outputs, *, kind="speed", confidence="high", artifacts=(), end_hr=None, source=None, hr=None,
           grades=None):
    rows = []
    for n, ((start, end), value) in enumerate(zip(spans, outputs, strict=True)):
        rows.append({
            "order": n + 1, "start_sec": start, "end_sec": end, "duration_sec": end - start,
            "distance_m": value * (end - start) if kind == "speed" else None,
            "avg_speed": value if kind == "speed" else None, "avg_power": value if kind == "power" else None,
            "avg_hr": hr, "end_hr": end_hr[n] if end_hr else None,
            "quality": {"hr_valid": True, "output_valid": True, "output_source": source or kind,
                        "output_confidence": confidence, "avg_grade_pct": grades[n] if grades else 0.0,
                        "grade_variable": False,
                        "artifacts": list(artifacts)},
        })
    return rows


def _watch(bouts):
    """The watch's own active steps where these bouts are."""
    kept = ("start_sec", "end_sec", "duration_sec", "distance_m", "avg_speed", "avg_power", "avg_hr")
    return [{"order": n + 1, "kind": "active"} | {key: b[key] for key in kept} for n, b in enumerate(bouts)]


def _spans(count, work, rest, start=600):
    return [(start + n * (work + rest), start + n * (work + rest) + work) for n in range(count)]


def _facts(structure, *, sport="run", bouts=None, watch_steps=None, info=None, zone=None, stream=None,
           report=None, commented=False, rpe=None, profile=PROFILE, anchor_status=None, **row):
    row = {"data_tier": "full", "duration_minutes": 60, "hr_source": HrSource.PAIRED_SENSOR} | row
    analysis = None if bouts is None else {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": []}]}
    if watch_steps is not None:
        analysis = (analysis or {"sets": []}) | {"watch_steps": watch_steps}
    activity = ActivityResult(
        sport_type=SportType(sport), started_at=dt.datetime(2026, 7, 9), interval_analysis=analysis, **row
    )
    plan = flatten_plan(SportType(sport), structure)
    adherence = adherence_to_dict(classify(
        sport=SportType(sport), session_structure=structure, interval_analysis=analysis, athlete_metrics=profile,
        general_info=info, zone_sets=ZONES,
    ))
    return key_part_facts(KeyPartInputs(
        sport=sport, plan=plan, declared_test=declares_test(info), planned_minutes=60.0, activity=activity,
        adherence=adherence, reps_as_one_effort=0, strength=None, effort=ResolvedEffort(rpe=rpe, rpe_source="athlete"),
        report=report, commented=commented, profile=profile, anchor_status=anchor_status or {}, zone_sets=ZONES,
        size=lambda b: ((b.duration_seconds or 0) / 60, (b.intensity_percent or 0) / 100),
        zone_minutes=lambda steps: zone, stream=lambda: stream,
    ))


def _set_of(count, minutes=4, rest=2, **target):
    return _repeat(count, _step(minutes, **target), _step(rest, intent="recovery"))


FOUR_MIN = {"percent": 100, "of": "threshold_pace"}


# ── how a set held ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("km_h", "half"), [
    ([11.9, 12.2, 12.1, 12.0, 11.8, 12.0], -1.1),  # first to last this set reads as a rise of 0.8 %
    ([12.0, 11.9, 11.5, 11.2, 11.1, 11.3], -5.1),
    ([10.0, 10.1, 10.2, 10.3, 10.4, 10.5], 3.0),
])
def test_a_set_is_read_half_against_half_and_a_late_spurt_does_not_hide_a_fade(km_h, half):
    assert round(hold_changes([v / 3.6 for v in km_h])[0], 1) == half


def test_a_faded_set_says_so_in_words_beside_each_rep():
    speeds = [4.0, 4.0, 3.9, 3.7, 3.7, 3.6]
    facts = _facts([_set_of(6, **FOUR_MIN)], bouts=_bouts(_spans(6, 240, 120), speeds))
    assert facts.held[0] == "Pace of 6 like reps of 4 min, in order: 4:10, 4:10, 4:16, 4:30, 4:30, 4:38 /km."
    assert facts.held[1].startswith("From the first half of them to the second speed fell 7.6 %;")


def test_three_reps_give_their_list_and_no_percentage():
    facts = _facts([_set_of(3, **FOUR_MIN)], bouts=_bouts(_spans(3, 240, 120), [4.0, 3.9, 3.6]))
    assert len(facts.held) == 1 and "%" not in facts.held[0]


def test_the_set_read_is_the_one_with_the_most_work():
    short, long = _set_of(8, 1 / 3, 1, percent=130, of="ftp"), _set_of(3, 10, 5, percent=95, of="ftp")
    spans = _spans(8, 20, 60) + _spans(3, 600, 300, start=2000)
    facts = _facts([short, long], sport="bike",
                   bouts=_bouts(spans, [320] * 8 + [240, 238, 236], kind="power"))
    assert facts.held[0] == "Power of 3 like reps of 10 min, in order: 240, 238, 236 W."


def test_heart_rate_is_compared_only_between_reps_long_enough_for_it_to_settle():
    held = {seconds: _facts([_set_of(3, seconds / 60, **FOUR_MIN)],
                            bouts=_bouts(_spans(3, seconds, 120), [4.0, 4.0, 3.9], end_hr=[165, 169, 174])).held
            for seconds in (180, 170)}
    assert held[180][-1] == ("Heart rate at the end of the first and the last of them: 165 and 174 bpm, "
                             "at 4:10 and 4:16 /km.")
    assert not any("Heart rate" in line for line in held[170])


def test_a_hilly_or_noisy_rep_is_left_out_of_the_change():
    bouts = _bouts(_spans(4, 240, 120), [4.0, 4.0, 3.9, 3.9])
    bouts[1]["quality"]["output_confidence"] = "low"
    facts = _facts([_set_of(4, **FOUR_MIN)], bouts=bouts)
    assert "Pace of 3 like reps" in facts.held[0]
    assert any("uneven ground" in gap for gap in facts.not_observed) and facts.evidence == "partly_measured"


def test_a_rep_with_a_faulty_signal_counts_for_nothing():
    """A spike's mean of 400 W is no rep over its target, and no rise across the set."""
    bouts = _bouts(_spans(3, 240, 120), [250, 251, 400], kind="power")
    bouts[2] |= {"max_power": 2400}
    facts = _facts([_set_of(3, percent=100, of="ftp")], sport="bike", bouts=bouts)
    assert "2 within 5 %, 0 under, 0 over; the mean deviation is +0.2 %" in facts.work[1]
    assert facts.held[0] == "Power of 2 like reps of 4 min, in order: 250, 251 W."
    assert "Reps with a faulty signal: 1. Their output is left out." in facts.not_observed
    assert facts.evidence == "partly_measured"


def test_a_sprint_above_twice_ftp_and_a_hard_start_are_no_faulty_signal():
    bouts = _bouts(_spans(6, 30, 240), [620, 615, 610, 600, 596, 590], kind="power", artifacts=["power_spike"])
    for bout in bouts:
        bout |= {"max_power": 930}
    facts = _facts([_set_of(6, 0.5, 4, percent=240, of="ftp")], sport="bike", bouts=bouts)
    assert "6 within 5 %" in facts.work[1] and "Power of 6 like reps" in facts.held[0]
    assert not any("faulty" in gap for gap in facts.not_observed)


def test_a_short_pause_in_a_rep_keeps_its_heart_rate_and_a_lost_strap_does_not():
    """12 s without a reading in 20 min leave a mean; a strap that read under four fifths of the rep leaves none."""
    bouts = _bouts(_spans(3, 1200, 120), [3.2] * 3, hr=149, end_hr=[150] * 3, artifacts=["hr_dropout"])
    paused = _facts([_set_of(3, 20, zone="Z2", of="lthr_run")], bouts=bouts, duration_minutes=80, avg_hr=140)
    assert "3 in it" in paused.work[1] and not any("faulty" in gap for gap in paused.not_observed)
    bouts[1]["quality"]["hr_valid"] = False
    lost = _facts([_set_of(3, 20, zone="Z2", of="lthr_run")], bouts=bouts, duration_minutes=80, avg_hr=140)
    assert "2 in it" in lost.work[1] and any("faulty signal: 1" in gap for gap in lost.not_observed)


def test_reps_cut_short_stay_in_the_set_and_are_counted():
    """The failure is what a floor on the recorded length would drop: ten 30 s reps, the last three given up on.
    Only the watch's own steps show that a rep was stopped; one found in the signal is shorter there (E-S319)."""
    spans = [(600 + 45 * n, 600 + 45 * n + (30 if n < 7 else 22)) for n in range(10)]
    step = _repeat(10, _step(0.5, percent=120, of="ftp"), _step(0.25, intent="recovery"))
    bouts = _bouts(spans, [300] * 7 + [255, 240, 225], kind="power")
    facts = _facts([step], sport="bike", bouts=bouts, watch_steps=_watch(bouts))
    assert facts.work[0] == "10 of 10 planned reps found, 3 of them cut short."
    detected = _facts([step], sport="bike", bouts=bouts)
    assert detected.work[0] == "10 of 10 planned reps found, 3 of them shorter in the recording than planned."
    assert "Power of 10 like reps" in facts.held[0] and "power fell 12.0 %" in facts.held[1]
    lap = _bouts([(600 + 300 * n, 600 + 300 * n + 179) for n in range(3)], [4.0] * 3, end_hr=[165, 166, 167])
    rounded = _facts([_set_of(3, 3, zone="Z4", of="lthr_run")], bouts=[b | {"avg_hr": 155} for b in lap])
    assert "3 in it" in rounded.work[1] and "cut short" not in rounded.work[0]


@pytest.mark.parametrize("stopped", [0, 2, 4])
def test_a_rep_stopped_before_half_was_begun_and_is_not_missing_from_the_watch(stopped):
    spans = [(600 + 360 * n, 600 + 360 * n + (108 if n == stopped else 240)) for n in range(5)]
    bouts = _bouts(spans, [4.0] * 5)
    facts = _facts([_set_of(5, **FOUR_MIN)], bouts=bouts, watch_steps=_watch(bouts))
    assert facts.work[0] == "4 of 5 planned reps found, and 1 begun and stopped before half (after 1:48 min)."
    assert not any("not among its steps" in gap for gap in facts.not_observed)


def test_a_drill_the_plan_holds_is_no_rep_begun_and_none_more():
    """Four planned 20 s drills run before a set whose last two reps were not: the reps are missing, not begun."""
    bouts = _bouts([(600 + 80 * n, 620 + 80 * n) for n in range(4)] + _spans(3, 240, 120, start=1200), [4.0] * 7)
    drills = _repeat(4, _step(1 / 3, intent="technique"), _step(1, intent="recovery"))
    facts = _facts([drills, _set_of(5, **FOUR_MIN)], bouts=bouts, watch_steps=_watch(bouts))
    assert facts.work[0] == "3 of 5 planned reps found."
    assert any("2 of the planned reps are not among its steps" in gap for gap in facts.not_observed)
    left = [(1920, 1941)]  # the fourth rep, left after 21 s: the four drills are spoken for
    bouts = _bouts([(600 + 80 * n, 620 + 80 * n) for n in range(4)] + _spans(3, 240, 120, start=840) + left, [4.0] * 8)
    fifth = _facts([drills, _set_of(5, **FOUR_MIN)], bouts=bouts, watch_steps=_watch(bouts))
    assert fifth.work[0] == "3 of 5 planned reps found, and 1 begun and stopped before half (after 21 s)."


def test_a_distance_rep_stopped_early_is_counted_and_keeps_its_place_in_the_list():
    def ran(planned, metres, speed):
        spans = [(600 + 500 * n, 600 + 500 * n + round(m / speed)) for n, m in enumerate(metres)]
        bouts = _bouts(spans, [speed] * len(metres))
        reps = _repeat(len(metres), _step(metres=planned, **FOUR_MIN), _step(2, intent="recovery"))
        return _facts([reps], bouts=bouts, watch_steps=_watch(bouts))

    assert ran(1000, [1000] * 4 + [600], 4.0).work[0] == "5 of 5 planned reps found, 1 of them cut short."
    quarters = ran(400, [400] * 6 + [260] * 2, 5.0)  # 52 s of a rep that takes 80
    assert quarters.work[0] == "8 of 8 planned reps found, 2 of them cut short."
    assert "Pace of 8 like reps of 400 m" in quarters.held[0]


@pytest.mark.parametrize("grade", [-1.4, 1.4])
def test_a_last_rep_on_another_slope_gets_no_percentage(grade):
    held = _facts([_set_of(6, **FOUR_MIN)], bouts=_bouts(
        _spans(6, 240, 120), [4.0] * 5 + [4.28 if grade < 0 else 3.72], grades=[0.0] * 5 + [grade])).held
    assert f"the last climbed at {grade:+.1f} % and the others at +0.0 %" in held[1]
    assert not any("against the others" in line for line in held)


def test_reps_run_down_and_then_up_get_their_grades_and_no_percentage():
    bouts = _bouts(_spans(4, 240, 120), [4.2, 4.2, 3.5, 3.5], grades=[-2.5, -2.5, 2.5, 2.5])
    held = _facts([_set_of(4, **FOUR_MIN)], bouts=bouts).held
    assert held[1] == ("The first half of them climbed at -2.5 % and the second at +2.5 %, so their change in pace "
                       "is not given; the last climbed at +2.5 % and the others at -0.8 %, so its change in pace is "
                       "not given.")
    assert not any("fell" in line for line in held)


@pytest.mark.parametrize(("target", "said"), [
    ({"rpe": 8}, "The target was an effort"), ({"percent": 95, "of": "lthr_run"}, "The target was a heart rate"),
    (FOUR_MIN, None),
])
def test_output_that_falls_while_an_effort_or_a_heart_rate_is_held_is_named_as_free_to_fall(target, said):
    held = _facts([_set_of(4, **target)], bouts=_bouts(_spans(4, 240, 120), [4.0, 3.9, 3.8, 3.7], hr=162)).held
    assert any("speed fell" in line for line in held)
    assert any(line.startswith(said or "The target was") for line in held) is (said is not None)


def test_a_long_set_of_short_power_reps_is_read_by_its_halves():
    """26 reps of 30 s fading from 300 to 260 W: a power meter reads them, and nobody reads a list of them."""
    step = _repeat(26, _step(0.5, percent=120, of="ftp"), _step(0.25, intent="recovery"))
    watts = [300 - 40 * n / 25 for n in range(26)]
    facts = _facts([step], sport="bike", bouts=_bouts(_spans(26, 30, 15), watts, kind="power"))
    assert facts.held[0] == "Power of 26 like reps of 30 s, the first half's mean and the second's: 290 and 270 W."
    assert "power fell 7.2 %" in facts.held[1]
    assert not any("short reps" in gap for gap in facts.not_observed)


def test_indoor_power_keeps_its_figure_and_carries_the_trainer_caveat():
    bouts = _bouts(_spans(4, 240, 120), [250] * 4, kind="power")
    indoors = _facts([_set_of(4, percent=100, of="ftp")], sport="bike", bouts=bouts, conditions={"indoor": True})
    outdoors = _facts([_set_of(4, percent=100, of="ftp")], sport="bike", bouts=bouts)
    assert "power did not change" in indoors.held[1]
    assert any("trainer" in gap for gap in indoors.not_observed)
    assert not any("trainer" in gap for gap in outdoors.not_observed)


# ── the work ────────────────────────────────────────────────────────────────


def test_every_rep_on_its_own_metric_is_measured_and_the_deviation_stands_beside_the_count():
    facts = _facts([_step(10, intent="warmup"), _set_of(4, **FOUR_MIN)],
                   bouts=_bouts(_spans(4, 240, 120), [4.0, 3.9, 3.9, 3.7]))
    assert facts.evidence == "measured"
    assert facts.work == [
        "4 of 4 planned reps found.",
        "Against the target pace: 3 within 5 %, 1 under, 0 over; the mean deviation is -3.1 % in speed, "
        "plus for faster.",
        "The reps found hold 16 min of the 16 min planned, 12 min of it on target.",
    ]


def test_a_zone_rep_of_the_right_length_far_below_its_zone_is_not_on_target():
    facts = _facts([_set_of(2, zone="Z4", of="ftp")], sport="bike",
                   bouts=_bouts(_spans(2, 240, 120), [180, 240], kind="power"))
    assert "Against power zone Z4 (225 to 262 W): 1 in it, 1 below, 0 above." in facts.work


def test_a_heart_rate_zone_is_read_where_the_reps_heart_rate_settled():
    """Four-minute reps that reach Z4 have a mean under it, because the climb is in the mean (E-S312)."""
    bouts = _bouts(_spans(4, 240, 120), [4.0] * 4, hr=153, end_hr=[165, 166, 167, 168])
    facts = _facts([_set_of(4, zone="Z4", of="lthr_run")], bouts=bouts)
    assert "by each rep's last 30 s: 4 in it, 0 below, 0 above." in facts.work[1]
    short = _facts([_set_of(4, 2, zone="Z4", of="lthr_run")],
                   bouts=_bouts(_spans(4, 120, 120), [4.0] * 4, hr=150, end_hr=[165] * 4))
    assert not any("zone" in line for line in short.work) and short.evidence == "partly_measured"
    assert any("too short for heart rate to settle" in gap for gap in short.not_observed)


def test_a_heart_rate_reads_the_same_as_a_zone_and_as_a_percentage_of_the_threshold():
    bouts = _bouts(_spans(4, 240, 120), [4.0] * 4, hr=155, end_hr=[164, 165, 166, 167])
    zone = _facts([_set_of(4, zone="Z4", of="lthr_run")], bouts=bouts).work
    share = _facts([_set_of(4, percent=97, of="lthr_run")], bouts=bouts).work
    assert "by each rep's last 30 s: 4 in it" in zone[1]
    assert "by each rep's last 30 s: 4 within 5 %, 0 under, 0 over; the mean deviation is +0.4 %" in share[1]
    assert zone[2] == share[2] == "The reps found hold 16 min of the 16 min planned, 16 min of it on target."


def test_a_watch_step_the_detector_made_no_rep_of_has_its_heart_rate_read_off_the_stream():
    steps = _watch(_bouts(_spans(4, 300, 120), [3.2] * 4, hr=150))
    stream = _stream(40, lambda m: 3.2, lambda m: 165 if (m * 60 - 600) % 420 >= 200 else 140)
    read = _facts([_set_of(4, 5, zone="Z4", of="lthr_run")], bouts=[], watch_steps=steps, stream=stream, avg_hr=150)
    assert "by each rep's last 30 s: 4 in it, 0 below, 0 above." in read.work[1]


def test_a_long_rep_in_a_heart_rate_zone_is_read_on_its_mean_and_not_on_its_drifted_end():
    bouts = _bouts(_spans(3, 1200, 120), [3.2] * 3, hr=149, end_hr=[154, 155, 157])
    facts = _facts([_set_of(3, 20, zone="Z2", of="lthr_run")], bouts=bouts, duration_minutes=80)
    assert "by each rep's mean: 3 in it, 0 below, 0 above." in facts.work[1]


def test_a_rep_on_effort_alone_is_counted_as_found_and_on_no_target():
    facts = _facts([_set_of(4, rpe=8)], bouts=_bouts(_spans(4, 240, 120), [4.0] * 4))
    assert facts.work == ["4 of 4 planned reps found.", "The reps found hold 16 min of the 16 min planned."]
    assert facts.evidence == "partly_measured"
    assert "The target is an effort, which no recording measures." in facts.not_observed


def test_lost_power_is_a_gap_and_no_target_missed():
    facts = _facts([_set_of(4, percent=100, of="ftp")], sport="bike", avg_hr=150,
                   bouts=_bouts(_spans(4, 240, 120), [None] * 4, kind="power", source="none"))
    assert "The recording has no power to compare with the target." in facts.not_observed
    assert facts.evidence == "partly_measured" and not facts.held


def test_an_unfound_rep_is_unknown_unless_the_watch_stepped_through_the_workout():
    found = _bouts(_spans(3, 240, 120), [4.0] * 3)
    plain = _facts([_set_of(4, **FOUR_MIN)], bouts=found)
    assert plain.work[0] == "3 of 4 planned reps found." and plain.evidence == "partly_measured"
    assert any("does not show they were skipped" in gap for gap in plain.not_observed)
    steps = [{"order": n + 1, "kind": "active", "start_sec": b["start_sec"], "end_sec": b["end_sec"],
              "duration_sec": 240, "avg_speed": 4.0, "distance_m": 960.0} for n, b in enumerate(found)]
    stepped = _facts([_set_of(4, **FOUR_MIN)], bouts=found, watch_steps=steps)
    assert stepped.evidence == "measured"
    assert any("not among its steps" in gap for gap in stepped.not_observed)


@pytest.mark.parametrize(("tier", "said"), [
    ("full", "The planned reps were not told apart in the recording"), ("partial", "The recording holds no detail"),
])
def test_steps_too_alike_to_tell_apart_are_no_recording_without_detail(tier, said):
    """A three-hour ride with an hour a little harder in its middle has every second recorded, and one effort."""
    plan = [_step(60, percent=60, of="ftp"), _step(60, percent=70, of="ftp"), _step(60, percent=60, of="ftp")]
    facts = _facts(plan, sport="bike", duration_minutes=180, data_tier=tier)
    assert facts.evidence == "partly_measured" and not facts.held
    assert [gap for gap in facts.not_observed if gap.startswith(said)]


def test_an_easy_run_with_strides_serves_the_run_beside_the_strides():
    strides = _repeat(6, _step(1 / 3, rpe=8), _step(1, intent="recovery"))
    easy = _step(45, percent=70, of="threshold_pace")
    facts = _facts([easy, strides], bouts=_bouts(_spans(6, 20, 60, start=2700), [5.5] * 6),
                   zone=ZoneMinutes("pace", "Z2", 45.0, 41.0, 6.0, 5.0))
    assert "6 of 6 planned reps found." in facts.work
    assert ("The steady part was planned for 45 min in pace Z2; the whole recording has 41 min there, 6 above it "
            "and 5 below it.") in facts.work
    assert "How well the short reps or drills were done was not measured." in facts.not_observed


def test_a_steady_sessions_minutes_are_never_a_share_of_the_whole_recording():
    facts = _facts([_step(10, intent="warmup"), _step(30, zone="Z3", of="threshold_pace")],
                   zone=ZoneMinutes("pace", "Z3", 30.0, 28.0, 2.0, 30.0))
    assert facts.evidence == "measured"
    assert "%" not in " ".join(facts.work)
    assert facts.work[0] == "The whole recording is 60 min against 60 planned, warm-up and cool-down included."


@pytest.mark.parametrize(("source", "evidence", "gap"), [
    (HrSource.PAIRED_SENSOR, "measured", None),
    (HrSource.WRIST_OPTICAL, "partly_measured", "Heart rate came from the wrist"),
    (None, "measured", "Which sensor gave the heart rate"),
])
def test_a_heart_rate_target_read_at_the_wrist_is_only_partly_measured(source, evidence, gap):
    facts = _facts([_step(45, zone="Z2", of="lthr_run")], hr_source=source,
                   zone=ZoneMinutes("heart_rate", "Z2", 45.0, 40.0, 3.0, 2.0))
    assert facts.evidence == evidence
    assert any(gap in text for text in facts.not_observed) if gap else not facts.not_observed[:-1]


def test_a_threshold_too_old_to_be_used_is_not_said_to_be_missing():
    lacking = {k: v for k, v in PROFILE.items() if k != "threshold_speed"}
    for structure, bouts in (([_step(45, percent=75, of="threshold_pace")], None),
                             ([_set_of(2, zone="Z4", of="threshold_pace")], _bouts(_spans(2, 240, 120), [4.0] * 2))):
        for status, said in (({"threshold_speed": "stale_admitted"}, "was stale or provisional that day"),
                             ({}, "had no value that day")):
            facts = _facts(structure, bouts=bouts, profile=lacking, anchor_status=status, distance_km=9.0)
            assert [gap for gap in facts.not_observed if "The threshold the target names" in gap and said in gap]


def test_a_stale_threshold_and_a_flagged_recording_are_said():
    bouts = _bouts(_spans(2, 240, 120), [4.0] * 2)
    stale = _facts([_set_of(2, **FOUR_MIN)], bouts=bouts, anchor_status={"threshold_speed": "stale_admitted"})
    assert "The target rests on a stale threshold." in stale.not_observed and stale.evidence == "measured"
    flagged = _facts([_set_of(2, **FOUR_MIN)], bouts=bouts, anomalies=["athlete_flagged"])
    assert flagged.evidence == "partly_measured"


# ── recoveries ──────────────────────────────────────────────────────────────


def test_the_recoveries_median_stands_through_a_set_break_and_an_unfound_rep():
    two_sets = [_set_of(4, **FOUR_MIN), _step(5, intent="recovery"), _set_of(4, **FOUR_MIN)]
    first, second = _spans(4, 240, 125), _spans(4, 240, 125, start=600 + 4 * 365 + 900)
    whole = _facts(two_sets, bouts=_bouts(first + second, [4.0] * 8))
    assert whole.recoveries == "Recoveries: 2:05 min taken against 2 min prescribed (medians of 7)."
    lacking = _facts(two_sets, bouts=_bouts(first[:2] + second, [4.0] * 6))
    assert lacking.recoveries.startswith("Recoveries: 2:05 min taken against 2 min prescribed")


def test_recoveries_are_not_read_off_reps_found_on_heart_rate():
    facts = _facts([_set_of(4, **FOUR_MIN)], bouts=_bouts(_spans(4, 240, 120), [4.0] * 4, source="none"))
    assert facts.recoveries is None


# ── the steady halves ───────────────────────────────────────────────────────


def _stream(minutes, output, hr, *, grade=None, kind="speed", speed=None):
    bins = minutes * 12
    channels = {kind: [output(n / 12) for n in range(bins)], "hr": [hr(n / 12) for n in range(bins)]}
    if kind == "speed":
        channels["distance"] = [5 * total for total in accumulate(channels["speed"])]
    if speed is not None:
        channels["speed"] = [speed(n / 12) for n in range(bins)]
    if grade is not None:
        channels["grade"] = [grade(n / 12) for n in range(bins)]
    return StreamPayload(step_s=5, channels=channels, pause_masked=True)


def test_a_runner_who_eased_off_shows_although_decoupling_is_refused():
    late = _stream(60, lambda m: 3.0 if m < 35 else 2.82, lambda m: 150 if m < 35 else 146)
    facts = _facts([_step(60, percent=75, of="threshold_pace")], stream=late, hr_pace_decoupling=None)
    assert facts.held == ["The steady part's first half to its second, warm-up left out: "
                          "5:33 to 5:55 /km: speed fell 6.0 %; heart rate 150 to 146 bpm."]


@pytest.mark.parametrize(("target", "said"), [
    ({"zone": "Z2", "of": "lthr_run"}, "a heart rate"), ({"rpe": 3}, "an effort"),
])
def test_a_steady_run_held_on_heart_rate_or_effort_says_its_speed_was_free_to_fall(target, said):
    stream = _stream(90, lambda m: 3.0 if m < 50 else 2.85, lambda m: 148)
    held = _facts([_step(90, **target)], stream=stream, duration_minutes=90).held
    assert "speed fell" in held[0]
    assert held[1] == f"The target was {said}, so the output may fall while the target is held."


def test_a_run_whose_halves_climb_differently_keeps_its_pace_uncompared():
    hilly = _stream(60, lambda m: 3.0 if m < 35 else 2.7, lambda m: 150, grade=lambda m: 0.0 if m < 35 else 2.0)
    facts = _facts([_step(60, percent=75, of="threshold_pace")], stream=hilly)
    assert "at mean grades of +0.0 and +2.0 %: the halves climb differently" in facts.held[0]
    assert "fell" not in facts.held[0]


def test_a_ride_up_and_then_down_says_how_its_halves_climbed():
    ride = _stream(130, lambda m: 200.0 if m < 70 else 90.0, lambda m: 140, grade=lambda m: 4.0 if m < 70 else -5.0,
                   kind="power")
    held = _facts([_step(130, percent=75, of="ftp")], sport="bike", stream=ride, duration_minutes=130).held
    assert "the halves climb differently" in held[0] and "at mean grades of +4.0 and -5.0 %" in held[0]


def test_a_ride_whose_recording_marks_no_pauses_has_no_halves():
    ride = _stream(90, lambda m: 0.0 if 60 < m < 80 else 200.0, lambda m: 140, kind="power")
    facts = _facts([_step(90, percent=75, of="ftp")], sport="bike", duration_minutes=90,
                   stream=ride.model_copy(update={"pause_masked": None}))
    assert not facts.held and any("does not mark its pauses" in gap for gap in facts.not_observed)


def test_a_run_under_fifty_minutes_has_no_halves():
    short = _stream(45, lambda m: 3.0, lambda m: 150)
    assert not _facts([_step(45, percent=75, of="threshold_pace")], stream=short, duration_minutes=45).held


def test_an_unridden_cool_down_takes_nothing_off_the_work():
    """The plan's 10 min of cool-down were never ridden: the last 10 min are work, and its fade stays."""
    plan = [_step(10, intent="warmup"), _step(50, percent=80, of="threshold_pace"), _step(10, intent="cooldown")]
    faded = _stream(60, lambda m: 3.3 if m < 50 else 3.0, lambda m: 160)
    ridden = _stream(70, lambda m: 3.3 if m < 60 else 3.0, lambda m: 160)
    cut, whole = _facts(plan, stream=faded).held, _facts(plan, stream=ridden, duration_minutes=70).held
    assert "speed fell" in cut[0] and "speed did not change" in whole[0]
    assert "warm-up left out:" in cut[0] and "some of the planned cool-down may be in the second half" in cut[1]
    assert "warm-up and cool-down left out:" in whole[0] and len(whole) == 1


def test_a_cool_down_set_by_distance_takes_its_own_metres_and_no_more():
    """An hour planned and 80 min run, with the last 1.5 km easy: the 20 min added to the work are work."""
    plan = [_step(10, intent="warmup"), _step(50, percent=80, of="threshold_pace"),
            _step(metres=1500, intent="cooldown")]
    stream = _stream(90, lambda m: 3.3 if m < 60 else 3.0 if m < 80 else 2.5, lambda m: 160)
    held = _facts(plan, stream=stream, duration_minutes=90).held
    assert "warm-up and cool-down left out: 5:03 to 5:20 /km: speed fell 5.2 %" in held[0] and len(held) == 1


def test_minutes_stood_at_the_lights_stay_on_the_timer_the_plan_was_run_by():
    """70 min planned and 70 run, four of them standing: no cool-down slips into the work, and nothing is missing."""
    plan = [_step(10, intent="warmup"), _step(50, percent=80, of="threshold_pace"), _step(10, intent="cooldown")]
    lights = [(15, 16), (25, 26), (40, 41), (55, 56)]
    stream = _stream(75, lambda m: 0.0 if m >= 70 or any(a <= m < b for a, b in lights) else 3.3 if m < 60 else 2.6,
                     lambda m: 160)
    held = _facts(plan, stream=stream, duration_minutes=75).held
    assert "warm-up and cool-down left out:" in held[0] and "speed did not change" in held[0] and len(held) == 1


@pytest.mark.parametrize(("stop", "faded", "coasted"), [
    ((30, 50), "power fell 8.3 %", "power rose"), ((80, 100), "power fell 5.0 %", "power fell"),
])
def test_a_stop_with_the_timer_running_is_no_fade_and_hides_none(stop, faded, coasted):
    """A coffee stop is stored as 0 W at 0 m/s, a descent as 0 W at speed: the first is no riding, the second is."""
    def held(watts, metres=lambda m: 0.0 if stop[0] <= m < stop[1] else 8.0):
        stream = _stream(130, lambda m: 0.0 if stop[0] <= m < stop[1] else watts(m), lambda m: 130, kind="power",
                         speed=metres)
        return _facts([_step(110, percent=72, of="ftp")], sport="bike", stream=stream, duration_minutes=130).held[0]

    assert "180 to 180 W: power did not change" in held(lambda m: 180.0)
    assert faded in held(lambda m: 180.0 if m < 80 else 165.0)
    assert coasted in held(lambda m: 180.0, metres=lambda m: 12.0)
    on_foot = held(lambda m: 180.0, metres=lambda m: 1.2 if stop[0] <= m < stop[1] else 8.0)
    assert "power did not change" in on_foot


def test_a_pause_in_an_old_run_is_no_time_on_the_timer():
    """An old recording keeps a pause as 0 m/s with no heart rate: 20 min of it do not make room for a cool-down."""
    plan = [_step(10, intent="warmup"), _step(50, percent=80, of="threshold_pace"), _step(10, intent="cooldown")]
    stream = _stream(80, lambda m: 0.0 if 30 <= m < 50 else 3.3 if m < 70 else 2.6,
                     lambda m: None if 30 <= m < 50 else 160).model_copy(update={"pause_masked": None})
    held = _facts(plan, stream=stream, duration_minutes=60).held
    assert "speed fell" in held[0] and "some of the planned cool-down may be in the second half" in held[1]


def test_a_stretch_the_watch_lost_is_unread_and_no_stop():
    """Four minutes with a heart rate and no speed: the timer ran, so the cool-down stays where the plan put it."""
    plan = [_step(10, intent="warmup"), _step(50, percent=80, of="threshold_pace"), _step(10, intent="cooldown")]
    stream = _stream(70, lambda m: 3.3 if m < 60 else 2.6, lambda m: 160)
    stream.channels["speed"][240:288] = [None] * 48
    assert "speed did not change" in _facts(plan, stream=stream, duration_minutes=70).held[0]


@pytest.mark.parametrize("warm_up", [0, 5, 10])
def test_a_cool_down_run_as_planned_is_no_fade_however_short_the_warm_up(warm_up):
    work_until = warm_up + 60
    plan = [*([_step(warm_up, intent="warmup")] if warm_up else []), _step(60, percent=80, of="threshold_pace"),
            _step(10, intent="cooldown")]
    even = _stream(work_until + 10, lambda m: 3.3 if m < work_until else 2.6, lambda m: 160 if m < work_until else 140)
    assert "speed did not change" in _facts(plan, stream=even, duration_minutes=work_until + 10).held[0]


@pytest.mark.parametrize(("minutes", "said"), [(60, "speed fell"), (70, "speed did not change")])
def test_work_set_by_distance_ends_where_the_watch_counted_it(minutes, said):
    """10 km at 3.3 m/s take 50 min: a cool-down never run takes nothing off the fade, and one run is no fade."""
    plan = [_step(10, intent="warmup"), _step(metres=9900, percent=80, of="threshold_pace"),
            _step(10, intent="cooldown")]
    stream = _stream(minutes, lambda m: 3.3 if m < (50 if minutes == 60 else 60) else 2.9, lambda m: 160)
    facts = _facts(plan, stream=stream, duration_minutes=minutes, distance_km=11.9)
    assert said in facts.held[0]
    assert "The work was planned as 9.90 km; the whole recording is 11.90 km." in facts.work
    assert "The work was set by distance, so its minutes were not compared by zone." in facts.not_observed
    assert not any("had no value that day" in gap for gap in facts.not_observed)


def test_a_worse_collapse_never_reads_as_a_smaller_fade_and_is_named():
    """An easier end nobody planned is part of how the session went, never cut off as a cool-down."""
    def held(share):
        stream = _stream(90, lambda m: 3.0 if m < 75 else 3.0 * share, lambda m: 150 if m < 75 else 135)
        return _facts([_step(90, percent=75, of="threshold_pace")], stream=stream, duration_minutes=90).held[0]

    assert "its last 15 min are 40 % slower than the rest, at a lower heart rate than just before" in held(0.6)
    fell = {share: float(held(share).split("speed fell ")[1].split(" %")[0]) for share in (0.88, 0.8, 0.6)}
    assert fell[0.88] < fell[0.8] < fell[0.6]


def test_reps_nobody_found_are_not_read_as_the_steady_part():
    plan = [_step(30, percent=75, of="threshold_pace"), _set_of(6, **FOUR_MIN)]
    stream = _stream(66, lambda m: 2.8 if m < 30 else 3.6, lambda m: 150)
    assert not _facts(plan, stream=stream, duration_minutes=66).held


def test_a_treadmill_run_says_the_belt_sets_the_speed():
    facts = _facts([_step(60, percent=75, of="threshold_pace")], stream=_stream(60, lambda m: 3.0, lambda m: 150),
                   conditions={"indoor": True})
    assert any("belt sets the speed" in gap for gap in facts.not_observed)


# ── swims, ticks and words ──────────────────────────────────────────────────


HUNDREDS = [_repeat(4, _step(metres=100, percent=100, of="css"), _step(1 / 3, intent="recovery"))]


def _swim(times, *, stated=True):
    spans, at = [], 0
    for seconds in times:
        spans.append((at, at + seconds))
        at += seconds + 20
    return _bouts(spans, [100 / t for t in times], confidence="high" if stated else "low",
                  artifacts=() if stated else ("inferred_pace",))


def test_a_swim_written_with_its_times_is_logged_and_read():
    facts = _facts(HUNDREDS, sport="swim", bouts=_swim([80, 81, 84, 86]), data_tier="manual")
    assert facts.evidence == "logged"
    assert facts.held[0] == "Pace of 4 like reps of 100 m, in order: 1:20, 1:21, 1:24, 1:26 /100 m."
    assert facts.recoveries is None


def test_a_watch_counting_a_length_too_few_is_no_fade():
    bouts = _swim([80, 81, 84, 86], stated=False)
    whole = _facts(HUNDREDS, sport="swim", bouts=bouts)
    assert whole.held[1].startswith("From the first half of them to the second speed fell")
    assert any("mistime a rep's start and end" in gap for gap in whole.not_observed)
    bouts[3] |= {"distance_m": 75.0, "avg_speed": 75 / 86}
    one = _facts(HUNDREDS, sport="swim", bouts=bouts)
    assert "Pace of 3 like reps" in one.held[0] and "0 under" in one.work[1]
    assert any(gap.startswith("Reps whose recorded distance does not fit the plan: 1.")
               for gap in one.not_observed)
    for bout, seconds in zip(bouts, (80, 81, 84, 86), strict=True):
        bout |= {"distance_m": 75.0, "avg_speed": 75 / seconds}
    every = _facts(HUNDREDS, sport="swim", bouts=bouts)
    assert every.held == ["Times of 4 reps planned at 100 m, which the watch counted as 75, 75, 75, 75 m, in order: "
                          "1:20, 1:21, 1:24, 1:26."]
    assert not any("under" in line for line in every.work) and every.evidence == "partly_measured"


def test_a_swim_in_a_yard_pool_or_by_time_is_still_compared_with_itself():
    yards = _swim([80, 81, 84, 86], stated=False)
    for bout in yards:
        bout |= {"distance_m": 91.4}
    assert "Pace of 4 like reps" in _facts(HUNDREDS, sport="swim", bouts=yards).held[0]
    timed = [_repeat(4, _step(5, percent=100, of="css"), _step(1, intent="recovery"))]
    facts = _facts(timed, sport="swim", bouts=_bouts(_spans(4, 300, 60, start=0), [1.25, 1.24, 1.20, 1.18],
                                                    confidence="low"))
    assert "speed fell" in facts.held[1]
    assert any("set by time" in gap for gap in facts.not_observed)
    assert not any("recorded distance" in gap for gap in facts.not_observed)


def test_a_swum_rep_with_no_distance_does_not_stop_the_facts():
    bouts = _swim([80, 81, 84], stated=False)
    for bout in bouts:
        bout |= {"distance_m": 75.0, "avg_speed": 0.9}
    bouts[2] |= {"distance_m": None, "avg_speed": None}
    assert _facts(HUNDREDS, sport="swim", bouts=bouts).work


@pytest.mark.parametrize(("planned", "counted", "read"), [
    (100, [100, 100, 75, 75], 2),  # the reps counted right stand, though the median is neither
    (300, [275, 275, 275, 275], 0),  # eleven 25 m lengths, one short of twelve
    (300, [274.3, 274.3, 274.3, 274.3], 4),  # 300 yards
])
def test_a_swum_rep_is_held_to_the_distance_it_was_planned_at(planned, counted, read):
    spans, bouts = _spans(4, planned, 30, start=0), []
    for bout, metres in zip(_bouts(spans, [1.0] * 4, confidence="low"), counted, strict=True):
        bouts.append(bout | {"distance_m": metres, "avg_speed": metres / planned})
    reps = [_repeat(4, _step(metres=planned, percent=100, of="css"), _step(0.5, intent="recovery"))]
    facts = _facts(reps, sport="swim", bouts=bouts)
    assert facts.held[0].startswith(f"Pace of {read} like reps" if read else "Times of 4 reps planned at 300 m, which")
    off = [gap for gap in facts.not_observed if "does not fit the plan" in gap]
    assert [f"plan: {4 - read}." in gap for gap in off] == ([True] if read < 4 else [])


@pytest.mark.parametrize(("bouts", "evidence", "gap"), [
    (_swim([80, 80, 80, 80]), "logged", "One time was given for all the reps"),
    (_swim([80, 81, 84, 86], stated=False), "reported", "estimated from the description"),
])
def test_a_swim_with_one_time_or_an_estimated_one_says_nothing_of_a_fade(bouts, evidence, gap):
    facts = _facts(HUNDREDS, sport="swim", bouts=bouts, data_tier="manual")
    assert not facts.held and facts.evidence == evidence
    assert any(gap in text for text in facts.not_observed)


@pytest.mark.parametrize(("said", "evidence"), [
    ({}, "none"),
    ({"rpe": 7}, "none"),
    ({"report": SessionReport(feel=4)}, "none"),
    ({"report": SessionReport(notes="Stopped after two.")}, "reported"),
    ({"report": SessionReport(effort_label="all_out")}, "reported"),
    ({"commented": True}, "reported"),
])
def test_a_tick_or_a_rating_alone_is_no_evidence_and_words_are(said, evidence):
    facts = _facts([_set_of(4, **FOUR_MIN)], data_tier="manual", **said)
    assert facts.evidence == evidence
    assert facts.not_observed[0] == "No recording: a ticked session carries the plan's own minutes."
    assert "Stopped" not in facts.model_dump_json()  # the athlete's words stay in their record


def test_a_session_typed_into_garmin_is_not_called_a_tick():
    """Its minutes and metres are the athlete's own, and no plan's; how the work went is as unknown as for a tick."""
    facts = _facts(HUNDREDS, sport="swim", data_tier="volume_only", distance_km=2.4)
    assert facts.evidence == "none"
    assert facts.not_observed[0].startswith("No recording: only the session's totals are known")


def test_the_hardest_part_and_the_whole_session_are_named_apart():
    report = SessionReport(effort_label="all_out", fresh=False, minutes_in_reserve=0)
    facts = _facts([_step(45, zone="Z2", of="lthr_run")], report=report, rpe=8)
    assert facts.effort == [
        "The whole session was rated 8 of 10 by the athlete.",
        "The hardest part, by the athlete: effort all out, not rested when it began, could have held it 0 min more.",
    ]


def test_a_strength_session_counts_its_ticked_sets_apart_and_reads_reps_left_against_the_range():
    from tests.traen.analytics.test_execution_lines import _set, _summary
    from traen.schemas.strength import StrengthSetEffort

    entered = _set("Squat", 1, 80, 85, load=82.5)
    entered.actual = entered.actual.model_copy(update={"actual_effort": StrengthSetEffort(mode="rir", value=0)})
    entered.target_reps_left_range = (2.0, 3.0)
    ticked = _set("Squat", 2, 80, 85, status="as_prescribed")
    inputs = KeyPartInputs(
        sport="strength", plan=[], declared_test=False, planned_minutes=45.0,
        activity=ActivityResult(sport_type=SportType.STRENGTH, data_tier="manual", duration_minutes=45),
        adherence=None, reps_as_one_effort=0, strength=_summary(("Squat", [entered, ticked])),
        effort=ResolvedEffort(), report=None, commented=False, profile={}, anchor_status={}, zone_sets={},
        size=SimpleNamespace, zone_minutes=SimpleNamespace, stream=SimpleNamespace,
    )
    facts = key_part_facts(inputs)
    assert facts.evidence == "logged"
    assert facts.strength[1:] == ["Sets ticked as planned: 1; entered with their own numbers: 1.",
                                  "Squat: 0 reps left stated against 2-3 planned."]
    entered.target_reps_left_range, back_off = (1.0, 1.0), entered.model_copy(deep=True)
    back_off.target_reps_left_range = (3.0, 4.0)
    back_off.actual = back_off.actual.model_copy(update={"actual_effort": StrengthSetEffort(mode="rir", value=4)})
    apart = key_part_facts(inputs.model_copy(update={"strength": _summary(("Squat", [entered, back_off]))}))
    assert apart.strength[-1] == "Squat: reps left stated, set by set: 0 (1 planned), 4 (3-4 planned)."
    unlogged = key_part_facts(inputs.model_copy(update={"strength": None}))
    assert unlogged.evidence == "none" and unlogged.not_observed[0] == "No sets were logged."
