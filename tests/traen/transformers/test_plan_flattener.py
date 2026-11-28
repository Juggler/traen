"""Tests for the planned-session flattener.

Inputs are dicts shaped like ``prescription.model_dump()`` for the traen
plan-file prescriptions (snake_case keys: ``time_minutes``,
``distance_meters``, ``cadence_spm`` / ``cadence_rpm``). This is the
regression guard for the snake_case key fix (Phase 3 Task 4): the traen
flattener reads snake_case so it can flatten a dumped prescription directly,
unlike the old app copy which read camelCase off ``Session.generated_data``.
We do *not* validate through the Pydantic Run/BikeStep models in these tests —
the flattener must be tolerant to dicts arriving directly.
"""

from __future__ import annotations

from traen.enums import SportType
from traen.transformers.plan_flattener import flatten_plan

# ----------------------------- helpers ---------------------------------


def _segment(
    *,
    name: str,
    intent: str,
    activity: str | None = None,
    time_minutes: float | None = None,
    distance_meters: float | None = None,
    intensity_zone: str | None = None,
    intensity_percent: float | None = None,
    intensity_of: str | None = None,
    rpe_min: int | None = None,
    rpe_max: int | None = None,
    cadence_min: float | None = None,
    cadence_max: float | None = None,
    recovery_style: str | None = None,
    cadence_key: str = "cadence_spm",
) -> dict:
    """Build a `segment`-typed step dict with snake_case keys."""
    intensity = None
    if intensity_zone or intensity_percent is not None or intensity_of:
        intensity = {
            "zone": intensity_zone,
            "percent": intensity_percent,
            "of": intensity_of,
            "offset": None,
        }
    rpe = None
    if rpe_min is not None or rpe_max is not None:
        rpe = {"min": rpe_min, "max": rpe_max}
    cadence = None
    if cadence_min is not None or cadence_max is not None:
        cadence = {"min": cadence_min, "max": cadence_max}
    targets = None
    if intensity or rpe or cadence:
        targets = {"intensity": intensity, "rpe": rpe, cadence_key: cadence}

    prescription = None
    if time_minutes is not None or distance_meters is not None:
        if time_minutes is not None:
            mode = "time"
        else:
            mode = "distance"
        prescription = {
            "mode": mode,
            "time_minutes": time_minutes,
            "distance_meters": distance_meters,
            "open_instruction": None,
        }

    recovery = None
    if recovery_style:
        recovery = {"style": recovery_style, "guidance": None}

    return {
        "type": "segment",
        "name": name,
        "description": None,
        "activity": activity,
        "intent": intent,
        "prescription": prescription,
        "targets": targets,
        "recovery": recovery,
        "children": None,
        "repeat": None,
        "progression": None,
        "block_summary": None,
    }


def _repeat(*, name: str, count: int, children: list[dict], intent: str = "work") -> dict:
    return {
        "type": "repeat",
        "name": name,
        "description": None,
        "activity": None,
        "intent": intent,
        "prescription": None,
        "targets": None,
        "recovery": None,
        "children": children,
        "repeat": {"count": count, "label": None},
        "progression": None,
        "block_summary": None,
    }


def _block(*, name: str, children: list[dict], intent: str | None = None) -> dict:
    return {
        "type": "block",
        "name": name,
        "description": None,
        "activity": None,
        "intent": intent,
        "prescription": None,
        "targets": None,
        "recovery": None,
        "children": children,
        "repeat": None,
        "progression": None,
        "block_summary": None,
    }


# ----------------------------- tests -----------------------------------


class TestFlattenPlanRun:
    def test_single_steady_state_segment(self):
        """A 60-minute Z2 run produces one work bout."""
        structure = [
            _segment(
                name="Easy aerobic",
                intent="work",
                activity="run",
                time_minutes=60,
                intensity_zone="Z2",
                intensity_of="threshold_pace",
            )
        ]
        bouts = flatten_plan(SportType.RUN, structure)

        work_bouts = [b for b in bouts if b.intent == "work"]
        assert len(work_bouts) == 1
        b = work_bouts[0]
        assert b.duration_seconds == 60 * 60
        assert b.intensity_zone == "Z2"
        assert b.intensity_of == "threshold_pace"
        assert b.set_id is None  # not inside a repeat

    def test_simple_repeat_expansion_5x800m(self):
        """A 5x800m at threshold expands to 5 work bouts with the same target."""
        rep_children = [
            _segment(
                name="800m hard",
                intent="work",
                activity="run",
                distance_meters=800,
                intensity_zone="Z4",
                intensity_of="threshold_pace",
            ),
            _segment(
                name="2 min jog",
                intent="recovery",
                activity="jog",
                time_minutes=2.0,
                recovery_style="jog",
            ),
        ]
        structure = [_repeat(name="5x800m", count=5, children=rep_children)]
        bouts = flatten_plan(SportType.RUN, structure)

        work_bouts = [b for b in bouts if b.intent == "work"]
        assert len(work_bouts) == 5

        # All 5 should share the same set_id
        set_ids = {b.set_id for b in work_bouts}
        assert len(set_ids) == 1
        assert next(iter(set_ids)) is not None

        # Each work bout has the planned target
        for b in work_bouts:
            assert b.distance_meters == 800
            assert b.intensity_zone == "Z4"
            assert b.intensity_of == "threshold_pace"
            # Recovery from following sibling (2 min jog) should be captured
            assert b.recovery_seconds_after == 2.0 * 60
            assert b.recovery_style == "jog"

        # Order should be 0..4 monotonically increasing
        orders = [b.order for b in bouts]
        assert orders == sorted(orders)
        assert len(set(orders)) == len(orders)  # unique

    def test_warmup_and_cooldown_preserved_with_intent(self):
        """Warmup and cooldown produce bouts but with non-work intent so the
        comparator can filter them out."""
        structure = [
            _segment(name="WU", intent="warmup", activity="jog", time_minutes=15),
            _repeat(
                name="3x3min",
                count=3,
                children=[
                    _segment(
                        name="3min hard",
                        intent="work",
                        time_minutes=3,
                        intensity_zone="Z4",
                        intensity_of="threshold_pace",
                    ),
                    _segment(name="2min easy", intent="recovery", time_minutes=2),
                ],
            ),
            _segment(name="CD", intent="cooldown", activity="jog", time_minutes=10),
        ]
        bouts = flatten_plan(SportType.RUN, structure)

        intents = [b.intent for b in bouts]
        assert intents.count("warmup") == 1
        assert intents.count("work") == 3
        assert intents.count("cooldown") == 1
        # warmup/cooldown have no set_id
        assert all(b.set_id is None for b in bouts if b.intent in ("warmup", "cooldown"))

    def test_two_separate_repeats_get_distinct_set_ids(self):
        """Two separate repeat blocks should get different set_ids."""
        structure = [
            _repeat(
                name="3x1km",
                count=3,
                children=[
                    _segment(
                        name="1km",
                        intent="work",
                        distance_meters=1000,
                        intensity_zone="Z4",
                        intensity_of="threshold_pace",
                    ),
                    _segment(name="rec", intent="recovery", time_minutes=2),
                ],
            ),
            _repeat(
                name="2x400m",
                count=2,
                children=[
                    _segment(
                        name="400m",
                        intent="work",
                        distance_meters=400,
                        intensity_zone="Z5",
                        intensity_of="threshold_pace",
                    ),
                    _segment(name="rec", intent="recovery", time_minutes=2),
                ],
            ),
        ]
        bouts = flatten_plan(SportType.RUN, structure)
        work_bouts = [b for b in bouts if b.intent == "work"]
        first_set = {b.set_id for b in work_bouts if b.distance_meters == 1000}
        second_set = {b.set_id for b in work_bouts if b.distance_meters == 400}
        assert len(first_set) == 1 and len(second_set) == 1
        assert first_set != second_set

    def test_block_is_transparent(self):
        """A `block` container should be walked through without affecting
        set grouping."""
        structure = [
            _block(
                name="Main",
                children=[
                    _repeat(
                        name="4x3min",
                        count=4,
                        children=[
                            _segment(
                                name="3min",
                                intent="work",
                                time_minutes=3,
                                intensity_zone="Z4",
                                intensity_of="threshold_pace",
                            ),
                            _segment(name="rec", intent="recovery", time_minutes=2),
                        ],
                    ),
                ],
            ),
        ]
        bouts = flatten_plan(SportType.RUN, structure)
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 4
        assert len({b.set_id for b in work}) == 1  # one set despite the block wrapper

    def test_recovery_capture_only_immediate_sibling(self):
        """Recovery is taken from the immediately-following sibling only —
        not from a recovery step that's two positions away."""
        rep_children = [
            _segment(
                name="3min hard", intent="work", time_minutes=3, intensity_zone="Z4", intensity_of="threshold_pace"
            ),
            _segment(name="filler", intent="technique", time_minutes=1),
            _segment(name="recovery", intent="recovery", time_minutes=2),
        ]
        structure = [_repeat(name="2x", count=2, children=rep_children)]
        bouts = flatten_plan(SportType.RUN, structure)
        work = [b for b in bouts if b.intent == "work"]
        # The work bout's next sibling is technique, NOT recovery.
        # So recovery_seconds_after should be None.
        for b in work:
            assert b.recovery_seconds_after is None

    def test_run_cadence_target_read_from_cadence_spm(self):
        """For run sessions cadence target lives under `cadence_spm`."""
        structure = [
            _segment(
                name="3min",
                intent="work",
                time_minutes=3,
                intensity_zone="Z4",
                intensity_of="threshold_pace",
                cadence_min=178,
                cadence_max=185,
                cadence_key="cadence_spm",
            )
        ]
        bouts = flatten_plan(SportType.RUN, structure)
        b = next(x for x in bouts if x.intent == "work")
        assert b.cadence_min == 178
        assert b.cadence_max == 185


class TestFlattenPlanBike:
    def test_bike_repeat_with_ftp_target(self):
        """5x5min at 95% FTP."""
        structure = [
            _repeat(
                name="5x5min",
                count=5,
                children=[
                    _segment(
                        name="5min @95% FTP",
                        intent="work",
                        activity="ride",
                        time_minutes=5,
                        intensity_zone="Z4",
                        intensity_percent=95,
                        intensity_of="ftp",
                        cadence_min=85,
                        cadence_max=95,
                        cadence_key="cadence_rpm",
                    ),
                    _segment(
                        name="3min easy",
                        intent="recovery",
                        activity="easy_spin",
                        time_minutes=3,
                        recovery_style="easy_spin",
                    ),
                ],
            ),
        ]
        bouts = flatten_plan(SportType.BIKE, structure)
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 5
        for b in work:
            assert b.intensity_of == "ftp"
            assert b.intensity_percent == 95
            assert b.cadence_min == 85
            assert b.cadence_max == 95
            assert b.recovery_seconds_after == 3.0 * 60
            assert b.recovery_style == "easy_spin"


class TestFlattenPlanEdgeCases:
    def test_repeat_with_count_one(self):
        """A repeat with count=1 produces one bout (degenerate case)."""
        structure = [
            _repeat(
                name="1x5min",
                count=1,
                children=[
                    _segment(
                        name="5min", intent="work", time_minutes=5, intensity_zone="Z4", intensity_of="threshold_pace"
                    ),
                ],
            )
        ]
        bouts = flatten_plan(SportType.RUN, structure)
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 1

    def test_repeat_with_missing_count_defaults_to_one(self):
        """A malformed repeat where count is missing falls back to 1."""
        bad_repeat = {
            "type": "repeat",
            "name": "bad",
            "description": None,
            "activity": None,
            "intent": "work",
            "prescription": None,
            "targets": None,
            "recovery": None,
            "children": [
                _segment(name="5min", intent="work", time_minutes=5, intensity_zone="Z4", intensity_of="threshold_pace")
            ],
            "repeat": {"count": None, "label": None},
            "progression": None,
            "block_summary": None,
        }
        bouts = flatten_plan(SportType.RUN, [bad_repeat])
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 1

    def test_open_instruction_segment_yields_no_duration_or_distance(self):
        """`mode: open` segments have no structured duration; both numeric
        fields are None on the bout."""
        open_seg = {
            "type": "segment",
            "name": "Open",
            "description": None,
            "activity": "run",
            "intent": "work",
            "prescription": {
                "mode": "open",
                "time_minutes": None,
                "distance_meters": None,
                "open_instruction": "fartlek by feel",
            },
            "targets": None,
            "recovery": None,
            "children": None,
            "repeat": None,
            "progression": None,
            "block_summary": None,
        }
        bouts = flatten_plan(SportType.RUN, [open_seg])
        assert len(bouts) == 1
        b = bouts[0]
        assert b.duration_seconds is None
        assert b.distance_meters is None

    def test_progression_metadata_marks_bouts(self):
        """A repeat carrying `progression` metadata should mark each
        produced bout with `is_progression=True`."""
        progressing_repeat = {
            "type": "repeat",
            "name": "ladder",
            "description": None,
            "activity": None,
            "intent": "work",
            "prescription": None,
            "targets": None,
            "recovery": None,
            "children": [
                _segment(name="rep", intent="work", time_minutes=3, intensity_zone="Z4", intensity_of="threshold_pace"),
                _segment(name="rec", intent="recovery", time_minutes=2),
            ],
            "repeat": {"count": 4, "label": None},
            "progression": {
                "variable": "pace",
                "pattern": "increase",
                "instruction": "get faster each rep",
            },
            "block_summary": None,
        }
        bouts = flatten_plan(SportType.RUN, [progressing_repeat])
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 4
        assert all(b.is_progression for b in work)


def _swim_segment(
    *,
    name: str,
    intent: str,
    activity: str | None = None,
    distance_meters: float | None = None,
    time_seconds: float | None = None,
    recovery_style: str | None = None,
) -> dict:
    """A SwimStep-shaped dict that can carry prescription.time_seconds — the
    swim-native unit for sub-minute wall rest (run/bike prescriptions have no
    time_seconds field)."""
    prescription = None
    if distance_meters is not None:
        prescription = {
            "mode": "distance",
            "distance_meters": distance_meters,
            "time_minutes": None,
            "time_seconds": None,
            "open_instruction": None,
        }
    elif time_seconds is not None:
        prescription = {
            "mode": "time",
            "distance_meters": None,
            "time_minutes": None,
            "time_seconds": time_seconds,
            "open_instruction": None,
        }
    recovery = {"style": recovery_style, "guidance": None} if recovery_style else None
    return {
        "type": "segment",
        "name": name,
        "description": None,
        "activity": activity,
        "intent": intent,
        "prescription": prescription,
        "targets": None,
        "recovery": recovery,
        "children": None,
        "repeat": None,
        "progression": None,
        "block_summary": None,
    }


class TestFlattenPlanSwimRest:
    def test_swim_rest_read_from_time_seconds(self):
        """Swim wall rest authored as prescription.time_seconds must surface as
        recovery_seconds_after on the preceding work bout (it is the swim-native
        rest unit; run/bike use time_minutes)."""
        rep_children = [
            _swim_segment(name="100 swim", intent="work", activity="swim", distance_meters=100.0),
            _swim_segment(
                name="Rest", intent="recovery", activity="rest", time_seconds=20.0, recovery_style="wall_rest"
            ),
        ]
        structure = [_repeat(name="8x100", count=8, children=rep_children)]
        bouts = flatten_plan(SportType.SWIM, structure)

        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 8
        for b in work:
            assert b.distance_meters == 100.0
            assert b.recovery_seconds_after == 20.0  # from time_seconds, not dropped
            assert b.recovery_style == "wall_rest"

    def test_swim_rest_segment_duration_from_time_seconds(self):
        """The recovery segment's own bout carries duration_seconds from
        time_seconds too (so a 20 s rest is 20 s, not None)."""
        structure = [
            _repeat(
                name="4x50",
                count=4,
                children=[
                    _swim_segment(name="50 swim", intent="work", activity="swim", distance_meters=50.0),
                    _swim_segment(name="Rest", intent="recovery", activity="rest", time_seconds=15.0),
                ],
            )
        ]
        bouts = flatten_plan(SportType.SWIM, structure)
        rests = [b for b in bouts if b.intent == "recovery"]
        assert len(rests) == 4
        assert all(b.duration_seconds == 15.0 for b in rests)


class TestFlattenPlanCompoundNesting:
    def test_repeat_within_repeat_expands_fully(self):
        """A compound set — 3 rounds of (4x100 + 200 easy) — flattens to 12 work
        bouts (3x4) via the recursive walk, with each round's inner set getting
        its own set_id."""
        inner = _repeat(
            name="4x100",
            count=4,
            children=[
                _swim_segment(name="100", intent="work", activity="swim", distance_meters=100.0),
                _swim_segment(
                    name="rest", intent="recovery", activity="rest", time_seconds=20.0, recovery_style="wall_rest"
                ),
            ],
        )
        between = _swim_segment(name="200 easy", intent="recovery", activity="easy_swim", distance_meters=200.0)
        outer = _repeat(name="3 rounds", count=3, children=[inner, between])

        bouts = flatten_plan(SportType.SWIM, [outer])
        work = [b for b in bouts if b.intent == "work"]
        assert len(work) == 12  # 3 rounds x 4 reps

        # Each round's inner set is a distinct set_id (3 rounds -> 3 inner sets).
        inner_set_ids = {b.set_id for b in work}
        assert len(inner_set_ids) == 3

        # The "200 easy" between-rounds segment appears once per round.
        between_bouts = [b for b in bouts if b.name == "200 easy"]
        assert len(between_bouts) == 3
