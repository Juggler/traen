"""``zone_distribution`` files each session under the week or month of the ATHLETE'S day
(BH-37), and its pace labels round to the nearest second (BH-65).

The window itself has been athlete-local since #282; the period key was not. A session
in the first local hours of a Monday (Copenhagen, 00:00-02:00) carried its UTC date, so
it landed in the previous week's row, or in no row at all when that week was outside
the window, while still counting in the sport totals. West of UTC it ran the other way
every evening: a Sunday 21:00 run in New York is Monday in UTC.

**The clock.** Every call travels to a ``ZoneInfo("Europe/Copenhagen")`` instant, so the
PROCESS zone is the deployment's (``time_machine`` sets ``TZ`` from a ZoneInfo
destination). A UTC-aware destination sets ``TZ=UTC`` for the block and hides every
process-zone defect (fix-plan rule 3). The New York athlete keeps that process zone and
stores their own: the production shape of an athlete west of the pinned deployment.

Driven through the handler ``/mcp`` would run were the tool published (``spec_for(...,
caller="mcp")``): it is an optional tool since D226, so ``build_specs`` no longer builds it.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from zoneinfo import ZoneInfo

import anyio
import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics.distribution import _speed_to_pace, format_pace_label
from traen.app.mcp.toolspec import spec_for
from traen.app.tools import iter_optional_tools
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

CPH = ZoneInfo("Europe/Copenhagen")
NEW_YORK = ZoneInfo("America/New_York")
#: Wednesday 2026-10-14 (2026-W42), midday in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)


def _athlete(subject: str, zone: ZoneInfo) -> uuid.UUID:
    athlete = provision_user(subject)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, zone.key)
    return athlete


def _run(athlete: uuid.UUID, local_start: dt.datetime, *, minutes: int) -> None:
    """One synced run, stored as the sync stores it: naive UTC."""
    with use_athlete(athlete), open_session() as s:
        add_activity(
            s, local_start.astimezone(dt.timezone.utc).replace(tzinfo=None), minutes=minutes, distance_km=9.0,
            load_score=50.0, session_intent={"primary": "endurance"}, zone_distribution={"Z2": float(minutes)},
        )


def _distribution(subject: str, args: dict) -> dict:
    spec = spec_for("zone_distribution", dict(iter_optional_tools())["zone_distribution"], subject, caller="mcp")
    with time_machine.travel(CLOCK, tick=False):
        result = anyio.run(spec.handler, args)
    assert not result.is_error, result.output
    return json.loads(result.output)


def _rows(view: dict, sport: str = "run") -> dict[str, dict[str, str]]:
    """The period table as ``{label: {column: cell}}``."""
    header, *lines = view["sports"][sport]["periods"].splitlines()
    columns = header.split("\t")
    return {cells[0]: dict(zip(columns, cells)) for cells in (line.split("\t") for line in lines)}


def _assert_rows_sum_to_the_totals(view: dict, sport: str = "run") -> None:
    rows = _rows(view, sport).values()
    totals = view["sports"][sport]
    assert sum(int(r["n"]) for r in rows) == totals["n"]
    assert sum(int(r["min"]) for r in rows) == totals["min"]


def test_a_session_after_local_midnight_on_a_monday_is_in_its_own_week():
    """Two runs at 00:30 Copenhagen time on Mondays: 22:30 the Sunday before in UTC. One is
    on the window's first day, whose UTC Sunday is outside the window altogether."""
    subject = "github|wp10-dist-cph"
    athlete = _athlete(subject, CPH)
    _run(athlete, dt.datetime(2026, 10, 12, 0, 30, tzinfo=CPH), minutes=40)  # Monday of W42
    _run(athlete, dt.datetime(2026, 10, 5, 0, 30, tzinfo=CPH), minutes=50)  # Monday of W41, the first day

    view = _distribution(subject, {"lookback": 2, "aggregation": "week", "sports": ["run"]})

    rows = _rows(view)
    assert rows["W41 (Oct 5–Oct 11)"]["n"] == "1" and rows["W41 (Oct 5–Oct 11)"]["min"] == "50"
    assert rows["W42 (Oct 12–Oct 18)"]["n"] == "1" and rows["W42 (Oct 12–Oct 18)"]["min"] == "40"
    _assert_rows_sum_to_the_totals(view)


def test_a_sunday_evening_in_new_york_stays_in_its_local_week():
    """21:00 on Sunday 11 October in New York is 01:00 Monday in UTC: the session belongs
    to W41, the week `recent_activities` and `week_review` date it in."""
    subject = "github|wp10-dist-nyc"
    athlete = _athlete(subject, NEW_YORK)
    _run(athlete, dt.datetime(2026, 10, 11, 21, 0, tzinfo=NEW_YORK), minutes=45)

    view = _distribution(subject, {"lookback": 2, "aggregation": "week", "sports": ["run"]})

    rows = _rows(view)
    assert rows["W41 (Oct 5–Oct 11)"]["n"] == "1"
    assert rows["W42 (Oct 12–Oct 18)"]["n"] == "0"
    _assert_rows_sum_to_the_totals(view)


def test_a_session_after_local_midnight_on_the_first_is_in_its_own_month():
    """00:30 on 1 October in Copenhagen is 22:30 on 30 September in UTC."""
    subject = "github|wp10-dist-month"
    athlete = _athlete(subject, CPH)
    _run(athlete, dt.datetime(2026, 10, 1, 0, 30, tzinfo=CPH), minutes=35)

    view = _distribution(subject, {"lookback": 2, "aggregation": "month", "sports": ["run"]})

    rows = _rows(view)
    assert rows["Oct 2026"]["n"] == "1" and rows["Sep 2026"]["n"] == "0"
    _assert_rows_sum_to_the_totals(view)


def test_pace_labels_round_the_seconds_rather_than_truncate_them():
    """4:59.6 per km is 5:00, not 4:59; 1:59.6 per 100 m is 2:00. Round the total
    seconds first, then split them, so a value never reads "m:60" either."""
    assert _speed_to_pace(1000 / 299.6, "km") == "5:00/km"
    assert _speed_to_pace(1000 / 239.4, "km") == "3:59/km"
    assert _speed_to_pace(100 / 119.6, "100m") == "2:00/100m"
    # The band labels are built from it: a breakpoint at 4:59.6 reads 5:00 there too.
    assert format_pace_label(0, [1000 / 299.6, 1000 / 240.0], unit="km") == "slower than 5:00/km"
