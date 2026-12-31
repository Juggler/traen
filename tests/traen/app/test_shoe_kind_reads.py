"""The page reads stay where they were when the kind of run is shown and corrected (WP46 PR 3, part 2).

The kind, who named it and the kinds a run can be set to travel in the planned-run payload from what the page
already reads (the shown pick, the session's own workout type, ``rules``): no page reads a statement more. The
counts are the ones measured at the base of this PR (``c47774c19``), with two shoes, five planned runs in the
window, each job-picked, one confirmed, one the athlete's own and one done, and one run whose kind the athlete
set; and for an athlete with no shoes, who must not gain a statement on any page (#799, #807).
"""

from __future__ import annotations

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import event, update
from sqlalchemy.engine import Engine

from tests.traen.shoe_fixtures import NOW, SUBJECT, W42_FOUR, W43, _seed, _seeded
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe
from traen.db.tenancy import provision_user

#: Statements per page, measured at the base of this PR in the seeded shape above. The snapshot's is one
#: more since plan-store package 3 (PR C): the Profile is built with no season profile too, as here, so
#: it reads what a season profile always cost it (the athletes row and the anchors, less what the request
#: had already read). Today's is one more since package 3 (PR A): the read of the present week's role
#: (the plan's week item), and one more since PR B: the Plan tab's flag (one EXISTS). Fewer since activity
#: links name the session by its id (2026-11, measured: today 27 to 24, session 23 to 20, snapshot 40 to 39,
#: shoes 16 to 15). Today and a session still to come read one more since the estimated distance
#: (D191): one read of the year's run and ride laps. The snapshot reads more since a session today is costed
#: on today's own set (E-S185, ``zones_view.day_inputs``): one EXISTS for an activity started today (27 to 28
#: with no run today), and where today's run is done, as with shoes, the second set's reads (39 to 42).
#: One more since Long sessions' bars open their activity (D217): the provider keys of the runs and rides
#: the card draws (42 to 43; none with no run or ride, as with no shoes). Two more on Today and the
#: snapshot since D221: the Overnight panel and the body cards read the role's grant on the plan store,
#: then the recorded illnesses (today 25 to 27, snapshot 43 to 45; with no shoes 21 to 23, 28 to 30).
#: One fewer on a session since one completion rule (D263), measured
#: (session 21 to 20; with no shoes 18 to 17). One more on Today since it reads the next ISO week for
#: Coming up (D284): that week's activities, one read per week (today 27 to 28; with no shoes 23 to 24).
#: One fewer on the snapshot since the plan loader reads in the caller's session, not one of its own
#: (snapshot 45 to 44; with no shoes 30 to 29). Two more on the snapshot since the Coach cost card (D304) is
#: read as it is served, in a session of its own: the athlete's scope, then the ledger summed by day (snapshot
#: 44 to 46; with no shoes 29 to 31). One fewer on a session since a done one reads its own day's
#: thresholds at any age (D305), so its page no longer reads the stored weeks (session 20 to 19; 17 to 16).
#: Two more on the snapshot since the Rep max card (D317): the strength logs and the typed maxes
#: (46 to 48; with no shoes 31 to 33).
#: One more on the snapshot since the AI estimate cards (D318): the estimates (48 to 49; with no shoes 33 to 34).
#: One more on the snapshot since the Profile shows the goals: the goal items (49 to 50; with no shoes 34 to 35).
#: One more on Today since a planned day is read against the athlete's own week, by the one builder it shares with the
#: Calendar's weeks (28 to 29; with no shoes 24 to 25); the snapshot reads that week with the goals, in one statement.
WITH_SHOES = {"today": 29, "session": 19, "snapshot": 50, "shoes": 15}
#: The same pages for an athlete with no shoes.
NO_SHOES = {"today": 25, "session": 16, "snapshot": 35, "shoes": 5}

PAGES = {"today": "/api/today", "session": "/api/plan/sessions/s_fri0000042", "snapshot": "/api/snapshot",
         "shoes": "/api/shoes"}


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def athlete(monkeypatch):
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    return athlete_id


def _statements(client, url: str) -> int:
    n = {"v": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        n["v"] += 1

    event.listen(Engine, "before_cursor_execute", _count)
    try:
        response = client.get(url)
        assert response.status_code == 200, response.text
    finally:
        event.remove(Engine, "before_cursor_execute", _count)
    return n["v"]


def _counts() -> dict[str, int]:
    with TestClient(build_app()) as client:
        return {name: _statements(client, url) for name, url in PAGES.items()}


def test_the_pages_read_no_more_with_a_kind_the_athlete_set(athlete):
    _seeded(athlete)
    with use_athlete(athlete), open_session() as s:  # the athlete's kind on Friday's run, as the route stores it
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_fri0000042")
                  .values(rule_row="long", kind_source="athlete"))
    assert _counts() == WITH_SHOES


def test_an_athlete_with_no_shoes_gains_no_statement_on_any_page(athlete):
    _seed(athlete, W42_FOUR, W43)
    assert _counts() == NO_SHOES
