"""Every plan write derives a run, bike or swim session's minutes from its structure
(session stimulus W3e; problem P6e).

Every verb that writes a session (``put_sessions``, a session ``revert``) takes a REQUIRED
anchor reader (`traen.analytics.zones_view.anchor_reader(engine)`: the athlete's current
anchors and zone sets, through the selection pipeline). Before W3e the resolver was optional
and only the CLI passed one, so a tool's session kept the minutes its caller typed, which
the ramp, taper and availability checks then summed. (The write cannot read
the anchors itself: gap 22's `commitment-authorship` guard keeps the threshold pipeline's
import closure out of it — see `traen.coach.write.AnchorReader`.)

The ladder is one function, `minutes_to_store`: resolved -> the derived minutes; not
resolved with an authored value -> the authored value stands; not resolved with none ->
the partial sum of the resolvable bouts.

A reader that RAISES never fails the write: it falls back to the no-usable-anchor path,
logged at warning and marked `anchor_read_failed` on the result (the last section).
"""

from __future__ import annotations

import datetime as dt
import inspect

import pytest
import time_machine
from structlog.testing import capture_logs

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.plan_seed import seed_session, seed_week, write_session, write_week
from traen.analytics.executed_sessions import executed_reader
from traen.analytics.forecast.estimator import minutes_to_store
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.zones_view import anchor_reader
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.derived import derive_duration_into
from traen.coach.write import put_sessions, revert
from traen.db.context import use_athlete
from traen.db.models import (
    AnchorId,
    AnchorSport,
)
from traen.db.session import get_engine
from traen.db.tenancy import provision_user, use_subject
from traen.plan.loader import load_week_file
from traen.plan.schema import PlannedSession

UTC = dt.timezone.utc

_TIME_RUN = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: time, time_minutes: 40}\n"
)
_DISTANCE_RUN = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: distance, distance_meters: 8000}\n"
    "          targets: {intensity: {percent: 80, of: threshold_pace}}\n"
)
#: 2 000 m at CSS + 5 s/100 m: with CSS 1:40/100 m it is 2 000 m at 1:45/100 m, 35 min.
_OFFSET_SWIM = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: distance, distance_meters: 2000}\n"
    "          targets: {intensity: {offset: '+5s/100m', of: css}}\n"
)
#: Two 30-min bike intervals at 90 % FTP, then a 5-min easy spin: 65 min.
_BIKE_SET = (
    "        - type: repeat\n"
    "          name: 2x30min\n"
    "          intent: work\n"
    "          repeat: {count: 2}\n"
    "          children:\n"
    "            - type: segment\n"
    "              intent: work\n"
    "              name: interval\n"
    "              prescription: {mode: time, time_minutes: 30}\n"
    "              targets: {intensity: {percent: 90, of: ftp}}\n"
    "        - type: segment\n"
    "          intent: recovery\n"
    "          name: spin\n"
    "          prescription: {mode: time, time_minutes: 5}\n"
)


def _one(item: str) -> str:
    """A week-list session item as a standalone session document."""
    return "\n".join(line[4:] for line in item.splitlines()) + "\n"


def _model(structure: str, *, sport: str = "run", minutes: float | None = None,
           workout_type: str = "easy") -> PlannedSession:
    text = week_yaml("2026-W28", [endurance_session(sport=sport, day="mon", minutes=minutes,
                                                    workout_type=workout_type, sid="s_derive0001",
                                                    structure_yaml=structure)])
    from tests.traen.plan_rows import parse_week_text

    return parse_week_text(text).sessions[0]


# ── the ladder ────────────────────────────────────────────────────────────────


def test_a_resolved_structure_replaces_the_authored_minutes():
    assert minutes_to_store(_model(_TIME_RUN, minutes=999.0), {}, {}) == 40.0


def test_an_unresolved_structure_leaves_the_authored_minutes_standing():
    """8 km at 80 % of threshold pace has no duration without the pace anchor."""
    assert minutes_to_store(_model(_DISTANCE_RUN, minutes=55.0), {}, {}) is None


def test_an_unresolved_structure_with_nothing_authored_stores_the_partial_sum():
    structure = _TIME_RUN + _DISTANCE_RUN.replace("name: main", "name: tail")
    assert minutes_to_store(_model(structure, minutes=None), {}, {}) == 40.0


def test_a_sport_without_a_time_axis_is_not_derived():
    model = PlannedSession.model_validate({
        "id": "s_derive0002", "day": "tue", "sport": "other", "title": "Y", "purpose": "m",
        "prescription": {"description": "d", "duration_minutes": 30.0, "effort": "easy", "activity_type": "yoga"},
    })
    assert minutes_to_store(model, {}, {}) is None


def test_the_derivation_writes_both_the_model_and_the_stored_prescription():
    model = _model(_TIME_RUN, minutes=999.0)
    raw = model.prescription.model_dump()
    derive_duration_into(model, raw, ({}, {}))
    assert model.prescription.general_info.estimated_duration_minutes == 40.0
    assert raw["general_info"]["estimated_duration_minutes"] == 40.0


def test_an_authored_value_that_stands_is_left_byte_for_byte():
    model = _model(_DISTANCE_RUN, minutes=55.0)
    raw = model.prescription.model_dump()
    raw["general_info"]["estimated_duration_minutes"] = 55  # an int, as typed
    derive_duration_into(model, raw, ({}, {}))
    assert raw["general_info"]["estimated_duration_minutes"] == 55
    assert isinstance(raw["general_info"]["estimated_duration_minutes"], int)


# ── the core write ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("verb", [put_sessions, revert])
def test_no_session_writing_verb_can_be_called_without_an_anchor_reader(verb):
    """P6e was an OPTIONAL resolver that only the CLI passed. Required, a caller that
    forgets it fails at the call rather than storing the typed minutes."""
    assert inspect.signature(verb).parameters["read_anchors"].default is inspect.Parameter.empty


def test_a_write_with_no_derived_sport_reads_no_anchors():
    """A strength-only week never pays for the threshold read."""
    calls: list[int] = []

    def _reader():
        calls.append(1)
        return AnchorSnapshot.from_values({})

    week = week_yaml("2026-W28", [strength_session(day="mon", minutes=45, workout_type="lower",
                                                   sid="s_derive0005")])
    seed_week(week, author="test", reason="strength only", read_anchors=_reader)
    assert calls == []


def test_a_one_session_write_derives_the_minutes():
    session = endurance_session(sport="run", day="mon", minutes=999.0, workout_type="easy",
                                sid="s_derive0003", structure_yaml=_TIME_RUN)
    text = _one(session)
    seed_session(text, week="2026-W28", author="test", reason="add")
    assert load_week_file("2026-W28").sessions[0].prescription.general_info.estimated_duration_minutes == 40.0


def test_a_write_resolves_distance_against_the_current_anchor():
    """The write reads the athlete's anchors through the selection pipeline: 8 km at
    80 % of a 4 m/s threshold pace is 8000 / 3.2 s = 41.7 min."""
    seed_candidate(AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s")
    seed_week(week_yaml("2026-W28", [
        endurance_session(sport="run", day="mon", minutes=60.0, workout_type="easy",
                          sid="s_derive0004", structure_yaml=_DISTANCE_RUN),
    ]), author="test", reason="add")
    minutes = load_week_file("2026-W28").sessions[0].prescription.general_info.estimated_duration_minutes
    assert minutes == pytest.approx(8000 / 3.2 / 60, abs=0.05)


# ── [W3e] a calling surface's write (``tests.traen.plan_seed``'s plan verbs) ──

SUBJECT = "derive@example.com"
#: Monday 2026-09-21: the weekly author writes 2026-W40.
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
NEXT_WEEK = "2026-W40"


@pytest.fixture
def athlete():
    aid = provision_user(SUBJECT)
    with use_athlete(aid):
        # CSS 1:40/100 m, through the selection pipeline, dated against the CLOCK the tool
        # tests travel to: dated by the real clock it fell out of force from 2026-10-06.
        seed_candidate(AnchorSport.SWIMMING, AnchorId.CSS, 1.0, "m/s", source_date=CLOCK.date() - dt.timedelta(days=14))
    return aid


def _stored_minutes(aid) -> dict[str, float | None]:
    with use_athlete(aid):
        week = load_week_file(NEXT_WEEK)
    return {s.id: s.prescription.general_info.estimated_duration_minutes for s in week.sessions}


def test_w3e_a_week_written_as_a_surface_stores_derived_run_bike_and_swim_minutes(athlete):
    """The writer types 60, 90 and 51.3 minutes; the structures cost 40, 65 and 35."""
    sessions = [
        endurance_session(sport="run", day="tue", minutes=60, workout_type="easy",
                          sid="s_derivew001", structure_yaml=_TIME_RUN),
        endurance_session(sport="bike", day="thu", minutes=90, workout_type="endurance",
                          sid="s_derivew002", structure_yaml=_BIKE_SET),
        endurance_session(sport="swim", day="fri", minutes=51.3, workout_type="aerobic_endurance",
                          sid="s_derivew003", structure_yaml=_OFFSET_SWIM),
    ]
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(week_yaml(NEXT_WEEK, sessions), base_revision="new", reason="the athlete asked for next week")
    stored = _stored_minutes(athlete)
    assert stored["s_derivew001"] == 40.0
    assert stored["s_derivew002"] == 65.0
    assert stored["s_derivew003"] == pytest.approx(35.0, abs=0.05)


def test_w3e_a_session_written_as_a_surface_stores_derived_minutes(athlete):
    """The writer adds a swim with 51.3 minutes typed (the pre-W3d fallback's figure); the
    store holds the 35 its offset set costs against CSS."""
    swim = endurance_session(sport="swim", day="wed", minutes=51.3, workout_type="aerobic_endurance",
                             sid="s_derives001", structure_yaml=_OFFSET_SWIM)
    text = _one(swim)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(week_yaml(NEXT_WEEK, []), base_revision="new", reason="open the week")
        write_session(text, base_revision="new", week=NEXT_WEEK, reason="the athlete asked for a swim")
    assert _stored_minutes(athlete)["s_derives001"] == pytest.approx(35.0, abs=0.05)


# ── a failed anchor read falls back, marked ───────────────────────────────────
#
# A derived value never gates content, so a threshold read that RAISES must not refuse
# the write. It is caught where the write reads anchors, logged at warning with the
# exception, and marked `anchor_read_failed` on the result (beside the estimator's
# `anchor_unusable`, which is a merely missing anchor). The write then goes on exactly as
# if no anchor were usable: percent and zone bouts derive from the prescription (W3a),
# and distance bouts keep their authored minutes.

#: 40 min at zone 2 of LTHR: a zone bout, whose minutes need no anchor.
_ZONE_RUN = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: time, time_minutes: 40}\n"
    "          targets: {intensity: {zone: Z2, of: lthr_run}}\n"
)


class _ThresholdPipelineDown(RuntimeError):
    pass


def _failing_reader():
    raise _ThresholdPipelineDown("the selection pipeline raised")


def _fallback_week(iso_week: str, prefix: str) -> str:
    """A distance run typed 60, a zone run typed 55 (costs 40), a percent bike set typed
    90 (costs 65) and a CSS-offset swim typed 51.3 (needs CSS)."""
    return week_yaml(iso_week, [
        endurance_session(sport="run", day="tue", minutes=60, workout_type="easy",
                          sid=f"{prefix}1", structure_yaml=_DISTANCE_RUN),
        endurance_session(sport="run", day="wed", minutes=55, workout_type="easy",
                          sid=f"{prefix}2", structure_yaml=_ZONE_RUN),
        endurance_session(sport="bike", day="thu", minutes=90, workout_type="endurance",
                          sid=f"{prefix}3", structure_yaml=_BIKE_SET),
        endurance_session(sport="swim", day="fri", minutes=51.3, workout_type="aerobic_endurance",
                          sid=f"{prefix}4", structure_yaml=_OFFSET_SWIM),
    ])


def _assert_fallback_minutes(stored: dict[str, float | None], prefix: str) -> None:
    assert stored[f"{prefix}1"] == 60  # distance: the authored minutes stand
    assert stored[f"{prefix}2"] == 40.0  # zone: from the prescription
    assert stored[f"{prefix}3"] == 65.0  # percent: from the prescription
    assert stored[f"{prefix}4"] == pytest.approx(51.3)  # offset distance: authored


def _anchor_warnings(logs: list[dict]) -> list[dict]:
    return [e for e in logs if e.get("event") == "plan write anchor read failed"]


def _assert_warned(logs: list[dict], times: int = 1) -> None:
    entries = _anchor_warnings(logs)
    assert len(entries) == times
    for entry in entries:
        assert entry["log_level"] == "warning"
        assert entry["error"] == "_ThresholdPipelineDown"
        assert isinstance(entry["exc_info"], _ThresholdPipelineDown)


#: A day before 2026-W28 begins: a revert has no past/done override, so one restoring a
#: session of that week runs while the week is still ahead.
BEFORE_W28 = dt.datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def _week_minutes(iso_week: str) -> dict[str, float | None]:
    return {s.id: s.prescription.general_info.estimated_duration_minutes
            for s in load_week_file(iso_week).sessions}


def test_a_failed_anchor_read_does_not_fail_a_week_of_sessions():
    with capture_logs() as logs:
        result = seed_week(_fallback_week("2026-W28", "s_fallwk000"), author="test", reason="add",
                           read_anchors=_failing_reader)
    assert result["anchor_read_failed"] == "_ThresholdPipelineDown"
    _assert_warned(logs)
    _assert_fallback_minutes(_week_minutes("2026-W28"), "s_fallwk000")


def test_a_failed_anchor_read_does_not_fail_a_one_session_write():
    with capture_logs() as logs:
        distance = seed_session(_one(endurance_session(
            sport="run", day="tue", minutes=60, workout_type="easy", sid="s_fallss0001",
            structure_yaml=_DISTANCE_RUN)), week="2026-W28", author="test", reason="add",
            read_anchors=_failing_reader)
        bike = seed_session(_one(endurance_session(
            sport="bike", day="thu", minutes=90, workout_type="endurance", sid="s_fallss0002",
            structure_yaml=_BIKE_SET)), week="2026-W28", author="test", reason="add",
            read_anchors=_failing_reader)
    assert distance["anchor_read_failed"] == bike["anchor_read_failed"] == "_ThresholdPipelineDown"
    _assert_warned(logs, times=2)
    stored = _week_minutes("2026-W28")
    assert stored["s_fallss0001"] == 60
    assert stored["s_fallss0002"] == 65.0


def test_a_failed_anchor_read_does_not_fail_a_session_revert():
    """r1 typed 60 on a distance run, r2 typed 45; the revert to r1 lands through a
    failing reader and keeps r1's authored 60."""
    engine = get_engine()
    seed_week(week_yaml("2026-W28", [
        endurance_session(sport="run", day="tue", minutes=60, workout_type="easy",
                          sid="s_fallrv0001", structure_yaml=_DISTANCE_RUN),
    ]), author="test", reason="r1")
    seed_session(_one(endurance_session(
        sport="run", day="tue", minutes=45, workout_type="easy", sid="s_fallrv0001",
        structure_yaml=_DISTANCE_RUN)), author="test", reason="r2")
    with capture_logs() as logs:
        with time_machine.travel(BEFORE_W28, tick=False):
            result = revert(engine, "s_fallrv0001", to_revision=1, author="test", reason="undo",
                            read_anchors=_failing_reader, read_executed=executed_reader(engine))
    assert result.anchor_read_failed == "_ThresholdPipelineDown"
    _assert_warned(logs)
    assert _week_minutes("2026-W28")["s_fallrv0001"] == 60


def test_a_working_anchor_read_leaves_the_result_unmarked_and_logs_nothing():
    with capture_logs() as logs:
        result = seed_week(_fallback_week("2026-W28", "s_fallok000"), author="test", reason="add")
    assert result["anchor_read_failed"] is None
    assert _anchor_warnings(logs) == []
    # No anchor is declared, so the same minutes: the fallback IS the no-anchor path.
    _assert_fallback_minutes(_week_minutes("2026-W28"), "s_fallok000")


def test_a_surface_write_falls_back_marked_when_the_anchor_read_fails(athlete, monkeypatch):
    """A week write and a one-session write both land through a failing reader, and the
    result the caller reads carries the mark. CSS is declared but unread, so the
    offset swim keeps its typed 51.3."""
    import traen.analytics.zones_view as zones_view

    monkeypatch.setattr(zones_view, "anchor_reader", lambda engine, **_: _failing_reader)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"), \
            capture_logs() as logs:
        week = write_week(_fallback_week(NEXT_WEEK, "s_falltl000"), base_revision="new",
                          reason="the athlete asked for next week")
        session = write_session(_one(endurance_session(
            sport="bike", day="sat", minutes=90, workout_type="endurance", sid="s_falltl0005",
            structure_yaml=_BIKE_SET)), base_revision="new", week=NEXT_WEEK,
            reason="the athlete asked for a ride")
    assert week["anchor_read_failed"] == session["anchor_read_failed"] == "_ThresholdPipelineDown"
    _assert_warned(logs, times=2)
    stored = _stored_minutes(athlete)
    _assert_fallback_minutes(stored, "s_falltl000")
    assert stored["s_falltl0005"] == 65.0


def test_a_surface_write_is_unmarked_when_the_anchor_read_works(athlete):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"), \
            capture_logs() as logs:
        week = write_week(_fallback_week(NEXT_WEEK, "s_fallun000"), base_revision="new",
                          reason="the athlete asked for next week")
    assert week["anchor_read_failed"] is None
    assert _anchor_warnings(logs) == []
    # CSS is read: the offset swim costs its 35 min.
    assert _stored_minutes(athlete)["s_fallun0004"] == pytest.approx(35.0, abs=0.05)


# ── the revert (phase 1 review, P1-07) ─────────────────────────────────────────


def test_a_working_anchor_read_re_derives_a_reverted_session_unmarked():
    """A revert is a write like the puts: it derives the restored content against the
    anchors in force NOW. r1 is 8 km at 80 % of threshold pace typed 60 with no pace
    anchor, so the typed 60 stood; once a 4 m/s threshold pace is declared, restoring r1
    stores the 41.7 min it costs, unmarked and unlogged."""
    engine = get_engine()
    seed_week(week_yaml("2026-W28", [
        endurance_session(sport="run", day="tue", minutes=60, workout_type="easy",
                          sid="s_revrok0001", structure_yaml=_DISTANCE_RUN),
    ]), author="test", reason="r1")
    seed_session(_one(endurance_session(
        sport="run", day="tue", minutes=45, workout_type="easy", sid="s_revrok0001",
        structure_yaml=_DISTANCE_RUN)), author="test", reason="r2")
    assert _week_minutes("2026-W28")["s_revrok0001"] == 45  # no pace anchor: typed stands
    # The pace is declared on the revert's own day, so the anchors in force then hold it.
    with time_machine.travel(BEFORE_W28, tick=False):
        seed_candidate(AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s")
    with capture_logs() as logs:
        with time_machine.travel(BEFORE_W28, tick=False):
            result = revert(engine, "s_revrok0001", to_revision=1, author="test", reason="undo",
                            read_anchors=anchor_reader(engine), read_executed=executed_reader(engine))
    assert result.anchor_read_failed is None
    assert _anchor_warnings(logs) == []
    assert _week_minutes("2026-W28")["s_revrok0001"] == pytest.approx(8000 / 3.2 / 60, abs=0.05)


def test_the_plan_revert_tool_falls_back_marked_when_the_anchor_read_fails(athlete, monkeypatch):
    """The agents' third write verb: `plan_revert` lands through a failing reader, keeps
    r1's typed minutes on the distance run, and the tool result carries the mark."""
    import traen.analytics.zones_view as zones_view

    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(_fallback_week(NEXT_WEEK, "s_fallrt000"), base_revision="new",
                   reason="the athlete asked for next week")
    with use_athlete(athlete):
        seed_session(_one(endurance_session(
            sport="run", day="tue", minutes=45, workout_type="easy", sid="s_fallrt0001",
            structure_yaml=_DISTANCE_RUN)), author="test", reason="r2")
    monkeypatch.setattr(zones_view, "anchor_reader", lambda engine, **_: _failing_reader)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"), \
            capture_logs() as logs:
        result = tools.plan_revert("s_fallrt0001", to_revision=1, reason="undo the shortening")
    assert result["anchor_read_failed"] == "_ThresholdPipelineDown"
    _assert_warned(logs)
    assert _stored_minutes(athlete)["s_fallrt0001"] == 60
