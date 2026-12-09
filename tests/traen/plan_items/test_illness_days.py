"""Which days a recorded illness covers: the one rule (``traen.plan.items_read.illness_spans``,
``ill_days``, ``illness_window``; WORKLOG D219), the format's date order, the read-only role's
branch, and the readers held to the rule (the ``illness-days`` harness check's cross-reader test).

The rule: each day from a dated ``onset`` through a dated ``closed_on`` (the last day with
symptoms), both included; with no dated ``closed_on`` and the illness active or monitoring, through
today; never past today. Withdrawn: not an illness. An onset in words: listed, no day. Resolved with
``closed_on`` "not stated": no day. Two overlapping illnesses: each day once, the newest onset's.
Made-up content only; the clock is pinned.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine
import yaml
from pydantic import ValidationError
from sqlalchemy import func, select, text

from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import digest, seed_item
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics import plan_measures as pm
from traen.analytics.training_query import snapshot
from traen.analytics.wellness_view import get_wellness_view
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem
from traen.db.session import get_engine, open_session, session_scope
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.plan import items_read
from traen.plan.items_read import (
    ILLNESS_NOT_READ,
    IllnessSpan,
    ill_days,
    illness_spans,
    illness_window,
    items_readable,
)
from traen.schemas.plan_items import ItemPut, parse_item

TODAY = dt.date(2026, 12, 9)
CLOCK = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.UTC)
FACT = "i_illfact00001"


def _day(n: int) -> dt.date:
    """``n`` days before today."""
    return TODAY - dt.timedelta(days=n)


def _illness(status: str, onset: str | dt.date, closed_on: str | dt.date | None = None, **extra) -> dict:
    content = {
        "kind": "episode", "status": status, "episode_type": "illness", "site": "nose and throat",
        "onset": onset.isoformat() if isinstance(onset, dt.date) else onset, "next_check_on": "not stated",
        "rests_on": FACT, "current_state": "not stated", **extra,
    }
    if closed_on is not None:
        content["closed_on"] = closed_on.isoformat() if isinstance(closed_on, dt.date) else closed_on
    return content


def _seed(**items: dict) -> None:
    with open_session() as s:
        for item_id, content in items.items():
            seed_item(s, item_id, content)


def _spans(**window) -> list[IllnessSpan]:
    with open_session() as s:
        return illness_spans(s, today=TODAY, **window)


def _days(start: dt.date, end: dt.date) -> dict[dt.date, str]:
    return ill_days(_spans(), start, end, today=TODAY)


# ── the counting rule ────────────────────────────────────────────────────────


def test_an_illness_closed_on_its_onset_day_counts_one_day():
    _seed(i_illone000001=_illness("resolved", _day(10), _day(10)))
    assert _days(_day(30), TODAY) == {_day(10): "i_illone000001"}


def test_a_withdrawn_illness_counts_no_day_and_is_not_listed():
    _seed(i_illwdrawn001=_illness("withdrawn", _day(10), _day(8)))
    assert _spans() == []
    assert _days(_day(30), TODAY) == {}


def test_an_onset_in_words_is_listed_as_not_stated_and_counts_no_day():
    _seed(i_illwords0001=_illness("active", "since about last week"))
    (span,) = _spans()
    assert span.onset_in_words and span.first_day is None and span.is_open
    assert span.counted(TODAY) is None
    assert span.agent_view() == {"id": "i_illwords0001", "first_day": "not stated", "last_day": "open"}
    assert _days(_day(30), TODAY) == {}
    assert _spans(start=_day(30), end=TODAY) == []  # no day: it falls in no range


def test_an_open_illness_counts_through_today_and_no_further():
    _seed(i_illopen00001=_illness("active", _day(1)))
    assert _days(_day(5), TODAY + dt.timedelta(days=5)) == {_day(1): "i_illopen00001", TODAY: "i_illopen00001"}
    (span,) = _spans()
    assert span.agent_view() == {"id": "i_illopen00001", "first_day": _day(1).isoformat(), "last_day": "open"}


def test_a_monitored_illness_with_no_dated_closing_counts_through_today():
    _seed(i_illmonit0001=_illness("monitoring", _day(2)))
    assert sorted(_days(_day(5), TODAY)) == [_day(2), _day(1), TODAY]


def test_a_monitored_illness_with_a_dated_closing_stops_there():
    _seed(i_illmonit0002=_illness("monitoring", _day(6), _day(4)))
    assert sorted(_days(_day(10), TODAY)) == [_day(6), _day(5), _day(4)]
    (span,) = _spans()
    assert not span.is_open and span.agent_view()["last_day"] == _day(4).isoformat()


def test_a_resolved_illness_closed_not_stated_is_listed_and_counts_no_day():
    _seed(i_illundated01=_illness("resolved", _day(20), "not stated"))
    (span,) = _spans(start=_day(25), end=TODAY)
    assert span.counted(TODAY) is None and span.agent_view()["last_day"] == "not stated"
    assert _days(_day(30), TODAY) == {}


def test_an_injury_is_no_illness():
    _seed(i_injury000001={**MINIMAL["episode"], "onset": _day(3).isoformat(), "rests_on": FACT})
    assert _spans() == []


def test_overlapping_illnesses_hold_each_day_once_the_newest_onsets():
    _seed(
        i_illolder0001=_illness("resolved", _day(10), _day(4)),
        i_illnewer0001=_illness("resolved", _day(6), _day(2)),
    )
    days = _days(_day(12), TODAY)
    assert len(days) == 9  # day 10 through day 2, each once
    assert {d for d, i in days.items() if i == "i_illolder0001"} == {_day(10), _day(9), _day(8), _day(7)}
    assert {d for d, i in days.items() if i == "i_illnewer0001"} == {_day(n) for n in range(2, 7)}


def test_a_range_lists_the_illnesses_falling_in_it_by_first_day():
    _seed(
        i_illearly0001=_illness("resolved", _day(60), _day(55)),
        i_illlater0001=_illness("resolved", _day(9), _day(7)),
    )
    assert [s.id for s in _spans(start=_day(14), end=TODAY)] == ["i_illlater0001"]
    assert [s.id for s in _spans()] == ["i_illearly0001", "i_illlater0001"]
    assert _days(_day(14), TODAY) == {_day(n): "i_illlater0001" for n in (9, 8, 7)}


# ── the format: a dated closed_on never before a dated onset ─────────────────


def test_a_closed_on_before_the_onset_is_a_format_error():
    with pytest.raises(ValidationError, match="never before onset"):
        parse_item(_illness("resolved", _day(3), _day(4)))
    assert parse_item(_illness("resolved", _day(3), _day(3))).closed_on == _day(3)
    assert parse_item(_illness("resolved", "last week", _day(3))).closed_on == _day(3)  # words: no order


def test_the_write_refuses_a_closed_on_before_the_onset(engine):
    with session_scope(engine) as s:
        seed_item(s, FACT, {**MINIMAL["fact"], "said_on": _day(5).isoformat()})
        before = digest(s)
    put = ItemPut(item_yaml=yaml.safe_dump(_illness("resolved", _day(3), _day(4)), sort_keys=False),
                  base_revision="new")
    with time_machine.travel(CLOCK, tick=False), pytest.raises(PlanItemsRefused) as caught:
        put_items(engine, [put], reason="made-up reason", author="mcp", stamp_measures=pm.stamp,
                  print_measure=pm.print_measure)
    assert caught.value.code == "FORMAT", caught.value.message
    assert "never before onset" in caught.value.message
    with session_scope(engine) as s:
        assert digest(s) == before


# ── the read-only role: left out, said, never failing ────────────────────────


def test_the_owner_and_app_roles_read_the_store():
    with open_session() as s:
        assert items_readable(s)


def test_a_role_that_cannot_read_the_store_gets_no_window_and_its_transaction_stays_usable(monkeypatch):
    _seed(i_illopen00002=_illness("active", _day(1)))
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    with open_session() as s:
        assert illness_window(s, _day(10), TODAY, today=TODAY) is None
        assert s.execute(select(func.count()).select_from(PlanItem)).scalar() == 1


def test_on_a_real_role_fenced_from_the_store_the_wellness_read_runs_without_illness():
    """A scratch role holding what the read-only role holds of these two tables (wellness yes, the
    plan store no), set for one transaction: the window is None, and the wellness read after it
    runs in the same transaction, which a refused query (42501) would have aborted."""
    name = f"ill_ro_{uuid.uuid4().hex[:10]}"
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f"CREATE ROLE {name} NOLOGIN"))
        conn.execute(text(f"GRANT {name} TO current_user WITH SET TRUE, INHERIT FALSE"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {name}"))
        conn.execute(text(f"GRANT SELECT ON wellness_observations TO {name}"))
    try:
        _seed(i_illopen00005=_illness("active", _day(1)))
        with open_session() as s:
            add_garmin_day(s, _day(1))
        with open_session() as s:
            s.execute(text(f"SET LOCAL ROLE {name}"))
            assert not items_readable(s)
            assert illness_window(s, _day(10), TODAY, today=TODAY) is None
            view = get_wellness_view(s, days=3, end_date=TODAY, today=TODAY, ill_days=None)
            assert view is not None and all(day.illness_id is None for day in view.days)
            s.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"REVOKE ALL ON wellness_observations FROM {name}"))
            conn.execute(text(f"REVOKE USAGE ON SCHEMA public FROM {name}"))
            conn.execute(text(f"DROP ROLE {name}"))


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
    assert out["illnesses"] == ILLNESS_NOT_READ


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
    assert mcp_call(SUBJECT, "week_review", {}, clock=CLOCK)["illnesses"] == []  # this week: none falls in it

    snapshot.clear_cache()
    rows = mcp_call(SUBJECT, "query_training_data",
                    {"sql": "SELECT date, illness_id FROM days WHERE illness_id IS NOT NULL ORDER BY date"},
                    clock=CLOCK)["rows"]
    assert rows == [[d.isoformat(), "i_illweekly001"] for d in sorted(rule)]
    counted = mcp_call(SUBJECT, "query_training_data", {
        "sql": "SELECT count(DISTINCT illness_id), count(illness_id) FROM days"}, clock=CLOCK)["rows"]
    assert counted == [[1, 3]]
