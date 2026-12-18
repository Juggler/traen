"""Undo a whole write (package 1, PR B): ``plan_revert(write_id=…)``.

Every session one write changed goes back, in one step: a replaced session to the revision
before the write, a session the write created is removed, a session it removed comes back. The
undo is a write of its own (its own write id, ``reverts_write_id`` on every row it cuts), held to
the checks ``put_sessions`` runs on what it restores and the same past/done guard as any write,
with no override; a
restored session's derived values are recomputed, never copied. A session changed since the
write refuses the whole undo, naming the newer write. A repeated undo answers ``changed: false``
with the undo already in force (the owner's rule, 2026-11-19). Driven through the handler ``/mcp``
runs, as the athlete's Claude calls it; made-up data only.
"""

from __future__ import annotations

import contextvars
import copy
import datetime as dt
import re
import threading

import pytest
import time_machine
from sqlalchemy import func, select, update

from tests.traen.activity_fixtures import add_activity
from tests.traen.app.plan_tool_calls import run_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_macro, seed_week
from traen.analytics import zones_view
from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.coach.write import put as put_module
from traen.coach.write import restore as restore_module
from traen.coach.write import txn as txn_module
from traen.coach.write import undo as undo_module
from traen.db.coach_models import PlanRevision, PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.plan.drift import content_intensity

SUBJECT = "github|plan-undo-write"
OTHER = "github|plan-undo-write-other"
UTC = dt.timezone.utc
#: Monday 2026-10-12 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 12, 12, 0, tzinfo=UTC)
#: The Wednesday after: Tuesday 2026-10-13 is past.
WEDNESDAY = dt.datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
WEEK = "2026-W42"
MON, RUN, RIDE, SHAKE = "s_undowr0001", "s_undowr0002", "s_undowr0003", "s_undowr0004"
WRITE_ID = re.compile(r"w_[a-z0-9]{16}")
#: A session row's authored fields: what "the same content" compares (its ordinal is a place).
AUTHORED = ("iso_week", "day", "sport", "title", "purpose", "prescription")


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="mon", minutes=30, workout_type="easy", sid=MON, title="Morning jog"),
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance", sid=RIDE,
                              title="Endurance ride"),
            endurance_session(sport="run", day="sat", minutes=30, workout_type="easy", sid=SHAKE, title="Shakeout"),
        ]))


def _tool(name: str, args: dict, *, subject: str = SUBJECT, clock: dt.datetime = CLOCK):
    return mcp_call(subject, name, args, clock=clock)


def _token(sid: str, *, subject: str = SUBJECT) -> str:
    return _tool("plan_session", {"session_id": sid}, subject=subject)["base_revision"]


def _rows(*where) -> list[PlanRevision]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        rows = s.execute(select(PlanRevision).where(*where).order_by(PlanRevision.id)).scalars().all()
        for row in rows:
            s.expunge(row)
        return rows


def _latest(sid: str) -> PlanRevision:
    return _rows(PlanRevision.entity_kind == "session", PlanRevision.entity_id == sid)[-1]


def _live() -> dict[str, dict]:
    """Every live session's authored content, by id."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return {
            row.id: {field: copy.deepcopy(getattr(row, field)) for field in AUTHORED}
            for row in s.execute(select(PlanSession)).scalars()
        }


def _places() -> dict[str, tuple[str, int]]:
    """Every live session's place: its week and its ordinal (the order the athlete sees in a week)."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return {row.id: (row.iso_week, row.ordinal) for row in s.execute(select(PlanSession)).scalars()}


def _week_order(week: str = WEEK) -> list[str]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return list(s.execute(
            select(PlanSession.id).where(PlanSession.iso_week == week).order_by(PlanSession.ordinal, PlanSession.id)
        ).scalars())


def _store() -> tuple[int, list[tuple]]:
    """The athlete's revision count and live sessions: what a refused undo must leave alone."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        count = s.execute(select(func.count()).select_from(PlanRevision)).scalar_one()
        live = s.execute(select(PlanSession.id, PlanSession.revision).order_by(PlanSession.id)).all()
    return count, [tuple(row) for row in live]


def _put(items: list[dict] = (), remove: list[str] = (), *, reason: str = "rebalanced",
         subject: str = SUBJECT) -> dict:
    return _tool("put_sessions", {
        "items": list(items),
        "remove": [{"session_id": sid, "base_revision": _token(sid, subject=subject)} for sid in remove],
        "reason": reason,
    }, subject=subject)


def _edit(sid: str, day: str, minutes: float, *, title: str = "Easy run") -> dict:
    return {"session_yaml": run_yaml(day, sid=sid, minutes=minutes, title=title), "base_revision": _token(sid)}


def _new(day: str, title: str) -> dict:
    return {"session_yaml": run_yaml(day, title=title), "base_revision": "new"}


def _undo(write_id: str, *, reason: str = "back to before", clock: dt.datetime = CLOCK) -> dict:
    return _tool("plan_revert", {"write_id": write_id, "reason": reason}, clock=clock)


def _the_write() -> tuple[dict, str]:
    """W: one write that replaces RUN (45 -> 40 min), creates a tempo run on Wednesday and
    removes RIDE. Returns its answer and the created session's id."""
    out = _put([_edit(RUN, "2026-10-13", 40), _new("2026-10-14", "Tempo base")], remove=[RIDE])
    created = next(o["session_id"] for o in out["sessions"] if o["status"] == "created")
    return out, created


def _activity_on(day: dt.datetime, sport: SportType, key: str) -> None:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        add_activity(s, day, sport=sport, minutes=31, key=key, raw_data={"activityId": key})
        s.commit()


# ── the undo itself ───────────────────────────────────────────────────────────


def test_a_whole_write_is_undone_exactly_in_one_write_of_its_own():
    before, places = _live(), _places()
    w, created = _the_write()
    assert set(_live()) == {MON, RUN, created, SHAKE}
    cut_before = {r.id for r in _rows()}

    out = _undo(w["write_id"])

    # Every session is as it was before the write: RUN's content, RIDE back at its place mid-week
    # (the ordinal it had, so SHAKE after it is back a place too), the new one gone.
    assert _live() == before and _places() == places
    # One new write, every row it cut carrying its id and the write it undoes.
    assert out["changed"] is True and out["undid"] == w["write_id"]
    assert WRITE_ID.fullmatch(out["write_id"]) and out["write_id"] != w["write_id"]
    cut = [r for r in _rows() if r.id not in cut_before]
    assert {(r.entity_kind, r.entity_id) for r in cut} == {("session", RUN), ("session", RIDE), ("session", created)}
    assert {(r.write_id, r.reverts_write_id) for r in cut} == {(out["write_id"], w["write_id"])}
    # The answer: per session, its id, its date and what happened to it.
    assert sorted((o["session_id"], o["date"], o["status"]) for o in out["sessions"]) == sorted([
        (RUN, "2026-10-13", "restored"), (RIDE, "2026-10-15", "recreated"), (created, "2026-10-14", "removed"),
    ])
    assert all("at_week_end" not in o for o in out["sessions"])
    # The removal still reads as a removal, and a restore names the revision it went back to.
    by_id = {r.entity_id: r for r in cut}
    assert by_id[created].reason == "back to before (removed)"
    assert by_id[RUN].reason == "back to before (revert to r1)"
    assert by_id[RIDE].reason == "back to before (revert to r1)"


def test_a_restored_sessions_derived_values_are_recomputed_not_copied():
    """The revision restored carries a stale derived minute count (a record is immutable, so its
    content is what can be made stale here): the undo derives it again from the structure, as any
    write does, rather than copying the revision; and the restore, which changes the prescription
    back, issues a prediction record of its own."""
    w, _created = _the_write()
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        r1 = s.execute(select(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == RUN, PlanRevision.revision == 1,
        )).scalar_one()
        content = copy.deepcopy(r1.content)
        content["prescription"]["general_info"]["estimated_duration_minutes"] = 999
        r1.content = content
        s.commit()
    _undo(w["write_id"])
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == RUN)).scalar_one()
        assert row.prescription["general_info"]["estimated_duration_minutes"] == 45
    restored = _latest(RUN)
    assert restored.content["prescription"]["general_info"]["estimated_duration_minutes"] == 45
    assert restored.prediction is not None


class _Anchors:
    """A stand-in anchor reader whose threshold pace a test moves (as ``test_prediction_record``)."""

    def __init__(self, speed: float) -> None:
        self.speed = speed

    def reader(self, engine=None, **_):
        return lambda: AnchorSnapshot.from_values({"threshold_speed": self.speed}, build="test")


def _anchor_speed(revision: PlanRevision) -> float | None:
    anchor = PredictionRecord.model_validate(revision.prediction).inputs.anchors.get("threshold_speed")
    return None if anchor is None else anchor.value


def test_a_restored_sessions_prediction_is_issued_under_todays_anchors_not_copied(monkeypatch):
    """The threshold pace moves between the write and its undo: the restored revision's prediction
    record is computed under the new one, so it is not the record of the revision it restores."""
    anchors = _Anchors(4.0)
    monkeypatch.setattr(zones_view, "anchor_reader", anchors.reader)
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    assert _anchor_speed(_latest(RUN)) == 4.0
    anchors.speed = 4.4
    _undo(w["write_id"])
    restored = _latest(RUN)
    (r1,) = _rows(PlanRevision.entity_kind == "session", PlanRevision.entity_id == RUN, PlanRevision.revision == 1)
    assert _anchor_speed(restored) == 4.4 and restored.prediction != r1.prediction


def test_a_week_the_write_created_stays_after_the_undo():
    w = _put([_new("2026-10-20", "Next week's run")], reason="into next week")
    _undo(w["write_id"])
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        assert s.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W43")).first() is not None
        assert s.execute(select(PlanSession).where(PlanSession.iso_week == "2026-W43")).first() is None


# ── refused, nothing written ──────────────────────────────────────────────────


def test_a_session_changed_since_refuses_the_whole_undo_naming_it_and_the_newer_write():
    w, _created = _the_write()
    later = _put([_edit(RUN, "2026-10-13", 35)], reason="shorter still")
    before = _store()
    with pytest.raises(ToolError) as refused:
        _undo(w["write_id"])
    text = str(refused.value)
    assert f"{RUN} (changed since by {later['write_id']})" in text
    assert f'plan_revert(write_id="{later["write_id"]}"' in text and "Nothing was written" in text
    assert _store() == before


def test_a_unique_key_lost_at_the_undo_is_a_conflict_with_no_token(monkeypatch):
    """The undo runs in the write package's transaction (``txn.write_txn``): a unique key another
    writer took first reads as CONFLICT, naming the re-read and the call to send again and no token
    (plan_revert takes none); nothing is written."""
    from sqlalchemy import text

    w, _created = _the_write()
    before = _store()

    def lost_the_key(s, *_args, **_kwargs):
        s.execute(text("DO $$ BEGIN RAISE unique_violation; END $$"))

    monkeypatch.setattr(undo_module, "ensure_week", lost_the_key)
    with pytest.raises(ToolError) as refused:
        _undo(w["write_id"])
    assert (
        "CONFLICT: another write to a session this undo restores, or to its week, landed first, so nothing was "
        "written. Re-read each with plan_history(<session_id>) and call plan_revert again if the undo is still "
        "wanted."
    ) in str(refused.value)
    assert "base_revision" not in str(refused.value)
    assert _store() == before


def test_a_newer_change_without_a_write_id_is_named_as_such():
    w, _created = _the_write()
    _put([_edit(RUN, "2026-10-13", 35)], reason="shorter still")
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        s.execute(update(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == RUN, PlanRevision.revision == 3,
        ).values(write_id=None))
    before = _store()
    with pytest.raises(ToolError, match=rf"{RUN} \(changed since by a change without a write id\)"):
        _undo(w["write_id"])
    assert _store() == before


def test_a_session_of_the_write_that_is_now_past_refuses_the_whole_undo():
    w, _created = _the_write()
    before = _store()
    with pytest.raises(ToolError, match=rf"plan_revert refused \(session {RUN}\): it touches 2026-10-13, a day "
                       r"before today \(2026-10-14\)"):
        _undo(w["write_id"], clock=WEDNESDAY)
    assert _store() == before


def test_a_session_of_the_write_that_is_done_refuses_the_whole_undo():
    w = _put([_edit(MON, "2026-10-12", 25, title="Morning jog"), _edit(SHAKE, "2026-10-17", 25, title="Shakeout")])
    _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "8801")
    before = _store()
    with pytest.raises(ToolError, match=rf"plan_revert refused \(session {MON}\): it already has its matched "
                       "activity"):
        _undo(w["write_id"])
    assert _store() == before


def test_an_undo_that_moves_a_done_session_to_another_place_lands_and_it_stays_done():
    """W creates a run on Friday; a later write adds a run on Monday, appended after it; that
    one is done today. Undoing W removes Friday's run, which moves the done one up a place in its
    week: its place is no part of its activity's link (``traen.plan.match_source``), so the undo
    lands and the run is still done. Until 2026-11 this was refused."""
    # The seeded Monday jog would take the activity; it goes a week on first.
    _put([_edit(MON, "2026-10-19", 30, title="Morning jog")], reason="jog to next week")
    w = _put([_new("2026-10-16", "Friday run")], reason="add Friday")
    friday = w["sessions"][0]["session_id"]
    lunch = _put([_new("2026-10-12", "Lunch run")], reason="add a lunch run")["sessions"][0]["session_id"]
    _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "8802")
    assert _week_order().index(lunch) > _week_order().index(friday)

    assert _undo(w["write_id"])["changed"] is True

    assert friday not in _live()
    review = _tool("week_review", {"iso_week": WEEK})
    # Done, 31 of its 45 minutes: partial, as every screen reads it (D297), never missed.
    assert {e["session_id"]: e["status"] for e in review["planned"]["sessions"]}[lunch] == "partial"


def test_an_unknown_write_id_is_refused_and_says_where_one_comes_from():
    before = _store()
    for unknown in ("w_zzzzzzzzzzzzzzzz", "not-a-write-id"):
        with pytest.raises(ToolError, match=rf"plan_revert refused: no write {unknown} is recorded in this plan\. "
                           r".*put_sessions or plan_history.*Nothing was written"):
            _undo(unknown)
    assert _store() == before


def test_another_athletes_write_id_is_refused_as_unknown():
    provision_user(OTHER)
    with time_machine.travel(CLOCK, tick=False), use_subject(OTHER):
        seed_week(week_yaml(WEEK, [endurance_session(sport="run", day="tue", minutes=30, workout_type="easy",
                                                     sid="s_otherund01", title="Theirs")]))
    theirs = _tool("put_sessions", {
        "items": [{"session_yaml": run_yaml("2026-10-13", sid="s_otherund01", minutes=25, title="Theirs"),
                   "base_revision": _token("s_otherund01", subject=OTHER)}],
        "reason": "theirs",
    }, subject=OTHER)
    before = _store()
    with pytest.raises(ToolError) as refused:
        _undo(theirs["write_id"])
    with pytest.raises(ToolError) as unknown:
        _undo("w_zzzzzzzzzzzzzzzz")
    assert str(refused.value).replace(theirs["write_id"], "W") == str(unknown.value).replace("w_zzzzzzzzzzzzzzzz", "W")
    assert _store() == before


@pytest.mark.parametrize("args", [
    {"session_id": RUN, "to_revision": 1, "write_id": "w_zzzzzzzzzzzzzzzz"},
    {"session_id": RUN, "write_id": "w_zzzzzzzzzzzzzzzz"},
    {"to_revision": 1, "write_id": "w_zzzzzzzzzzzzzzzz"},
    {},
    {"session_id": RUN},
    {"to_revision": 1},
], ids=["both-forms", "write-id-and-session", "write-id-and-revision", "neither", "session-alone", "revision-alone"])
def test_mixing_the_two_forms_or_giving_neither_is_refused_in_one_sentence(args):
    before = _store()
    with pytest.raises(ToolError, match=r"plan_revert takes either session_id and to_revision \(restore one "
                       r"session\), item_id and to_revision \(restore one plan item\) or write_id alone "
                       r"\(undo a whole write\)\. Nothing was written\."):
        _tool("plan_revert", {**args, "reason": "which one"})
    assert _store() == before


def test_an_unknown_session_id_in_the_reason_refuses_the_undo():
    w, _created = _the_write()
    before = _store()
    with pytest.raises(ToolError, match=r"plan_revert refused: the reason names s_zzzzzzzzzz"):
        _undo(w["write_id"], reason="as s_zzzzzzzzzz was")
    assert _store() == before
    out = _undo(w["write_id"], reason=f"as {SHAKE} needs")
    assert _latest(RUN).reason_links == [{"kind": "session", "id": SHAKE}] and out["changed"] is True


def test_a_stored_season_row_error_no_longer_refuses_the_whole_write_undo():
    """C5, flipped for the whole-write undo too (plan-store package 5, D168): the undo validates the
    sessions it restores by the write's rules and reads no season row, so a fault stored there
    refuses nothing."""
    before = _live()
    w, _created = _the_write()
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_macro(
            "blocks:\n"
            "  - {name: Base, start_date: 2026-10-05, end_date: 2026-10-18, focus: aerobic_base}\n"
            "  - {name: Base, start_date: 2026-10-19, end_date: 2026-11-01, focus: aerobic_base}\n",
            reason="two blocks, one name",
        )
    assert _undo(w["write_id"])["changed"] is True
    assert _live() == before


def test_an_undo_that_would_restore_structure_in_prose_is_refused_whole():
    """The undo runs what ``put_sessions`` runs on what it restores (D168): a revision from before the
    gate held a set in prose, so restoring it is refused, nothing written."""
    w, _created = _the_write()
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        prior = s.execute(select(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == RUN,
            PlanRevision.write_id != w["write_id"]).order_by(PlanRevision.revision.desc())).scalars().first()
        content = copy.deepcopy(prior.content)
        content["prescription"]["session_structure"][0]["description"] = (
            "6x50 easy COUNT STROKES (rest 20 s) + 100 loose + 400 TIMED even pace "
            "+ 100 loose + 2x50 steady stroke-rate check (rest 30 s)"
        )
        prior.content = content
        s.commit()
    before = _store()
    with pytest.raises(ToolError, match="STRUCTURE_IN_PROSE"):
        _undo(w["write_id"])
    assert _store() == before


# ── a repeated undo (the owner's rule, 2026-11-19) ────────────────────────────


def test_a_repeated_undo_an_undo_of_the_undo_and_the_first_undo_again():
    before = _live()
    w, created = _the_write()
    after_w = _live()

    first = _undo(w["write_id"])
    assert first["changed"] is True and _live() == before

    # The same undo again: nothing changes, and the answer names the undo already in force.
    store = _store()
    again = _undo(w["write_id"])
    assert again == {"undid": w["write_id"], "write_id": first["write_id"], "changed": False}
    assert _store() == store

    # An undo of the undo is an ordinary whole-write undo: W's content is back.
    redo = _undo(first["write_id"], reason="the write was right")
    assert redo["changed"] is True and redo["undid"] == first["write_id"]
    assert _live() == after_w and created in _live()
    assert {r.reverts_write_id for r in _rows(PlanRevision.write_id == redo["write_id"])} == {first["write_id"]}

    # The first undo again: undone by the redo, which is in force, so nothing changes.
    store = _store()
    assert _undo(first["write_id"]) == {"undid": first["write_id"], "write_id": redo["write_id"], "changed": False}
    assert _store() == store

    # W again: its only undo is undone, so W is not undone, and W's content is in force (as the redo's
    # revisions): an undo of W is simply allowed, a new undo U3 (the coordinator's rule, 2026-11-19).
    third = _undo(w["write_id"], reason="undo it after all")
    assert third["changed"] is True and third["write_id"] not in (first["write_id"], redo["write_id"])
    assert _live() == before
    assert {r.reverts_write_id for r in _rows(PlanRevision.write_id == third["write_id"])} == {w["write_id"]}

    # W again: undone by U3 now, so nothing changes.
    store = _store()
    assert _undo(w["write_id"]) == {"undid": w["write_id"], "write_id": third["write_id"], "changed": False}
    assert _store() == store
    # The first undo again: its sessions are as it left them (U3 put them so), so it is an ordinary
    # undo whatever was undone before (the orchestrator's order, 2026-11-19): W's content back.
    fourth = _undo(first["write_id"], reason="W after all")
    assert fourth["changed"] is True and _live() == after_w


# ── the order: the state first, then "already undone", then "changed since" ──


def _edit_run(minutes: float, reason: str) -> dict:
    return _put([_edit(RUN, "2026-10-13", minutes)], reason=reason)


def _minutes() -> float:
    return _live()[RUN]["prescription"]["general_info"]["estimated_duration_minutes"]


def test_after_an_undo_and_an_unrelated_edit_the_write_answers_already_undone():
    w = _edit_run(40, "w")
    u = _undo(w["write_id"])
    _edit_run(35, "w9, unrelated")
    store = _store()
    assert _undo(w["write_id"]) == {"undid": w["write_id"], "write_id": u["write_id"], "changed": False}
    assert _store() == store and _minutes() == 35


def test_an_undo_of_an_undone_undo_answers_the_undo_that_undid_it():
    w = _edit_run(40, "w")
    u = _undo(w["write_id"])
    u2 = _undo(u["write_id"])
    store = _store()
    assert _undo(u["write_id"]) == {"undid": u["write_id"], "write_id": u2["write_id"], "changed": False}
    assert _store() == store and _minutes() == 40


def test_after_an_undo_its_undo_and_an_unrelated_edit_the_write_is_refused_naming_the_edit():
    w = _edit_run(40, "w")
    u = _undo(w["write_id"])
    _undo(u["write_id"])
    w9 = _edit_run(35, "w9")
    store = _store()
    with pytest.raises(ToolError) as refused:
        _undo(w["write_id"])
    assert w9["write_id"] in str(refused.value)
    assert f'plan_revert(write_id="{w9["write_id"]}"' in str(refused.value)
    assert _store() == store


def test_the_repair_with_two_newer_writes_names_the_write_still_in_force_each_time():
    """W, W2, W3 each edit RUN. Refused naming W3; after W3 is undone (RUN as W2 left it), refused
    naming W2, not the undo of W3; after W2 is undone, RUN is as W left it and W is undone."""
    before = _live()
    w = _edit_run(40, "w")
    w2 = _edit_run(35, "w2")
    w3 = _edit_run(30, "w3")
    with pytest.raises(ToolError) as first:
        _undo(w["write_id"])
    assert f'plan_revert(write_id="{w3["write_id"]}"' in str(first.value)
    _undo(w3["write_id"])
    with pytest.raises(ToolError) as second:
        _undo(w["write_id"])
    assert f'plan_revert(write_id="{w2["write_id"]}"' in str(second.value)
    _undo(w2["write_id"])
    assert _undo(w["write_id"])["changed"] is True and _live() == before


def test_the_refusals_repair_works_undo_the_newer_write_then_the_write():
    """W edits RUN, W2 edits it again: undoing W is refused, naming W2; undoing W2 puts RUN back as W
    left it, and then the undo of W succeeds, back to RUN before W."""
    before = _live()
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="first")
    w2 = _put([_edit(RUN, "2026-10-13", 35)], reason="second")
    with pytest.raises(ToolError, match=rf'{RUN} \(changed since by {w2["write_id"]}\).*'
                       rf'plan_revert\(write_id="{w2["write_id"]}"'):
        _undo(w["write_id"])
    _undo(w2["write_id"], reason="follow the advice")
    out = _undo(w["write_id"])
    assert out["changed"] is True and _live() == before


def test_a_session_changed_and_changed_back_by_hand_is_not_changed_since():
    before = _live()
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="first")
    _put([_edit(RUN, "2026-10-13", 35)], reason="shorter")
    _put([_edit(RUN, "2026-10-13", 40)], reason="back to forty")
    assert _undo(w["write_id"])["changed"] is True and _live() == before


def test_revisions_cut_before_the_export_flags_retired_read_as_the_sessions_they_were():
    """A revision is never rewritten, so one cut before the export flags retired still holds them
    (``session_row.revision_content``): the write that removed its session reads as a removal, it
    restores by the whole-write undo and by the single-session revert, and its rung still reads."""
    before = _live()
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        for row in s.execute(select(PlanRevision).where(PlanRevision.entity_kind == "session")).scalars():
            row.content = {**row.content, "export_to_garmin": True, "export_zwo": False}
        s.commit()
    w, _created = _the_write()
    assert _tool("plan_history", {"session_id": RIDE})["revisions"][-1].get("removed") is True
    assert _undo(w["write_id"])["changed"] is True and _live() == before
    _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    assert _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "back"})["changed"] is True
    assert _live() == before
    old = _rows(PlanRevision.entity_id == RUN, PlanRevision.revision == 1)[0].content
    assert "export_zwo" in old and content_intensity(old) is not None


def test_a_reason_ending_in_the_removal_suffix_does_not_make_an_edit_a_removal():
    """A put_sessions reason may end in "(removed)". The undo reads a revision as a removal only when
    it also holds the session's last state; so undoing the next write restores RUN rather than
    removing it, and undoing that edit itself restores it rather than refusing or recreating."""
    w0 = _put([_edit(RUN, "2026-10-13", 40)], reason="shortened (removed)")
    after_w0 = _live()
    w1 = _put([_edit(RUN, "2026-10-13", 35)], reason="shorter")
    out = _undo(w1["write_id"])
    assert RUN in _live() and _live() == after_w0
    assert [(o["session_id"], o["status"]) for o in out["sessions"]] == [(RUN, "restored")]
    # RUN is as w0 left it again, so w0 itself can be undone: an edit, restored, not a removal.
    again = _undo(w0["write_id"])
    assert [(o["session_id"], o["status"]) for o in again["sessions"]] == [(RUN, "restored")]
    assert _live()[RUN]["prescription"]["general_info"]["estimated_duration_minutes"] == 45


def test_an_undo_of_a_single_session_revert_is_a_whole_write_undo_of_one_session():
    _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    revert = _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "back"})
    out = _undo(revert["write_id"])
    assert out["changed"] is True and [o["session_id"] for o in out["sessions"]] == [RUN]
    assert _live()[RUN]["prescription"]["general_info"]["estimated_duration_minutes"] == 40


# ── the single-session form, and the definition ───────────────────────────────


def test_the_single_session_form_is_unchanged_and_now_returns_its_write_id():
    _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    out = _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "back"})
    assert set(out) == {"session_id", "date", "base_revision", "changed", "write_id"}
    assert (out["session_id"], out["date"], out["changed"]) == (RUN, "2026-10-13", True)
    row = _latest(RUN)
    assert out["write_id"] == row.write_id and row.reverts_write_id is None
    assert row.reason == "back (revert to r1)"
    again = _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "back"})
    assert again["changed"] is False and "write_id" not in again


# ── places in the week ────────────────────────────────────────────────────────


def test_a_session_removed_from_mid_week_comes_back_at_its_place():
    order = _week_order()
    w = _put([], remove=[RUN], reason="drop the easy run")
    assert _week_order() == [MON, RIDE, SHAKE]
    out = _undo(w["write_id"])
    assert _week_order() == order == [MON, RUN, RIDE, SHAKE]
    assert "at_week_end" not in out["sessions"][0]


def test_a_session_moved_to_another_week_comes_back_at_its_place():
    places = _places()
    w = _put([_edit(RUN, "2026-10-20", 45)], reason="push to next week")
    assert _places()[RUN][0] == "2026-W43"
    _undo(w["write_id"])
    assert _places() == {**places} and _week_order() == [MON, RUN, RIDE, SHAKE]
    assert _week_order("2026-W43") == []


def test_two_sessions_on_one_day_keep_their_order():
    strides = _put([_new("2026-10-13", "Tue strides")], reason="add strides")["sessions"][0]["session_id"]
    order = _week_order()
    assert order.index(RUN) < order.index(strides)
    w = _put([], remove=[RUN], reason="drop the easy run")
    _undo(w["write_id"])
    assert _week_order() == order


def test_a_return_before_a_done_session_comes_back_at_its_place():
    """RIDE is removed from mid-week; a run added later is done today. RIDE comes back at its place,
    before that done run, which keeps its link (until 2026-11 RIDE joined the week's end instead)."""
    _put([_edit(MON, "2026-10-19", 30, title="Morning jog")], reason="jog to next week")
    w = _put([], remove=[RIDE], reason="no ride")
    lunch = _put([_new("2026-10-12", "Lunch run")], reason="add a lunch run")["sessions"][0]["session_id"]
    _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "8803")
    assert _week_order() == [RUN, SHAKE, lunch]
    out = _undo(w["write_id"])
    assert _week_order() == [RUN, RIDE, SHAKE, lunch]
    assert out["sessions"] == [{"session_id": RIDE, "date": "2026-10-15", "status": "recreated",
                                "base_revision": _token(RIDE)}]


def test_a_return_whose_place_another_session_took_since_goes_to_the_end_of_its_week():
    """SHAKE, last in the week, is removed; a session added later takes its ordinal. The place rule does
    not say where SHAKE goes then (reported for a decision); it joins the end and the answer says so."""
    w = _put([], remove=[SHAKE], reason="no shakeout")
    later = _put([_new("2026-10-16", "Friday run")], reason="a Friday run")["sessions"][0]["session_id"]
    out = _undo(w["write_id"])
    assert _week_order() == [MON, RUN, RIDE, later, SHAKE]
    assert out["sessions"][0]["at_week_end"] is True


# ── two writers at once (real overlapping transactions) ───────────────────────


def _call(name: str, args: dict) -> dict:
    """A tool call without its own clock: the threads below share the test's one travelled clock."""
    return mcp_call(SUBJECT, name, args)


class _Gate:
    """Holds one writer's thread (the undo's, unless ``writer`` names another) at its week locks:
    before taking them (``before=True``) or just after, until the test opens the gate; every other
    thread passes straight through."""

    def __init__(self, monkeypatch, *, before: bool, writer: str = "undo") -> None:
        self.at, self.go, self.before = threading.Event(), threading.Event(), before
        real = txn_module.lock_weeks

        def gated(s, *args, **kwargs):
            held = _WRITER.get() == writer
            if held and self.before:
                self.at.set()
                self.go.wait(20)
            out = real(s, *args, **kwargs)
            if held and not self.before:
                self.at.set()
                self.go.wait(20)
            return out

        for module in (put_module, restore_module, undo_module):
            monkeypatch.setattr(module, "lock_weeks", gated)


#: Which of the test's writers a call belongs to: the tool runs on a worker thread of its own, which
#: carries the caller's context, not its thread name.
_WRITER: contextvars.ContextVar[str | None] = contextvars.ContextVar("undo_test_writer", default=None)


def _in_thread(name: str, fn, results: dict) -> threading.Thread:
    def run():
        _WRITER.set(name)
        try:
            results[name] = fn()
        except Exception as exc:  # noqa: BLE001 — the test reads what each writer got
            results[name] = exc
    thread = threading.Thread(target=run, name=name)
    thread.start()
    return thread


def test_two_undos_of_one_write_at_once_make_one_undo_and_the_other_answers_it(monkeypatch):
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    gate = _Gate(monkeypatch, before=False)
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        first = _in_thread("undo", lambda: _call("plan_revert", {"write_id": w["write_id"], "reason": "one"}),
                           results)
        assert gate.at.wait(20)  # the first undo holds the week's lock, its checks passed
        second = _in_thread("undo-2", lambda: _call("plan_revert", {"write_id": w["write_id"], "reason": "two"}),
                            results)
        second.join(2)
        assert second.is_alive()  # waiting on the lock
        gate.go.set()
        first.join(20)
        second.join(20)
    assert results["undo"]["changed"] is True
    assert results["undo-2"] == {"undid": w["write_id"], "write_id": results["undo"]["write_id"], "changed": False}
    assert {r.write_id for r in _rows(PlanRevision.reverts_write_id == w["write_id"])} == {results["undo"]["write_id"]}


def test_a_put_that_lands_while_an_undo_is_checked_refuses_the_undo(monkeypatch):
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    gate = _Gate(monkeypatch, before=True)
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        undo = _in_thread("undo", lambda: _call("plan_revert", {"write_id": w["write_id"], "reason": "back"}),
                          results)
        assert gate.at.wait(20)  # the undo's first pass is done; it has not locked
        token = _call("plan_session", {"session_id": RUN})["base_revision"]
        put = _call("put_sessions", {"items": [{"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=30),
                                                "base_revision": token}], "reason": "racing"})
        gate.go.set()
        undo.join(20)
    assert isinstance(results["undo"], ToolError)
    assert f"{RUN} (changed since by {put['write_id']})" in str(results["undo"])
    assert _live()[RUN]["prescription"]["general_info"]["estimated_duration_minutes"] == 30


def test_a_session_matched_to_an_activity_while_an_undo_is_checked_refuses_the_undo(monkeypatch):
    """W shortens MON (today); between the undo's first pass and its locks MON is matched to an
    activity. No plan row moved, so the week check passes; the guard under the locks sees a done
    session changed, and nothing is written."""
    w = _put([_edit(MON, "2026-10-12", 20, title="Morning jog")], reason="shorter jog")
    gate = _Gate(monkeypatch, before=True)
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        undo = _in_thread("undo", lambda: _call("plan_revert", {"write_id": w["write_id"], "reason": "back"}),
                          results)
        assert gate.at.wait(20)  # the first pass found MON not done
        _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "9901")
        before = _store()
        gate.go.set()
        undo.join(20)
    assert isinstance(results["undo"], ToolError)
    assert f"plan_revert refused (session {MON}): it already has its matched activity" in str(results["undo"])
    assert _store() == before


def test_a_session_matched_to_an_activity_while_a_put_is_checked_refuses_the_put(monkeypatch):
    """put_sessions closes the same window: MON (today) is changed, and between the put's first
    pass and its locks MON is matched to an activity. Its token has not moved; the guard under the
    locks sees a done session changed, and nothing is written."""
    token = _token(MON)
    gate = _Gate(monkeypatch, before=True, writer="put")
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        put = _in_thread("put", lambda: _call("put_sessions", {
            "items": [{"session_yaml": run_yaml("2026-10-12", sid=MON, minutes=20, title="Morning jog"),
                       "base_revision": token}],
            "reason": "shorter jog",
        }), results)
        assert gate.at.wait(20)  # the first pass found MON not done
        _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "9902")
        before = _store()
        gate.go.set()
        put.join(20)
    assert isinstance(results["put"], ToolError)
    assert f"put_sessions refused (session {MON}): it already has its matched activity" in str(results["put"])
    assert _store() == before


def test_a_session_matched_to_an_activity_while_a_revert_is_checked_refuses_the_revert(monkeypatch):
    """A session revert closes the same window: MON (today) goes back to its first revision, and
    between the revert's first pass and its locks MON is matched to an activity. The guard under
    the locks sees a done session changed, and nothing is written."""
    _put([_edit(MON, "2026-10-12", 20, title="Morning jog")], reason="shorter jog")
    gate = _Gate(monkeypatch, before=True, writer="revert")
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        revert = _in_thread("revert", lambda: _call("plan_revert", {
            "session_id": MON, "to_revision": 1, "reason": "back to the longer jog",
        }), results)
        assert gate.at.wait(20)  # the first pass found MON not done
        _activity_on(dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC), SportType.RUN, "9903")
        before = _store()
        gate.go.set()
        revert.join(20)
    assert isinstance(results["revert"], ToolError), results["revert"]
    assert f"plan_revert refused (session {MON}): it already has its matched activity" in str(results["revert"])
    assert _store() == before


def test_a_put_that_waits_on_an_undos_lock_is_refused_as_stale(monkeypatch):
    w = _put([_edit(RUN, "2026-10-13", 40)], reason="shorter")
    with time_machine.travel(CLOCK, tick=False):
        token = _call("plan_session", {"session_id": RUN})["base_revision"]
    gate = _Gate(monkeypatch, before=False)
    results: dict = {}
    with time_machine.travel(CLOCK, tick=False):
        undo = _in_thread("undo", lambda: _call("plan_revert", {"write_id": w["write_id"], "reason": "back"}),
                          results)
        assert gate.at.wait(20)  # the undo holds the lock
        put = _in_thread("put", lambda: _call("put_sessions", {
            "items": [{"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=30), "base_revision": token}],
            "reason": "racing",
        }), results)
        put.join(2)
        assert put.is_alive()  # waiting on the lock
        gate.go.set()
        undo.join(20)
        put.join(20)
    assert results["undo"]["changed"] is True
    assert isinstance(results["put"], ToolError) and "CONFLICT" in str(results["put"])
    assert _live()[RUN]["prescription"]["general_info"]["estimated_duration_minutes"] == 45
