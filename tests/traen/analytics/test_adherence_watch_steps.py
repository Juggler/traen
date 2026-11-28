"""The comparator on the watch's own steps (WP15; ``traen.analytics.adherence``'s last section).

When the interval analysis carries ``watch_steps``, the plan's whole flattened sequence is aligned
to the watch's whole step sequence by order and size, a pair of different kinds allowed only for a
plan step outside a repeat; that alignment stands when it finds more of the plan's work than
pairing the work with the watch's active steps alone, which otherwise stands. Each case below is
shaped like a session the watch's interval feature records (warm-up, active steps, the recoveries
between them, cool-down), with synthetic values.
"""

from __future__ import annotations

from typing import Any

import pytest

from traen.analytics.adherence import classify
from traen.enums import SportType
from traen.schemas.interval_adherence import AdherenceVerdict, BoutOutcome

# -------------------- the plan side (the prescription dump's snake_case shape) --------------------


def _segment(name: str, intent: str, *, minutes: float | None = None, meters: float | None = None,
             percent: float | None = None, of: str | None = None) -> dict[str, Any]:
    prescription = {"mode": "time" if minutes is not None else "distance", "time_minutes": minutes,
                    "distance_meters": meters}
    targets = {"intensity": {"percent": percent, "of": of}} if percent is not None else None
    return {"type": "segment", "name": name, "intent": intent, "prescription": prescription, "targets": targets}


def _repeat(count: int, *children: dict[str, Any]) -> dict[str, Any]:
    return {"type": "repeat", "name": "set", "repeat": {"count": count}, "children": list(children)}


#: An easy block authored as work, 4 x (20 s stride, 60 s jog), a 5 min cool-down.
EASY_AND_STRIDES = [
    _segment("Easy", "work", minutes=30),
    _repeat(4, _segment("Stride", "work", minutes=0.3333), _segment("Jog", "recovery", minutes=1)),
    _segment("Easy finish", "cooldown", minutes=5),
]

# -------------------- the watch side (``IntervalAnalysis.to_dict()``'s shape) --------------------


def _analysis(*steps: tuple, **means: Any) -> dict[str, Any]:
    """``(kind, seconds)`` or ``(kind, seconds, metres)`` steps, back to back from second 0, as the
    analysis stores them: every step in ``watch_steps``, the active ones also as the set's bouts
    with the gaps between them as its recoveries. ``means`` go on every active step."""
    stored, clock = [], 0
    for order, (kind, seconds, *metres) in enumerate(steps, start=1):
        step = {"order": order, "kind": kind, "start_sec": clock, "end_sec": clock + seconds,
                "duration_sec": seconds, "distance_m": metres[0] if metres else None,
                "avg_speed": None, "avg_power": None, "avg_hr": None}
        if kind == "active":
            step.update(means)
        stored.append(step)
        clock += seconds
    bouts = [dict(s) for s in stored if s["kind"] == "active"]
    recoveries = [{"order": i + 1, "start_sec": a["end_sec"], "end_sec": b["start_sec"],
                   "duration_sec": b["start_sec"] - a["end_sec"]} for i, (a, b) in enumerate(zip(bouts, bouts[1:]))]
    sets = [{"set_order": 1, "bouts": bouts, "recoveries": recoveries}] if bouts else []
    return {"sets": sets, "watch_steps": stored}


def _strides_watch(strides: int = 4, *, warmup_s: int = 1802, jogs: int | None = None) -> dict[str, Any]:
    """The watch's record of the easy run with strides: the last jog skipped, as the watch does."""
    steps: list[tuple] = [("warmup", warmup_s)]
    jogs = strides - 1 if jogs is None else jogs
    for rep in range(strides):
        steps.append(("active", 21))
        if rep < jogs:
            steps.append(("recovery", 60))
    steps.append(("cooldown", 337))
    return _analysis(*steps)


def _sets(result) -> list[tuple]:
    return [(s.set_id, s.planned_count, s.actual_count, s.missed_count, s.extra_count) for s in result.sets]


def _pairs(result) -> list[tuple]:
    """Each comparison as (outcome, planned order, actual duration): what pairs with what."""
    return [
        (c.outcome, c.planned.order if c.planned else None, c.actual.duration_sec if c.actual else None)
        for c in result.bout_comparisons
    ]


class TestTheWholePlanAligns:
    def test_the_easy_block_authored_as_work_pairs_with_the_watch_warm_up(self):
        result = classify(SportType.RUN, EASY_AND_STRIDES, _strides_watch())
        assert _sets(result) == [(1, 4, 4, 0, 0), (None, 1, 1, 0, 0)]
        block = next(c for c in result.bout_comparisons if c.planned.set_id is None)
        assert (block.actual.order, block.actual.duration_sec) == (1, 1802)  # the warm-up step
        assert block.outcome == BoutOutcome.ON_TARGET
        assert result.verdict == AdherenceVerdict.AS_PRESCRIBED

    def test_a_stride_the_athlete_skipped_is_missed_and_the_block_is_still_found(self):
        result = classify(SportType.RUN, EASY_AND_STRIDES, _strides_watch(strides=3))
        assert _sets(result) == [(1, 4, 3, 1, 0), (None, 1, 1, 0, 0)]

    def test_an_extra_stride_is_an_extra_rep_and_an_unpaired_jog_or_warm_up_is_nothing(self):
        result = classify(SportType.RUN, EASY_AND_STRIDES, _strides_watch(strides=5, jogs=5))
        extras = [c for c in result.bout_comparisons if c.outcome == BoutOutcome.EXTRA]
        assert [(c.actual.duration_sec, c.actual.order) for c in extras] == [(21, 10)]
        # The extra stride sits apart from the easy block's one paired rep (T3).
        assert _sets(result) == [(1, 4, 4, 0, 0), (None, 1, 1, 0, 1)]

    def test_a_rep_of_a_repeat_is_never_found_in_the_cool_down(self):
        """Rep 2 skipped, the cool-down cut to a rep's length: by size alone the cool-down would
        pass for rep 2. A repeat's rep pairs only with an active step."""
        plan = [
            _segment("WU", "warmup", minutes=10),
            _repeat(2, _segment("Rep", "work", minutes=10), _segment("Easy", "recovery", minutes=5)),
            _segment("CD", "cooldown", minutes=20),
        ]
        watch = _analysis(("warmup", 600), ("active", 600), ("recovery", 300), ("cooldown", 600))
        result = classify(SportType.RUN, plan, watch)
        assert _sets(result) == [(1, 2, 1, 1, 0)]

    def test_a_ride_is_aligned_on_its_steps_and_judged_on_power(self):
        plan = [
            _segment("WU", "warmup", minutes=10),
            _repeat(3, _segment("Effort", "work", minutes=6, percent=95, of="ftp"),
                    _segment("Spin", "recovery", minutes=3)),
            _segment("CD", "cooldown", minutes=10),
        ]
        watch = _analysis(("warmup", 600), ("active", 360), ("recovery", 180), ("active", 360),
                          ("recovery", 180), ("active", 360), ("cooldown", 600), avg_power=265)
        result = classify(SportType.BIKE, plan, watch, {"ftp": 280.0})
        assert _sets(result) == [(1, 3, 3, 0, 0)]
        assert result.target_metric == "power"
        assert all(c.outcome == BoutOutcome.ON_TARGET for c in result.bout_comparisons)
        # The active steps' places among the watch's steps: how the segment map finds them.
        assert [c.actual.order for c in result.bout_comparisons] == [2, 4, 6]


class TestTodaysPairingStands:
    def test_a_plan_and_a_watch_that_cannot_be_aligned_keep_todays_pairing(self):
        """6 x 800 m planned, 10 x 1 min done: the whole plan finds no more than the work alone,
        so the plan's work is paired with the active steps alone, as without step data."""
        plan = [
            _segment("WU", "warmup", minutes=15),
            _repeat(6, _segment("800", "work", meters=800), _segment("Jog", "recovery", meters=400)),
            _segment("CD", "cooldown", minutes=10),
        ]
        steps = [("warmup", 900, 2700.0)]
        for rep in range(10):
            steps.append(("active", 60, 250.0))
            if rep < 9:
                steps.append(("recovery", 60, 150.0))
        steps.append(("cooldown", 600, 1600.0))
        watch = _analysis(*steps)
        result = classify(SportType.RUN, plan, watch)
        today = classify(SportType.RUN, plan, {"sets": watch["sets"]})
        assert _pairs(result) == _pairs(today)
        assert _sets(result) == _sets(today) == [(1, 6, 0, 6, 0), (None, 0, 0, 0, 10)]

    def test_a_tie_keeps_todays_pairing(self):
        """Intervals done as planned: both pairings find every rep, and the work-alone one stands."""
        plan = [
            _segment("WU", "warmup", minutes=10),
            _repeat(3, _segment("Rep", "work", minutes=3), _segment("Jog", "recovery", minutes=2)),
            _segment("CD", "cooldown", minutes=10),
        ]
        watch = _analysis(("warmup", 600), ("active", 180), ("recovery", 120), ("active", 180),
                          ("recovery", 120), ("active", 180), ("cooldown", 600))
        result = classify(SportType.RUN, plan, watch)
        assert _sets(result) == [(1, 3, 3, 0, 0)]
        assert _pairs(result) == _pairs(classify(SportType.RUN, plan, {"sets": watch["sets"]}))

    def test_no_active_step_and_no_work_found_is_no_work_bouts_detected(self):
        plan = [_repeat(4, _segment("Rep", "work", minutes=3), _segment("Jog", "recovery", minutes=2))]
        result = classify(SportType.RUN, plan, _analysis(("warmup", 600), ("cooldown", 600)))
        assert (result.applicable, result.reason) == (False, "no_work_bouts_detected")

    @pytest.mark.parametrize("plan", [EASY_AND_STRIDES[:1], [_segment("Easy", "work", minutes=40)]])
    def test_a_continuous_plan_is_still_judged_on_its_minutes(self, plan):
        """The gates before the pairing are unchanged: one work step, no repeat, no test."""
        result = classify(SportType.RUN, plan, _strides_watch())
        assert (result.applicable, result.reason) == (False, "continuous_prescription")
