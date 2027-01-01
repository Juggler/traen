"""Which days a recorded illness covers: the one rule (``traen.plan.items_read.illness_spans``,
``ill_days``, ``illness_window``; WORKLOG D221), the write's date order, the read-only role's
branch. The tools held to the rule are ``tests/traen/app/test_illness_tool_reads.py``.

The rule is ``illness_spans``' docstring; each case of it is a test below.
Made-up content only; the clock is pinned.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine
import yaml
from sqlalchemy import func, select, text

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import digest, seed_item
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics import plan_measures as pm
from traen.analytics.wellness_view import get_wellness_view, reference_days
from traen.coach.items.checks import closing_order
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.plan_item_models import PlanItem
from traen.db.session import get_engine, open_session, session_scope
from traen.plan import items_read
from traen.plan.items_read import (
    IllnessSpan,
    explained_days,
    ill_days,
    illness_spans,
    illness_window,
    items_readable,
    profile_episodes,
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


def test_a_resolved_illness_closed_not_stated_counts_its_onset_day_alone():
    """The athlete was ill on the onset day; the end is unknown, so that day alone counts, and the
    illness falls in a range by it (the sport-science post-review's "should change" 4)."""
    _seed(i_illundated01=_illness("resolved", _day(20), "not stated"))
    (span,) = _spans(start=_day(25), end=TODAY)
    assert span.counted(TODAY) == (_day(20), _day(20)) and span.agent_view()["last_day"] == "not stated"
    assert _days(_day(30), TODAY) == {_day(20): "i_illundated01"}
    assert _spans(start=_day(19), end=TODAY) == []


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


# ── a dated closed_on never before a dated onset: the write's check ─────────


def test_the_closing_order_check_refuses_a_closed_on_before_the_onset_only():
    fault = closing_order(parse_item(_illness("resolved", _day(3), _day(4))))
    assert fault is not None and fault.code == "FORMAT" and "never before onset" in fault.message
    assert closing_order(parse_item(_illness("resolved", _day(3), _day(3)))) is None
    assert closing_order(parse_item(_illness("resolved", "last week", _day(3)))) is None  # words: no order
    assert closing_order(parse_item({**MINIMAL["episode"], "rests_on": FACT})) is None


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


def test_a_stored_episode_closed_before_its_onset_still_parses_and_is_read():
    """Stored before the check, an illness and an injury closed the day before their onset: both
    parse, the Profile lists both, and the illness counts its onset day alone."""
    _seed(
        i_illbackw0001=_illness("resolved", _day(3), _day(4)),
        i_injbackw0001={**MINIMAL["episode"], "status": "resolved", "onset": _day(9).isoformat(),
                        "closed_on": _day(10).isoformat(), "rests_on": FACT},
    )
    with open_session() as s:
        assert {e.id for e in profile_episodes(s)} == {"i_illbackw0001", "i_injbackw0001"}
    (span,) = _spans()
    assert span.counted(TODAY) == (_day(3), _day(3))
    assert _days(_day(10), TODAY) == {_day(3): "i_illbackw0001"}
    assert [s.id for s in _spans(start=_day(3), end=_day(3))] == ["i_illbackw0001"]


# ── a condition that does not end ────────────────────────────────────────────


@pytest.mark.parametrize(("condition", "explained", "nights"), [
    ({"kind": "profile", "status": "standing", "profile_type": "limit", "title": "No training in hard frost",
      "note": "My airways, every winter."}, 0, 28),
    (_illness("active", _day(90)), 7, 0),
    (_illness("active", _day(54)), 7, 1),
    (_illness("active", _day(55)), 7, 0),
], ids=["their-own-limit", "an-active-illness", "one-night-left-in-reach", "the-whole-reach-covered"])
def test_a_lasting_condition_is_the_athletes_own_limit_and_no_illness(condition, explained, nights):
    """E-S344: as an illness that never ends it would explain every empty day, and cover every night a reference may
    reach back to. As a limit of theirs it takes nothing from either."""
    _seed(i_illfact00001=MINIMAL["fact"], i_condition001=condition)
    with open_session() as s:
        assert len(explained_days(s, _day(6), TODAY, today=TODAY)) == explained
    covered = _days(_day(90), TODAY)
    assert len(reference_days(TODAY, 28, covered)[0]) == nights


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
