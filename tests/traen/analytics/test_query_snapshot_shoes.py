"""A run's shoe, read only (WORKLOG D244): the query snapshot's ``shoes`` table and ``activities.shoe_id``,
and ``activity_detail``'s ``shoe``.

Both read ``traen.shoes.store``: a run's shoe is the athlete's choice on the activity, else the shoe of the
planned session it completed (``session_athlete``, or ``session_job`` for traen's unconfirmed pick), else none;
a shoe's distance is what Profile shows. Which shoe a run gets is ``test_shoe_distance.py``'s; this module checks
that the two reads carry it unchanged. Garmin listing rows through the device sync, Copenhagen midday, made-up
names only.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import sync_listing
from tests.traen.plan_seed import seed_week
from tests.traen.shoe_fixtures import WEEK, _listing
from traen.analytics.training_query import snapshot
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe
from traen.db.tenancy import provision_user, use_subject
from traen.enums import ShoeType
from traen.shoes.store import session_content_hash, set_activity_shoe, shoe_totals

pytestmark = [pytest.mark.fail_closed, pytest.mark.usefixtures("copenhagen_midday")]

SUBJECT = "query-shoes@example.invalid"
FROM = dt.date(2026, 10, 1)


@pytest.fixture(autouse=True)
def _fresh_cache():
    snapshot.clear_cache()
    yield
    snapshot.clear_cache()


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _shoe(athlete_id, name: str, shoe_type: ShoeType = ShoeType.DAILY, *, start_km: float = 0.0,
          retired: dt.datetime | None = None) -> uuid.UUID:
    with use_athlete(athlete_id), open_session() as s:
        shoe = Shoe(name=name, shoe_type=shoe_type, starting_km=start_km, counts_from=FROM, retired_at=retired)
        s.add(shoe)
        s.flush()
        return shoe.id


def _pick(athlete_id, session_id: str, shoe_id: uuid.UUID) -> None:
    """traen's own pick for a planned session, not yet confirmed by the athlete."""
    from traen.db.coach_models import PlanSession

    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
        s.add(SessionShoe(session_id=session_id, shoe_id=shoe_id, chosen_by="job", rule_row="easy",
                          content_hash=session_content_hash(row)))


def _ask(sql: str) -> list[list]:
    with use_subject(SUBJECT):
        return tools.query_training_data(sql, 200)["rows"]


def _three_runs_and_a_ride(athlete_id) -> tuple[str, str, str, str, uuid.UUID, uuid.UUID]:
    """Monday's easy run in traen's pick, Tuesday's tempo run in the athlete's own (retired) choice, a run on
    Wednesday with no shoe, and a ride."""
    with use_athlete(athlete_id):
        seed_week(WEEK)
    cushion = _shoe(athlete_id, "Soft pair", ShoeType.MAX_CUSHION, start_km=120.0)
    racer = _shoe(athlete_id, "Fast pair", ShoeType.RACE, retired=dt.datetime(2026, 10, 13, 18, tzinfo=dt.UTC))
    _pick(athlete_id, "s_easy000042", cushion)
    monday = sync_listing(athlete_id, _listing(31600000001, "2026-10-12 05:00:00"))
    tuesday = sync_listing(athlete_id, _listing(31600000002, "2026-10-13 05:00:00", distance_m=12000.0))
    with use_athlete(athlete_id), open_session() as s:
        set_activity_shoe(s, tuesday, racer)
    bare = sync_listing(athlete_id, _listing(31600000003, "2026-10-14 05:00:00"))
    ride = sync_listing(athlete_id, _listing(31600000004, "2026-10-11 07:00:00", type_key="road_biking",
                                             distance_m=40000.0))
    return monday, tuesday, bare, ride, cushion, racer


def test_the_snapshot_names_each_runs_shoe_and_where_it_came_from(athlete):
    monday, tuesday, bare, ride, cushion, racer = _three_runs_and_a_ride(athlete)
    rows = _ask("SELECT activity_key, sport, shoe_id, shoe_source FROM activities ORDER BY start_local")
    assert rows == [
        [ride, "bike", None, None],
        [monday, "run", str(cushion), "session_job"],
        [tuesday, "run", str(racer), "athlete"],
        [bare, "run", None, None],
    ]


def test_the_shoes_table_carries_each_shoe_and_the_distance_profile_shows(athlete):
    *_, cushion, racer = _three_runs_and_a_ride(athlete)
    with use_athlete(athlete), open_session() as s:
        totals = shoe_totals(s).shoes
    rows = _ask("SELECT shoe_id, name, shoe_type, counts_from, retired_on, starting_km, distance_km, runs "
                "FROM shoes ORDER BY name")
    assert rows == [
        [str(racer), "Fast pair", "race", FROM.isoformat(), "2026-10-13", 0.0, round(totals[racer].km, 2), 1],
        [str(cushion), "Soft pair", "max_cushion", FROM.isoformat(), None, 120.0,
         round(totals[cushion].km, 2), 1],
    ]
    assert totals[cushion].km == pytest.approx(129.0) and totals[racer].km == pytest.approx(12.0)
    joined = _ask("SELECT s.name, count(*) FROM activities a JOIN shoes s USING (shoe_id) GROUP BY 1 ORDER BY 1")
    assert joined == [["Fast pair", 1], ["Soft pair", 1]]
    described = _ask("SELECT table_name, column_name FROM data_dictionary "
                     "WHERE table_name = 'shoes' OR column_name LIKE 'shoe%' ORDER BY 1, 2")
    assert ["activities", "shoe_source"] in described and ["shoes", "distance_km"] in described


def test_an_athlete_with_no_shoes_has_an_empty_table_and_no_shoe_on_any_run(athlete):
    with use_athlete(athlete):
        seed_week(WEEK)
    sync_listing(athlete, _listing(31600000005, "2026-10-12 05:00:00"))
    assert _ask("SELECT count(*) FROM shoes") == [[0]]
    assert _ask("SELECT count(*), count(shoe_id), count(shoe_source) FROM activities") == [[1, 0, 0]]


def test_activity_detail_names_a_runs_shoe_its_source_and_retirement_and_none_on_a_ride(athlete):
    monday, tuesday, bare, ride, *_ = _three_runs_and_a_ride(athlete)
    with use_subject(SUBJECT):
        shoes = {key: tools.activity_detail(key).get("shoe") for key in (monday, tuesday, bare, ride)}
    assert shoes == {
        monday: {"name": "Soft pair", "type": "max_cushion", "source": "session_job"},
        tuesday: {"name": "Fast pair", "type": "race", "source": "athlete", "retired_on": "2026-10-13"},
        bare: None,
        ride: None,
    }
