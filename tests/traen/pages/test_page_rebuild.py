"""Pages rebuilt when their data arrives (WP22): the web's listener, the sync Job and local midnight.

After a write, the pages the athlete opens are rebuilt where the write lands, so the next view is
a hit: by the web's listener on the data-version channel (debounced, one build at a time, and
surviving a dropped connection), by the sync Job at the end of each athlete's pull, and at the
athlete's local midnight. One build per page key runs at a time, and a request that misses while
it runs waits for it. Only pages opened in the last 14 days are rebuilt.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
import uuid
from collections.abc import Callable
from zoneinfo import ZoneInfo

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import text
from typer.testing import CliRunner

from tests.traen.pages.conftest import BUILD, data_version
from tests.traen.pages.test_page_cache import _seed_week, _titles
from traen.app.page_rebuilder import LISTENER_APPLICATION, PageRebuilder
from traen.app.server import build_app
from traen.cli import app as cli
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import current_athlete_id, use_athlete
from traen.db.locks import athlete_batch, athlete_batch_lock_key, is_held
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.pages import views
from traen.pages.cache import PageName, PageRequest, rebuild_page, serve_page
from traen.pages.flight import FLIGHTS
from traen.pages.rebuild import REBUILT, pages_to_rebuild, rebuild_pages

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

TODAY = PageRequest(page=PageName.TODAY)
THIS_WEEK = PageRequest(page=PageName.WEEK)
STATS = PageRequest(page=PageName.STATS)
GRID = PageRequest(page=PageName.GRID)
WEEK_28 = PageRequest(page=PageName.WEEK, weeks=("2026-W28",))
CPH, NEW_YORK = ZoneInfo("Europe/Copenhagen"), ZoneInfo("America/New_York")
runner = CliRunner()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _serve(athlete_id: uuid.UUID, request: PageRequest):
    with use_athlete(athlete_id):
        return serve_page(request, generated_at=_now())


def _stored(athlete_id: uuid.UUID) -> dict[str, tuple[int, dt.date]]:
    """The athlete's stored default pages: page -> (data version, day)."""
    with use_athlete(athlete_id), open_session() as s:
        return {page: (version, as_of) for page, version, as_of in s.execute(text(
            "SELECT page, data_version, as_of FROM page_cache WHERE params NOT LIKE '%2026-W%'"))}


def _wait_for(predicate: Callable[[], bool], timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _rebuilds(events: list[dict], trigger: str) -> list[tuple[str, str]]:
    return [(e["page"], e["outcome"]) for e in events if e.get("event") == "page_rebuild" and e["trigger"] == trigger]


def _boot_settled(events: list[dict], *pages: str) -> None:
    """Wait for a started rebuilder's boot sweep to find the athlete's opened pages current."""
    _wait_for(lambda: sorted(_rebuilds(events, "boot")) == sorted((page, "current") for page in pages))


class _Counted:
    """A page builder wrapped to count its calls and how many ran at once; the first call can be
    held at ``gate`` (before or after the real build)."""

    def __init__(self, real, *, hold_first: str | None = None) -> None:
        self.real, self.hold_first = real, hold_first
        self.calls = self.active = self.most = 0
        self.gate, self.entered = threading.Event(), threading.Event()
        self._lock = threading.Lock()

    def __call__(self, session, **kwargs):
        with self._lock:
            self.calls += 1
            first = self.calls == 1
            self.active += 1
            self.most = max(self.most, self.active)
        try:
            if first and self.hold_first == "before":
                self.entered.set()
                assert self.gate.wait(30)
            page = self.real(session, **kwargs)
            if first and self.hold_first == "after":
                self.entered.set()
                assert self.gate.wait(30)
            return page
        finally:
            with self._lock:
                self.active -= 1


@pytest.fixture
def make_rebuilder(cache_on):
    """A started rebuilder, listening once made (its boot sweep finds the athletes made before it
    current: trigger ``boot``); stopped after the test."""
    started: list[PageRebuilder] = []

    def make(**kwargs) -> PageRebuilder:
        rebuilder = PageRebuilder(**{"boot_delay_s": 0.0, **kwargs})
        rebuilder.start()
        started.append(rebuilder)
        assert rebuilder.listening.wait(10)
        return rebuilder

    yield make
    for rebuilder in started:
        rebuilder.stop()


# ── the listener ─────────────────────────────────────────────────────────────


def test_a_write_and_the_listener_leave_today_and_stats_stored(make_rebuilder, events):
    athlete = provision_user("listener-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    assert [_serve(athlete, request).cache for request in (TODAY, STATS)] == ["miss", "miss"]  # opened
    make_rebuilder(debounce_s=0.05)
    _boot_settled(events, "today", "stats")
    _seed_week(athlete, "Tempo run")
    version = data_version(athlete)
    _wait_for(lambda: {page: v for page, (v, _day) in _stored(athlete).items()} == {"today": version, "stats": version})
    assert [_serve(athlete, request).cache for request in (TODAY, STATS)] == ["hit", "hit"]
    # The Week was never opened: it is not built ahead.
    assert sorted(_rebuilds(events, "write")) == [("stats", "built"), ("today", "built")]
    assert all(e["duration_ms"] >= 0 for e in events if e.get("event") == "page_rebuild")


def test_a_burst_of_notifications_is_one_rebuild(make_rebuilder, monkeypatch, events):
    from traen.pages import dashboard

    athlete = provision_user("burst-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    assert _serve(athlete, TODAY).cache == "miss"
    counted = _Counted(dashboard.build_today_payload)
    monkeypatch.setattr(dashboard, "build_today_payload", counted)
    make_rebuilder(debounce_s=0.5)
    _boot_settled(events, "today")
    before = data_version(athlete)
    for n in range(5):  # five commits, five notifications
        with use_athlete(athlete), open_session() as s:
            s.execute(text("UPDATE plan_weeks SET notes = :n"), {"n": f"edit {n}"})
    assert data_version(athlete) == before + 5
    _wait_for(lambda: _stored(athlete).get("today", (0,))[0] == before + 5)
    assert counted.calls == 1
    assert [outcome for _page, outcome in _rebuilds(events, "write")] == ["built"]


def test_the_debounce_waits_for_quiet_but_not_past_its_cap():
    clock = [0.0]
    rebuilder = PageRebuilder(debounce_s=1.0, clock=lambda: clock[0])
    athlete = uuid.uuid4()
    for clock[0] in (0.0, 0.5, 1.25):
        rebuilder.note(athlete, "write")
    assert rebuilder._due[athlete].at == 2.25  # one second after the last note
    for clock[0] in (2.0, 3.0, 4.0, 4.5):
        rebuilder.note(athlete, "write")
    assert rebuilder._due[athlete].at == 5.0  # a stream of notes waits no longer than the cap


def test_the_listener_survives_a_dropped_connection(make_rebuilder, events):
    # The athlete opens Today BEFORE the rebuilder starts, as in the tests above. Opened after
    # it, the first write's own notification raced that first view: the worker, due one
    # debounce after the write, could start Today's build between `serve_page` recording the
    # view and taking the build's flight, and the view then met it (`wait`, not `miss`; #698's
    # run, 2026-11-12).
    athlete = provision_user("reconnect-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    assert _serve(athlete, TODAY).cache == "miss"
    rebuilder = make_rebuilder(debounce_s=0.05, backoff_first_s=0.1)
    _boot_settled(events, "today")
    dropped = rebuilder.listener_pid
    with open_session() as s:
        assert s.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": dropped}).scalar_one()
    _wait_for(lambda: rebuilder.listening.is_set() and rebuilder.listener_pid != dropped)
    (failure,) = [e for e in events if e.get("event") == "page_listener.failed"]
    # SEC: the error's type and SQLSTATE only, never its text.
    assert failure["error_type"] in ("AdminShutdown", "OperationalError"), failure
    assert set(failure) <= {"event", "error_type", "sqlstate", "retry_s", "method_name"}
    # The reconnect's sweep (a notification may have been missed) finds Today current.
    _wait_for(lambda: _rebuilds(events, "reconnect") == [("today", "current")])
    _seed_week(athlete, "Tempo run")
    _wait_for(lambda: _stored(athlete).get("today", (0,))[0] == data_version(athlete))
    assert _serve(athlete, TODAY).cache == "hit"


def test_a_payload_counts_for_its_athlete_only_and_a_bad_one_is_dropped(cache_on, events):
    clock = [0.0]
    rebuilder = PageRebuilder(clock=lambda: clock[0])
    for payload in ("not json", '{"athlete_id": "someone"}', '{"version": 3}'):
        rebuilder._on_payload(payload)
    assert rebuilder._due == {}
    bad = [e for e in events if e.get("event") == "page_listener.bad_payload"]
    assert len(bad) == 3 and not any("someone" in json.dumps(e, default=str) for e in bad)
    # A uuid no athlete has opened a page under: due, and nothing is built for it.
    stranger = uuid.uuid4()
    rebuilder._on_payload(json.dumps({"athlete_id": str(stranger), "version": 7, "table": "ignored"}))
    assert list(rebuilder._due) == [stranger]
    clock[0] = 1.0
    assert rebuilder.step() is False
    assert rebuilder._due == {}


def test_the_app_runs_the_rebuilder_only_while_the_cache_is_on(monkeypatch):
    def listeners() -> int:
        with open_session() as s:
            return s.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name = :name AND datname = current_database()"
            ), {"name": LISTENER_APPLICATION}).scalar_one()

    monkeypatch.delenv("BUILD_COMMIT", raising=False)
    with TestClient(build_app()):
        assert listeners() == 0
    monkeypatch.setenv("BUILD_COMMIT", BUILD)
    with TestClient(build_app()):
        _wait_for(lambda: listeners() == 1)
    _wait_for(lambda: listeners() == 0)


# ── one build per key ────────────────────────────────────────────────────────


def test_a_request_waits_for_the_background_build_of_its_page(monkeypatch, events):
    """The tick's refetch: Today misses while the rebuild the tick set off is building it, waits,
    and serves that build (``cache=wait``). One build ran, never two at once."""
    from traen.pages import dashboard

    email = "wait-rebuild@example.com"
    athlete = provision_user(email)
    monkeypatch.setenv("DEV_SUBJECT", email)
    _seed_week(athlete, "Easy run")
    counted = _Counted(dashboard.build_today_payload, hold_first="before")
    monkeypatch.setattr(dashboard, "build_today_payload", counted)
    outcomes, responses = [], []
    with TestClient(build_app()) as client:  # entered with the cache off: no rebuilder of its own
        monkeypatch.setenv("BUILD_COMMIT", BUILD)

        def background():
            with use_athlete(athlete):
                outcomes.append(rebuild_page(TODAY, generated_at=_now()))

        rebuild = threading.Thread(target=background)
        rebuild.start()
        assert counted.entered.wait(30)
        request = threading.Thread(target=lambda: responses.append(client.get("/api/today")))
        request.start()
        _wait_for(lambda: FLIGHTS.waiting() == 1)
        counted.gate.set()
        rebuild.join(30)
        request.join(30)
    (response,) = responses
    assert response.status_code == 200
    assert outcomes == ["built"] and (counted.calls, counted.most) == (1, 1)
    (line,) = [e for e in events if e.get("path") == "/api/today" and str(e.get("event")).startswith("request.")]
    assert line["cache"] == "wait"
    hit = _serve(athlete, TODAY)
    assert hit.cache == "hit"
    waited = response.json()
    assert waited["identity"] == {"email": email}
    assert {k: v for k, v in waited.items() if k not in ("generated_at", "identity")} == {
        k: v for k, v in hit.document.items() if k not in ("generated_at", "identity")}


def test_a_waiter_never_takes_a_build_of_older_data(cache_on, monkeypatch):
    """A write lands while the rebuild is building: the request that then misses waits for it, finds
    it made from older data, and builds its own after it, never beside it."""
    from traen.pages import dashboard

    athlete = provision_user("older-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    counted = _Counted(dashboard.build_calendar_payload, hold_first="after")
    monkeypatch.setattr(dashboard, "build_calendar_payload", counted)
    outcomes, served = [], []

    def background():
        with use_athlete(athlete):
            outcomes.append(rebuild_page(WEEK_28, generated_at=_now()))

    rebuild = threading.Thread(target=background)
    rebuild.start()
    assert counted.entered.wait(30)  # built from "Easy run", not yet stored
    _seed_week(athlete, "Tempo run")
    request = threading.Thread(target=lambda: served.append(_serve(athlete, WEEK_28)))
    request.start()
    _wait_for(lambda: FLIGHTS.waiting() == 1)
    counted.gate.set()
    rebuild.join(30)
    request.join(30)
    (page,) = served
    assert (page.cache, _titles(page)) == ("miss", ["Tempo run"])
    assert outcomes == ["unstored"]  # the write moved the version under it: not kept
    assert (counted.calls, counted.most) == (2, 1)
    assert _serve(athlete, WEEK_28).cache == "hit"


# ── which pages: the 14-day record ───────────────────────────────────────────


def test_only_pages_opened_in_the_last_14_days_are_rebuilt(cache_on, monkeypatch):
    athlete = provision_user("opened-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    with use_athlete(athlete):
        assert pages_to_rebuild() == []  # nothing opened yet
    before = data_version(athlete)
    for request in (STATS, THIS_WEEK, TODAY):
        _serve(athlete, request)
    assert data_version(athlete) == before  # noting a view is not a write a page reads
    with use_athlete(athlete):
        assert pages_to_rebuild() == [TODAY, THIS_WEEK, STATS]  # Today first
    with use_athlete(athlete), open_session() as s:
        s.execute(text("UPDATE page_views SET last_served_at = now() - interval '15 days' WHERE page = 'stats'"))
        s.execute(text("UPDATE page_views SET last_served_at = now() - interval '13 days' WHERE page = 'week'"))
    _serve(athlete, STATS)  # a view within the hour of the last note is not written again
    with use_athlete(athlete):
        assert pages_to_rebuild() == [TODAY, THIS_WEEK]
    _seed_week(athlete, "Tempo run")
    assert rebuild_pages(athlete, "write") == {"today": "built", "week": "built"}
    assert rebuild_pages(athlete, "write") == {"today": "current", "week": "current"}
    monkeypatch.setattr(views, "NOTE_EVERY_S", 0.0)
    _serve(athlete, STATS)
    with use_athlete(athlete):
        assert pages_to_rebuild() == [TODAY, THIS_WEEK, STATS]
    # Another athlete's views are not this one's.
    assert rebuild_pages(provision_user("unopened-rebuild@example.com"), "write") == {}


def test_an_opened_grid_is_rebuilt_ahead_after_the_week_it_widens(cache_on):
    """The default grid (the Calendar's landing on a wide screen) is rebuilt ahead like the Week,
    after it and before Stats, once the athlete has opened it."""
    assert REBUILT == (TODAY, THIS_WEEK, GRID, STATS)
    athlete = provision_user("grid-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    for request in (GRID, THIS_WEEK):
        _serve(athlete, request)
    with use_athlete(athlete):
        assert pages_to_rebuild() == [THIS_WEEK, GRID]
    _seed_week(athlete, "Tempo run")
    assert rebuild_pages(athlete, "write") == {"week": "built", "grid": "built"}
    assert _serve(athlete, GRID).cache == "hit"


def test_nothing_is_rebuilt_while_the_cache_is_off(monkeypatch):
    monkeypatch.delenv("BUILD_COMMIT", raising=False)
    athlete = provision_user("off-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    _serve(athlete, TODAY)
    assert rebuild_pages(athlete, "write") == {}
    with use_athlete(athlete), open_session() as s:
        assert s.execute(text("SELECT count(*) FROM page_views")).scalar_one() == 0
        assert s.execute(text("SELECT count(*) FROM page_cache")).scalar_one() == 0


# ── the batch lock and the sync Job ──────────────────────────────────────────


def test_the_listener_leaves_an_athlete_alone_while_their_batch_is_held(cache_on):
    clock = [0.0]
    rebuilder = PageRebuilder(debounce_s=0.1, defer_s=1.0, clock=lambda: clock[0])
    athlete = provision_user("batch-rebuild@example.com")
    _seed_week(athlete, "Easy run")
    _serve(athlete, TODAY)
    stale = data_version(athlete)
    with athlete_batch(athlete):
        _seed_week(athlete, "Tempo run")
        rebuilder.note(athlete, "write")
        clock[0] = 0.2
        assert rebuilder.step() is False  # mid-batch: put back
        assert _stored(athlete)["today"][0] == stale
    clock[0] = 1.3
    assert rebuilder.step() is True
    assert _stored(athlete)["today"][0] == data_version(athlete)


def test_every_pull_holds_the_athletes_batch(monkeypatch):
    from traen.garmin import service

    athlete = provision_user("pull-batch@example.com")
    held = []
    monkeypatch.setattr(service.store, "get_credentials", lambda s: {
        "token_version": 1, "token": "t", "password": None, "api_key": None,
    })
    monkeypatch.setattr(service, "_pull", lambda creds, days: held.append(
        is_held(athlete_batch_lock_key(current_athlete_id()))) or {})
    with use_athlete(athlete):
        service.sync_current_athlete()
    assert held == [True]
    assert not is_held(athlete_batch_lock_key(athlete))


@pytest.fixture
def job(monkeypatch):
    """``traen sync --all`` as the mirror-sync Job runs it, its pull replaced by one plan write."""
    monkeypatch.setattr("traen.cli.configure_logging", lambda: None)  # keep the events captured
    email = "job-rebuild@example.com"
    athlete = provision_user(email)
    _seed_week(athlete, "Easy run")
    held = []

    def pull(days=None):
        held.append(is_held(athlete_batch_lock_key(current_athlete_id())))
        _seed_week(athlete, "Tempo run")
        return {"new_activities": 1, "transformed": 1, "transform_failed": 0, "wellness_days": 1}

    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", pull)

    def run():
        result = runner.invoke(cli, ["sync", "--all"])
        assert result.exit_code == 0, result.output
        assert held[-1] is True  # the Job's pull and rebuild ran inside the athlete's batch

    return athlete, run


def test_the_sync_job_rebuilds_the_pages_the_web_then_serves_as_hits(job, make_rebuilder, events):
    athlete, run = job
    for request in (TODAY, THIS_WEEK, STATS):
        _serve(athlete, request)
    make_rebuilder(debounce_s=0.05, defer_s=0.1)
    _boot_settled(events, "today", "week", "stats")
    run()
    version = data_version(athlete)
    # Stored by the Job before it let go of the athlete.
    assert {page: v for page, (v, _day) in _stored(athlete).items()} == {"today": version, "week": version,
                                                                          "stats": version}
    assert _rebuilds(events, "sync") == [("today", "built"), ("week", "built"), ("stats", "built")]
    # The web's listener, held off while the Job ran, finds them current and builds nothing.
    _wait_for(lambda: len(_rebuilds(events, "write")) == 3)
    assert sorted(_rebuilds(events, "write")) == [("stats", "current"), ("today", "current"), ("week", "current")]
    assert [_serve(athlete, request).cache for request in (TODAY, THIS_WEEK, STATS)] == ["hit", "hit", "hit"]


def test_a_job_on_another_build_leaves_the_web_to_rebuild_its_own(job, cache_on, monkeypatch):
    """A Job run that began before a deploy keeps its old image: its pages are stored under its own
    build, which the app never serves, and the web's rebuild stores the app's."""
    athlete, run = job
    _serve(athlete, TODAY)
    monkeypatch.setenv("BUILD_COMMIT", "the-previous-deploy")
    run()
    monkeypatch.setenv("BUILD_COMMIT", BUILD)
    clock = [0.0]
    rebuilder = PageRebuilder(debounce_s=0.0, clock=lambda: clock[0])
    rebuilder.note(athlete, "write")
    assert rebuilder.step() is True
    assert _serve(athlete, TODAY).cache == "hit"


# ── midnight ─────────────────────────────────────────────────────────────────


def test_the_midnight_rebuild_fires_at_each_athletes_local_midnight(cache_on):
    copenhagen = provision_user("cph-midnight@example.com")
    new_york = provision_user("ny-midnight@example.com")
    for athlete, zone in ((copenhagen, CPH), (new_york, NEW_YORK)):
        with use_athlete(athlete), open_session() as s:
            set_athlete_timezone(s, zone.key)
        _seed_week(athlete, "Easy run")
    clock = [0.0]
    rebuilder = PageRebuilder(clock=lambda: clock[0])
    evening = dt.datetime(2026, 7, 7, 23, 59, 30, tzinfo=CPH)  # 17:59:30 in New York
    with time_machine.travel(evening, tick=False):
        for athlete in (copenhagen, new_york):
            _serve(athlete, TODAY)
        rebuilder._check_clock(force=True)  # the first look only notes each athlete's day
        assert rebuilder.step() is False
    with time_machine.travel(evening + dt.timedelta(minutes=1), tick=False):
        rebuilder._check_clock(force=True)
        assert rebuilder.step() is True  # Copenhagen's new day
        assert rebuilder.step() is False  # New York's day has not moved
    assert (_stored(copenhagen)["today"][1], _stored(new_york)["today"][1]) == (dt.date(2026, 7, 8),
                                                                                dt.date(2026, 7, 7))
    with time_machine.travel(dt.datetime(2026, 7, 8, 0, 0, 30, tzinfo=NEW_YORK), tick=False):
        rebuilder._check_clock(force=True)
        assert rebuilder.step() is True
        assert _serve(new_york, TODAY).cache == "hit"
    assert _stored(new_york)["today"][1] == dt.date(2026, 7, 8)
