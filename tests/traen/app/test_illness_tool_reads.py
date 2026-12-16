"""The tools that name a recorded illness, held to the one rule (WORKLOG D221): ``wellness`` and
``week_review`` list it (also with no reading in the window, and when only their references read its
days) or list none and say it was not read, and the wellness tool's day rows, the week's list and the
query snapshot's ``days.illness_id`` name the rule's days (the cross-reader test of ``confined-names``'
illness row). The rule itself: ``tests/traen/plan_items/test_illness_days.py``. Made-up content
only; the clock is pinned.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_items.test_illness_days import CLOCK, TODAY, _day, _illness
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics.training_query import snapshot
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.plan import items_read
from traen.plan.items_read import ILLNESS_NOT_READ

SUBJECT = "illness-days@example.invalid"


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _wellness_days(athlete, first: dt.date, last: dt.date) -> None:
    with use_athlete(athlete), open_session() as s:
        day = first
        while day <= last:
            add_garmin_day(s, day)
            day += dt.timedelta(days=1)


@pytest.mark.parametrize("tool", ["wellness", "week_review"])
def test_the_tools_on_a_role_that_cannot_read_the_store_leave_illness_out_and_say_so(athlete, monkeypatch, tool):
    _wellness_days(athlete, _day(3), TODAY)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illopen00003", _illness("active", _day(1)))
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    out = mcp_call(SUBJECT, tool, {}, clock=CLOCK)
    assert out["illnesses"] == [] and out["illnesses_note"] == ILLNESS_NOT_READ


@pytest.mark.parametrize("tool", ["wellness", "week_review"])
def test_the_tools_that_read_the_store_answer_a_list_and_no_note(athlete, tool):
    _wellness_days(athlete, _day(3), TODAY)
    out = mcp_call(SUBJECT, tool, {}, clock=CLOCK)
    assert out["illnesses"] == [] and "illnesses_note" not in out


def test_an_illness_the_references_left_out_is_listed_beside_the_window(athlete):
    """``wellness(days=7)``: an illness 20 days back lies outside the window, but the 28-day
    references read past it and leave its nights out, so it is listed; one 50 days back lies
    past every reference's reach and is not."""
    _wellness_days(athlete, _day(70), TODAY)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illreach0001", _illness("resolved", _day(22), _day(20)))
        seed_item(s, "i_illfaraway01", _illness("resolved", _day(52), _day(50)))
    out = mcp_call(SUBJECT, "wellness", {"days": 7, "detail": True}, clock=CLOCK)
    assert out["illnesses"] == [
        {"id": "i_illreach0001", "first_day": _day(22).isoformat(), "last_day": _day(20).isoformat()},
    ]
    assert out["days"][0]["baselines"]["resting_hr"]["gap_counts"].get("ill") == 3
    # The week's 28-day execution window reads further back: both are listed, each once.
    week = mcp_call(SUBJECT, "week_review", {}, clock=CLOCK)
    assert [i["id"] for i in week["illnesses"]] == ["i_illfaraway01", "i_illreach0001"]


def test_the_wellness_tool_lists_illnesses_also_with_no_reading_in_the_window(athlete):
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illopen00004", _illness("active", _day(1)))
    out = mcp_call(SUBJECT, "wellness", {"days": 7}, clock=CLOCK)
    assert out["note"] == "no wellness observations in the window"
    assert out["illnesses"] == [{"id": "i_illopen00004", "first_day": _day(1).isoformat(), "last_day": "open"}]
    assert list(out)[-1] == "illnesses"


# ── the readers held to the rule ─────────────────────────────────────────────


def test_the_wellness_week_and_query_readers_agree_on_the_ill_days(athlete):
    """One monitored illness, dated closing: the wellness tool's day rows, the week review's list
    and the query snapshot's ``days.illness_id`` name the same days, the rule's."""
    _wellness_days(athlete, _day(40), TODAY)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_illweekly001", _illness("monitoring", _day(5), _day(3)))
        # The snapshot's days start at the first activity.
        add_activity(s, dt.datetime.combine(_day(30), dt.time(7), tzinfo=dt.UTC), sport=SportType.RUN, minutes=40,
                     key="ill-run-1")
    rule = {_day(5), _day(4), _day(3)}

    detail = mcp_call(SUBJECT, "wellness", {"days": 14, "detail": True}, clock=CLOCK)
    assert {dt.date.fromisoformat(d["date"]) for d in detail["days"] if d.get("illness_id")} == rule
    assert detail["illnesses"] == [
        {"id": "i_illweekly001", "first_day": _day(5).isoformat(), "last_day": _day(3).isoformat()},
    ]
    summary = mcp_call(SUBJECT, "wellness", {"days": 14}, clock=CLOCK)
    assert summary["illnesses"] == detail["illnesses"] and list(summary)[-1] == "illnesses"

    week = mcp_call(SUBJECT, "week_review", {"iso_week": "2026-W49"}, clock=CLOCK)  # 30 November - 6 December
    assert week["illnesses"] == detail["illnesses"]
    # This week holds none of its days, but its references read them: listed all the same.
    assert mcp_call(SUBJECT, "week_review", {}, clock=CLOCK)["illnesses"] == detail["illnesses"]

    snapshot.clear_cache()
    rows = mcp_call(SUBJECT, "query_training_data",
                    {"sql": "SELECT date, illness_id FROM days WHERE illness_id IS NOT NULL ORDER BY date"},
                    clock=CLOCK)["rows"]
    assert rows == [[d.isoformat(), "i_illweekly001"] for d in sorted(rule)]
    counted = mcp_call(SUBJECT, "query_training_data", {
        "sql": "SELECT count(DISTINCT illness_id), count(illness_id) FROM days"}, clock=CLOCK)["rows"]
    assert counted == [[1, 3]]
