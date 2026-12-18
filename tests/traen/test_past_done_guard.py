"""The past/done guard (the MCP pivot's D3; ``traen.coach.past_guard``).

A session dated before the athlete's today, or one that already has its matched
activity, is the record of what was planned against what was done: no write changes it.
The guard lives in the core write path, so it binds both session writers, ``put_sessions``
and ``revert``. Only ``allow_past_or_done`` on ``put_sessions`` lifts it, and no command or
tool can pass it: the test suite's seeds do, to write a history on record
(``past-done-override``). An unchanged resubmission is not a change and is never refused.
"""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager

import pytest
import time_machine
from sqlalchemy import update

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_seed import seed_session, seed_week
from traen.analytics.executed_sessions import executed_session_ids_in
from traen.analytics.zones_view import anchor_reader
from traen.app import tools
from traen.app.mcp.toolspec import schema_for
from traen.coach.athlete import set_athlete_timezone
from traen.coach.write import PastOrDoneRefused, put_sessions, revert, session_revisions
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.schemas.plan_sessions import SessionPut, SessionRemoval

SUBJECT = "github|past-guard"
UTC = dt.timezone.utc
#: Monday 2026-09-21 (2026-W39) at midday, and the Wednesday after.
MONDAY = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
WEDNESDAY = dt.datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
WEEK, NEXT_WEEK = "2026-W39", "2026-W40"
MON, FRI, NEXT_TUE = "s_guard00001", "s_guard00002", "s_guard00003"


def _run(sid: str, day: str, minutes: float = 45) -> str:
    return endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy", sid=sid, title="Easy run")


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [_run(MON, "mon"), _run(FRI, "fri")]))
        seed_week(week_yaml(NEXT_WEEK, [_run(NEXT_TUE, "tue")]))


@contextmanager
def _engine(clock: dt.datetime):
    engine = get_engine()
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT), athlete_context():
        yield engine


def _readers(engine, allow: bool) -> dict:
    return {"read_executed": executed_session_ids_in, "allow_past_or_done": allow}


def _revert(sid: str, to: int, *, clock: dt.datetime = WEDNESDAY):
    with _engine(clock) as engine:
        return revert(engine, sid, to_revision=to, author="test", reason="undo",
                      read_anchors=anchor_reader(engine), read_executed=executed_session_ids_in)


def _put_sessions(items=(), removals=(), *, clock: dt.datetime = WEDNESDAY, allow: bool = False):
    with _engine(clock) as engine:
        return put_sessions(engine, list(items), list(removals), author="test", reason="edit",
                            read_anchors=anchor_reader(engine), **_readers(engine, allow))


def _revisions(sid: str) -> int:
    engine = get_engine()
    with use_subject(SUBJECT), athlete_context():
        return len(session_revisions(engine, sid))


def _dated(sid: str, day: str, minutes: float) -> str:
    """A session as a put_sessions item, ``day`` an ISO date (a one-item YAML list, which
    the item accepts as it accepts a mapping)."""
    return _run(sid, day, minutes)


def _token(sid: str) -> str:
    with use_subject(SUBJECT):
        return tools.plan_session(sid)["base_revision"]


def _edit(sid: str, date: str, minutes: float, *, clock: dt.datetime = WEDNESDAY, allow: bool = False):
    """``put_sessions`` of one stored session, ``date`` its ISO date."""
    return _put_sessions([SessionPut(session_yaml=_dated(sid, date, minutes), base_revision=_token(sid))],
                         clock=clock, allow=allow)


def _as_read(sid: str, *, clock: dt.datetime = WEDNESDAY):
    """``put_sessions`` of the session exactly as ``plan_session`` returns it."""
    with use_subject(SUBJECT):
        read = tools.plan_session(sid)
    return _put_sessions([SessionPut(session_yaml=read["session_yaml"], base_revision=read["base_revision"])],
                         clock=clock)


# ── a day before today ────────────────────────────────────────────────────────


def test_no_session_write_changes_a_session_dated_before_today():
    with pytest.raises(PastOrDoneRefused, match=r"put_sessions refused \(session s_guard00001\): it touches "
                       r"2026-09-21, a day before today \(2026-09-23\).*log_activity.*Nothing was written"):
        _put_sessions([SessionPut(session_yaml=_dated(MON, "2026-09-21", 30), base_revision=_token(MON))])
    with pytest.raises(PastOrDoneRefused, match="put_sessions refused.*a day before today"):
        _put_sessions(removals=[SessionRemoval(session_id=MON, base_revision=_token(MON))])
    with pytest.raises(PastOrDoneRefused, match="put_sessions refused.*it touches 2026-09-22"):
        _put_sessions([SessionPut(session_yaml=_dated(FRI, "2026-09-22", 45), base_revision=_token(FRI))])
    # Nothing was written by any of them.
    assert _revisions(MON) == 1 and _revisions(FRI) == 1


def test_a_new_session_placed_before_today_is_refused():
    new = _dated("s_guard00012", "2026-09-22", 40).replace("  - id: s_guard00012\n    ", "  - ", 1)
    assert "s_guard00012" not in new
    with pytest.raises(PastOrDoneRefused, match="put_sessions refused.*it touches 2026-09-22, a day before today"):
        _put_sessions([SessionPut(session_yaml=new, base_revision="new")])


def test_an_unchanged_resubmission_of_a_past_session_is_not_a_change():
    assert _as_read(MON).changed is False
    # Beside it, changing the future one is fine.
    assert _edit(FRI, "2026-09-25", 50).changed is True
    assert _revisions(MON) == 1


def test_a_past_strength_session_resubmitted_without_an_estimated_tss_is_not_a_change():
    """The write stores no ``estimated_tss`` the author did not give (E-S94: the planned
    strength load is computed at read time), so an author's copy without one is the
    session as it was, not a change to the record."""
    lift = strength_session(day="mon", minutes=40, workout_type="full_body", sid="s_guard00010", title="Gym")
    with time_machine.travel(dt.datetime(2026, 10, 5, 8, 0, tzinfo=UTC), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W41", [lift]), allow_past_or_done=False)
    later = dt.datetime(2026, 10, 7, 12, 0, tzinfo=UTC)
    # The item is dated, and carries no estimated_tss.
    dated = lift.replace("day: mon", "day: '2026-10-05'")
    out = _put_sessions([SessionPut(session_yaml=dated, base_revision=_token("s_guard00010"))], clock=later)
    assert out.changed is False and [s.status for s in out.sessions] == ["unchanged"]
    assert _revisions("s_guard00010") == 1


def _stored_general(sid: str) -> dict:
    import yaml

    with use_subject(SUBJECT):
        doc = yaml.safe_load(tools.plan_session(sid)["session_yaml"])
    return (doc[0] if isinstance(doc, list) else doc)["prescription"]["general_info"]


def _with_tss(session: str, tss: float) -> str:
    return session.replace("difficulty: 5\n", f"difficulty: 5\n        estimated_tss: {tss}\n")


def test_a_past_strength_session_keeps_its_legacy_frozen_tss_when_a_copy_omits_it():
    """Before issue 829 the write froze ``minutes / 60 × 40`` into a strength session that
    stated no load. A past session stored so, resubmitted without it, is not refused: it
    is unchanged and keeps its stored value. A future one drops it (the read-time 30/h)."""
    past = strength_session(day="mon", minutes=40, workout_type="full_body", sid="s_guard00015", title="Gym")
    ahead = strength_session(day="fri", minutes=40, workout_type="full_body", sid="s_guard00016", title="Lift")
    with time_machine.travel(dt.datetime(2026, 10, 5, 8, 0, tzinfo=UTC), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W41", [_with_tss(past, 26.7), _with_tss(ahead, 26.7)]), allow_past_or_done=False)
    later = dt.datetime(2026, 10, 7, 12, 0, tzinfo=UTC)
    out = _put_sessions([
        SessionPut(session_yaml=past.replace("day: mon", "day: '2026-10-05'"), base_revision=_token("s_guard00015")),
        SessionPut(session_yaml=ahead.replace("day: fri", "day: '2026-10-09'"), base_revision=_token("s_guard00016")),
    ], clock=later)
    assert [s.status for s in out.sessions] == ["unchanged", "updated"]
    assert _revisions("s_guard00015") == 1
    assert _stored_general("s_guard00015")["estimated_tss"] == 26.7
    assert "estimated_tss" not in _stored_general("s_guard00016")


def test_a_past_strength_session_still_refuses_dropping_an_authored_tss():
    """Only the legacy frozen value is kept: an authored load that is not ``minutes / 60 ×
    40`` dropped from a past session is a change to the record, and refused."""
    past = strength_session(day="mon", minutes=40, workout_type="full_body", sid="s_guard00017", title="Gym")
    with time_machine.travel(dt.datetime(2026, 10, 5, 8, 0, tzinfo=UTC), tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W41", [_with_tss(past, 55)]), allow_past_or_done=False)
    later = dt.datetime(2026, 10, 7, 12, 0, tzinfo=UTC)
    with pytest.raises(PastOrDoneRefused, match="a day before today"):
        _put_sessions([SessionPut(session_yaml=past.replace("day: mon", "day: '2026-10-05'"),
                                  base_revision=_token("s_guard00017"))], clock=later)
    assert _stored_general("s_guard00017")["estimated_tss"] == 55.0


def test_a_strength_write_stores_only_an_authored_estimated_tss():
    """No default load is frozen into a strength session: one written without
    ``estimated_tss`` stores none, and its planned load is read as the duration times the
    executed rate (30/h); an authored one is stored and wins."""
    import yaml

    from traen.plan.prescriptions.strength import resolve_strength_tss

    bare = strength_session(day="2026-09-24", minutes=60, workout_type="full_body", sid="s_guard00013", title="Gym")
    authored = strength_session(day="2026-09-25", minutes=60, workout_type="full_body", sid="s_guard00014",
                                title="Lift").replace("difficulty: 5\n", "difficulty: 5\n        estimated_tss: 55\n")
    _put_sessions([SessionPut(session_yaml=bare, base_revision="new"),
                   SessionPut(session_yaml=authored, base_revision="new")])
    with use_subject(SUBJECT):
        read = {sid: yaml.safe_load(tools.plan_session(sid)["session_yaml"])
                for sid in ("s_guard00013", "s_guard00014")}
    general = {sid: (doc[0] if isinstance(doc, list) else doc)["prescription"]["general_info"]
               for sid, doc in read.items()}
    assert "estimated_tss" not in general["s_guard00013"]
    assert resolve_strength_tss(general["s_guard00013"]) == 30.0
    assert general["s_guard00014"]["estimated_tss"] == 55.0
    assert resolve_strength_tss(general["s_guard00014"]) == 55.0


def _zone(name: str) -> None:
    """Store the athlete's calendar zone, as ``set_athlete_timezone`` does."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        set_athlete_timezone(s, name)


def test_today_is_the_athletes_day_not_the_servers():
    """At 03:00 UTC on Wednesday a −11 athlete is still in Tuesday evening, so Tuesday's
    session is today's and may change; at 12:00 UTC on Tuesday a +14 athlete's Wednesday
    has begun, so Tuesday is past."""
    tue = "s_guard00011"
    with time_machine.travel(MONDAY, tick=False), use_subject(SUBJECT):
        seed_session(_run(tue, "tue"), week=WEEK, base_revision="new")
    _zone("Pacific/Midway")
    assert _edit(tue, "2026-09-22", 30, clock=dt.datetime(2026, 9, 23, 3, 0, tzinfo=UTC)).changed
    _zone("Pacific/Kiritimati")
    with pytest.raises(PastOrDoneRefused, match=r"it touches 2026-09-22, a day before today \(2026-09-23\)"):
        _edit(tue, "2026-09-22", 35, clock=dt.datetime(2026, 9, 22, 12, 0, tzinfo=UTC))
    assert _revisions(tue) == 2


def test_a_revert_that_rewrites_a_past_session_is_refused():
    # On Monday the session is today's, so it may still change: r2.
    assert _edit(MON, "2026-09-21", 30, clock=MONDAY).changed is True
    with pytest.raises(PastOrDoneRefused, match=r"plan_revert refused \(session s_guard00001\)"):
        _revert(MON, 1)
    assert _revisions(MON) == 2
    # A future session reverts freely.
    assert _edit(NEXT_TUE, "2026-09-29", 30).changed is True
    assert _revert(NEXT_TUE, 1).changed is True


# ── already done ──────────────────────────────────────────────────────────────


def _activity_on_monday_morning() -> None:
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime(2026, 9, 21, 6, 0, tzinfo=UTC), minutes=44, key="7101",
                     raw_data={"activityId": "7101"})


def test_a_session_with_its_matched_activity_is_done_even_today():
    """The week summary's own matcher decides (here its same-day, same-sport inference):
    Monday's run is done at midday Monday, and nothing changes it or removes it."""
    _activity_on_monday_morning()
    with pytest.raises(PastOrDoneRefused, match=r"put_sessions refused \(session s_guard00001\): it already "
                       r"has its matched activity.*record_session_report"):
        _edit(MON, "2026-09-21", 30, clock=MONDAY)
    with pytest.raises(PastOrDoneRefused, match="already has its matched activity"):
        _put_sessions(removals=[SessionRemoval(session_id=MON, base_revision=_token(MON))], clock=MONDAY)
    with pytest.raises(PastOrDoneRefused, match="put_sessions refused.*already has its matched activity"):
        _put_sessions([SessionPut(session_yaml=_dated(MON, "2026-09-23", 45), base_revision=_token(MON))],
                      clock=MONDAY)
    assert _revisions(MON) == 1
    # Its resubmission is not a change, and the session without an activity stays open.
    assert _as_read(MON, clock=MONDAY).changed is False
    assert _edit(FRI, "2026-09-25", 50, clock=MONDAY).changed is True


def _break_friday() -> None:
    """Friday's stored row stops validating, as after a schema tightened since it was written."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        s.execute(update(PlanSession).where(PlanSession.id == FRI)
                  .values(prescription={"description": "made-up broken prescription"}))


def test_a_done_session_stays_the_record_when_a_sibling_no_longer_validates():
    """When a sibling's stored row no longer validates, the week summary turns the failure into a note and
    matches nothing, which let Monday's done run be rewritten; the guard reads that week as its rows stand."""
    _activity_on_monday_morning()
    _break_friday()
    with pytest.raises(PastOrDoneRefused, match=r"put_sessions refused \(session s_guard00001\): it already "
                       r"has its matched activity"):
        _edit(MON, "2026-09-21", 30, clock=MONDAY)
    assert _revisions(MON) == 1


def test_the_session_that_no_longer_validates_can_still_be_removed():
    """The near miss: the broken sibling has no activity, so the week read as its rows stand leaves it open,
    and the repair goes through."""
    _activity_on_monday_morning()
    token = _token(FRI)
    _break_friday()
    assert _put_sessions(removals=[SessionRemoval(session_id=FRI, base_revision=token)], clock=MONDAY).changed


# ── the override, which only the seeds pass ───────────────────────────────────


def test_the_override_lifts_the_guard_on_put_sessions_and_a_revert_has_none():
    assert _edit(MON, "2026-09-21", 30, allow=True).changed is True
    with pytest.raises(PastOrDoneRefused, match=r"plan_revert refused \(session s_guard00001\)"):
        _revert(MON, 1)
    assert _put_sessions(removals=[SessionRemoval(session_id=MON, base_revision=_token(MON))],
                         allow=True).changed is True
    assert _revisions(MON) == 3  # r2 edit, r3 tombstone


def test_no_tool_publishes_the_override():
    for fn in (tools.put_sessions, tools.plan_revert):
        assert "allow_past_or_done" not in schema_for(fn)["properties"]


def test_a_seed_writes_the_record_as_an_operator_and_can_opt_back_into_the_guard():
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        assert seed_session(_run(MON, "mon", minutes=20))["changed"] is True
        with pytest.raises(PastOrDoneRefused):
            seed_session(_run(MON, "mon", minutes=25), allow_past_or_done=False)
