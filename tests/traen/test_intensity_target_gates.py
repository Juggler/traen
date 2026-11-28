"""The three structural gates on intensity targets (session stimulus W2a; the doc's W2
item 2): the `of` belongs to the session's sport, a zone name exists in its anchor's zone
set, and an RPE lies in 1-10. New writes are refused; `plan_validate` warns on stored rows
(the fuelling precedent), and the draft audit previews the refusal.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from tests.traen.plan_seed import validate_stored_plan, write_session, write_week
from traen.app.surface import use_tool_caller
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.validation import (
    check_intensity_targets,
    require_intensity_targets_valid,
    run_session_checks,
    submission_blockers,
)

UTC = dt.timezone.utc


def _step(targets: str) -> str:
    return (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: main\n"
        "          prescription: {mode: time, time_minutes: 40}\n"
        f"          targets: {targets}\n"
    )


def _repeat(targets: str) -> str:
    """The target on a child of a repeat: the gates read every child."""
    return (
        "        - type: repeat\n"
        "          intent: work\n"
        "          name: reps\n"
        "          repeat: {count: 4}\n"
        "          children:\n"
        "            - type: segment\n"
        "              intent: work\n"
        "              name: rep\n"
        "              prescription: {mode: time, time_minutes: 4}\n"
        f"              targets: {targets}\n"
    )


def _session(structure: str, *, sport: str = "run", sid: str = "s_gatetest01"):
    workout_type = {"run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[sport]
    text = week_yaml("2026-W28", [endurance_session(sport=sport, day="mon", minutes=40, workout_type=workout_type,
                                                    sid=sid, structure_yaml=structure)])
    return parse_week_text(text)


def _codes(week) -> list[str]:
    return [b.code for b in submission_blockers(week.sessions, where=f"week:{week.iso_week}")]


# ── each gate, on the submission ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("sport", "targets", "code"),
    [
        # the anchor belongs to the session's sport
        ("run", "{intensity: {percent: 90, of: ftp}}", "TARGET_ANCHOR_WRONG_SPORT"),
        ("bike", "{intensity: {zone: Z2, of: threshold_pace}}", "TARGET_ANCHOR_WRONG_SPORT"),
        ("swim", "{intensity: {percent: 95, of: lthr_run}}", "TARGET_ANCHOR_WRONG_SPORT"),
        # a zone name exists in its anchor's zone set
        ("run", "{intensity: {zone: Z6, of: threshold_pace}}", "TARGET_ZONE_UNKNOWN"),
        ("bike", "{intensity: {zone: Z5a, of: ftp}}", "TARGET_ZONE_UNKNOWN"),
        ("swim", "{intensity: {zone: Z3, of: css}}", "TARGET_ZONE_UNKNOWN"),
        # an RPE lies in 1-10
        ("run", "{rpe: {min: 0, max: 3}}", "TARGET_RPE_OUT_OF_RANGE"),
        ("bike", "{rpe: {min: 7, max: 11}}", "TARGET_RPE_OUT_OF_RANGE"),
    ],
)
def test_each_gate_refuses_the_submission(sport, targets, code):
    week = _session(_step(targets), sport=sport)
    assert _codes(week) == [code]
    with pytest.raises(ValueError, match=code):
        require_intensity_targets_valid(week.sessions, scope="week:2026-W28")


def test_a_repeat_child_is_read_too():
    assert _codes(_session(_repeat("{intensity: {percent: 105, of: ftp}}"))) == ["TARGET_ANCHOR_WRONG_SPORT"]


@pytest.mark.parametrize(
    ("sport", "targets"),
    [
        ("run", "{intensity: {percent: 98, of: threshold_pace}}"),
        ("run", "{intensity: {zone: Z2, of: lthr_run}}"),
        ("run", "{intensity: {zone: Z5a, of: threshold_pace}}"),
        ("run", "{intensity: {zone: Z2-high, of: threshold_pace}}"),  # a sub-zone
        ("bike", "{intensity: {zone: Z6, of: ftp}}"),
        ("bike", "{intensity: {zone: Z5c, of: lthr_bike}}"),
        ("swim", "{intensity: {offset: '+5s/100m', of: css}}"),
        ("swim", "{intensity: {zone: Threshold, of: css}}"),
        ("run", "{rpe: {min: 1, max: 10}}"),
        ("bike", "{intensity: {percent: 90, of: ftp}, rpe: {min: 6, max: 7}}"),
    ],
)
def test_a_well_formed_target_passes(sport, targets):
    week = _session(_step(targets), sport=sport)
    assert _codes(week) == []
    require_intensity_targets_valid(week.sessions, scope="week:2026-W28")


# ── stored rows: a warning, never a blocker ──────────────────────────────────


def test_plan_validate_warns_on_a_stored_row():
    week = _session(_step("{intensity: {zone: Z9, of: ftp}}"), sport="bike")
    found = check_intensity_targets([week])
    assert [(v.code, v.severity) for v in found] == [("TARGET_ZONE_UNKNOWN", "warning")]
    assert "Z9" in found[0].message
    assert any(v.code == "TARGET_ZONE_UNKNOWN" for v in run_session_checks([week]))


# ── a calling surface's write: refused on write, warned once stored ──────────

SUBJECT = "gates@example.com"
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
NEXT_WEEK = "2026-W40"


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _week(structure: str, sid: str) -> str:
    return week_yaml(NEXT_WEEK, [endurance_session(sport="run", day="tue", minutes=40, workout_type="easy",
                                                   sid=sid, structure_yaml=structure)])


def test_a_week_write_refuses_a_run_bout_on_ftp_and_writes_nothing(athlete):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        with pytest.raises(Exception, match="TARGET_ANCHOR_WRONG_SPORT"):
            write_week(_week(_step("{intensity: {percent: 90, of: ftp}}"), "s_gatetool01"),
                       base_revision="new", reason="the athlete asked")
    with use_athlete(athlete), open_session() as s:
        assert s.query(PlanSession).filter(PlanSession.id == "s_gatetool01").count() == 0


def test_a_stored_violation_warns_in_plan_validate_and_blocks_no_unrelated_write(athlete):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(_week(_step("{rpe: {min: 3, max: 4}}"), "s_gatetool02"), base_revision="new",
                   reason="the athlete asked")
    # Seed the violation into the stored row, bypassing the gate — a pre-W2a write.
    with use_athlete(athlete), open_session() as s:
        row = s.query(PlanSession).filter(PlanSession.id == "s_gatetool02").one()
        presc = dict(row.prescription)
        steps = [dict(step) for step in presc["session_structure"]]
        steps[0]["targets"] = {"rpe": {"min": 3, "max": 12}}
        presc["session_structure"] = steps
        row.prescription = presc
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        report = validate_stored_plan()
        assert report["stored_plan_ok"] is True
        assert [v["severity"] for v in report["violations"] if v["code"] == "TARGET_RPE_OUT_OF_RANGE"] == ["warning"]
        assert [b["code"] for b in report["submission_blockers"]] == ["TARGET_RPE_OUT_OF_RANGE"]


# ── the fourth gate: an offset names a pace anchor (P1-04; the owner, 2026-10-02) ──
# An offset ("+5s/100m") is a pace band. Against power or HR it names nothing the
# forecast, the audit or the exporters can read, so it is refused like the three.


@pytest.mark.parametrize(
    ("sport", "targets"),
    [
        ("run", "{intensity: {offset: '+10s/km', of: lthr_run}}"),
        ("bike", "{intensity: {offset: '+10W', of: ftp}}"),
        ("bike", "{intensity: {offset: '+5bpm', of: lthr_bike}}"),
        ("swim", "{intensity: {offset: '+5s/100m', of: ftp}}"),  # also another sport's anchor
    ],
)
def test_an_offset_against_power_or_hr_is_refused(sport, targets):
    week = _session(_step(targets), sport=sport)
    codes = _codes(week)
    assert "TARGET_OFFSET_NOT_PACE" in codes
    # The refusal names the first problem: on a swim offset of `ftp`, the wrong sport.
    with pytest.raises(ValueError, match=codes[0]):
        require_intensity_targets_valid(week.sessions, scope="week:2026-W28")


@pytest.mark.parametrize(
    ("sport", "targets"),
    [
        ("run", "{intensity: {offset: '+10s/km', of: threshold_pace}}"),
        ("swim", "{intensity: {offset: '+5s/100m', of: css}}"),
    ],
)
def test_an_offset_on_the_sports_pace_anchor_passes(sport, targets):
    week = _session(_step(targets), sport=sport)
    assert _codes(week) == []


def test_an_offset_on_another_sports_pace_anchor_is_the_wrong_sport_only():
    """A run offset on CSS names a pace anchor, but not this sport's: that is the first gate's."""
    week = _session(_step("{intensity: {offset: '+5s/100m', of: css}}"), sport="run")
    assert _codes(week) == ["TARGET_ANCHOR_WRONG_SPORT"]


def test_plan_validate_warns_on_a_stored_offset_against_power():
    week = _session(_step("{intensity: {offset: '+10W', of: ftp}}"), sport="bike")
    found = check_intensity_targets([week])
    assert [(v.code, v.severity) for v in found] == [("TARGET_OFFSET_NOT_PACE", "warning")]


def test_a_week_write_refuses_an_offset_on_hr_and_writes_nothing(athlete):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        with pytest.raises(Exception, match="TARGET_OFFSET_NOT_PACE"):
            write_week(_week(_step("{intensity: {offset: '+10s/km', of: lthr_run}}"), "s_gatetool03"),
                       base_revision="new", reason="the athlete asked")
    with use_athlete(athlete), open_session() as s:
        assert s.query(PlanSession).filter(PlanSession.id == "s_gatetool03").count() == 0


def test_put_session_refuses_an_offset_on_hr_and_writes_nothing(athlete):
    import textwrap

    session = endurance_session(sport="run", day="tue", minutes=40, workout_type="easy", sid="s_gatetool04",
                                structure_yaml=_step("{intensity: {offset: '+10s/km', of: lthr_run}}"))
    session_yaml = textwrap.dedent(session.replace("  - id:", "    id:", 1))
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        with pytest.raises(Exception, match="TARGET_OFFSET_NOT_PACE"):
            write_session(session_yaml, base_revision="new", reason="the athlete asked", week=NEXT_WEEK)
    with use_athlete(athlete), open_session() as s:
        assert s.query(PlanSession).filter(PlanSession.id == "s_gatetool04").count() == 0


def test_a_stored_offset_on_hr_warns_in_plan_validate(athlete):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(_week(_step("{intensity: {offset: '+10s/km', of: threshold_pace}}"), "s_gatetool05"),
                   base_revision="new", reason="the athlete asked")
    # Seed the violation into the stored row, bypassing the gate: a write from before the gate.
    with use_athlete(athlete), open_session() as s:
        row = s.query(PlanSession).filter(PlanSession.id == "s_gatetool05").one()
        presc = dict(row.prescription)
        steps = [dict(step) for step in presc["session_structure"]]
        steps[0]["targets"] = {"intensity": {"offset": "+10s/km", "of": "lthr_run"}}
        presc["session_structure"] = steps
        row.prescription = presc
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        report = validate_stored_plan()
        assert report["stored_plan_ok"] is True
        assert [v["severity"] for v in report["violations"] if v["code"] == "TARGET_OFFSET_NOT_PACE"] == ["warning"]
