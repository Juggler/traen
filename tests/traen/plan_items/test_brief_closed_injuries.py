"""Part 7's resolved injuries (WORKLOG D242, E-S228, E-S229): an injury closed in the year to today keeps a line in
the brief, with the running since its last day with symptoms, counted by the athlete's day; the earlier ones are
named on one line; an illness, a withdrawn episode and an open one never print there."""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items.brief import (
    CLOSED_INJURY_DAYS,
    CLOSED_SHOWN,
    STANDING_HEADING,
    _Context,
    build_brief,
    closed_injuries,
)
from traen.db.session import session_scope
from traen.enums import SportType
from traen.schemas.plan_items import NOT_STATED
from traen.timezone import athlete_day, use_athlete_zone

TODAY = dt.date(2026, 11, 29)


def _none(session, *, today):
    return []


def _part_7(engine) -> list[str]:
    with session_scope(engine) as s:
        text = build_brief(s, today=TODAY, measure_reader=pm.print_measure, dose_reader=_none,
                           block_reader=_none, key_reader=_none).text
    return text.split(f"== {STANDING_HEADING} ==\n")[1].split("\n\n")[0].splitlines()


def _episode(s, item_id: str, **fields) -> None:
    fact = f"i_f{item_id[3:]}"
    seed_item(s, fact, MINIMAL["fact"])
    seed_item(s, item_id, {**MINIMAL["episode"], "rests_on": fact, **fields})


def _closed(s, item_id: str, closed_on, *, onset="2026-06-01", site="left calf", **fields) -> None:
    _episode(s, item_id, status="resolved", closed_on=closed_on, onset=onset, site=site, **fields)


def _run(s, local: dt.datetime, minutes: float, key: str, sport: SportType = SportType.RUN) -> None:
    add_activity(s, local.astimezone(dt.UTC).replace(tzinfo=None), sport=sport, minutes=minutes, key=key)


def test_an_injury_closed_in_the_year_prints_with_the_running_since(engine):
    utc = dt.UTC
    with session_scope(engine) as s:
        _closed(s, "i_closedinj001", "2026-07-14", onset="2026-06-20")
        _run(s, dt.datetime(2026, 7, 1, 7, tzinfo=utc), 20, "during")      # during it
        _run(s, dt.datetime(2026, 7, 14, 7, tzinfo=utc), 15, "closing")    # on closed_on: a day with symptoms
        _run(s, dt.datetime(2026, 7, 20, 7, tzinfo=utc), 30, "first")
        _run(s, dt.datetime(2026, 10, 4, 7, tzinfo=utc), 95, "longest")
        _run(s, dt.datetime(2026, 11, 27, 7, tzinfo=utc), 40, "last")
        _run(s, dt.datetime(2026, 11, 28, 7, tzinfo=utc), 60, "ride", sport=SportType.BIKE)
    assert _part_7(engine) == [
        "i_closedinj001 injury · left calf · onset 2026-06-20 · closed 2026-07-14 · 2 runs in it · since: 3 runs, "
        "first 2026-07-20, longest 95 min, last 2d ago"]


def test_the_year_is_365_days_from_closed_on_both_ends_included(engine):
    inside, outside = TODAY - dt.timedelta(days=CLOSED_INJURY_DAYS), TODAY - dt.timedelta(days=CLOSED_INJURY_DAYS + 1)
    with session_scope(engine) as s:
        _closed(s, "i_closedinj002", inside.isoformat(), onset="2025-11-01", site="right knee")
        _closed(s, "i_closedinj003", outside.isoformat(), onset="2025-10-01", site="left hip")
    lines = _part_7(engine)
    assert lines[0].startswith(f"i_closedinj002 injury · right knee · onset 2025-11-01 · closed {inside.isoformat()}")
    assert lines[0].endswith("· since: no run")
    assert lines[1] == f"injuries closed earlier: i_closedinj003 left hip {outside.isoformat()}"


def test_a_run_on_closed_on_is_not_since_and_one_the_next_athlete_day_is_across_midnight(engine):
    """Copenhagen: 23:30 local on closed_on is that day; 00:30 local the next day is 23:30 UTC on closed_on."""
    cph = dt.timezone(dt.timedelta(hours=1))
    with use_athlete_zone("Europe/Copenhagen"):
        with session_scope(engine) as s:
            _closed(s, "i_closedinj004", "2026-11-20", onset="a few weeks before")
            _run(s, dt.datetime(2026, 11, 20, 23, 30, tzinfo=cph), 25, "late")
            _run(s, dt.datetime(2026, 11, 21, 0, 30, tzinfo=cph), 35, "early")
        (line,) = _part_7(engine)
    assert line == ("i_closedinj004 injury · left calf · onset a few weeks before · closed 2026-11-20 · since: 1 run, "
                    "first 2026-11-21, longest 35 min, last 8d ago")


def test_illness_withdrawn_and_open_episodes_never_print_as_closed(engine):
    with session_scope(engine) as s:
        _closed(s, "i_closedill001", "2026-11-12", onset="2026-11-09", episode_type="illness")
        _episode(s, "i_withdrawn001", status="withdrawn", closed_on="2026-11-01", onset="2026-10-01")
        _episode(s, "i_monitoring01", status="monitoring", onset="2026-10-01")
    part = "\n".join(_part_7(engine))
    assert "closed 2026-11-12" not in part and "i_withdrawn001" not in part and "closed earlier" not in part
    assert "i_monitoring01 injury · left calf · onset 2026-10-01 · check 2026-11-30 · monitoring" in part


def test_a_closing_not_stated_says_so_with_the_day_it_was_written_and_no_running(engine):
    with session_scope(engine) as s:
        _closed(s, "i_closedinj005", NOT_STATED)
        _run(s, dt.datetime.now(dt.UTC) - dt.timedelta(days=1), 30, "after")
    (line,) = _part_7(engine)
    written = athlete_day(dt.datetime.now(dt.UTC)).isoformat()
    assert line == f"i_closedinj005 injury · left calf · onset 2026-06-01 · closed, date not stated, written {written}"


def test_past_three_in_the_year_and_three_before_it_the_rest_are_counted(engine):
    with session_scope(engine) as s:
        for n in range(CLOSED_SHOWN + 2):
            _closed(s, f"i_closedrec{n:03d}", (TODAY - dt.timedelta(days=30 * (n + 1))).isoformat(), onset="2025-12-01")
        for n in range(CLOSED_SHOWN + 1):
            _closed(s, f"i_closedold{n:03d}", f"202{4 - n}-03-01", onset="2020-01-01", site=f"site {n}")
    lines = _part_7(engine)
    # Newest first, at most CLOSED_SHOWN, the rest counted; the earlier ones named on one line, the rest counted.
    assert [line.split(" ")[0] for line in lines[:CLOSED_SHOWN]] == [
        "i_closedrec000", "i_closedrec001", "i_closedrec002"]
    assert lines[CLOSED_SHOWN] == "2 more injuries closed in the year: plan_items"
    assert lines[CLOSED_SHOWN + 1] == ("injuries closed earlier: i_closedold000 site 0 2024-03-01, i_closedold001 "
                                       "site 1 2023-03-01, i_closedold002 site 2 2022-03-01 +1")


def test_one_run_during_and_since_reads_in_the_singular(engine):
    with session_scope(engine) as s:
        _closed(s, "i_closedinj006", "2026-09-10", onset="2026-09-01")
        _run(s, dt.datetime(2026, 9, 5, 7, tzinfo=dt.UTC), 20, "during")
        _run(s, dt.datetime(2026, 9, 12, 7, tzinfo=dt.UTC), 25, "after")
    (line,) = _part_7(engine)
    assert line == ("i_closedinj006 injury · left calf · onset 2026-09-01 · closed 2026-09-10 · 1 run in it · since: "
                    "1 run, first 2026-09-12, longest 25 min, last 78d ago")


def test_cut_each_keeps_its_id_site_and_closing_day_and_the_earlier_ones_are_a_count(engine):
    """The cut "closed injuries to their ids" (D242): no onset, no running; the earlier ones counted."""
    with session_scope(engine) as s:
        _closed(s, "i_closedinj007", "2026-10-01", onset="2026-09-01")
        _closed(s, "i_closedinj008", NOT_STATED)
        for n in range(2):
            _closed(s, f"i_closedold{n:03d}", f"202{4 - n}-03-01", onset="2020-01-01", site=f"site {n}")
        _run(s, dt.datetime(2026, 10, 5, 7, tzinfo=dt.UTC), 30, "after")
    with session_scope(engine) as s:
        lines = closed_injuries(_Context(s, TODAY, pm.print_measure), short=True)
    written = athlete_day(dt.datetime.now(dt.UTC)).isoformat()
    assert lines == [f"i_closedinj008 injury · left calf · closed, date not stated, written {written}",
                     "i_closedinj007 injury · left calf · closed 2026-10-01",
                     "2 injuries closed earlier: plan_items"]
