"""An easy lead-in to a repeat is the warm-up, not rep 1 (survey finding M2).

An "easy run + N strides" is authored as one long easy WORK step, then a repeat of strides with
jogs, then a short easy finish. The comparator counted the easy step as a rep ("Completed 7/7
planned reps" for six strides), the segment map called it ``rep:1`` and the strides
``rep:2..7``, and the structure signature read ``7x``. The rule now lives in
``adherence.rep_plan``; these tests hold it on synthetic plans and recordings shaped like the two
sessions the survey found (no real values), and on the shapes it must leave alone.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from traen.analytics.adherence import (
    DURATION_TOLERANCE_MIN_S,
    _compare_pair,
    adherence_to_dict,
    classify,
    prescribes_low_intensity,
    rep_plan,
)
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.signature import signature_from_plan
from traen.analytics.session_analysis.subject import SessionSubject, no_stream_coverage
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.schemas.interval_adherence import ActualBout, AdherenceVerdict, BoutOutcome, PlannedBout
from traen.transformers.plan_flattener import flatten_plan

RUN_METRICS = {"threshold_speed": 4.0, "lthr_run": 170}

# -------------------- plans (snake_case dump shape) --------------------


def _timed(name: str, intent: str, minutes: float, **targets: Any) -> dict:
    step: dict[str, Any] = {"type": "segment", "name": name, "intent": intent,
                            "prescription": {"mode": "time", "time_minutes": minutes}}
    if targets:
        step["targets"] = targets
    return step


def _rpe(low: int, high: int) -> dict:
    return {"min": low, "max": high}


def _strides(count: int) -> dict:
    return {"type": "repeat", "name": "Strides", "intent": "work", "repeat": {"count": count}, "children": [
        _timed("Stride", "work", 0.3333, rpe=_rpe(6, 7)),
        {**_timed("Jog back", "recovery", 1.0), "recovery": {"style": "jog"}},
    ]}


def _easy_plus_strides(easy_min: float, strides: int) -> list[dict]:
    return [
        _timed("Easy", "work", easy_min, rpe=_rpe(2, 3)),
        _strides(strides),
        _timed("Easy finish", "cooldown", 3.0, rpe=_rpe(2, 3)),
    ]


# -------------------- recordings: the watch's steps, as the analysis stores them --------------------


def _step(order: int, kind: str, start: int, seconds: int, *, avg_hr: int | None = 150) -> dict:
    return {"order": order, "kind": kind, "start_sec": start, "end_sec": start + seconds, "duration_sec": seconds,
            "distance_m": None, "avg_speed": None, "avg_power": None, "avg_hr": avg_hr}


def _recording(lead_kind: str, lead_s: int, strides_s: list[int], jog_s: int = 60, cool_s: int = 180) -> dict:
    """``interval_analysis`` of a stepped run: the lead-in step, then a stride and a jog per entry
    of ``strides_s``, then the cool-down. The active steps are the one set's bouts."""
    steps = [_step(1, lead_kind, 0, lead_s)]
    cursor = lead_s
    bouts, recoveries = [], []
    for i, seconds in enumerate(strides_s):
        active = _step(len(steps) + 1, "active", cursor, seconds, avg_hr=None)
        steps.append(active)
        bouts.append({**active, "order": i + 1})
        cursor += seconds
        if i < len(strides_s) - 1:
            jog = _step(len(steps) + 1, "recovery", cursor, jog_s)
            steps.append(jog)
            recoveries.append({"order": i + 1, "start_sec": cursor, "end_sec": cursor + jog_s, "duration_sec": jog_s})
            cursor += jog_s
    steps.append(_step(len(steps) + 1, "cooldown", cursor, cool_s))
    if lead_kind == "active":
        bouts.insert(0, {**steps[0], "order": 0})
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": recoveries}], "watch_steps": steps}


def _bout(**kw: Any) -> PlannedBout:
    base: dict[str, Any] = dict(
        order=0, set_id=None, intent="work", name="x", duration_seconds=600.0, distance_meters=None,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=None, rpe_max=None,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )
    base.update(kw)
    return PlannedBout(**base)


def _intents(structure: list[dict]) -> list[tuple[str, int | None]]:
    return [(b.intent, b.set_id) for b in rep_plan(flatten_plan(SportType.RUN, structure))]


# -------------------- the rule --------------------


class TestTheRule:
    def test_an_easy_lead_in_to_strides_is_the_warm_up(self):
        intents = _intents(_easy_plus_strides(34, 2))
        assert intents == [
            ("warmup", None), ("work", 1), ("recovery", 1), ("work", 1), ("recovery", 1), ("cooldown", None),
        ]

    def test_an_easy_step_after_the_repeats_is_the_cool_down(self):
        plan = [_strides(2), _timed("Easy", "work", 15, rpe=_rpe(2, 3))]
        assert _intents(plan)[-1] == ("cooldown", None)

    def test_a_tempo_lead_in_stays_a_rep(self):
        plan = [_timed("WU", "warmup", 15), _timed("Tempo", "work", 20, rpe=_rpe(5, 6)), _strides(4)]
        assert _intents(plan)[1] == ("work", None)

    def test_an_easy_step_behind_a_tempo_lead_in_stays_a_rep_too(self):
        plan = [_timed("Easy", "work", 20, rpe=_rpe(2, 3)), _timed("Tempo", "work", 20, rpe=_rpe(5, 6)), _strides(4)]
        assert [i for i, _s in _intents(plan)[:2]] == ["warmup", "work"]

    def test_an_easy_step_between_two_repeats_stays_a_rep(self):
        plan = [_strides(2), _timed("Easy", "work", 10, rpe=_rpe(2, 3)), _strides(2)]
        assert ("work", None) in _intents(plan)

    @pytest.mark.parametrize("plan", [
        pytest.param([_timed("WU", "warmup", 15), _strides(6), _timed("CD", "cooldown", 10)], id="repeats_only"),
        pytest.param([_timed("Easy", "work", 45, rpe=_rpe(2, 3))], id="single_continuous_step"),
        pytest.param([_timed("Easy", "work", 30, rpe=_rpe(2, 3)), _timed("Steady", "work", 10, rpe=_rpe(2, 3))],
                     id="work_steps_without_a_repeat"),
    ])
    def test_plans_without_a_lead_in_are_unchanged(self, plan):
        flat = flatten_plan(SportType.RUN, plan)
        assert rep_plan(flat) == flat

    def test_the_copies_keep_their_order(self):
        flat = flatten_plan(SportType.RUN, _easy_plus_strides(34, 6))
        assert [b.order for b in rep_plan(flat)] == [b.order for b in flat]


class TestLowIntensity:
    @pytest.mark.parametrize(("bout", "low"), [
        # An RPE reads its midpoint, low below 3 (E-S132): 2-3 is 2.5, a single 3 is tempo.
        (_bout(rpe_min=2, rpe_max=3), True),
        (_bout(rpe_max=3), False),
        (_bout(rpe_min=3), False),
        (_bout(rpe_max=2), True),
        (_bout(rpe_min=3, rpe_max=4), False),
        (_bout(rpe_max=4), False),
        (_bout(intensity_zone="Z2", intensity_of="threshold_pace"), True),
        (_bout(intensity_zone="Z2-high", intensity_of="lthr_run"), True),
        (_bout(intensity_zone="Z3", intensity_of="threshold_pace"), False),
        (_bout(intensity_percent=75, intensity_of="threshold_pace"), True),
        (_bout(intensity_percent=95, intensity_of="threshold_pace"), False),
        (_bout(intensity_zone="Z2", intensity_of="ftp"), True),
        (_bout(intensity_offset="+5s/100m", intensity_of="css"), False),
        (_bout(), False),
        (_bout(intensity_zone="NotAZone", intensity_of="ftp"), False),
    ])
    def test_the_step_states_its_domain(self, bout, low):
        assert prescribes_low_intensity(bout) is low

    @pytest.mark.parametrize(("of", "below", "at"), [
        ("threshold_pace", 87, 88),  # run pace Z3 from 0.88 of threshold speed
        ("ftp", 74, 75),  # bike power Z3 from 0.75 of FTP
        ("lthr_run", 89, 90),  # run HR Z3 from 0.90 of LTHR
        ("lthr_bike", 89, 90),  # bike HR Z3 from 0.90 of LTHR
    ])
    def test_a_percent_is_low_below_the_default_z3_floor(self, of, below, at):
        assert prescribes_low_intensity(_bout(intensity_percent=below, intensity_of=of)) is True
        assert prescribes_low_intensity(_bout(intensity_percent=at, intensity_of=of)) is False

    def test_a_percent_reads_the_athletes_own_zone_set(self):
        """An athlete whose pace Z3 starts at 0.84 of threshold speed: 86 % is tempo for them."""
        own = {("run", "pace"): [
            {"name": "Z1", "lower": 0.0, "upper": 0.75}, {"name": "Z2", "lower": 0.75, "upper": 0.84},
            {"name": "Z3", "lower": 0.84, "upper": 0.94}, {"name": "Z4", "lower": 0.94, "upper": 1.01},
            {"name": "Z5a", "lower": 1.01, "upper": 1.03}, {"name": "Z5b", "lower": 1.03, "upper": 1.11},
            {"name": "Z5c", "lower": 1.11, "upper": None},
        ]}
        step = _bout(intensity_percent=86, intensity_of="threshold_pace")
        assert prescribes_low_intensity(step) is True
        assert prescribes_low_intensity(step, own) is False
        plan = [{**_timed("Easy", "work", 20), "targets": {"intensity": {"percent": 86, "of": "threshold_pace"}}},
                _strides(4)]
        recording = _recording("warmup", 1200, [20] * 4)
        assert classify(SportType.RUN, plan, recording, RUN_METRICS).summary_notes[0] == "Completed 4/4 planned reps"
        assert classify(SportType.RUN, plan, recording, RUN_METRICS, zone_sets=own).summary_notes[0] == (
            "Completed 5/5 planned reps"  # a rep again, paired with the watch's warm-up
        )


# -------------------- the comparator --------------------


class TestTheComparison:
    def test_six_strides_after_an_easy_block_count_six_of_six(self):
        """The first survey session's shape: strides of 21 and 22 s against 20 s are on target."""
        recording = _recording("warmup", 2040, [21, 22, 21, 21, 22, 21])
        result = classify(SportType.RUN, _easy_plus_strides(34, 6), recording, RUN_METRICS)
        assert result.summary_notes[0] == "Completed 6/6 planned reps"
        assert {c.outcome for c in result.bout_comparisons} == {BoutOutcome.ON_TARGET}
        assert [(s.set_id, s.planned_count, s.actual_count) for s in result.sets] == [(1, 6, 6)]
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED

    def test_four_strides_after_a_short_easy_block(self):
        """The second survey session's shape: a 22 min easy block cut short and strides of 22, 24,
        20 and 22 s. Only the 24 s one is longer than the recording's resolution allows."""
        recording = _recording("warmup", 1114, [22, 24, 20, 22])
        result = classify(SportType.RUN, _easy_plus_strides(22, 4), recording, RUN_METRICS)
        assert result.summary_notes[0] == "Completed 4/4 planned reps"
        assert [c.outcome for c in result.bout_comparisons] == [
            BoutOutcome.ON_TARGET, BoutOutcome.OVER, BoutOutcome.ON_TARGET, BoutOutcome.ON_TARGET,
        ]
        assert result.verdict == AdherenceVerdict.MOSTLY

    def test_an_easy_block_the_watch_ran_as_an_active_step_is_no_extra_rep(self):
        recording = _recording("active", 2040, [21] * 6)
        result = classify(SportType.RUN, _easy_plus_strides(34, 6), recording, RUN_METRICS)
        assert result.summary_notes == ["Completed 6/6 planned reps"]
        assert not any(c.outcome == BoutOutcome.EXTRA for c in result.bout_comparisons)

    def test_without_step_data_the_easy_block_is_not_missed(self):
        recording = _recording("warmup", 2040, [21] * 6)
        result = classify(SportType.RUN, _easy_plus_strides(34, 6), {"sets": recording["sets"]}, RUN_METRICS)
        assert result.summary_notes[0] == "Completed 6/6 planned reps"
        assert not any(c.outcome == BoutOutcome.MISSED for c in result.bout_comparisons)

    def test_a_single_easy_step_stays_a_continuous_prescription(self):
        recording = _recording("active", 2700, [])
        result = classify(SportType.RUN, [_timed("Easy", "work", 45, rpe=_rpe(2, 3))], recording, RUN_METRICS)
        assert (result.applicable, result.reason) == (False, "continuous_prescription")

    def test_an_explicit_warm_up_plan_keeps_its_reps(self):
        plan = [_timed("WU", "warmup", 34), _strides(6), _timed("CD", "cooldown", 3)]
        result = classify(SportType.RUN, plan, _recording("warmup", 2040, [21] * 6), RUN_METRICS)
        assert result.summary_notes[0] == "Completed 6/6 planned reps"


class TestDurationTolerance:
    """A rep's duration is on target within the wider of 10 % and two seconds of its planned time,
    the planned time rounded to whole seconds as the recording is."""

    def _outcome(self, planned_min: float, actual_s: int) -> BoutOutcome:
        plan = [_timed("WU", "warmup", 10), {"type": "repeat", "name": "R", "intent": "work", "repeat": {"count": 1},
                                             "children": [_timed("Rep", "work", planned_min, rpe=_rpe(6, 7))]}]
        recording = _recording("warmup", 600, [actual_s])
        return classify(SportType.RUN, plan, recording, RUN_METRICS).bout_comparisons[0].outcome

    def test_two_seconds_on_a_stride_is_on_target(self):
        assert DURATION_TOLERANCE_MIN_S == 2.0
        assert self._outcome(0.3333, 22) == BoutOutcome.ON_TARGET
        assert self._outcome(0.3333, 18) == BoutOutcome.ON_TARGET

    def test_more_than_that_is_still_over(self):
        assert self._outcome(0.3333, 23) == BoutOutcome.OVER

    def test_a_long_rep_keeps_its_ten_percent(self):
        assert self._outcome(5.0, 330) == BoutOutcome.ON_TARGET
        assert self._outcome(5.0, 331) == BoutOutcome.OVER

    # A recorded bout's duration is whole seconds (``ActualBout.duration_sec``, cast by each builder).
    @pytest.mark.parametrize(("planned_s", "actual_s", "outcome"), [
        (20.0, 22, BoutOutcome.ON_TARGET),
        (20.0, 23, BoutOutcome.OVER),
        (19.998, 22, BoutOutcome.ON_TARGET),  # 0.3333 min, authored as 20 s
        (30.0, 33, BoutOutcome.ON_TARGET),  # 10 % and 3 s: the wider band
        (30.0, 34, BoutOutcome.OVER),
        (15.0, 17, BoutOutcome.ON_TARGET),
        (15.0, 12, BoutOutcome.UNDER),
    ])
    def test_the_band_at_its_edges(self, planned_s, actual_s, outcome):
        planned = _bout(duration_seconds=planned_s, rpe_min=6, rpe_max=7, set_id=1)
        actual = ActualBout(actual_set_order=1, order=1, duration_sec=actual_s, distance_m=None, avg_speed=None,
                            avg_power=None, avg_hr=None, recovery_sec_after=None, start_sec=0, end_sec=int(actual_s))
        assert _compare_pair(planned, actual, RUN_METRICS).outcome == outcome


# -------------------- the segment map and the signature --------------------


def _subject(structure: list[dict], recording: dict) -> SessionSubject:
    total_s = max(s["end_sec"] for s in recording["watch_steps"])
    activity = ActivityResult(sport_type=SportType.RUN, duration_minutes=total_s // 60 + 1,
                              interval_analysis=recording)
    flat = flatten_plan(SportType.RUN, structure)
    adherence = classify(SportType.RUN, structure, recording, RUN_METRICS)
    return SessionSubject(
        activity=activity, raw=RawActivity(), activity_key="1", day=dt.date(2026, 7, 9),
        iso_week="2026-W28", stream=None, coverage=no_stream_coverage(None), laps=[], lengths=[], summary=None,
        entry=None, planned=None, session_revision=None, general_info={"workout_type": "easy"}, all_planned=flat,
        adherence=adherence_to_dict(adherence), adherence_failed=None, profile=dict(RUN_METRICS), zone_sets={},
    )


class TestTheSegmentMap:
    def test_the_strides_are_rep_1_to_6_and_the_easy_block_is_the_warm_up(self):
        recording = _recording("warmup", 2040, [21] * 6)
        structure = build_structure(_subject(_easy_plus_strides(34, 6), recording))
        ids = [s.id for s in structure.segments]
        assert ids[0] == "warmup"
        assert [i for i in ids if i.startswith("rep:")] == [f"rep:{n}" for n in range(1, 7)]
        assert [i for i in ids if i.startswith("rest:")] == [f"rest:{n}" for n in range(1, 6)]
        assert ids[-1] == "cooldown"
        warmup = structure.segments[0]
        assert (warmup.start_s, warmup.end_s) == (0, 2040)
        assert warmup.target is not None and warmup.target.step_name == "Easy"
        rep1 = next(s for s in structure.segments if s.id == "rep:1")
        assert rep1.start_s == 2040 and rep1.target.step_name == "Stride" and rep1.target.rep_index == 1
        assert structure.alignment.notes[0] == "Completed 6/6 planned reps"

    def test_the_signature_counts_the_strides(self):
        flat = flatten_plan(SportType.RUN, _easy_plus_strides(34, 6))
        signature = signature_from_plan("run", "easy", flat)
        assert (signature.structure, signature.work_steps) == ("intervals", 6)
        assert "|6x|" in signature.string


def test_a_short_bout_prescribed_by_distance_never_judges_its_lagging_heart_rate():
    """A 100 m rep at 85 % of LTHR, done in 20 s: its bout HR is filled for display, but the HR
    target needs a bout held 120 s or more, so no target delta is read from it."""
    planned = _bout(duration_seconds=None, distance_meters=100.0, intensity_percent=85.0, intensity_of="lthr_run")
    actual = ActualBout(actual_set_order=1, order=1, duration_sec=20.0, distance_m=100.0, avg_speed=5.0,
                        avg_power=None, avg_hr=120.0, recovery_sec_after=None, start_sec=0, end_sec=20)
    comparison = _compare_pair(planned, actual, RUN_METRICS)
    assert comparison.target_delta_pct is None
    assert comparison.target_metric is None
    long_actual = ActualBout(actual_set_order=1, order=1, duration_sec=150.0, distance_m=100.0, avg_speed=5.0,
                             avg_power=None, avg_hr=120.0, recovery_sec_after=None, start_sec=0, end_sec=150)
    assert _compare_pair(planned, long_actual, RUN_METRICS).target_metric == "heart_rate"
