"""A done session keeps its activity link, whatever a plan write does to the rest of its week.

An activity's link to a planned session is the session's own id (``traen.plan.match_source``):
sync stores it in ``ActivityResult.planned_session_id``, the dashboard's completed-click in the
manual activity and its claim. Until 2026-11 the link was the session's place in its week, so a
write that removed a session, moved one to another week or slotted one back in mid-week moved
every session after it and detached their links, and the past/done guard refused every such
write beside a done session. These tests pin that the writes land and the done session's link
still finds it.

The week here is ordered as appends leave a week: Friday's run first, then Monday's,
then Saturday's — Friday is placed before Monday although it is later in the week.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.plan.match_source import plan_sessions_for_links, prescribed_sessions_for_date

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

SUBJECT = "github|link-places"
UTC = dt.timezone.utc
WEEK = "2026-W42"  # Monday 2026-10-12
WEDNESDAY = dt.datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
THURSDAY = dt.datetime(2026, 10, 15, 18, 0, tzinfo=UTC)
FRI, MON, SAT = "s_place00001", "s_place00002", "s_place00003"
DAYS = {FRI: dt.date(2026, 10, 16), MON: dt.date(2026, 10, 12), SAT: dt.date(2026, 10, 17)}


def _run(sid: str, day: str, title: str, minutes: float = 45) -> str:
    return endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy", sid=sid, title=title)


def _week(*sessions: str) -> str:
    return week_yaml(WEEK, list(sessions))


STORED = (_run(FRI, "fri", "Tempo"), _run(MON, "mon", "Easy run"), _run(SAT, "sat", "Long run"))


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        seed_week(_week(*STORED))


def _tool(name: str, args: dict, *, clock: dt.datetime = WEDNESDAY):
    return mcp_call(SUBJECT, name, args, clock=clock)


def _item(sid: str, *, clock: dt.datetime = WEDNESDAY) -> dict:
    return _tool("plan_session", {"session_id": sid}, clock=clock)


def _put(items=(), remove=(), *, clock: dt.datetime = WEDNESDAY) -> dict:
    args: dict = {"reason": "edit"}
    if items:
        args["items"] = list(items)
    if remove:
        args["remove"] = list(remove)
    return _tool("put_sessions", args, clock=clock)


def _remove(sid: str, *, clock: dt.datetime = WEDNESDAY) -> dict:
    return _put(remove=[{"session_id": sid, "base_revision": _item(sid, clock=clock)["base_revision"]}], clock=clock)


def _moved(sid: str, to: str, *, clock: dt.datetime = WEDNESDAY) -> dict:
    """The session as a put_sessions item, dated ``to``."""
    item = _item(sid, clock=clock)
    day = yaml.safe_load(item["session_yaml"])["day"]
    return {**item, "session_yaml": item["session_yaml"].replace(f"day: '{day}'", f"day: '{to}'")}


def _link(sid: str) -> str:
    """The session's activity link as the sync builds it now."""
    with use_subject(SUBJECT), athlete_context(), open_session() as s:
        return next(d["id"] for d in prescribed_sessions_for_date(s, DAYS[sid]) if d["id"] == sid)


def _done(sid: str, started: dt.datetime) -> str:
    """An activity the sync linked to ``sid`` (its link id as of now); returns the link."""
    link = _link(sid)
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        add_activity(s, started, minutes=44, key=f"link-{sid}", planned_session_id=link)
    return link


def _resolves(link: str) -> str | None:
    """The session a stored link names now (None: it dangles)."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        row = plan_sessions_for_links(s, [link]).get(link)
        return row.id if row is not None else None


def _ordinals() -> dict[str, int]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return {row.id: row.ordinal for row in s.execute(select(PlanSession)).scalars()}


def _monday_done() -> str:
    return _done(MON, dt.datetime(2026, 10, 12, 6, 0, tzinfo=UTC))


# ── a done session is not changed, wherever its day is ───────────────────────


def test_a_session_done_a_day_early_is_done():
    """The sync takes an activity a day before its session (``DATE_SHIFTED``), and the
    athlete can mark a session done on the dashboard ahead of its day: Friday's run, done
    on Thursday morning and linked, is the record on Thursday though its day is ahead."""
    link = _done(FRI, dt.datetime(2026, 10, 15, 7, 0, tzinfo=UTC))
    item = _item(FRI, clock=THURSDAY)
    renamed = {"session_yaml": item["session_yaml"].replace("Tempo", "Recovery jog"),
               "base_revision": item["base_revision"]}
    with pytest.raises(ToolError, match=rf"put_sessions refused \(session {FRI}\): it already has its matched "
                       "activity"):
        _put([renamed], clock=THURSDAY)
    with pytest.raises(ToolError, match="already has its matched activity"):
        _remove(FRI, clock=THURSDAY)
    assert _resolves(link) == FRI


def test_an_edit_of_a_future_session_keeps_its_link():
    before = {sid: _link(sid) for sid in (FRI, MON, SAT)}
    item = _item(SAT)
    longer = item["session_yaml"].replace("estimated_duration_minutes: 45", "estimated_duration_minutes: 60") \
        .replace("time_minutes: 45", "time_minutes: 60")
    assert _put([{"session_yaml": longer, "base_revision": item["base_revision"]}])["sessions"][0]["status"] \
        == "updated"
    assert {sid: _link(sid) for sid in (FRI, MON, SAT)} == before


# ── other sessions in the week ────────────────────────────────────────────────


def test_adding_moving_within_the_week_and_removing_a_later_session_keep_a_done_sessions_place():
    link = _monday_done()
    # A new session joins the week at its end.
    _put([{"session_yaml": _run("s_place00009", "'2026-10-15'", "Strides"),
           "base_revision": "new"}])
    # Friday's run moves to Sunday: a date in the same week keeps its ordinal.
    _put([_moved(FRI, "2026-10-18")])
    # Saturday's run is placed after Monday's.
    _remove(SAT)
    assert _resolves(link) == MON
    assert _link(MON) == link


def test_removing_or_moving_out_a_session_placed_before_a_done_one_lands_and_it_stays_done():
    """The writes the place guard refused until 2026-11: Monday's done run moves up a place each
    time, and its link still finds it, so the week still reads it as done."""
    link = _monday_done()
    assert _link(MON) == link == MON
    _put([_moved(FRI, "2026-10-20")])  # to next week
    _remove(SAT)
    assert set(_ordinals()) == {FRI, MON}
    assert _resolves(link) == MON
    with use_subject(SUBJECT), athlete_context(), open_session() as s:
        from traen.analytics.executed_sessions import executed_session_ids

        assert executed_session_ids(s, {MON: DAYS[MON]}) == {MON}


# ── a revert puts a session back without sharing a place ─────────────────────


def test_a_revert_puts_a_removed_session_back_at_the_end_of_its_week():
    _remove(FRI)
    link = _monday_done()
    restored = _tool("plan_revert", {"session_id": FRI, "to_revision": 1, "reason": "back on"})
    assert restored["date"] == "2026-10-16" and restored["changed"] is True
    ordinals = _ordinals()
    assert ordinals[FRI] > max(ordinals[MON], ordinals[SAT])  # a restore keeps no old place
    assert _resolves(link) == MON


def test_a_revert_never_shares_an_ordinal():
    _remove(SAT)
    _put([{"session_yaml": _run("s_place00009", "'2026-10-18'", "Hills"),
           "base_revision": "new"}])  # takes the ordinal Saturday's run left
    _tool("plan_revert", {"session_id": SAT, "to_revision": 1, "reason": "back on"})
    ordinals = list(_ordinals().values())
    assert len(ordinals) == len(set(ordinals)) == 4
