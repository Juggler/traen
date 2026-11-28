"""What a recorded run's shoe is, and how far each shoe has run (WP45; science pre-review "Should change 1").

A run's shoe is derived when read, never stored on the activity row: the athlete's own choice on that activity,
else the shoe of the planned session it is matched to, else none. A shoe's distance is its starting distance plus
the recorded distance of every live run whose derived shoe it is, dated on or after the shoe's ``counts_from``,
each once. Fixtures follow ``test_manual_supersession.py``: Garmin listing rows with their real keys, the device
sync's write path, ``log_manual_activity`` for a self-report, and the clock at Copenhagen midday.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import sync_listing
from tests.traen.plan_seed import seed_week
from tests.traen.shoe_fixtures import WEEK, _kept_report, _listing, _log, _run_session
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe
from traen.db.tenancy import provision_user
from traen.enums import ShoeType
from traen.shoes.store import (
    ShoeSource,
    last_test_shoe,
    run_shoes,
    session_content_hash,
    set_activity_shoe,
    shoe_totals,
)
from traen.sync.manual import materialize_completion
from traen.sync.service import SyncService

# reaches the server (fail-closed-tests; tests/traen/conftest.py)
pytestmark = [pytest.mark.fail_closed, pytest.mark.usefixtures("copenhagen_midday")]

SUBJECT = "wp45-shoes@example.invalid"
#: Every fixture shoe counts from Monday the 12th, unless a test says otherwise.
FROM = dt.date(2026, 10, 12)




@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _shoe(athlete_id, name: str, shoe_type: ShoeType = ShoeType.DAILY, *, start_km: float = 0.0,
          counts_from: dt.date = FROM) -> uuid.UUID:
    with use_athlete(athlete_id), open_session() as s:
        shoe = Shoe(name=name, shoe_type=shoe_type, starting_km=start_km, counts_from=counts_from)
        s.add(shoe)
        s.flush()
        return shoe.id


def _pick(athlete_id, session_id: str, shoe_id: uuid.UUID, chosen_by: str = "job") -> None:
    """A planned session's pick, as PR 3's job (or the athlete's REST call) leaves it."""
    from traen.db.coach_models import PlanSession

    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
        s.add(SessionShoe(session_id=session_id, shoe_id=shoe_id, chosen_by=chosen_by,
                          rule_row="easy" if chosen_by == "job" else None,
                          content_hash=session_content_hash(row)))


def _choose(athlete_id, key: str, shoe_id: uuid.UUID | None) -> None:
    with use_athlete(athlete_id), open_session() as s:
        set_activity_shoe(s, key, shoe_id)


def _derived(athlete_id) -> dict[str, tuple[uuid.UUID | None, ShoeSource | None]]:
    with use_athlete(athlete_id), open_session() as s:
        return {run.activity_key: (run.shoe_id, run.source) for run in run_shoes(s)}


def _totals(athlete_id):
    with use_athlete(athlete_id), open_session() as s:
        return shoe_totals(s)


def _seed(athlete_id) -> None:
    with use_athlete(athlete_id):
        seed_week(WEEK)


# ── what a recorded run's shoe is ───────────────────────────────────────────


def test_a_run_matched_to_a_planned_session_takes_its_shoe_and_says_who_chose_it(athlete):
    _seed(athlete)
    daily, cushion = _shoe(athlete, "Grey pair"), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, "s_easy000042", cushion, "job")
    _pick(athlete, "s_tempo00042", daily, "athlete")
    monday = sync_listing(athlete, _listing(31500000001, "2026-10-12 05:00:00"))
    tuesday = sync_listing(athlete, _listing(31500000002, "2026-10-13 05:00:00"))

    derived = _derived(athlete)
    assert derived[monday] == (cushion, ShoeSource.SESSION_JOB)  # a screen says "not confirmed"
    assert derived[tuesday] == (daily, ShoeSource.SESSION_ATHLETE)


def test_the_athletes_choice_on_the_activity_wins_over_the_sessions_shoe(athlete):
    _seed(athlete)
    daily, cushion = _shoe(athlete, "Grey pair"), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, "s_easy000042", cushion, "athlete")
    monday = sync_listing(athlete, _listing(31500000003, "2026-10-12 05:00:00"))
    _choose(athlete, monday, daily)
    assert _derived(athlete)[monday] == (daily, ShoeSource.ATHLETE)


def test_clearing_the_choice_says_no_shoe_and_still_wins(athlete):
    """A cleared choice is the athlete's word "no shoe of mine": the row is updated in place, never deleted."""
    _seed(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, "s_easy000042", cushion, "job")
    monday = sync_listing(athlete, _listing(31500000004, "2026-10-12 05:00:00"))
    _choose(athlete, monday, cushion)
    _choose(athlete, monday, None)
    assert _derived(athlete)[monday] == (None, ShoeSource.ATHLETE)


def test_a_run_with_no_planned_session_and_no_choice_has_no_shoe(athlete):
    _shoe(athlete, "Grey pair")
    lone = sync_listing(athlete, _listing(31500000005, "2026-10-13 05:00:00"))
    assert _derived(athlete)[lone] == (None, None)


def test_two_runs_matched_to_one_session_both_take_its_shoe(athlete):
    """Two activities can link one session (``matching.py``); the plain reading: each inherits its shoe."""
    _seed(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, "s_easy000042", cushion, "job")
    morning = sync_listing(athlete, _listing(31500000006, "2026-10-12 05:00:00"))
    evening = sync_listing(athlete, _listing(31500000007, "2026-10-12 15:00:00"))
    derived = _derived(athlete)
    assert derived[morning] == derived[evening] == (cushion, ShoeSource.SESSION_JOB)


def test_a_choice_on_an_activity_survives_a_retransform(athlete):
    _seed(athlete)
    daily = _shoe(athlete, "Grey pair")
    key = sync_listing(athlete, _listing(31500000008, "2026-10-13 05:00:00"))
    _choose(athlete, key, daily)
    with use_athlete(athlete), open_session() as s:
        for raw in s.execute(select(RawActivity)).scalars():
            raw.processed = False
        s.flush()
        SyncService(s, match_plan=True).retransform()
    assert _derived(athlete)[key] == (daily, ShoeSource.ATHLETE)


def test_a_choice_on_a_self_report_follows_the_recording_that_supersedes_it(athlete):
    daily = _shoe(athlete, "Grey pair")
    logged = _log(athlete, dt.date(2026, 10, 13), minutes=30, km=6.0, start=dt.time(7, 0))
    _choose(athlete, logged, daily)
    device = sync_listing(athlete, _listing(31500000009, "2026-10-13 05:05:00", distance_m=8700.0))  # 07:05 local

    with use_athlete(athlete), open_session() as s:
        superseded_by = s.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == logged)
        ).scalar_one()
    assert superseded_by == device
    assert _derived(athlete) == {device: (daily, ShoeSource.ATHLETE)}


def test_a_choice_made_on_the_self_reports_key_after_the_sync_lands_on_the_recording(athlete):
    daily = _shoe(athlete, "Grey pair")
    logged = _log(athlete, dt.date(2026, 10, 13), minutes=30, km=6.0, start=dt.time(7, 0))
    device = sync_listing(athlete, _listing(31500000010, "2026-10-13 05:05:00"))
    _choose(athlete, logged, daily)
    assert _derived(athlete) == {device: (daily, ShoeSource.ATHLETE)}


def test_the_recordings_own_choice_wins_over_one_left_on_the_self_report(athlete):
    daily, race = _shoe(athlete, "Grey pair"), _shoe(athlete, "Fast pair", ShoeType.RACE)
    logged = _log(athlete, dt.date(2026, 10, 13), minutes=30, km=6.0, start=dt.time(7, 0))
    _choose(athlete, logged, daily)
    device = sync_listing(athlete, _listing(31500000011, "2026-10-13 05:05:00"))
    _choose(athlete, device, race)
    assert _derived(athlete) == {device: (race, ShoeSource.ATHLETE)}


# ── distance ─────────────────────────────────────────────────────────────────


def test_a_self_report_superseded_by_a_recording_adds_its_distance_once(athlete):
    daily = _shoe(athlete, "Grey pair", start_km=100.0)
    logged = _log(athlete, dt.date(2026, 10, 13), minutes=30, km=6.0, start=dt.time(7, 0))
    _choose(athlete, logged, daily)
    sync_listing(athlete, _listing(31500000012, "2026-10-13 05:05:00", distance_m=8700.0))

    totals = _totals(athlete)
    assert totals.shoes[daily].km == pytest.approx(108.7)  # 100 entered + the recording's 8.7, never the 6 too
    assert (totals.shoes[daily].runs, totals.shoes[daily].no_distance_runs) == (1, 0)


def test_a_run_before_the_shoe_counts_from_does_not_count(athlete):
    daily = _shoe(athlete, "Grey pair", counts_from=dt.date(2026, 10, 13))
    before = sync_listing(athlete, _listing(31500000013, "2026-10-12 05:00:00"))
    on_the_day = sync_listing(athlete, _listing(31500000014, "2026-10-13 05:00:00", distance_m=5000.0))
    _choose(athlete, before, daily)
    _choose(athlete, on_the_day, daily)

    totals = _totals(athlete)
    assert totals.shoes[daily].km == pytest.approx(5.0)
    assert totals.shoes[daily].runs == 1


def test_the_local_date_decides_counts_from(athlete):
    """23:30 UTC on the 12th is 01:30 on the 13th in Copenhagen: it counts from the 13th."""
    daily = _shoe(athlete, "Grey pair", counts_from=dt.date(2026, 10, 13))
    late = sync_listing(athlete, _listing(31500000015, "2026-10-12 23:30:00", distance_m=4000.0))
    _choose(athlete, late, daily)
    assert _totals(athlete).shoes[daily].km == pytest.approx(4.0)


def test_a_run_with_no_distance_adds_nothing_and_is_counted_as_such(athlete):
    """A ticked planned run carries no distance (``materialize_completion``): it adds 0 km, and says so."""
    _seed(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, start_km=20.0)
    _pick(athlete, "s_easy000042", cushion, "athlete")
    with use_athlete(athlete), open_session() as s:
        materialize_completion(s, "s_easy000042")

    totals = _totals(athlete)
    assert totals.shoes[cushion].km == pytest.approx(20.0)
    assert (totals.shoes[cushion].runs, totals.shoes[cushion].no_distance_runs) == (1, 1)


def test_kilometres_in_runs_with_no_shoe(athlete):
    """The same sum over runs with no derived shoe, from the athlete's earliest counts_from; walks never count."""
    daily = _shoe(athlete, "Grey pair", counts_from=dt.date(2026, 10, 13))
    _shoe(athlete, "Old pair", counts_from=dt.date(2026, 10, 12))
    sync_listing(athlete, _listing(31500000016, "2026-10-11 05:00:00", distance_m=7000.0))  # before every counts_from
    sync_listing(athlete, _listing(31500000017, "2026-10-12 05:00:00", distance_m=8000.0))
    sync_listing(athlete, _listing(31500000018, "2026-10-13 05:00:00", type_key="treadmill_running", distance_m=6000.0))
    sync_listing(athlete, _listing(31500000019, "2026-10-13 15:00:00", distance_m=None))
    sync_listing(athlete, _listing(31500000020, "2026-10-13 10:00:00", type_key="walking", distance_m=3000.0))
    sync_listing(athlete, _listing(31500000021, "2026-10-13 12:00:00", type_key="hiking", distance_m=9000.0))
    assigned = sync_listing(athlete, _listing(31500000022, "2026-10-14 05:00:00", distance_m=10000.0))
    _choose(athlete, assigned, daily)

    totals = _totals(athlete)
    assert totals.unassigned_km == pytest.approx(14.0)  # 8 + the treadmill's 6, as recorded
    assert (totals.unassigned_runs, totals.unassigned_no_distance_runs) == (3, 1)
    assert totals.shoes[daily].km == pytest.approx(10.0)


def test_with_no_shoe_there_are_no_kilometres_without_one(athlete):
    sync_listing(athlete, _listing(31500000023, "2026-10-13 05:00:00"))
    totals = _totals(athlete)
    assert (totals.shoes, totals.unassigned_km, totals.unassigned_runs) == ({}, 0.0, 0)


def test_a_walk_given_a_shoe_still_does_not_count(athlete):
    """Only runs are read: a walk is never a run of a shoe (the brief: walks and hikes never count)."""
    daily = _shoe(athlete, "Grey pair")
    walk = sync_listing(athlete, _listing(31500000024, "2026-10-13 10:00:00", type_key="walking", distance_m=3000.0))
    assert walk not in _derived(athlete)
    assert _totals(athlete).shoes[daily].km == 0.0


# ── the test row's input ────────────────────────────────────────────────────


def _test_week(protocol: str) -> str:
    session = _run_session("s_test000042", "tue", "30 min test", "test", 45.0).replace(
        "        workout_type: test\n", f"        workout_type: test\n        test_protocol_id: {protocol}\n")
    return 'iso_week: "2026-W42"\nsessions:\n' + session


def test_the_last_test_of_the_same_protocol_names_its_shoe(athlete):
    with use_athlete(athlete):
        seed_week(_test_week("threshold_pace_30min"))
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    test_run = sync_listing(athlete, _listing(31500000025, "2026-10-13 05:00:00", seconds=2700.0))
    with use_athlete(athlete), open_session() as s:
        linked = s.execute(select(ActivityResult.planned_session_id)).scalar_one()
    assert linked is not None  # the matcher took the recording for the test
    _choose(athlete, test_run, race)

    with use_athlete(athlete), open_session() as s:
        assert last_test_shoe(s, "threshold_pace_30min", before=dt.date(2026, 10, 20)) == race
        assert last_test_shoe(s, "threshold_pace_20min", before=dt.date(2026, 10, 20)) is None
        assert last_test_shoe(s, "threshold_pace_30min", before=dt.date(2026, 10, 13)) is None


def test_the_last_tests_shoe_reads_only_the_runs_of_that_protocols_tests(athlete, monkeypatch):
    """The sweep asks again every round while a planned test has no shoe kept, and a shoe write asks in its
    request: the read is the runs matched to the protocol's tests, never every run the athlete recorded."""
    from traen.shoes import store

    with use_athlete(athlete):
        seed_week(_test_week("threshold_pace_30min") + _run_session("s_easy000042", "mon", "Easy Run", "easy", 50.0))
    sync_listing(athlete, _listing(31500000040, "2026-10-12 05:00:00"))  # the easy run, matched to its session
    test_run = sync_listing(athlete, _listing(31500000041, "2026-10-13 05:00:00", seconds=2700.0))
    sync_listing(athlete, _listing(31500000042, "2026-10-08 05:00:00"))  # a run of a week with no plan
    with use_athlete(athlete), open_session() as s:
        links = set(s.execute(select(ActivityResult.planned_session_id)).scalars())
    assert links == {"s_easy000042", "s_test000042", None}
    read: list[str] = []
    original = store.run_shoes

    def spy(*args, **kwargs):
        runs = original(*args, **kwargs)
        read.extend(run.activity_key for run in runs)
        return runs

    monkeypatch.setattr(store, "run_shoes", spy)
    with use_athlete(athlete), open_session() as s:
        assert last_test_shoe(s, "threshold_pace_30min", before=dt.date(2026, 10, 20)) is None
        assert last_test_shoe(s, "threshold_pace_20min", before=dt.date(2026, 10, 20)) is None
    assert read == [test_run]  # the other protocol has no test, so nothing is read for it


# ── a kept overlap counts once (post-review Must 1) ─────────────────────────


def test_a_kept_overlap_on_one_shoe_adds_the_recordings_km_once(athlete):
    daily = _shoe(athlete, "Grey pair")
    report = _kept_report(athlete)
    recording = sync_listing(athlete, _listing(31500000030, "2026-10-13 15:00:00", seconds=1200.0, distance_m=4000.0))
    assert set(_derived(athlete)) == {report, recording}  # both stand
    _choose(athlete, report, daily)
    _choose(athlete, recording, daily)

    totals = _totals(athlete)
    assert totals.shoes[daily].km == pytest.approx(4.0)  # the recording only, never 14
    assert totals.shoes[daily].runs == 1
    assert totals.possible_double_runs == 1


def test_a_kept_overlap_with_no_shoe_adds_once_to_the_kilometres_with_no_shoe(athlete):
    _shoe(athlete, "Grey pair")
    _kept_report(athlete)
    sync_listing(athlete, _listing(31500000031, "2026-10-13 15:00:00", seconds=1200.0, distance_m=4000.0))
    totals = _totals(athlete)
    assert (totals.unassigned_km, totals.unassigned_runs, totals.possible_double_runs) == (4.0, 1, 1)


def test_a_pair_confirmed_distinct_counts_both(athlete):
    daily = _shoe(athlete, "Grey pair")
    report = _kept_report(athlete, distinct=True)
    recording = sync_listing(athlete, _listing(31500000032, "2026-10-13 15:00:00", seconds=1200.0, distance_m=4000.0))
    _choose(athlete, report, daily)
    _choose(athlete, recording, daily)
    totals = _totals(athlete)
    assert totals.shoes[daily].km == pytest.approx(14.0)
    assert (totals.shoes[daily].runs, totals.possible_double_runs) == (2, 0)


# ── a session's shoe stops at its retirement (post-review Must 2) ───────────


def _retire(athlete_id, shoe_id: uuid.UUID, at: dt.datetime) -> None:
    with use_athlete(athlete_id), open_session() as s:
        s.execute(select(Shoe).where(Shoe.id == shoe_id)).scalar_one().retired_at = at


def test_a_session_pick_does_not_carry_a_shoe_past_its_retirement(athlete):
    _seed(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION, counts_from=dt.date(2026, 10, 10))
    daily = _shoe(athlete, "Grey pair", counts_from=dt.date(2026, 10, 10))
    _pick(athlete, "s_easy000042", cushion, "athlete")
    _pick(athlete, "s_tempo00042", daily, "job")
    _retire(athlete, cushion, dt.datetime(2026, 10, 12, 6, 0))  # retired on the Monday run's own day
    _retire(athlete, daily, dt.datetime(2026, 10, 13, 20, 0))  # retired after the Tuesday run, on its day
    monday = sync_listing(athlete, _listing(31500000033, "2026-10-12 05:00:00"))
    tuesday = sync_listing(athlete, _listing(31500000034, "2026-10-13 05:00:00"))

    derived = _derived(athlete)
    assert derived[monday] == (None, None)
    assert derived[tuesday] == (None, None)
    totals = _totals(athlete)
    assert (totals.unassigned_km, totals.unassigned_runs) == (18.0, 2)
    assert totals.shoes[cushion].runs == totals.shoes[daily].runs == 0


def test_a_session_pick_still_gives_the_shoe_to_runs_before_its_retirement(athlete):
    _seed(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _pick(athlete, "s_easy000042", cushion, "athlete")
    _retire(athlete, cushion, dt.datetime(2026, 10, 13, 6, 0))
    monday = sync_listing(athlete, _listing(31500000035, "2026-10-12 05:00:00"))
    assert _derived(athlete)[monday] == (cushion, ShoeSource.SESSION_ATHLETE)


def test_the_athletes_own_choice_stands_on_a_retired_shoe(athlete):
    daily = _shoe(athlete, "Grey pair")
    key = sync_listing(athlete, _listing(31500000036, "2026-10-13 05:00:00"))
    _choose(athlete, key, daily)
    _retire(athlete, daily, dt.datetime(2026, 10, 12, 6, 0))
    assert _derived(athlete)[key] == (daily, ShoeSource.ATHLETE)
    assert _totals(athlete).shoes[daily].km == pytest.approx(9.0)


# ── an unconfirmed pick is not the last test's shoe (post-review Should 1) ──


@pytest.mark.parametrize(("chosen_by", "kept"), [("job", False), ("athlete", True)])
def test_the_last_tests_shoe_counts_only_when_the_athlete_chose_it(athlete, chosen_by, kept):
    with use_athlete(athlete):
        seed_week(_test_week("threshold_pace_30min"))
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pick(athlete, "s_test000042", race, chosen_by)
    sync_listing(athlete, _listing(31500000037, "2026-10-13 05:00:00", seconds=2700.0))
    with use_athlete(athlete), open_session() as s:
        found = last_test_shoe(s, "threshold_pace_30min", before=dt.date(2026, 10, 20))
    assert found == (race if kept else None)
