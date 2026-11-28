"""A swim repeat's send-off times it, and a session the write cannot time says so (WORKLOG D178).

"8 x 200 on 3:25" is how a pool set is written: each rep starts on the clock, so one round lasts
the send-off with no pace anchor needed. Before D178 the planned timing never read
``repeat.send_off_seconds``; a distance swim for an athlete with no usable CSS counted only its
timed rest steps, and 60- and 90-minute camp swims were stored as 5.5 to 11 minutes (2026-11-27).
The science review (pre, REVISE) asked that, with a usable CSS, the swim keep its pace-derived
time and the rest the clock leaves read as a rest step, so a send-off set reads as the same set
written with explicit rests.
"""

from __future__ import annotations

from traen.analytics.forecast.estimator import (
    bout_duration_hours,
    bout_if,
    minutes_to_store,
    session_duration_minutes,
    swim_pace_weighted_reading,
    untimed_steps,
)
from traen.enums import SportType
from traen.plan.schema import PlannedSession
from traen.transformers.plan_flattener import flatten_plan

#: CSS 1:30 per 100 m, in m/s.
CSS = {"css": 100 / 90}


def _rep(metres: float = 100, rpe: int = 6) -> dict:
    return {"type": "segment", "name": f"{metres:g}", "intent": "work", "activity": "swim",
            "prescription": {"mode": "distance", "distance_meters": metres},
            "targets": {"rpe": {"min": rpe, "max": rpe}}}


def _rest(seconds: float) -> dict:
    return {"type": "segment", "name": "Rest", "intent": "recovery", "activity": "rest",
            "prescription": {"mode": "time", "time_seconds": seconds}}


def _set(count: int, children: list[dict], send_off: float | None) -> dict:
    repeat: dict = {"count": count}
    if send_off is not None:
        repeat["send_off_seconds"] = send_off
    return {"type": "repeat", "name": "Main set", "intent": "work", "repeat": repeat, "children": children}


_WARM_UP = {"type": "segment", "name": "200 easy", "intent": "warmup", "activity": "easy_swim",
            "prescription": {"mode": "distance", "distance_meters": 200}}


def _swim(structure: list[dict], minutes: float | None = None) -> PlannedSession:
    info: dict = {"title": "Swim", "purpose": "p", "workout_type": "aerobic_endurance", "difficulty": 5}
    if minutes is not None:
        info["estimated_duration_minutes"] = minutes
    return PlannedSession.model_validate({
        "id": "s_sendoff001", "day": "2026-12-01", "sport": "swim", "title": "Swim", "purpose": "p",
        "prescription": {"description": "d", "general_info": info, "session_structure": structure},
    })


def test_without_css_a_send_off_set_lasts_count_times_the_send_off():
    """10 x 100 on 1:45 is 17.5 min, whether or not a rest step is written inside it."""
    for children in ([_rep()], [_rep(), _rest(20)]):
        timed = session_duration_minutes(_swim([_set(10, children, 105)]), {}, {})
        assert timed.resolved and timed.minutes == 17.5


def test_the_send_off_is_shared_by_distance():
    """4 x (100 swim + 50 kick) on 3:00: 120 s and 60 s of each round."""
    kick = _rep(50) | {"name": "50 kick", "activity": "kick"}
    bouts = flatten_plan(SportType.SWIM, [_set(4, [_rep(), kick], 180)])
    assert [b.send_off_share_seconds for b in bouts[:2]] == [120.0, 60.0]


def test_with_css_the_swim_keeps_its_pace_and_the_rest_reads_as_a_rest_step():
    """The same set written with the rest the clock leaves as explicit rest steps reads alike."""
    on_send_off = _swim([_set(10, [_rep()], 105)])
    bout = flatten_plan(SportType.SWIM, [_set(1, [_rep()], None)])[0]
    swim_s = bout_duration_hours(bout, bout_if(bout, CSS, {}, "swim")[0], CSS, "swim") * 3600
    written_out = _swim([_set(10, [_rep(), _rest(105 - swim_s)], None)])
    assert session_duration_minutes(on_send_off, CSS, {}).minutes == 17.5
    assert swim_pace_weighted_reading(on_send_off, CSS, {}) == swim_pace_weighted_reading(written_out, CSS, {})


def test_a_pace_slower_than_the_send_off_is_timed_at_the_send_off():
    """A 100 at RPE 2 is far slower than 1:00: the round still lasts one minute."""
    slow = _swim([_set(10, [_rep(rpe=2)], 60)])
    assert session_duration_minutes(slow, CSS, {}).minutes == 10.0


def test_a_send_off_not_longer_than_the_timed_children_is_ignored():
    timed = session_duration_minutes(_swim([_set(10, [_rep(), _rest(30)], 30)]), {}, {})
    assert not timed.resolved and timed.minutes == 5.0


def test_a_nested_repeat_is_not_timed_by_the_outer_send_off():
    nested = _set(2, [_set(4, [_rep(50)], None)], 300)
    assert not session_duration_minutes(_swim([nested]), {}, {}).resolved


def test_an_authored_total_below_the_timed_steps_gives_way_to_them():
    """A stored partial sum read back and resent is not a total; a real total stands."""
    structure = [_WARM_UP, _set(10, [_rep()], 105)]
    assert minutes_to_store(_swim(structure, minutes=5.5), {}, {}) == 17.5
    assert minutes_to_store(_swim(structure, minutes=60), {}, {}) is None


def test_the_untimed_steps_are_named_only_when_no_total_covers_them():
    structure = [_WARM_UP, _set(10, [_rep()], 105)]
    assert untimed_steps(_swim(structure, minutes=17.5), {}, {}) == ["200 easy"]
    assert untimed_steps(_swim(structure, minutes=60), {}, {}) == []
    assert untimed_steps(_swim(structure, minutes=17.5), CSS, {}) == []


def test_put_sessions_reports_the_untimed_steps():
    from tests.traen.plan_seed import seed_session

    text = (
        "id: s_sendoff002\nday: '2026-07-14'\nsport: swim\ntitle: Camp swim\npurpose: p\n"
        "prescription:\n  description: d\n  general_info:\n    title: Camp swim\n    purpose: p\n"
        "    workout_type: aerobic_endurance\n    difficulty: 5\n  session_structure:\n"
        "  - {type: segment, name: 400 easy, intent: warmup, activity: easy_swim,"
        " prescription: {mode: distance, distance_meters: 400}}\n"
        "  - type: repeat\n    name: 8 x 200\n    intent: work\n    repeat: {count: 8, send_off_seconds: 205}\n"
        "    children:\n    - {type: segment, name: '200', intent: work, activity: swim,"
        " prescription: {mode: distance, distance_meters: 200}}\n"
    )
    result = seed_session(text, week="2026-W29", reason="add")
    (outcome,) = result["sessions"]
    assert outcome["untimed_steps"] == ["400 easy"]


def test_the_prescription_analysis_reads_a_send_off_set_as_the_set_with_explicit_rests():
    """The class and effective intensity a write stores read the rest the clock leaves as rest."""
    from traen.analytics.prescription.analysis import analyse_session

    on_send_off = _swim([_set(10, [_rep(rpe=8)], 120)])
    bout = flatten_plan(SportType.SWIM, [_set(1, [_rep(rpe=8)], None)])[0]
    swim_s = bout_duration_hours(bout, bout_if(bout, CSS, {}, "swim")[0], CSS, "swim") * 3600
    written_out = _swim([_set(10, [_rep(rpe=8), _rest(120 - swim_s)], None)])
    a, b = analyse_session(on_send_off, CSS, {}), analyse_session(written_out, CSS, {})
    assert a.domain_minutes == b.domain_minutes and a.computed_class == b.computed_class


def test_without_css_the_analysis_leaves_a_send_off_set_untimed_as_before():
    """No pace splits the share into swim and rest: the label's word stands."""
    from traen.analytics.prescription.analysis import analyse_session

    with_send_off = analyse_session(_swim([_set(10, [_rep(rpe=8)], 120)]), {}, {})
    without = analyse_session(_swim([_set(10, [_rep(rpe=8)], None)]), {}, {})
    assert with_send_off.resolution == without.resolution
    assert with_send_off.effective_intensity == without.effective_intensity


def test_the_camp_case_times_the_warm_up_at_pace_and_the_set_on_its_send_off():
    """400 easy + 8 x 200 on 3:25 with a usable CSS: the set is 27.33 min whatever the pace."""
    structure = [_WARM_UP | {"prescription": {"mode": "distance", "distance_meters": 400}},
                 _set(8, [_rep(200, rpe=5)], 205)]
    warm = session_duration_minutes(_swim(structure[:1]), CSS, {}).minutes
    assert session_duration_minutes(_swim(structure), CSS, {}).minutes == round(warm + 8 * 205 / 60, 2)
