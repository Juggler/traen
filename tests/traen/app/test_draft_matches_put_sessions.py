"""The draft overlay against the write it previews (the WP3b review, F1 and F6).

``plan_audit`` and ``training_forecast`` read a draft as ``put_sessions`` would leave the
plan (``traen.coach.draft``). These tests hold the overlay to that claim the only way it can
be held: the same draft is laid over the plan, then written with ``put_sessions`` through
the handler ``/mcp`` runs, and the plan the write left is the plan the overlay read — the
same sessions in the same weeks and order, the live session where the write answers
``existing``, and the write's own refusal where it refuses.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine
import yaml
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup, week_text
from tests.traen.audit_yaml import strength_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.analytics import zones_view
from traen.analytics.executed_sessions import executed_session_ids
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.zones_view import resolver_inputs
from traen.coach.draft import overlay, stored_session
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.scoped import get_plan_session
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.schemas.plan_sessions import PlanDraft

SUBJECT = "github|draft-vs-put-sessions"
#: Wednesday 2026-10-14 (2026-W42), midday: every session below is in the future.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)
W43, W44 = "2026-W43", "2026-W44"


def _tool(name: str, args: dict):
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _run(title: str, day: str, minutes: float, sid: str | None = None) -> str:
    session = session_dict("run", "easy", seg(min_=minutes, pct=70), sid=sid or "s_x", day=day, title=title)
    if sid is None:
        del session["id"]
    return json.dumps(session)


def _strength(title: str, day: str, minutes: float = 20) -> str:
    """A strength session as an author sends it: no frozen load, which the write adds."""
    return json.dumps({
        "day": day, "sport": "strength", "title": title, "purpose": "test", "export_to_garmin": False,
        "prescription": {
            "description": title,
            "general_info": {"title": title, "workout_type": "lower", "estimated_duration_minutes": minutes,
                             "purpose": "test", "equipment_needed": [], "difficulty": 5},
            "blocks": [],
        },
    })


@pytest.fixture(autouse=True)
def athlete():
    aid = provision_user(SUBJECT)
    with use_subject(SUBJECT):
        written = _tool("put_sessions", {"items": [
            {"session_yaml": _run("Easy run", "2026-10-20", 40), "base_revision": "new"},
            {"session_yaml": _run("Steady run", "2026-10-22", 50), "base_revision": "new"},
            {"session_yaml": _strength("Lower strength", "2026-10-23"), "base_revision": "new"},
            {"session_yaml": _run("Long run", "2026-10-25", 90), "base_revision": "new"},
        ], "reason": "seed"})
    return aid, [o["session_id"] for o in written["sessions"]]


def _overlaid(aid, draft: PlanDraft):
    with use_athlete(aid), open_session() as s:
        return overlay(s, draft, first=dt.date(2026, 10, 19), last=dt.date(2026, 11, 1), anchors=resolver_inputs(s),
                       read_executed=lambda candidates: executed_session_ids(s, candidates))


def _plan(plan) -> dict[str, list[tuple[str, str]]]:
    return {week: [(s.day, s.title) for s in plan.week(week).sessions] for week in (W43, W44)}


def _stored(aid) -> dict[str, list[tuple[str, str]]]:
    with use_athlete(aid), open_session() as s:
        rows = list(s.execute(select(PlanSession).order_by(PlanSession.ordinal)).scalars())
    return {week: [(r.day, r.title) for r in rows if r.iso_week == week] for week in (W43, W44)}


def _token(sid: str) -> str:
    with use_subject(SUBJECT):
        return _tool("plan_session", {"session_id": sid})["base_revision"]


def test_a_move_a_new_session_and_a_removal_land_where_the_overlay_put_them(athlete):
    aid, (easy, steady, _, _) = athlete
    tokens = {sid: _token(sid) for sid in (easy, steady)}
    moved, new = _run("Steady run", "2026-10-27", 50, sid=steady), _run("Strides", "2026-10-21", 30)
    plan = _overlaid(aid, PlanDraft(items=[moved, new], remove=[easy]))
    with use_subject(SUBJECT):
        _tool("put_sessions", {"items": [
            {"session_yaml": moved, "base_revision": tokens[steady]},
            {"session_yaml": new, "base_revision": "new"},
        ], "remove": [{"session_id": easy, "base_revision": tokens[easy]}], "reason": "move"})
    assert _plan(plan) == _stored(aid) == {
        W43: [("fri", "Lower strength"), ("sun", "Long run"), ("wed", "Strides")],
        W44: [("tue", "Steady run")],
    }


@pytest.mark.parametrize("item", [_run("Easy run", "2026-10-20", 40), _strength("Lower strength", "2026-10-23")],
                         ids=["run", "strength-with-its-load-frozen-by-the-write"])
def test_an_identical_id_less_copy_is_the_live_session_on_both_sides(athlete, item):
    aid, ids = athlete
    before = _stored(aid)
    plan = _overlaid(aid, PlanDraft(items=[item]))
    (drafted,) = plan.drafted
    assert drafted.existing in ids and drafted.refused is None
    assert _plan(plan) == before  # counted once, not twice
    with use_subject(SUBJECT):
        (outcome,) = _tool("put_sessions", {"items": [{"session_yaml": item, "base_revision": "new"}],
                                            "reason": "again"})["sessions"]
    assert (outcome["status"], outcome["session_id"]) == ("existing", drafted.existing)
    assert _stored(aid) == before
    # The audit counts it once and says why.
    with use_subject(SUBJECT):
        report = _tool("plan_audit", {"draft": {"items": [item]}})
    assert any(f"is already on record as {drafted.existing}" in n for n in report["notes"])
    assert not report.get("submission_blockers")


def test_a_changed_id_less_copy_is_refused_by_the_write_and_reported_by_the_audit(athlete):
    aid, (easy, *_) = athlete
    longer = _run("Easy run", "2026-10-20", 55)
    plan = _overlaid(aid, PlanDraft(items=[longer]))
    (drafted,) = plan.drafted
    assert drafted.existing is None and easy in (drafted.refused or "")
    with use_subject(SUBJECT):
        report = _tool("plan_audit", {"draft": {"items": [longer]}})
        (blocker,) = report["submission_blockers"]
        assert blocker["code"] == "DUPLICATE_SESSION"
        assert blocker["location"] == "items[0] 2026-10-20/session:Easy run"
        with pytest.raises(ToolError) as refused:
            _tool("put_sessions", {"items": [{"session_yaml": longer, "base_revision": "new"}], "reason": "copy"})
    # One wording: the blocker is the write's own refusal.
    assert blocker["message"] in str(refused.value)
    # The forecast lays it over as drafted (what an allow_duplicate write would leave).
    assert [s.title for s in plan.week(W43).sessions].count("Easy run") == 2


@pytest.mark.parametrize("first", [_run("Strides", "2026-10-21", 30), _run("Easy run", "2026-10-20", 40)],
                         ids=["two-new", "the-first-already-on-record"])
def test_an_id_less_item_repeated_in_one_draft_is_refused_as_the_write_refuses_it(athlete, first):
    """G-9: the write refuses an id-less create that repeats an earlier one of the same call (date,
    sport and title, case and punctuation aside), even when the earlier one is a live session's
    copy; a draft cannot set allow_duplicate, so the audit reports the refusal on the repeat."""
    aid, _ids = athlete
    again = json.loads(first)
    again["title"] = again["title"].upper() + "!"
    again["prescription"]["general_info"]["title"] = again["title"]
    second = json.dumps(again)
    plan = _overlaid(aid, PlanDraft(items=[first, second]))
    assert plan.drafted[0].refused is None
    assert (plan.drafted[1].refused or "").startswith("items[1] repeats items[0] — the same date, sport and title.")
    with use_subject(SUBJECT):
        report = _tool("plan_audit", {"draft": {"items": [first, second]}})
        (blocker,) = report["submission_blockers"]
        with pytest.raises(ToolError) as refused:
            _tool("put_sessions", {"items": [{"session_yaml": first, "base_revision": "new"},
                                             {"session_yaml": second, "base_revision": "new"}], "reason": "twice"})
    assert blocker["code"] == "DUPLICATE_SESSION" and blocker["location"].startswith("items[1] ")
    assert "items[1] repeats items[0] — the same date, sport and title." in str(refused.value)


# ── the record: a past or done session keeps its derived values ───────────────

W42 = "2026-W42"
PAST, DONE, AHEAD = "s_drftrec001", "s_drftrec002", "s_drftrec003"


def _track_run(sid: str, day: str) -> dict:
    """3 x 3 000 m at threshold pace, labelled easy: its minutes and its effective intensity need
    the pace anchor."""
    return session_dict("run", "easy", warmup(), rep(3, seg(m=3000, pct=100), rest(min_=3)), cooldown(),
                        sid=sid, day=day, minutes=60, title="Track reps")


def _minutes(session) -> float:
    return session.prescription.general_info.estimated_duration_minutes


def _this_week_planned_without_a_pace(aid) -> None:
    """2026-W42's track runs, written while no pace was on record (the caller's anchor reader reads
    none yet): Monday's is past at the clock, Wednesday's today and matched to an activity, Friday's
    still to come."""
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_text(_track_run(PAST, "mon"), _track_run(DONE, "wed"), _track_run(AHEAD, "fri"),
                            iso_week=W42), reason="seed")
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime(2026, 10, 14, 6, 0, tzinfo=dt.timezone.utc), minutes=55, key="7301",
                     raw_data={"activityId": "7301"})


@pytest.mark.parametrize("kept", [PAST, DONE], ids=["past", "done"])
def test_a_past_or_done_session_sent_back_keeps_its_derived_values_on_both_sides(athlete, monkeypatch, kept):
    """This week's runs were planned with no pace on record. A pace declared since, a draft that sends
    a past session (Monday) or a done one (today's, matched) back as read, with a run still to come
    (Friday): the write keeps the record's minutes and intensity (``traen.coach.past_guard``) and
    refreshes Friday's, and the overlay reads both as the write leaves them."""
    aid, _ = athlete
    profile: dict = {}
    monkeypatch.setattr(zones_view, "anchor_reader",
                        lambda engine=None, **_: lambda: AnchorSnapshot.from_values(dict(profile)))
    _this_week_planned_without_a_pace(aid)
    profile.update(threshold_speed=4.0)
    with use_subject(SUBJECT):
        reads = [_tool("plan_session", {"session_id": sid}) for sid in (kept, AHEAD)]
    with time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        plan = overlay(s, PlanDraft(items=[r["session_yaml"] for r in reads]), first=dt.date(2026, 10, 12),
                       last=dt.date(2026, 10, 18), anchors=AnchorSnapshot.from_values(dict(profile)).resolver(),
                       read_executed=lambda candidates: executed_session_ids(s, candidates))
    with use_subject(SUBJECT):
        written = _tool("put_sessions", {"items": [
            {"session_yaml": r["session_yaml"], "base_revision": r["base_revision"]} for r in reads
        ], "reason": "resubmit as read"})
    assert written["changed"] is False
    drafted = {o.session.id: o for o in plan.drafted}
    with use_athlete(aid), open_session() as s:
        stored = {sid: stored_session(get_plan_session(s, sid)) for sid in (kept, AHEAD)}
    assert _minutes(stored[kept]) == 60 and stored[kept].prescription.general_info.effective_intensity == "easy"
    # The numbers the plan reads are the stored ones; the checks judge the copy as sent, as the write's guards do.
    numbers = drafted[kept].session
    assert (_minutes(numbers), numbers.prescription.general_info.effective_intensity) == (60, "easy")
    assert drafted[kept].judged.prescription.general_info.effective_intensity is None
    assert drafted[kept].judged.title == stored[kept].title
    assert _minutes(drafted[AHEAD].session) == _minutes(stored[AHEAD]) != 60
    assert drafted[AHEAD].as_sent is None


@pytest.mark.parametrize("sid", [PAST, DONE, AHEAD], ids=["past", "done", "ahead"])
def test_a_session_sent_back_as_read_is_no_blocker_in_the_audit_as_the_write_answers_it_unchanged(
        athlete, monkeypatch, sid):
    """The audit judges a drafted item as the write's guards do, the copy as sent: a session read with
    plan_session (which serves no effective intensity) and sent back unchanged after a pace change is
    no blocker, past, done or still to come, as put_sessions answers it ``unchanged``."""
    aid, _ = athlete
    profile: dict = {}
    monkeypatch.setattr(zones_view, "anchor_reader",
                        lambda engine=None, **_: lambda: AnchorSnapshot.from_values(dict(profile)))
    _this_week_planned_without_a_pace(aid)
    profile.update(threshold_speed=4.0)
    with use_subject(SUBJECT):
        read = _tool("plan_session", {"session_id": sid})
        assert "effective_intensity" not in read["session_yaml"]
        report = _tool("plan_audit", {"draft": {"items": [read["session_yaml"]]}})
        written = _tool("put_sessions", {"items": [
            {"session_yaml": read["session_yaml"], "base_revision": read["base_revision"]}], "reason": "as read"})
    assert [o["status"] for o in written["sessions"]] == ["unchanged"]
    assert not report.get("submission_blockers")


def test_a_past_strength_session_sent_back_without_its_legacy_load_reads_as_stored(athlete):
    """A past strength session stored with the pre-829 frozen load (``minutes / 60 x 40``), sent back
    without it: the write restores it and answers ``unchanged`` (``put.keep_legacy_strength_tss``),
    and the overlay, through the same function, reads the session as stored, its load included."""
    aid, _ = athlete
    lift = strength_session(day="mon", minutes=40, workout_type="full_body", sid="s_drftlift01", title="Gym")
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(W42, [lift.replace("difficulty: 5\n", "difficulty: 5\n        estimated_tss: 26.7\n")]),
                  reason="seed")
    item = yaml.safe_load(lift.replace("day: mon", "day: '2026-10-12'"))[0]
    with time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        plan = overlay(s, PlanDraft(items=[json.dumps(item)]), first=dt.date(2026, 10, 12),
                       last=dt.date(2026, 10, 18), anchors=resolver_inputs(s),
                       read_executed=lambda candidates: executed_session_ids(s, candidates))
    with use_subject(SUBJECT):
        token = _token("s_drftlift01")
        written = _tool("put_sessions", {"items": [{"session_yaml": json.dumps(item), "base_revision": token}],
                                         "reason": "as authored"})
    assert [o["status"] for o in written["sessions"]] == ["unchanged"]
    (drafted,) = plan.drafted
    with use_athlete(aid), open_session() as s:
        stored = stored_session(get_plan_session(s, "s_drftlift01"))
    assert stored.prescription.general_info.estimated_tss == 26.7
    assert drafted.session.prescription.general_info.estimated_tss == 26.7
    assert drafted.session == stored
