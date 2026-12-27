"""Strength set validation and planned-vs-actual comparison."""

import datetime as dt
import uuid

import pytest
from pydantic import ValidationError

from traen.analytics.execution import _session_report
from traen.analytics.strength_execution import build_planned_strength_rows, build_strength_execution, logged_sets
from traen.analytics.week import PlannedSessionEntry
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.schema import PlannedSession
from traen.schemas.execution import ExecutionStatus
from traen.schemas.strength import StrengthCompletionLog, StrengthSetActual, performed_set_count


def _session() -> PlannedSession:
    return PlannedSession.model_validate({
        "id": "s_1234567890",
        "day": "mon",
        "sport": "strength",
        "title": "Lower strength",
        "purpose": "Maintain force capacity",
        "prescription": {
            "description": "Two precise working sets",
            "general_info": {
                "title": "Lower strength",
                "purpose": "Maintain force capacity",
                "workout_type": "lower",
                "estimated_duration_minutes": 45,
                "equipment_needed": ["barbell"],
                "difficulty": 6,
            },
            "blocks": [{
                "block_type": "main",
                "title": "Main lift",
                "format": {"kind": "straight_sets"},
                "items": [{
                    "type": "exercise",
                    "title": "Back squat",
                    "program_exercise_id": "back-squat",
                    "prescription_id": "lower-a-squat",
                    "dose": {
                        "mode": "reps",
                        "sets": 2,
                        "reps": {"min": 5, "max": 6},
                        "side": "bilateral",
                    },
                    "load_prescription": {"mode": "kg", "min": 80, "max": 85},
                    "effort_target": {"mode": "rir", "min": 2, "max": 2},
                    "priority": "must_do",
                }],
            }],
        },
    })


def _actual(set_index: int, **updates) -> dict:
    value = {
        "block_index": 0,
        "item_index": 0,
        "set_index": set_index,
        "title": "Back squat",
        "program_exercise_id": "back-squat",
        "prescription_id": "lower-a-squat",
        "mode": "reps",
        "actual_reps": 5,
        "actual_load": 82.5,
        "load_unit": "kg",
        "load_semantics": "external",
        "side": "bilateral",
        "status": "done",
    }
    value.update(updates)
    return value


def test_planned_rows_materialize_each_set_with_stable_identity():
    rows = build_planned_strength_rows(_session())
    assert [row.set_index for row in rows] == [1, 2]
    assert rows[0].target_reps_min == 5
    assert rows[0].target_load_max == 85
    assert rows[0].target_effort.value == 2
    assert rows[0].program_exercise_id == "back-squat"


def test_comparison_classifies_and_calculates_same_exercise_volume():
    summary = build_strength_execution(
        _session(),
        [_actual(1), _actual(2, actual_reps=4, actual_load=82.5)],
    )
    assert summary is not None
    assert [row.outcome for row in summary.exercises[0].sets] == ["on_target", "under"]
    assert summary.exercises[0].volume_load == 742.5
    assert summary.exercises[0].load_unit == "kg"
    assert summary.exercises[0].top_set_label == "82.5 kg × 5"
    assert summary.statement == "Completed 2 of 2 planned sets — 1 at target."


def test_as_prescribed_is_honest_and_has_no_invented_volume():
    summary = build_strength_execution(
        _session(),
        [{
            **_actual(1),
            "status": "as_prescribed",
            "actual_reps": None,
            "actual_load": None,
        }],
    )
    assert summary is not None
    assert summary.as_prescribed_count == 1
    assert summary.exercises[0].sets[0].outcome == "on_target"
    assert summary.exercises[0].volume_load is None


def _squat(low: float | None, high: float | None, unit: str = "kg", **dose) -> PlannedSession:
    raw = _session().model_dump(mode="json")
    item = raw["prescription"]["blocks"][0]["items"][0]
    item["dose"] |= {"sets": 3, "reps": {"min": 5, "max": 5}} | dose
    item["load_prescription"] = {"mode": unit, "min": low, "max": high}
    return PlannedSession.model_validate(raw)


TICKED = {"status": "as_prescribed", "actual_reps": None, "actual_load": None}


def _counted(session: PlannedSession, *logs: dict) -> tuple[float | None, str | None]:
    summary = build_strength_execution(session, [_actual(n) | log for n, log in enumerate(logs, start=1)])
    assert summary is not None
    return summary.exercises[0].volume_load, summary.exercises[0].top_set_label


@pytest.mark.parametrize(("bounds", "log", "counted"), [
    # Ticked three times at 3 x 5 at exactly 60 kg: lifted, so counted.
    ((60, 60), TICKED, (900, "60 kg × 5")),
    # Reps typed, the weight left empty: done at the planned weight (the athlete's word).
    ((60, 60), {"actual_reps": 4, "actual_load": None}, (720, "60 kg × 4")),
    # A range, or one bound alone, names no one weight.
    ((60, 70), TICKED, (None, None)),
    ((60, 70), {"actual_reps": 4, "actual_load": None}, (None, None)),
    ((60, None), TICKED, (None, None)),
    # A typed 0 is the athlete's own number, never filled.
    ((60, 60), {"actual_load": 0}, (0, "0 kg × 5")),
])
def test_a_weight_left_to_the_plan_counts_at_the_plans_one_weight(bounds, log, counted):
    """2026-12-25: ticked sets and sets logged without a weight fell out of the volume and the top set."""
    assert _counted(_squat(*bounds), log, log, log) == counted


@pytest.mark.parametrize(("side", "volume"), [("each_side", 600), ("alternating", 300)])
def test_a_ticked_set_counts_its_reps_by_side(side, volume):
    assert _counted(_squat(60, 60, side=side), TICKED | {"side": side})[0] == volume


@pytest.mark.parametrize(("unit", "semantics", "dose"), [
    ("assisted", "assistance", {}),
    ("bodyweight", "added_to_bodyweight", {}),
    ("kg", "external", {"mode": "time", "seconds": 30}),
])
def test_assisted_added_and_timed_sets_are_filled_but_never_volume(unit, semantics, dose):
    session = _squat(20, 20, unit, **dose)
    log = TICKED | {"load_unit": unit, "load_semantics": semantics, "mode": dose.get("mode", "reps")}
    (logged,) = logged_sets(session, [_actual(1) | log])
    assert logged.done.actual_load == 20 and logged.from_plan
    assert (logged.done.actual_reps, logged.done.actual_seconds) == ((None, 30) if dose else (5, None))
    assert _counted(session, log) == (None, None)


@pytest.mark.parametrize("failed", [{"actual_reps": 0, "actual_load": None}, {"actual_reps": 0, "actual_load": 60}])
def test_a_set_of_no_reps_is_no_top_set(failed):
    """A lift missed at 60 kg after two sets of 5 at 55 read "Top 60 kg × 0"."""
    light = {"actual_load": 55}
    assert _counted(_squat(60, 60), light, light, failed) == (550, "55 kg × 5")


def _with_warm_up(warm_up: dict, main: dict) -> PlannedSession:
    raw = _session().model_dump(mode="json")
    (block,) = raw["prescription"]["blocks"]
    (item,) = block["items"]
    block["items"] = [item | {"prescription_id": "lower-a-ramp"} | warm_up, item | main]
    return PlannedSession.model_validate(raw)


def test_ticked_warm_ups_are_not_the_top_set_of_main_sets_at_an_unknown_weight():
    """The warm-up's one weight filled in and the main sets' range did not: "Top 40 kg × 5" for a day at 80-90."""
    reps = {"mode": "reps", "sets": 1, "reps": {"min": 5, "max": 5}, "side": "bilateral"}
    warm_up = {"dose": reps, "load_prescription": {"mode": "kg", "min": 40, "max": 40}}
    main = {"dose": reps, "load_prescription": {"mode": "kg", "min": 80, "max": 90}}
    logs = [_actual(1, **TICKED, prescription_id="lower-a-ramp"), _actual(1, **TICKED, item_index=1)]
    assert _exercise_figures(_with_warm_up(warm_up, main), logs) == (None, None)
    # The main weight typed: the day's top set, whatever its range.
    logs[1] = _actual(1, item_index=1, actual_load=82.5)
    assert _exercise_figures(_with_warm_up(warm_up, main), logs) == (612.5, "82.5 kg × 5")


def _exercise_figures(session: PlannedSession, logs: list[dict]) -> tuple[float | None, str | None]:
    summary = build_strength_execution(session, logs)
    assert summary is not None
    (exercise,) = summary.exercises
    return exercise.volume_load, exercise.top_set_label


def test_the_summary_counts_the_planned_sets_and_the_exercise_counts_its_extras():
    """B-10: a set beyond the plan read "2 logged of 2 planned" at the top and "3 exact" beside
    it. Every summary count is over the planned sets now; the exercise row counts the extra in
    its ``logged_set_count``, as its field says."""
    summary = build_strength_execution(
        _session(),
        [_actual(1), _actual(2), _actual(3), {**_actual(4), "status": "as_prescribed", "actual_reps": None,
                                              "actual_load": None}],
    )
    assert summary is not None
    assert [row.outcome for row in summary.exercises[0].sets][-2:] == ["extra", "extra"]
    assert (summary.planned_set_count, summary.logged_set_count) == (2, 2)
    assert (summary.exact_set_count, summary.as_prescribed_count) == (2, 0)
    assert (summary.exercises[0].planned_set_count, summary.exercises[0].logged_set_count) == (2, 4)
    assert summary.statement == "Completed 2 of 2 planned sets — 2 at target, 2 extra recorded."


def test_set_boundary_rejects_ambiguous_or_incompatible_actuals():
    with pytest.raises(ValidationError, match="requires actual_reps"):
        StrengthSetActual.model_validate({**_actual(1), "actual_reps": None})
    with pytest.raises(ValidationError, match="incompatible"):
        StrengthSetActual.model_validate({
            **_actual(1),
            "load_unit": "bodyweight",
            "load_semantics": "external",
        })
    with pytest.raises(ValidationError, match="cannot carry invented"):
        StrengthSetActual.model_validate({**_actual(1), "status": "skipped"})
    with pytest.raises(ValidationError, match="coordinates must be unique"):
        StrengthCompletionLog.model_validate({"sets": [_actual(1), _actual(1)]})


def test_invalid_exact_plan_effort_degrades_without_breaking_rows():
    raw = _session().model_dump(mode="json")
    raw["prescription"]["blocks"][0]["items"][0]["effort_target"] = {
        "mode": "rir", "min": 12, "max": 12,
    }
    rows = build_planned_strength_rows(PlannedSession.model_validate(raw))
    assert len(rows) == 2
    assert rows[0].target_effort is None


def test_stable_identity_survives_rename_and_reorder():
    summary = build_strength_execution(
        _session(),
        [_actual(1, title="Barbell back squat", item_index=2)],
    )
    assert summary is not None
    assert len(summary.exercises) == 1
    assert [row.outcome for row in summary.exercises[0].sets] == ["on_target", "pending"]
    assert all(row.outcome != "extra" for row in summary.exercises[0].sets)


def test_a_warm_up_not_logged_never_takes_a_main_set_of_the_same_exercise():
    """2026-12-25 (Astra's read of the matching): the warm-up's row took the main single, which then counted
    twice; and a main set beyond the plan took the warm-up's weight, on target."""
    session = _with_warm_up(
        {"load_prescription": {"mode": "kg", "min": 50, "max": 50},
         "dose": {"mode": "reps", "sets": 3, "reps": {"min": 5, "max": 5}, "side": "bilateral"}}, {})
    summary = build_strength_execution(session, [_actual(1, item_index=1),
                                                 _actual(3, item_index=1, actual_load=None)])
    assert summary is not None
    (squat,) = summary.exercises
    assert [(row.item_index, row.outcome) for row in squat.sets] == [
        (0, "pending"), (0, "pending"), (0, "pending"), (1, "on_target"), (1, "pending"), (1, "extra")]
    assert (summary.logged_set_count, squat.volume_load) == (1, 412.5)


def test_identity_mismatch_is_separate_extra_and_never_cross_sums_volume():
    summary = build_strength_execution(
        _session(),
        [_actual(1, title="Deadlift", program_exercise_id="deadlift", prescription_id="deadlift-a")],
    )
    assert summary is not None
    assert len(summary.exercises) == 2
    planned, extra = summary.exercises
    assert planned.title == "Back squat" and planned.volume_load is None
    assert extra.title == "Deadlift" and extra.planned_set_count == 0
    assert extra.volume_load == 412.5


def test_outcomes_cover_over_adjusted_and_time_directions():
    reps = build_strength_execution(
        _session(),
        [_actual(1, actual_reps=7), _actual(2, actual_reps=4, actual_load=90)],
    )
    assert reps is not None
    assert [row.outcome for row in reps.exercises[0].sets] == ["over", "adjusted"]

    raw = _session().model_dump(mode="json")
    item = raw["prescription"]["blocks"][0]["items"][0]
    item["dose"] = {"mode": "time", "sets": 2, "seconds": 30, "side": "bilateral"}
    item["load_prescription"] = {"mode": "bodyweight"}
    timed = build_strength_execution(
        PlannedSession.model_validate(raw),
        [
            {**_actual(1), "mode": "time", "actual_reps": None, "actual_seconds": 20,
             "actual_load": None, "load_unit": "bodyweight", "load_semantics": "bodyweight"},
            {**_actual(2), "mode": "time", "actual_reps": None, "actual_seconds": 40,
             "actual_load": None, "load_unit": "bodyweight", "load_semantics": "bodyweight"},
        ],
    )
    assert timed is not None
    assert timed.exercises[0].sets[0].target_seconds == 30
    assert [row.outcome for row in timed.exercises[0].sets] == ["under", "over"]


def _assisted_session() -> PlannedSession:
    """An assisted pull-up: 2 x 8 with 20-25 kg of assistance (`load_prescription.mode: assisted`)."""
    raw = _session().model_dump(mode="json")
    item = raw["prescription"]["blocks"][0]["items"][0]
    item.update(title="Assisted pull-up", program_exercise_id="assisted-pull-up", prescription_id="upper-a-pull")
    item["dose"] = {"mode": "reps", "sets": 2, "reps": {"min": 8, "max": 8}, "side": "bilateral"}
    item["load_prescription"] = {"mode": "assisted", "min": 20, "max": 25}
    return PlannedSession.model_validate(raw)


def _assisted(set_index: int, **updates) -> dict:
    values = dict(title="Assisted pull-up", program_exercise_id="assisted-pull-up", prescription_id="upper-a-pull",
                  actual_reps=8, load_unit="assisted", load_semantics="assistance")
    values.update(updates)
    return _actual(set_index, **values)


def test_more_assistance_is_an_easier_set_and_scores_under():
    """BH-16, the hunt's P8 inverted: assistance subtracts from the load, so 35 kg of help
    against 20-25 kg prescribed is under the prescription, and 10 kg is over it."""
    summary = build_strength_execution(
        _assisted_session(), [_assisted(1, actual_load=35), _assisted(2, actual_load=10)],
    )
    assert summary is not None
    assert [row.outcome for row in summary.exercises[0].sets] == ["under", "over"]

    # Both directions together still read as adjusted: more reps, but with more help.
    mixed = build_strength_execution(
        _assisted_session(), [_assisted(1, actual_reps=10, actual_load=35), _assisted(2, actual_load=22.5)],
    )
    assert mixed is not None
    assert [row.outcome for row in mixed.exercises[0].sets] == ["adjusted", "on_target"]


def test_each_side_volume_and_top_set_are_explicit_per_side():
    raw = _session().model_dump(mode="json")
    raw["prescription"]["blocks"][0]["items"][0]["dose"]["side"] = "each_side"
    summary = build_strength_execution(
        PlannedSession.model_validate(raw),
        [_actual(1, side="each_side"), _actual(2, side="each_side")],
    )
    assert summary is not None
    assert summary.exercises[0].volume_load == 1650
    assert summary.exercises[0].top_set_label == "82.5 kg × 5/side"


def test_skips_and_extras_do_not_inflate_planned_completion_count():
    skipped = {**_actual(1), "status": "skipped", "actual_reps": None, "actual_load": None}
    extra = _actual(1, item_index=3, title="Carry", program_exercise_id="carry", prescription_id="carry-a")
    summary = build_strength_execution(_session(), [skipped, _actual(2), extra])
    assert summary is not None
    assert summary.logged_set_count == 1
    assert summary.skipped_count == 1
    assert summary.statement == (
        "Completed 1 of 2 planned sets — 1 at target, 1 skipped, 1 extra recorded."
    )


def test_invalid_stored_actual_is_ignored_instead_of_crashing_read_surface():
    summary = build_strength_execution(_session(), [{**_actual(1), "actual_reps": None}])
    assert summary is not None
    assert summary.logged_set_count == 0
    assert summary.statement == "Completed 0 of 2 planned sets."


def _skipped(set_index: int) -> dict:
    return {**_actual(set_index), "status": "skipped", "actual_reps": None, "actual_load": None}


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("minutes", "sets", "status"), [
    # One of the 2 planned sets done, the other skipped or never logged: a skip is not done (D40).
    (45, [_skipped(1), _actual(2)], ExecutionStatus.PARTIAL),
    (45, [_actual(1)], ExecutionStatus.PARTIAL),
    # None done: every set skipped, or one skipped and one never logged.
    (45, [_skipped(1), _skipped(2)], ExecutionStatus.PARTIAL),
    (45, [_skipped(1)], ExecutionStatus.PARTIAL),
    # Both done: the set log decides, never the minutes (the estimate, twice it, a third of it).
    (45, [_actual(1), _actual(2)], ExecutionStatus.COMPLETED),
    (90, [_actual(1), _actual(2)], ExecutionStatus.COMPLETED),
    (15, [_actual(1), _actual(2)], ExecutionStatus.COMPLETED),
])
def test_execution_report_judges_strength_by_its_set_log(summary_only, minutes, sets, status):
    day = dt.date(2026, 7, 6)
    entry = PlannedSessionEntry(
        id=_session().id,
        date=day,
        weekday="Monday",
        sport="strength",
        title="Lower strength",
        purpose="Maintain force capacity",
        duration_minutes=45,
        executed=True,
    )
    activity = ActivityResult(
        raw_activity_id=uuid.uuid4(),
        sport_type=SportType.STRENGTH,
        started_at=dt.datetime(2026, 7, 6, 8, 0),
        duration_minutes=minutes,
        load_score=30,
        generated_by="test",
        data_tier="manual",
        strength_sets=sets,
    )
    report = _session_report(
        entry,
        _session(),
        activity,
        as_of=day,
        metrics={},
        profile={},
        zone_sets={},
        summary_only=summary_only,
    )
    assert report.status is status
    assert "athlete_reported_strength_sets" in report.flags
    assert "no_device_data" not in report.flags


def _as_prescribed(set_index: int) -> dict:
    return {**_actual(set_index), "status": "as_prescribed", "actual_reps": None, "actual_load": None}


@pytest.mark.parametrize(("log", "done"), [
    ([_actual(1), _actual(2)], 2),
    ([_as_prescribed(1), _skipped(2)], 1),  # as prescribed is done; a skip is not (D40)
    ([_skipped(1), _skipped(2)], 0),
    ([{**_actual(1), "actual_reps": None}, _actual(2)], 1),  # a malformed stored entry counts for nothing
    ([], 0),
    (None, 0),
])
def test_the_sets_done_are_counted_once(log, done):
    """The completion rule ranks two hand logs by ``performed_set_count`` (WP17, WORKLOG D43): the
    count the status ladder reads, ``logged_set_count``, on a log of the plan's sets."""
    assert performed_set_count(log) == done
    summary = build_strength_execution(_session(), log)
    assert (summary.logged_set_count if summary is not None else 0) == done


def test_one_exercise_as_a_required_and_an_optional_item_is_counted_apart():
    """The two items share a stable id, so one exercise row holds both: the plan's marking goes with the set."""
    session = _session()
    item = session.prescription.blocks[0].items[0]
    session.prescription.blocks[0].items.append(item.model_copy(update={"priority": "nice_to_have"}))
    assert [row.required for row in build_planned_strength_rows(session)] == [True, True, False, False]
    summary = build_strength_execution(session, [_actual(1), _actual(2), _actual(1, item_index=1)])
    assert summary.judged == (2, 2) and summary.optional == (1, 2)
    assert summary.statement == "Completed 2 of 2 required sets and 1 of 2 optional — 3 at target."


def test_a_session_of_optional_exercises_alone_counts_them_all():
    session = _session()
    session.prescription.blocks[0].items[0].priority = "nice_to_have"
    summary = build_strength_execution(session, [_actual(1)])
    assert summary.judged == (1, 2) and summary.optional == (0, 0)
    assert summary.statement == "Completed 1 of 2 planned sets — 1 at target."
