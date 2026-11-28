"""What a tool call does to stored state — what a retry or a replacement does.

Every call names its surface (a tool call names one), and a week it writes lies ahead of
the clock: a past session is closed to every writer."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml

from tests.traen.app.test_tool_surface import WEEK_YAML
from tests.traen.plan_brief_token import current_brief
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.tenancy import provision_user, use_subject

#: Before the fixture week (2026-W28).
BEFORE_THE_WEEK = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface: these carry the deleted coach chat's label."""
    with use_tool_caller("chat"):
        yield


def _dated_run() -> str:
    """WEEK_YAML's run as a put_sessions item: one mapping, no id, ``day`` its date."""
    session = yaml.safe_load(WEEK_YAML)["sessions"][0]
    session.pop("id")
    session["day"] = "2026-07-07"
    return yaml.safe_dump(session, sort_keys=False)


def test_put_sessions_retries_converge_on_a_create_and_refuse_a_replacement():
    """A retried id-less create is the session the first call created, never a second
    identity — and a retried replacement is refused as stale, so the write may not claim
    idempotency (``idempotentHint``)."""
    from traen.coach.write import PlanWriteConflict

    provision_user("audit@example.invalid")
    item = {"session_yaml": _dated_run(), "base_revision": "new"}
    with use_subject("audit@example.invalid"), time_machine.travel(BEFORE_THE_WEEK, tick=True):
        first = tools.put_sessions(items=[item], brief=current_brief(), reason="athlete requested a run")["sessions"][0]
        again = tools.put_sessions(items=[item], brief=current_brief(), reason="athlete requested a run")["sessions"][0]
        assert (again["session_id"], again["status"]) == (first["session_id"], "existing")
        changed = yaml.safe_load(item["session_yaml"])
        changed.update(id=first["session_id"], title="Easy Run, longer")
        replace = {"session_yaml": yaml.safe_dump(changed, sort_keys=False), "base_revision": first["base_revision"]}
        longer = tools.put_sessions(items=[replace], brief=current_brief(), reason="longer")
        assert longer["sessions"][0]["status"] == "updated"
        with pytest.raises(PlanWriteConflict):
            tools.put_sessions(items=[replace], brief=current_brief(), reason="longer")
    assert not tools.tool_annotations(tools.put_sessions)["idempotentHint"]


def test_put_sessions_removes_what_it_names_so_is_not_additive():
    provision_user("audit@example.invalid")
    with use_subject("audit@example.invalid"), time_machine.travel(BEFORE_THE_WEEK, tick=True):
        sid = tools.put_sessions(items=[{"session_yaml": _dated_run(), "base_revision": "new"}],
                                 brief=current_brief(), reason="seed planned run")["sessions"][0]["session_id"]
        tools.put_sessions(remove=[{"session_id": sid, "base_revision": tools.plan_session(sid)["base_revision"]}],
                           brief=current_brief(), reason="athlete requested rest")
        read = tools.plan_week(start="2026-07-06")
        assert sid not in read["sessions"]
        # The week's drift since it was first written names what went (#358).
        assert any(label.startswith(sid) for label in read["weeks"][0]["since_authored"]["removed"])
    assert tools.tool_annotations(tools.put_sessions)["destructiveHint"]


