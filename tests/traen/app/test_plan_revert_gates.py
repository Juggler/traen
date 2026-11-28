"""``plan_revert``'s whole contract through the tool: what it returns and every refusal it gives.

``revert`` validates the restored session as ``put_sessions`` validates what it writes (the
four submission guards, the derived duration and intensity, ``STRUCTURE_IN_PROSE``), and
nothing else: no other week and no season row (plan-store package 5, WORKLOG D168, which
flipped C5 here). Beside that, the refusals the session itself can give: no such revision,
a session dated before today, and one already done. Each test calls the published tool.
"""

from __future__ import annotations

import copy
import datetime as dt

import pytest
import time_machine
from sqlalchemy import select, text

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_macro, seed_session, seed_week
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.write import PastOrDoneRefused, PlanWriteConflict, PlanWriteError, restore
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.enums import SportType
from traen.plan.loader import load_all_weeks
from traen.plan.validation import run_session_checks

SUBJECT = "github|plan-revert-gates"
UTC = dt.timezone.utc
#: Monday 2026-09-21 (2026-W39) at midday: 2026-W40 and 2026-W41 lie ahead.
MONDAY = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
#: The Wednesday after: Monday is past.
WEDNESDAY = dt.datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
RIDE_W40, RIDE_W41, MON_RUN = "s_rvgate0001", "s_rvgate0002", "s_rvgate0003"
#: The fields ``plan_revert`` answers a restore that changed the session with: the four it always
#: gave, and the write id of the restore (package 1, PR B).
FIELDS = {"session_id", "date", "base_revision", "changed", "write_id"}


def _ride(sid: str, minutes: float) -> str:
    return endurance_session(sport="bike", day="tue", minutes=minutes, workout_type="endurance", sid=sid,
                             title="Endurance ride")


def _run(sid: str, minutes: float) -> str:
    return endurance_session(sport="run", day="mon", minutes=minutes, workout_type="easy", sid=sid,
                             title="Easy run")


@pytest.fixture(autouse=True)
def _athlete():
    """2026-W40 holds a 60-minute ride. 2026-W41's ride was written at 120 minutes (r1) and
    cut to 60 (r2), so restoring r1 doubles that week's volume against the week before."""
    provision_user(SUBJECT)
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W39", [_run(MON_RUN, 45)]), reason="this week")
        seed_week(week_yaml("2026-W40", [_ride(RIDE_W40, 60)]), reason="next week")
        seed_week(week_yaml("2026-W41", [_ride(RIDE_W41, 120)]), reason="the week after")
        seed_session(_ride(RIDE_W41, 60), reason="cut back")


def _revert(session_id: str, to: int, *, clock: dt.datetime = MONDAY) -> dict:
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        return tools.plan_revert(session_id=session_id, to_revision=to, reason="restore")


def test_a_revert_that_breaks_the_ten_percent_ramp_lands_with_no_ramp_warning():
    """The restored 120 minutes are a 100 % rise on 2026-W40's 60: the revert lands and answers its
    fields, and no ramp advisory is computed anywhere (the restore runs ``put_sessions``' checks
    only; the whole-plan ramp warning left with plan-store package 5, D168)."""
    out = _revert(RIDE_W41, 1)
    assert set(out) == FIELDS
    assert out["session_id"] == RIDE_W41 and out["date"] == "2026-10-06" and out["changed"] is True
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT), athlete_context():
        codes = {v.code for v in run_session_checks(load_all_weeks())}
    assert not any("RAMP" in code for code in codes)


#: The season-row faults the old whole-plan checks refused every restore over (C5, pinned before
#: package 5): each stored raw in the dormant row, one at a time.
_SEASON_FAULTS = {
    "TARGET_LEG_UNKNOWN": (
        "goal_races:\n"
        "  - name: Autumn Ten\n    date: 2026-10-25\n    priority: B\n    sport: run\n"
        "    targets:\n"
        "      - {measure_id: sustained_speed, value: 4.0, effort_basis: fixed_distance, distance_m: 10000.0,\n"
        "         leg_id: l_00000000aa, basis: athlete_stated}\n"
    ),
    "RACE_RESULT_ACTIVITY_DUPLICATE": (
        "goal_races:\n"
        "  - {name: Spring Ten, date: 2026-04-12, priority: B, sport: run,\n"
        "     result: {status: finished, activity_key: '9001'}}\n"
        "  - {name: Summer Ten, date: 2026-06-14, priority: B, sport: run,\n"
        "     result: {status: finished, activity_key: '9001'}}\n"
    ),
    "INJURY_LOCATION_DUPLICATE": (
        "athlete_profile:\n"
        "  name: Test Athlete\n"
        "  injuries:\n"
        "    - {location: Left calf, status: resolved}\n"
        "    - {location: left calf, status: monitoring}\n"
    ),
    "BLOCK_NAME_DUPLICATE": (
        "blocks:\n"
        "  - {name: Base, start_date: 2026-09-21, end_date: 2026-10-04, focus: aerobic_base}\n"
        "  - {name: Base, start_date: 2026-10-05, end_date: 2026-10-18, focus: aerobic_base}\n"
    ),
    "AVAILABILITY_WINDOW_INVALID_RANGE": (
        "availability_windows:\n"
        "  - {start_date: 2026-10-10, end_date: 2026-10-01, unavailable_sports: [swim], reason: pool closed}\n"
    ),
}


@pytest.mark.parametrize("code", list(_SEASON_FAULTS))
def test_a_season_row_fault_no_longer_refuses_a_restore(code):
    """C5, flipped by plan-store package 5 (D168): the restore validates what it restores by the
    write's rules and reads no season row, so a fault stored there refuses nothing."""
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_macro(_SEASON_FAULTS[code], reason=f"season row holding {code}")
    out = _revert(RIDE_W41, 1)
    assert out["changed"] is True
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        assert [r["revision"] for r in tools.plan_history(RIDE_W41)["revisions"]] == [1, 2, 3]


def _tamper_first_revision(change) -> None:
    """Rewrite revision 1 of 2026-W41's ride as an older store could hold it, before the gate that
    now refuses it existed: ``change`` edits the revision's content in place."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        rev = s.execute(select(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == RIDE_W41, PlanRevision.revision == 1,
        )).scalar_one()
        content = copy.deepcopy(rev.content)
        change(content)
        rev.content = content
        s.commit()


def _compound_prose(content: dict) -> None:
    content["prescription"]["session_structure"][0]["description"] = (
        "6x50 easy COUNT STROKES (rest 20 s) + 100 loose + 400 TIMED even pace "
        "+ 100 loose + 2x50 steady stroke-rate check (rest 30 s)"
    )


def _test_without_protocol(content: dict) -> None:
    content["prescription"]["general_info"]["workout_type"] = "test"
    content["prescription"]["general_info"].pop("test_protocol_id", None)


@pytest.mark.parametrize(("change", "code"), [
    (_compound_prose, "STRUCTURE_IN_PROSE"),
    (_test_without_protocol, "requires prescription.general_info.test_protocol_id"),
], ids=["structure-in-prose", "test-without-protocol-markers"])
def test_a_restored_session_the_write_would_refuse_is_refused(change, code):
    """C5's other side: what ``put_sessions`` refuses, a restore of it is refused too, nothing
    written (D168; the science pre-review's Must 3: a test session missing its protocol markers
    stays refused)."""
    _tamper_first_revision(change)
    with pytest.raises(PlanWriteError, match=code):
        _revert(RIDE_W41, 1)
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        assert [r["revision"] for r in tools.plan_history(RIDE_W41)["revisions"]] == [1, 2]


def _fraction_percent(content: dict) -> None:
    content["prescription"]["session_structure"][0]["targets"]["intensity"]["percent"] = 1.06


def test_a_revision_todays_schema_rejects_is_refused_with_the_reason():
    """An old revision is validated against today's schema: one stored before the 20-300 percent
    band existed is a refusal naming the field (the tool answers "refused"), as the whole-write undo
    answers it, never a raw validation error; nothing is written."""
    _tamper_first_revision(_fraction_percent)
    with pytest.raises(PlanWriteError, match=rf"(?s)plan_revert session:{RIDE_W41}.*percent 1\.06 is outside the "
                       "plausible 20-300 band"):
        _revert(RIDE_W41, 1)
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        assert [r["revision"] for r in tools.plan_history(RIDE_W41)["revisions"]] == [1, 2]


def test_a_revision_that_was_never_recorded_is_refused():
    with pytest.raises(PlanWriteError, match=f"no revision 9 recorded for session {RIDE_W41}"):
        _revert(RIDE_W41, 9)


def test_a_session_dated_before_today_is_refused():
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_session(_run(MON_RUN, 30), reason="shorter")
    with pytest.raises(PastOrDoneRefused, match=rf"plan_revert refused \(session {MON_RUN}\): it touches "
                       r"2026-09-21, a day before today \(2026-09-23\)"):
        _revert(MON_RUN, 1, clock=WEDNESDAY)


def test_a_session_already_done_is_refused_even_today():
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_session(_run(MON_RUN, 30), reason="shorter")
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="7301", raw_data={"activityId": "7301"},
                          generated_by="sync", processed=True)
        s.add(raw)
        s.flush()
        s.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.RUN,
                             started_at=dt.datetime(2026, 9, 21, 6, 0, tzinfo=UTC), duration_minutes=31,
                             generated_by="sync", data_tier="full"))
        s.commit()
    with pytest.raises(PastOrDoneRefused, match=rf"plan_revert refused \(session {MON_RUN}\): it already has "
                       "its matched activity"):
        _revert(MON_RUN, 1)


def test_a_unique_key_lost_at_the_restore_is_a_conflict(monkeypatch):
    """The restore runs in the write package's transaction (``txn.write_txn``): a unique key another
    writer took first (the session's revision or its week, which two restores create at once) reads
    as CONFLICT with the re-read and no token, not as a raw integrity error; nothing is written."""
    def lost_the_key(s, *_args, **_kwargs):
        s.execute(text("DO $$ BEGIN RAISE unique_violation; END $$"))

    monkeypatch.setattr(restore, "ensure_week", lost_the_key)
    with pytest.raises(PlanWriteConflict) as conflict:
        _revert(RIDE_W41, 1)
    assert str(conflict.value) == (
        f"CONFLICT: another write to session {RIDE_W41} or its week landed first, so nothing was written. "
        f"Re-read it with plan_history('{RIDE_W41}') and call plan_revert again if the restore is still wanted."
    )
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        assert [r["revision"] for r in tools.plan_history(RIDE_W41)["revisions"]] == [1, 2]
