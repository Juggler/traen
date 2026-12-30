"""The page cache serves a stored page only while it is what a fresh build would be (WP21).

Each page is requested three ways on one athlete: with the cache off (the fresh build), then twice
with it on (the miss that stores, then the hit). The three bodies are equal but for
``generated_at``, which is stamped when served. Around that: the key (another athlete, another
build, another day), the version (a write, a write landing mid-build) and the build watch (a
database error during a build).
"""

from __future__ import annotations

import datetime as dt
import importlib
import re
import uuid

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.traen.activity_fixtures import add_activity
from tests.traen.e2e import gallery_seed
from tests.traen.pages.conftest import BUILD, data_version, stored_pages
from tests.traen.plan_seed import seed_week
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.pages.cache import PageName, PageRequest, serve_page

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

GALLERY = "gallery-cache@example.com"


def _request_line(events: list[dict], path: str) -> dict:
    (line,) = [e for e in events if e.get("path") == path and str(e.get("event", "")).startswith("request.")]
    events.clear()
    return line


def _unstamped(document: dict) -> dict:
    return {key: value for key, value in document.items() if key != "generated_at"}


@pytest.fixture
def gallery(monkeypatch):
    """The screen gallery's athlete, every state seeded: a plan, device and manual activities with
    streams and splits, thresholds, wellness, a check-in and the Stats evidence."""
    gallery_seed.seed_gallery_athlete(GALLERY, week_states=True, fixed_weeks=True, stats=True)
    monkeypatch.setenv("DEV_SUBJECT", GALLERY)
    with TestClient(build_app()) as client:
        yield client


def test_every_page_from_the_store_equals_a_fresh_build(gallery, monkeypatch, events):
    client = gallery
    today = client.get("/api/today").json()
    sessions = [s["id"] for w in today["plan"]["weeks"] for s in w["sessions"]]
    activities = [a["key"] for a in client.get("/api/activities?limit=300").json()["activities"]]
    weeks = client.get("/api/plan/weeks").json()["available_weeks"]
    urls = [
        "/api/today", "/api/snapshot", "/api/plan", "/api/plan/weeks",
        f"/api/plan/weeks?weeks={weeks[0]}&weeks={weeks[-1]}",
        "/api/plan/grid", f"/api/plan/grid?week={weeks[0]}", "/api/effort-ask", "/api/strength",
        *[f"/api/plan/sessions/{sid}" for sid in sessions[:4]],
        # The board's device activities (streams, peaks, splits, a matched session) and a manual one.
        *[f"/api/activity/{key}" for key in activities[:4]],
        f"/api/activity/{next(key for key in activities if key.startswith('man_'))}",
    ]
    fresh = {url: client.get(url).json() for url in urls}
    events.clear()

    monkeypatch.setenv("BUILD_COMMIT", BUILD)
    for url in urls:
        path = url.split("?")[0]
        missed = client.get(url)
        assert missed.status_code == 200, (url, missed.text)
        assert _request_line(events, path)["cache"] == "miss", url
        hit = client.get(url)
        assert hit.status_code == 200, (url, hit.text)
        assert _request_line(events, path)["cache"] == "hit", url
        assert _unstamped(hit.json()) == _unstamped(missed.json()) == _unstamped(fresh[url]), url
        if "generated_at" in fresh[url]:
            # Stamped when served: the hit says when it was read, not when it was built.
            assert dt.datetime.fromisoformat(hit.json()["generated_at"]) > dt.datetime.fromisoformat(
                missed.json()["generated_at"])
    # Today's identity is the requester's, added to the stored page as it is served.
    assert client.get("/api/today").json()["identity"] == {"email": GALLERY}
    athlete = provision_user(GALLERY)
    assert {page for page, *_ in stored_pages(athlete)} == {p.value for p in PageName}


# ── a small athlete for the key and the version ─────────────────────────────


def _week_yaml(iso_week: str, title: str) -> str:
    return f"""\
iso_week: "{iso_week}"
sessions:
  - id: s_{uuid.uuid4().hex[:10]}
    day: tue
    sport: run
    title: "{title}"
    purpose: easy aerobic run
    prescription:
      description: easy
      general_info:
        title: "{title}"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""


def _seed_week(athlete_id, title: str, iso_week: str = "2026-W28") -> None:
    with use_athlete(athlete_id):
        seed_week(_week_yaml(iso_week, title), author="test", reason="seed")


WEEK = PageRequest(page=PageName.WEEK, weeks=("2026-W28",))


def _serve(athlete_id, request: PageRequest = WEEK):
    with use_athlete(athlete_id):
        return serve_page(request, generated_at=dt.datetime.now(dt.timezone.utc))


def _titles(served) -> list[str]:
    return [s["title"] for w in served.document["weeks"] for s in w["sessions"]]


def test_two_athletes_never_share_a_stored_page(cache_on):
    alice, bob = provision_user("alice-cache@example.com"), provision_user("bob-cache@example.com")
    _seed_week(alice, "Alice's run")
    _seed_week(bob, "Bob's run")
    # The same page, parameters, day, zone, build and data version: only the athlete differs.
    assert data_version(alice) == data_version(bob)
    assert (_serve(alice).cache, _serve(alice).cache) == ("miss", "hit")
    bobs = _serve(bob)
    assert (bobs.cache, _titles(bobs)) == ("miss", ["Bob's run"])
    assert (_serve(bob).cache, _titles(_serve(bob)), _titles(_serve(alice))) == ("hit", ["Bob's run"], ["Alice's run"])
    assert len(stored_pages(alice)) == len(stored_pages(bob)) == 1


def test_a_write_makes_the_stored_page_stale(cache_on):
    athlete = provision_user("write-cache@example.com")
    _seed_week(athlete, "Easy run")
    assert [_serve(athlete).cache for _ in range(2)] == ["miss", "hit"]
    before = data_version(athlete)
    _seed_week(athlete, "Tempo run")  # the plan is rewritten: one transaction, one bump
    assert data_version(athlete) == before + 1
    served = _serve(athlete)
    assert (served.cache, _titles(served)) == ("miss", ["Tempo run"])
    assert _serve(athlete).cache == "hit"
    # The superseded row went when the new one was stored: one row per page and parameters.
    assert [(page, version) for page, _params, version, _build in stored_pages(athlete)] == [
        ("week", before + 1)]


def test_the_grid_is_a_page_of_its_own_beside_the_week(cache_on):
    """The grid is stored under its own name, one row per focus week: never served as the Week page
    of the same parameters, nor one focus week's grid as another's."""
    athlete = provision_user("grid-cache@example.com")
    _seed_week(athlete, "Easy run")
    focused, default = PageRequest(page=PageName.GRID, weeks=("2026-W28",)), PageRequest(page=PageName.GRID)
    assert [_serve(athlete, request).cache for request in (WEEK, focused, focused, default)] == [
        "miss", "miss", "hit", "miss"]
    assert [(page, params) for page, params, _version, _build in stored_pages(athlete)] == [
        ("grid", focused.params()), ("grid", default.params()), ("week", WEEK.params())]
    grid = _serve(athlete, focused).document
    assert [w["iso_week"] for w in grid["weeks"]] == ["2026-W27", "2026-W28", "2026-W29", "2026-W30"]
    assert [s["title"] for s in grid["weeks"][1]["sessions"]] == ["Easy run"]


def test_another_build_misses_and_the_old_builds_rows_go(cache_on, monkeypatch):
    athlete = provision_user("build-cache@example.com")
    _seed_week(athlete, "Easy run")
    today = PageRequest(page=PageName.TODAY)
    assert [_serve(athlete).cache, _serve(athlete, today).cache, _serve(athlete).cache] == ["miss", "miss", "hit"]
    monkeypatch.setenv("BUILD_COMMIT", "the-next-deploy")
    assert [_serve(athlete).cache, _serve(athlete).cache] == ["miss", "hit"]
    assert [(page, build) for page, _params, _version, build in stored_pages(athlete)] == [
        ("week", "the-next-deploy")]


def test_the_next_day_misses(cache_on):
    athlete = provision_user("day-cache@example.com")
    _seed_week(athlete, "Easy run")
    today = PageRequest(page=PageName.TODAY)
    with time_machine.travel(dt.datetime(2026, 7, 7, 12, tzinfo=dt.timezone.utc), tick=False):
        assert [_serve(athlete, today).cache, _serve(athlete, today).cache] == ["miss", "hit"]
    with time_machine.travel(dt.datetime(2026, 7, 8, 12, tzinfo=dt.timezone.utc), tick=False):
        served = _serve(athlete, today)
        assert served.cache == "miss"
        assert _serve(athlete, today).cache == "hit"


def test_a_page_built_across_a_write_is_served_but_not_stored(cache_on, monkeypatch):
    """The compare-and-set: the version is read before the page's data, and a write that commits
    while the page builds leaves the store as it was."""
    from traen.pages import dashboard

    athlete = provision_user("race-cache@example.com")
    _seed_week(athlete, "Easy run")
    real = dashboard.build_calendar_payload
    writes = {"n": 0}

    def build_then_write(session, **kwargs):
        page = real(session, **kwargs)
        if writes["n"] == 0:
            writes["n"] += 1
            with use_athlete(athlete), open_session() as other:
                other.execute(text("UPDATE plan_weeks SET notes = 'landed mid-build'"))
        return page

    monkeypatch.setattr(dashboard, "build_calendar_payload", build_then_write)
    before = data_version(athlete)
    assert _serve(athlete).cache == "miss"
    assert data_version(athlete) == before + 1
    assert stored_pages(athlete) == []
    assert [_serve(athlete).cache, _serve(athlete).cache] == ["miss", "hit"]


def test_a_build_the_database_failed_during_is_served_but_not_stored(cache_on, monkeypatch, events):
    """A builder that swallows a failed read still serves a page; the page is not kept."""
    from sqlalchemy.exc import DBAPIError

    from traen.pages import dashboard

    athlete = provision_user("degraded-cache@example.com")
    _seed_week(athlete, "Easy run")
    real = dashboard.build_calendar_payload

    def swallowing(session, **kwargs):
        try:
            with session.begin_nested():
                session.execute(text("SELECT 1 / 0"))
        except DBAPIError:
            pass  # a fail-soft read, as the builders have
        return real(session, **kwargs)

    monkeypatch.setattr(dashboard, "build_calendar_payload", swallowing)
    first = _serve(athlete)
    assert (first.cache, _titles(first)) == ("miss", ["Easy run"])
    assert stored_pages(athlete) == []
    assert any(e.get("event") == "page_cache.not_stored" for e in events)
    assert _serve(athlete).cache == "miss"


def test_a_rebuild_after_a_write_leaves_the_page_stored(cache_on):
    """``rebuild_page``, the seam a rebuild outside a request uses (WP22): after a write it stores
    the page fresh, so the next view is a hit on the new data; a page already current is left."""
    from traen.pages.cache import rebuild_page

    athlete = provision_user("rebuild-cache@example.com")
    _seed_week(athlete, "Easy run")
    assert _serve(athlete).cache == "miss"
    _seed_week(athlete, "Tempo run")
    now = dt.datetime.now(dt.timezone.utc)
    with use_athlete(athlete):
        assert [rebuild_page(WEEK, generated_at=now), rebuild_page(WEEK, generated_at=now)] == ["built", "current"]
    served = _serve(athlete)
    assert (served.cache, _titles(served)) == ("hit", ["Tempo run"])


def test_a_missing_page_is_not_stored(cache_on):
    athlete = provision_user("missing-cache@example.com")
    gone = PageRequest(page=PageName.ACTIVITY, activity_key="no-such-activity")
    assert [(s.document, s.cache) for s in (_serve(athlete, gone), _serve(athlete, gone))] == [
        (None, "miss"), (None, "miss")]
    assert stored_pages(athlete) == []


def test_without_a_build_the_cache_is_off(monkeypatch):
    monkeypatch.delenv("BUILD_COMMIT", raising=False)
    athlete = provision_user("off-cache@example.com")
    _seed_week(athlete, "Easy run")
    assert [_serve(athlete).cache, _serve(athlete).cache] == [None, None]
    assert stored_pages(athlete) == []


def test_the_request_line_says_hit_or_miss_and_nothing_while_off(monkeypatch, events):
    athlete = provision_user("line-cache@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "line-cache@example.com")
    _seed_week(athlete, "Easy run")
    with TestClient(build_app()) as client:
        client.get("/api/plan/weeks")
        assert "cache" not in _request_line(events, "/api/plan/weeks")
        monkeypatch.setenv("BUILD_COMMIT", BUILD)
        client.get("/api/plan/weeks")
        assert _request_line(events, "/api/plan/weeks")["cache"] == "miss"
        client.get("/api/plan/weeks")
        line = _request_line(events, "/api/plan/weeks")
        assert line["cache"] == "hit" and line["calendar_build_count"] == 1
        # Not a cached page: no field.
        client.get("/api/activities")
        assert "cache" not in _request_line(events, "/api/activities")


# ── a failure a builder swallows: served, logged, never stored ──────────────


def _done_run(athlete_id, day: dt.date, key: str = "done-run") -> None:
    """A run on ``day``, the seeded session's: the week summary matches it (same day and sport)."""
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime.combine(day, dt.time(12)), minutes=40, key=key, title="Easy run", distance_km=8.0)


def _statuses(page: PageName, document: dict) -> list[str]:
    if page is PageName.SESSION:
        return [document["status"]]
    weeks = document["plan"]["weeks"] if page is PageName.TODAY else document.get("weeks", [])
    return [s["status"] for w in weeks for s in w["sessions"]]


@pytest.mark.parametrize(("page", "module", "name"), [
    (PageName.WEEK, "traen.pages.dashboard.plan_view", "build_week_execution_report"),
    (PageName.TODAY, "traen.pages.dashboard.plan_view", "build_week_execution_report"),
    (PageName.SESSION, "traen.pages.dashboard.plan_view", "build_matched_session_report"),
    (PageName.STATS, "traen.pages.dashboard.stats_plan", "build_week_execution_report"),
    (PageName.ACTIVITY, "traen.analytics.session_analysis.subject", "load_subject"),
    (PageName.WEEK, "traen.pages.dashboard.plan_view", "build_threshold_dict"),
    (PageName.STATS, "traen.pages.dashboard.item_measures", "Thresholds._load"),
    (PageName.STATS, "traen.pages.dashboard.profile", "_load_anchors"),
    (PageName.STATS, "traen.pages.dashboard.progress", "_state"),
    (PageName.STATS, "traen.pages.dashboard.stats_context", "day_inputs"),
])
def test_a_page_whose_report_raises_is_served_logged_and_stored(cache_on, monkeypatch, events, page, module, name):
    """A Python exception a builder swallows is logged with its type and traceback, and its fallback
    page (an unexecuted week, relative targets, no report) is stored: under the same key it would
    raise again. A session the week's summary saw done still reads done."""
    athlete = provision_user(f"swallowed-{page.value}-{name}@example.com".lower())
    week = _week_yaml("2026-W28", "Easy run")
    with use_athlete(athlete):
        seed_week(week, author="test", reason="seed")
        if name == "Thresholds._load":
            # A goal measured by a threshold: the Profile reads today's thresholds for it.
            from tests.traen.plan_items.examples import MINIMAL
            from tests.traen.plan_items.seed import seed_item

            with open_session() as s:
                seed_item(s, "i_goalthresh01", {**MINIMAL["goal"], "measures": [
                    {"measure": "threshold", "anchor": "ftp"}]})
    _done_run(athlete, dt.date(2026, 7, 7))

    def boom(*_args, **_kwargs):
        raise RuntimeError("made-up report failure")

    owner, _, attribute = name.rpartition(".")
    target = importlib.import_module(module)
    monkeypatch.setattr(getattr(target, owner) if owner else target, attribute, boom)
    request = PageRequest(page=page, session_id=re.search(r"id: (s_\w+)", week).group(1),
                          activity_key="done-run")
    with time_machine.travel(dt.datetime(2026, 7, 9, 12, tzinfo=dt.timezone.utc), tick=False):
        served = _serve(athlete, request)
        assert (served.document is not None, served.cache) == (True, "miss")
        assert "missed" not in _statuses(page, served.document)
        (warning,) = [e for e in events if e.get("error_type") == "RuntimeError"]
        assert warning["method_name"] == "warning" and isinstance(warning["exc_info"], RuntimeError)
        assert [stored[0] for stored in stored_pages(athlete)] == [page.value]
        assert _serve(athlete, request).cache == "hit"


def test_an_activity_page_whose_segment_map_hits_a_database_error_surfaces_that_error(cache_on, monkeypatch):
    """A database error inside the segment map's read surfaces as itself, as on every page, and nothing is
    stored. Swallowed, it left the transaction aborted and a run's shoe read failed in its place."""
    import psycopg
    from sqlalchemy.exc import DBAPIError

    from traen.analytics.session_analysis import subject

    athlete = provision_user("swallowed-db-activity@example.com")
    _seed_week(athlete, "Easy run")
    _done_run(athlete, dt.date(2026, 7, 7))

    def failing_read(session, *_args, **_kwargs):
        session.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr(subject, "load_subject", failing_read)
    with pytest.raises(DBAPIError) as failure:
        _serve(athlete, PageRequest(page=PageName.ACTIVITY, activity_key="done-run"))
    assert isinstance(failure.value.orig, psycopg.errors.DivisionByZero)
    assert stored_pages(athlete) == []
