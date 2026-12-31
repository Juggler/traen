"""Round-trip ceilings for the two reads that make the dashboard slow.

`/api/snapshot` and `/api/inbox` were the whole of the dashboard's latency —
17.4 s and 13.7 s cold, 10.3 s and 7.4 s warm, measured on production
2026-09-01 (b5ff3d60:wiki/overall-project/app-performance.md). Both had been optimised
before (#154, #163) and both had regressed by the time anyone looked, because
nothing was watching: there was no performance check in this harness and no
latency budget anywhere. The inbox went in the final-design cleanup; the
check-ins it carried come with `/api/state`, whose per-question slope is
pinned below.

**Why round trips and not milliseconds here.** Counts deterministically catch
added queries; CPU work has separate history/protocol/window regressions. Neither
proves the production latency budget. The capture-file checker evaluates actual
request telemetry against operations.md; runner wall time stays outside this gate.

**What each test is for.** Two shapes, and the difference matters:

- A CEILING catches a change that adds a fixed batch of new reads.
- A SLOPE catches the failure mode that has actually bitten twice: a per-item
  query. A ceiling measured on a near-empty test athlete cannot see one — which
  is precisely how a request measured at 67 queries locally was doing 385 on an
  athlete with real data.

The numbers below were measured on 2026-09-04 against the seeded shapes here.
They are a ledger of where this stands, deliberately set close to the observed
count: a ceiling with generous headroom is a ceiling that never fires.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions import store as interactions_store

EMAIL = "dev@example.com"

# Measured 2026-09-04: snapshot 32 with 90 and 180 activities. No headroom: a
# new batch needs a measured explanation and a budget re-check. (The inbox's own
# ceiling and its re-measurements went with /api/inbox in the final-design cleanup.)
#
# Snapshot re-measured 2026-09-06 at 31, one BELOW the previous ceiling, and the
# explanation is one read that stopped happening. #282 made
# `zones_view.normalise_as_of` the only place a threshold horizon is computed;
# `analytics/dashboard/tables.py` had been building its own
# `combine(as_of, time.max)`, which no longer matched what every other consumer's
# `(sport, as_of)` memo key held, so the pipeline ran twice inside one snapshot.
# It now runs once. Lowered rather than left with headroom, per the paragraph
# above: a ceiling nothing can reach is a ceiling that never fires.
#
# Snapshot re-measured 2026-09-29 at 29, two BELOW the ceiling, across the Stats
# first cut (b5ff3d60:wiki/overall-project/project-goal/ideas/stats-visuals-redesign.md §10).
# The batches it retired and added, in this file's seeded shape (activities, no plan):
# - Out: the bike power buckets and rolling output trend (the selection pipeline
#   run per period), the four compliance views, the weekly-hours plan read,
#   the thresholds table and step, and two 12-week duration curves.
# - In, measured by attributing each statement to its builder:
#   - the threshold history's one candidate read (3 statements; with no evidence
#     nothing is replayed);
#   - the best-efforts curves for three periods and two sports (6 statements;
#     the all-time pair is memoised and shared with the personal-bests table).
# - Changes that kept the rest flat:
#   - the intensity view bands time in zone with the dose model's own helpers
#     on the activities already loaded, instead of preloading the dose's six
#     stores;
#   - the pipeline no longer scans for a provisional LTHR that nobody requested;
#   - under a request memo, one whole-table candidate read serves every
#     replayed date.
# Lowered to the measure, per the paragraphs above.
#
# Snapshot re-measured 2026-11-01 at 19, ten BELOW the ceiling, across the Stats rework
# (WORKLOG WP10), attributing each statement. Out with the 23 cards that went: the weekly
# monotony history, the benchmarks, the elevation, cadence and per-sport splits, the wellness
# view's second read and the weight read. In: nothing; the aerobic card reads the activities
# and wellness rows already loaded. The 19, in this seeded shape (activities, no plan): six
# scope and identity reads, one wellness load, one activity load, the plan's weeks and its
# macro, the threshold candidates, two activity projections, four duration curves and the
# personal bests' activity keys.
#
# Snapshot re-measured 2026-11-05 at 18, one BELOW the ceiling (WORKLOG WP19): the two
# activity projections were the protocol links of each sport, and under the request memo
# both sports' links are now one read. Lowered to the measure.
#
# Snapshot re-measured 2026-11-08 at 19, one ABOVE (WP24, within its two): the first reading at
# all of each ranged wellness metric, one MIN(date) read, so a body or aerobic card offers a long
# range where its history truly reaches the start, not only where its window's first night does.
# Best efforts' four ranges cost nothing more (one read a sport, as its 12 weeks did).
#
# Snapshot re-measured 2026-11-17 at 20, one ABOVE (WP45 PR 2): Profile's Shoes card reads the
# athlete's shoes, one SELECT. With none, as in this seeded shape, nothing more is read
# (`traen.shoes.views.shoes_card`); with shoes, `store.list_shoes` adds its run and session reads.
#
# Snapshot re-measured 2026-11-21 at 22, two ABOVE (plan-store package 3, PR C): the Profile is
# built without the old season profile too, as this seeded shape has none, so it now reads the
# athletes row (name, sex) and its threshold anchors, the reads a season profile always cost.
#
# Snapshot re-measured 2026-12-05 at 23, one ABOVE (D217): Long sessions' bars open the activity each
# stands for, so the card reads the provider keys of the weeks' longest and farthest runs and rides it
# draws, one SELECT of two light columns (none with no run or ride in its range).
#
# Snapshot re-measured 2026-12-09 at 25, two ABOVE (D221): the body cards leave a recorded illness's
# days out of their 28-day references, so they read the role's grant on the plan store (a fenced role
# leaves illness out rather than abort the transaction) and then the illness episodes.
#
# Snapshot re-measured 2026-12-20 at 26, one ABOVE (D304): the Coach cost card is read as the snapshot is
# served, one SELECT of the chat's ledger rows summed by day; an athlete with coach spend adds the thread's
# cap, one more (`traen.app.coach_cost`). The seeded shape here has none.
#
# Snapshot re-measured 2026-12-25 at 28, two ABOVE (D317): the Rep max card reads the strength logs and the
# typed maxes, one SELECT each.
#
# Snapshot re-measured 2026-12-27 at 29, one ABOVE (D318): the AI estimate cards read the estimates, one SELECT; an
# athlete who has some adds their all-out efforts, read once per sport. The seeded shape here has none.
#
# Snapshot re-measured 2026-12-30 at 30, one ABOVE: the Profile shows the goals, one SELECT of the goal items, the
# dropped ones that can be brought back with them. An athlete with goals adds one read of their revisions, however
# many there are (who changed each last, and its measures' stamps). The seeded shape here has no goal.
SNAPSHOT_CEILING = 30

# Answer reads are batched by cadence. Once a cadence is represented, more
# due questions must add ZERO statements (daily by date, others latest-created).
MAX_QUERIES_PER_QUESTION = 0.0


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user(EMAIL)
    monkeypatch.setenv("DEV_SUBJECT", EMAIL)
    return aid


def _seed_activities(athlete_id, n: int, offset: int = 0) -> None:
    """`n` days of alternating run/bike, the shape compute-on-read walks.

    `offset` keeps a second batch from colliding on the provider-id uniqueness
    constraint (and from landing on the same days as the first)."""
    with use_athlete(athlete_id), open_session() as s:
        for i in range(offset, offset + n):
            add_activity(s, dt.datetime.now(dt.UTC) - dt.timedelta(days=i), minutes=50, key=f"g-rt-{i}",
                         sport=SportType.RUN if i % 2 else SportType.BIKE, distance_km=9.0, load_score=60.0)


def _seed_questions(athlete_id, n: int, offset: int = 0) -> None:
    """`n` due questions, seeded alone. `offset` keeps a second batch distinct."""
    for i in range(offset, offset + n):
        with use_subject(EMAIL), use_athlete(athlete_id), open_session() as s:
            interactions_store.create_question(
                s, f"How did the calf feel after session {i} (0-10)?", "scale_0_10",
                dt.date.today().isoformat(), "2099-12-31", "daily",
            )


def _round_trips(client, url: str) -> int:
    """Statements executed while serving one request.

    Listens on the Engine CLASS, not an instance: the app opens its own engine
    through `get_engine()` and a test holding a different handle would count
    nothing (`before_cursor_execute`, the seam a statement count listens on).
    """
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


def test_snapshot_stays_under_its_round_trip_ceiling(athlete):
    _seed_activities(athlete, 90)
    with TestClient(build_app()) as client:
        assert _round_trips(client, "/api/snapshot") <= SNAPSHOT_CEILING


def test_snapshot_does_not_read_per_activity(athlete):
    """The invariant #154 bought and this pins: compute-on-read batches its reads,
    so three months of training costs the same round trips as ten days. Losing it
    is how the endpoint silently gets slower as an athlete accumulates data —
    "the count scales with the athlete's data, so it grows on its own between
    fixes" (the app-performance brief, root cause C: b5ff3d60:wiki/overall-project/app-performance.md)."""
    _seed_activities(athlete, 10)
    with TestClient(build_app()) as client:
        few = _round_trips(client, "/api/snapshot")
    _seed_activities(athlete, 80, offset=10)  # 90 total
    with TestClient(build_app()) as client:
        many = _round_trips(client, "/api/snapshot")
    assert many == few, f"snapshot scales with activity volume: {few} → {many}"


def test_state_per_question_cost_does_not_grow(athlete):
    """Answer reads are batched: adding check-ins must add no statements to the dashboard
    state that carries them (it once rode `/api/inbox`, which read the same store)."""
    state = f"/api/state?date={dt.date.today().isoformat()}"
    _seed_questions(athlete, 5)
    with TestClient(build_app()) as client:
        small = _round_trips(client, state)
    _seed_questions(athlete, 15, offset=5)  # 20 total
    with TestClient(build_app()) as client:
        large = _round_trips(client, state)

    added = 20 - 5
    per_question = (large - small) / added
    assert per_question <= MAX_QUERIES_PER_QUESTION, (
        f"/api/state got more expensive per question: {small} → {large} queries "
        f"over {added} added questions ({per_question:.2f}/question)"
    )


def test_batched_answers_preserve_cadence_and_tenant(athlete):
    from traen.db.interactions_models import Answer, Question

    other = provision_user("other@example.com")
    today = dt.date.today().isoformat()
    for aid, prefix in ((athlete, "a"), (other, "b")):
        with use_athlete(aid), open_session() as s:
            for suffix, cadence in (("daily", "daily"), ("once", "once"), ("empty", "daily")):
                s.add(Question(
                    id=f"q_{prefix}_{suffix}", prompt=suffix, kind="text", cadence=cadence,
                    active_from="2000-01-01", active_to="2099-12-31", created_at="2026-01-01",
                ))
            s.flush()
            for suffix in ("daily", "once"):
                s.add_all([
                    Answer(question_id=f"q_{prefix}_{suffix}", answer_date=today,
                           value=f"{prefix}-today", created_at="2026-01-01"),
                    # A correction for an older date is the newest answer by creation time.
                    Answer(question_id=f"q_{prefix}_{suffix}", answer_date="1999-01-01",
                           value=f"{prefix}-latest", created_at="2026-02-01"),
                ])
    for aid, prefix in ((athlete, "a"), (other, "b")):
        with use_athlete(aid), open_session() as s:
            answers = {q["id"]: q["answer"] for q in interactions_store.get_state(s, today)["due_questions"]}
        # An older one-off is asked on no day (traen.interactions.schedule), so Today leaves it out;
        # a daily check-in carries the day's answer, never an older one's.
        assert answers == {
            f"q_{prefix}_daily": f"{prefix}-today",
            f"q_{prefix}_empty": None,
        }



def _seed_week(athlete_id, day: dt.date, session_id: str) -> None:
    """One easy run in `day`'s ISO week, through the plan's own write path."""
    from tests.traen.e2e.conftest import week_yaml_for

    with use_athlete(athlete_id):
        seed_week(week_yaml_for(day, title="Round-trip ride", session_id=session_id),
                  author="test", reason="round-trip seed")


def test_today_does_not_read_per_stored_week(athlete):
    """The app's first paint must not read per stored plan week: history grows every
    week, and a per-week read would bring the cost back one round trip at a time.

    This pins round trips only. A whole-history batch can remain flat while parsing
    more rows, so the separate Today summary and bounded-materialization tests also
    guard the work performed, not merely the number of statements."""
    from traen.timezone import athlete_today

    _seed_activities(athlete, 30)
    with use_athlete(athlete):
        today = athlete_today()
    _seed_week(athlete, today, "s_7d0da70001")
    with TestClient(build_app()) as client:
        few = _round_trips(client, "/api/today")
    for n in range(6):
        _seed_week(athlete, today - dt.timedelta(weeks=5 + n), f"s_7d0da7010{n}")
    with TestClient(build_app()) as client:
        many = _round_trips(client, "/api/today")
    assert many == few, f"/api/today scales with stored plan weeks: {few} → {many}"
