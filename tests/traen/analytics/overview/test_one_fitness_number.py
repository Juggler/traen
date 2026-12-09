"""``athlete_overview``'s weekly and daily tables print the stored load and its curve, the numbers
``training_load`` and the ``fitness`` table give, and no other; the fixed yardstick is in its own
``fx_`` columns in the tables that compare years (WORKLOG D228): one fitness number across the
tools, and the yardstick for comparing years.

Driven through the handler ``/mcp`` runs. The seed's rides were scored on an older FTP (90 an hour
stored) and today's anchor puts them at 64 (200 W against 250 W, squared), so the two scales differ
on every ride."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport, ProtocolQuality
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType

SUBJECT = "github|one-fitness-number"
#: Wednesday 2026-11-25 (2026-W48), evening.
CLOCK = dt.datetime(2026, 11, 25, 18, 0, tzinfo=dt.timezone.utc)
TODAY = CLOCK.date()
pytestmark = pytest.mark.fail_closed
STORED_RIDE, FIXED_RIDE = 90.0, 64.0


@pytest.fixture(autouse=True)
def _history():
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", TODAY - dt.timedelta(days=5),
                      derivation_method="test fixture", evidence_ref={"recorded_via": "test"},
                      protocol_quality=ProtocolQuality.ACCEPTABLE)
        for i in range(1, 71):
            day = TODAY - dt.timedelta(days=i)
            noon = dt.datetime.combine(day, dt.time(12), tzinfo=dt.timezone.utc)
            if i % 7 != 3:
                add_activity(s, noon, sport=SportType.BIKE, minutes=60, key=f"one-ride-{i}", distance_km=30.0,
                             avg_power=195, weighted_power=200, load_score=STORED_RIDE)
            if i % 7 in (1, 4):
                add_activity(s, noon, minutes=40, key=f"one-run-{i}", distance_km=8.0, load_score=40.0 + i % 5)


def _table(text: str, title: str) -> dict[str, dict[str, str]]:
    """The section's TSV rows by their first cell (the brief drops a line's trailing empty cells)."""
    body = text[text.index(title):].split("\n## ", 1)[0]
    header, *rows = [line.split("\t") for line in body.splitlines() if "\t" in line]
    return {row[0]: dict(zip(header, row + [""] * (len(header) - len(row)), strict=True)) for row in rows}


def _iso_week(day: str) -> str:
    iso = dt.date.fromisoformat(day).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _number(cell: str) -> float | None:
    return float(cell) if cell else None


def test_the_weekly_table_prints_what_training_load_gives_and_no_yardstick():
    text = mcp_call(SUBJECT, "athlete_overview", {"sections": ["weekly"]}, clock=CLOCK)["text"]
    weekly = _table(text, "6. Weekly")
    tool = mcp_call(SUBJECT, "training_load", {"days": 70, "granularity": "week"}, clock=CLOCK)
    header, *lines = tool["rows"].splitlines()
    rows = [dict(zip(header.split("\t"), line.split("\t"), strict=True)) for line in lines]
    by_week = {_iso_week(row["period"].split("/")[0]): row for row in rows}
    assert list(weekly["2026-W47"])[-11:] == ["load", "load_run", "load_bike", "load_swim", "load_oth", "ctl", "atl",
                                              "tsb", "d_ctl", "mono", "strain"]
    compared = 0
    for week, row in weekly.items():
        theirs = by_week.get(week)
        if theirs is None:
            continue
        compared += 1
        assert _number(row["load"]) == pytest.approx(float(theirs["load_score"]), abs=0.5), week
        for column in ("ctl", "atl", "tsb"):  # none in the curve's warm-up, in both
            assert _number(row[column]) == pytest.approx(_number(theirs[column]), abs=0.5), (week, column)
        if theirs["monotony"]:  # an ended week: Foster's monotony on the same daily loads
            assert _number(row["mono"]) == pytest.approx(float(theirs["monotony"]), abs=0.05), week
    assert compared >= 4
    ended = weekly["2026-W47"]
    rides = int(ended["n"]) - 2  # two runs a week
    assert float(ended["load_bike"]) == rides * STORED_RIDE


def test_the_monthly_table_keeps_the_yardstick_apart():
    """The yardstick's job is comparing years: the monthly table prints it beside the stored load."""
    text = mcp_call(SUBJECT, "athlete_overview", {"sections": ["monthly"]}, clock=CLOCK)["text"]
    october = _table(text, "5. Monthly")["2026-10"]
    rides = sum(1 for i in range(1, 71)
                if (TODAY - dt.timedelta(days=i)).month == 10 and i % 7 != 3)
    assert float(october["fx_bike"]) == pytest.approx(rides * FIXED_RIDE, abs=1)
    # the runs keep their stored load on the yardstick (no threshold pace), so the rides are the difference
    assert float(october["load"]) - float(october["fx_load"]) == pytest.approx(rides * (STORED_RIDE - FIXED_RIDE),
                                                                               abs=1)


def test_on_a_sunday_neither_prints_monotony_for_the_week_holding_today():
    """The week holding today is still running on its Sunday (``monotony.week_ended``, WORKLOG D176),
    in both tools: ``training_load`` printed that week's monotony and strain on a Sunday, where the
    overview printed none. The week before has both, the same in each."""
    sunday = dt.datetime(2026, 11, 29, 18, 0, tzinfo=dt.timezone.utc)
    text = mcp_call(SUBJECT, "athlete_overview", {"sections": ["weekly"]}, clock=sunday)["text"]
    weekly = _table(text, "6. Weekly")
    tool = mcp_call(SUBJECT, "training_load", {"days": 14, "granularity": "week"}, clock=sunday)
    header, *lines = tool["rows"].splitlines()
    rows = [dict(zip(header.split("\t"), line.split("\t"), strict=True)) for line in lines]
    by_week = {_iso_week(row["period"].split("/")[0]): row for row in rows}
    assert "partial_period" not in tool  # the evidence reaches the week's last day
    assert float(by_week["2026-W48"]["load_score"]) > 0
    assert (weekly["2026-W48"]["mono"], weekly["2026-W48"]["strain"]) == ("", "")
    assert (by_week["2026-W48"]["monotony"], by_week["2026-W48"]["strain"]) == ("", "")
    assert by_week["2026-W47"]["monotony"]
    assert _number(weekly["2026-W47"]["mono"]) == pytest.approx(float(by_week["2026-W47"]["monotony"]), abs=0.05)


def test_the_daily_table_prints_the_fitness_tables_numbers_and_no_yardstick():
    text = mcp_call(SUBJECT, "athlete_overview", {"sections": ["daily"]}, clock=CLOCK)["text"]
    daily = _table(text, "11. Last")
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        answer = tools.query_training_data(
            "SELECT date, load, ctl, atl, tsb FROM fitness WHERE date >= '2026-10-01' ORDER BY date", 100)
    fitness = {row[0]: row for row in answer["rows"]}
    assert set(daily) <= set(fitness)
    for day, row in daily.items():
        _, load, ctl, atl, tsb = fitness[day]
        assert (_number(row["load"]) or 0.0) == pytest.approx(load, abs=0.5), day
        for column, theirs in (("ctl", ctl), ("atl", atl), ("tsb", tsb)):
            assert _number(row[column]) == pytest.approx(theirs, abs=0.5), (day, column)
    ride_only = daily[(TODAY - dt.timedelta(days=2)).isoformat()]
    assert float(ride_only["load"]) == STORED_RIDE
    assert not [column for column in ride_only if column.startswith("fx_")]


def test_every_legend_says_which_load_is_which():
    text = mcp_call(SUBJECT, "athlete_overview", {"sections": ["all"]}, clock=CLOCK)["text"]
    assert "load = TSS-scale session load" in text and "as stored" in text
    assert "an fx_ column is the same on ONE fixed yardstick" in text
    assert "\tst_load" not in text and "st_ctl_pk" not in text
    for title, columns in (("3. Training history", ("fx_load", "fx_ctl_peak", "fx_ctl_end", "load", "ctl_peak")),
                           ("5. Monthly", ("fx_load", "fx_run", "fx_ctl", "fx_tsb", "load")),
                           ("6. Weekly", ("load", "ctl")),
                           ("11. Last", ("load", "ctl")),
                           ("12. Every session", ("load", "basis"))):
        rows = _table(text, title)
        header = set(next(iter(rows.values())))
        assert set(columns) <= header, title
        if "fx_load" not in columns:  # the recent tables print the stored load alone (D228)
            assert not [column for column in header if column.startswith("fx_")], title
