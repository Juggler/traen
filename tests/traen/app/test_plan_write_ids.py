"""Write ids and the ids a reason names (package 1, PR A).

Every write that cuts revisions stamps one opaque write id on all of them, its sessions,
removals and container weeks alike, for ``put_sessions`` and ``plan_revert``; ``put_sessions``
returns it when it changed something and ``plan_history`` shows it per revision. A session id
named in a reason must be this athlete's (live, removed, or created by the same call): an unknown
one refuses the whole write, the known ones are linked, and the reason is kept word for word.
Driven through the handler ``/mcp`` runs, as the athlete's Claude calls it.
"""

from __future__ import annotations

import datetime as dt
import re

import pytest
import time_machine
from sqlalchemy import delete, func, select, update

from tests.traen.app.plan_tool_calls import run_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.db.coach_models import PlanRevision, PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.schemas.plan_vocabulary import session_ids_in

SUBJECT = "github|plan-write-ids"
OTHER = "github|plan-write-ids-other"
#: Monday 2026-10-12 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 12, 12, 0, tzinfo=dt.timezone.utc)
WEEK = "2026-W42"
RUN, RIDE, SWIM = "s_writeid001", "s_writeid002", "s_writeid003"
WRITE_ID = re.compile(r"w_[a-z0-9]{16}")


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance", sid=RIDE,
                              title="Endurance ride"),
            endurance_session(sport="run", day="sat", minutes=30, workout_type="easy", sid=SWIM, title="Shakeout"),
        ]))


def _tool(name: str, args: dict, *, subject: str = SUBJECT):
    return mcp_call(subject, name, args, clock=CLOCK)


def _token(sid: str) -> str:
    return _tool("plan_session", {"session_id": sid})["base_revision"]


def _rows(*where) -> list[PlanRevision]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        rows = s.execute(select(PlanRevision).where(*where).order_by(PlanRevision.id)).scalars().all()
        for row in rows:
            s.expunge(row)
        return rows


def _latest(sid: str) -> PlanRevision:
    return _rows(PlanRevision.entity_kind == "session", PlanRevision.entity_id == sid)[-1]


def _store() -> tuple[int, list[tuple]]:
    """The athlete's revision count and live sessions: what a refused write must leave alone."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        count = s.execute(select(func.count()).select_from(PlanRevision)).scalar_one()
        live = s.execute(select(PlanSession.id, PlanSession.revision).order_by(PlanSession.id)).all()
    return count, [tuple(row) for row in live]


def _easier(sid: str, minutes: float = 40) -> dict:
    """``sid``, read and sent back with other minutes: an update."""
    return {"session_yaml": run_yaml("2026-10-13", sid=sid, minutes=minutes), "base_revision": _token(sid)}


# ── one write, one id ─────────────────────────────────────────────────────────


def test_one_call_stamps_one_write_id_on_every_revision_it_cuts_and_returns_it():
    before = {r.id for r in _rows()}
    out = _tool("put_sessions", {
        "items": [
            {"session_yaml": run_yaml("2026-10-20", title="Tempo base"), "base_revision": "new"},  # a new week too
            _easier(RUN),
        ],
        "remove": [{"session_id": RIDE, "base_revision": _token(RIDE)}],
        "reason": "rebalanced the fortnight",
    })
    write_id = out["write_id"]
    assert WRITE_ID.fullmatch(write_id)
    created = out["sessions"][0]["session_id"]
    cut = [r for r in _rows() if r.id not in before]
    assert {(r.entity_kind, r.entity_id) for r in cut} == {
        ("session", created), ("session", RUN), ("session", RIDE), ("week", "2026-W43"),
    }
    assert {r.write_id for r in cut} == {write_id}
    # The seed's sessions are a write of their own, through the same core: one other id. Its week
    # row is stored directly by the seed (``plan_seed._store_week_fields``), so it carries none.
    seed = _rows(PlanRevision.id.in_(before))
    (seeded,) = {r.write_id for r in seed if r.entity_kind == "session"}
    assert WRITE_ID.fullmatch(seeded) and seeded != write_id
    assert {r.write_id for r in seed if r.entity_kind == "week"} == {None}


def test_two_writes_get_different_ids_and_a_write_that_changed_nothing_returns_none():
    first = _tool("put_sessions", {"items": [_easier(RUN, 40)], "reason": "shorter"})
    second = _tool("put_sessions", {"items": [_easier(RUN, 35)], "reason": "shorter"})
    assert WRITE_ID.fullmatch(first["write_id"]) and WRITE_ID.fullmatch(second["write_id"])
    assert first["write_id"] != second["write_id"]
    same = _tool("put_sessions", {"items": [_easier(RUN, 35)], "reason": "shorter"})
    assert same["changed"] is False and "write_id" not in same


def test_a_single_session_revert_stamps_one_write_id():
    put = _tool("put_sessions", {"items": [_easier(RUN)], "reason": "shorter"})
    before = {r.id for r in _rows()}
    _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "back to the first cut"})
    (cut,) = [r for r in _rows() if r.id not in before]
    assert (cut.entity_id, cut.reason) == (RUN, "back to the first cut (revert to r1)")
    assert WRITE_ID.fullmatch(cut.write_id) and cut.write_id != put["write_id"]


def test_a_revert_that_recreates_a_week_stamps_the_week_with_the_same_id():
    _tool("put_sessions", {
        "items": [{"session_yaml": run_yaml("2026-10-21", sid=RUN), "base_revision": _token(RUN)}],
        "reason": "to next week",
    })
    _tool("put_sessions", {"remove": [{"session_id": RUN, "base_revision": _token(RUN)}], "reason": "dropped"})
    with use_athlete(provision_user(SUBJECT)), open_session() as s:  # the emptied week's row gone, as a re-import
        s.execute(delete(PlanWeek).where(PlanWeek.iso_week == "2026-W43"))
    before = {r.id for r in _rows()}
    _tool("plan_revert", {"session_id": RUN, "to_revision": 2, "reason": "back to next week"})
    cut = [r for r in _rows() if r.id not in before]
    assert {(r.entity_kind, r.entity_id) for r in cut} == {("session", RUN), ("week", "2026-W43")}
    (write_id,) = {r.write_id for r in cut}
    assert WRITE_ID.fullmatch(write_id)


def test_plan_history_shows_each_revisions_write_id_and_null_before_write_ids():
    out = _tool("put_sessions", {"items": [_easier(RUN)], "reason": "shorter"})
    with use_athlete(provision_user(SUBJECT)), open_session() as s:  # r1 as a row stored before write ids
        s.execute(update(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == RUN, PlanRevision.revision == 1,
        ).values(write_id=None))
    first, second = _tool("plan_history", {"session_id": RUN})["revisions"]
    assert "write_id" in first and first["write_id"] is None
    assert second["write_id"] == out["write_id"]


# ── the ids a reason names ────────────────────────────────────────────────────


def test_an_unknown_session_id_in_the_reason_refuses_the_whole_write_and_nothing_lands():
    before = _store()
    with pytest.raises(ToolError, match=r"put_sessions refused: the reason names s_zzzzzzzzzz.*Nothing was written"):
        _tool("put_sessions", {
            "items": [{"session_yaml": run_yaml("2026-10-20", title="Tempo base"), "base_revision": "new"},
                      _easier(RUN)],
            "reason": "swapped with s_zzzzzzzzzz",
        })
    assert _store() == before


def test_another_athletes_session_is_unknown_here():
    provision_user(OTHER)
    with time_machine.travel(CLOCK, tick=False), use_subject(OTHER):
        seed_week(week_yaml(WEEK, [endurance_session(sport="run", day="tue", minutes=30, workout_type="easy",
                                                     sid="s_otherath01", title="Theirs")]))
    with pytest.raises(ToolError, match="s_otherath01"):
        _tool("put_sessions", {"items": [_easier(RUN)], "reason": "like s_otherath01"})


def test_a_known_id_is_linked_once_in_order_and_the_reason_is_kept_word_for_word():
    reason = f"eased: {RIDE} is hard, {RUN} stays short, and {RIDE} comes first"
    out = _tool("put_sessions", {"items": [_easier(RUN)], "reason": reason})
    row = _latest(RUN)
    assert row.write_id == out["write_id"] and row.reason == reason
    assert row.reason_links == [{"kind": "session", "id": RIDE}, {"kind": "session", "id": RUN}]
    plain = _tool("put_sessions", {"items": [_easier(RUN, 35)], "reason": "no ids here"})
    assert plain["changed"] is True and _latest(RUN).reason_links is None


def test_an_id_created_in_the_same_write_is_accepted_and_linked():
    new = "s_newwrite01"
    _tool("put_sessions", {
        "items": [{"session_yaml": run_yaml("2026-10-20", sid=new, title="Tempo base"), "base_revision": "new"}],
        "reason": f"{new} replaces nothing",
    })
    assert _latest(new).reason_links == [{"kind": "session", "id": new}]


def test_a_removed_sessions_id_is_accepted_and_linked():
    _tool("put_sessions", {"remove": [{"session_id": RIDE, "base_revision": _token(RIDE)}], "reason": "no bike"})
    _tool("put_sessions", {"items": [_easier(RUN)], "reason": f"shorter now {RIDE} is gone"})
    assert _latest(RUN).reason_links == [{"kind": "session", "id": RIDE}]
    # The removal's own row carries the links of the reason it was given: none.
    assert _latest(RIDE).reason == "no bike (removed)" and _latest(RIDE).reason_links is None


def test_the_id_shape_inside_a_longer_word_is_not_an_id():
    reason = "xs_zzzzzzzzzz, s_zzzzzzzzzz9 and s_zzzzzzzzzz_b are not ids"
    assert session_ids_in(reason) == []
    out = _tool("put_sessions", {"items": [_easier(RUN)], "reason": reason})
    assert out["changed"] is True and _latest(RUN).reason == reason and _latest(RUN).reason_links is None


def test_plan_revert_checks_the_ids_its_reason_names():
    _tool("put_sessions", {"items": [_easier(RUN)], "reason": "shorter"})
    before = _store()
    with pytest.raises(ToolError, match=r"plan_revert refused: the reason names s_zzzzzzzzzz"):
        _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": "as s_zzzzzzzzzz was"})
    assert _store() == before
    _tool("plan_revert", {"session_id": RUN, "to_revision": 1, "reason": f"as {RIDE} needs"})
    row = _latest(RUN)
    assert row.reason == f"as {RIDE} needs (revert to r1)"
    assert row.reason_links == [{"kind": "session", "id": RIDE}]
