"""One read per request for threshold evidence (WP19).

A page reads the selection pipeline on several days: today's targets, each matched session's
own day, each day the threshold history replays. Each read used to fetch its own stored
candidates, protocol tests and provisional-LTHR pool, per sport and per day; now a page primes
every day it needs (``candidates.prime_threshold_reads``) and each test's evidence is read once
per request. These tests hold that to what it must never change and to what it buys, on an
athlete whose every page reads threshold evidence on many days
(``tests/traen/threshold_pages_fixtures.py``):

- every page's JSON is the same with and without the request memo;
- a page's statements do not grow with its own days or its replay days (a slope; the ceilings
  below are a ledger of where it stands);
- each protocol test's stream is read at most once per request.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import uuid

import pytest
import time_machine
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import undefer

from tests.traen import threshold_pages_fixtures as fx
from traen.analytics.threshold_state.candidates import (
    derive_provisional_lthr_candidates,
    derive_workout_candidates,
    stored_candidates_for_sport,
)
from traen.analytics.zones_view import normalise_as_of
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, ActivityStream, AnchorId, AnchorSport, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.memo import analytics_memo, bounded_reads
from traen.pages.dashboard import (
    build_calendar_payload,
    build_dashboard_snapshot,
    build_session_payload,
    build_today_payload,
)
from traen.timezone import athlete_today


def _activity_page(db, key: str):
    """The activity page as its route builds it (``rest.activity_detail``)."""
    from traen.analytics.efficiency import internal_load
    from traen.analytics.execution import build_activity_execution_report
    from traen.interactions.session_report import report_view, reports_by_raw_id
    from traen.pages.dashboard.activity_detail import build_activity_detail_payload

    activity = db.execute(select(ActivityResult).join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
                          .where(RawActivity.provider_activity_id == key)).scalars().one()
    stream_row = db.execute(select(ActivityStream).where(ActivityStream.activity_result_id == activity.id)
                            .options(undefer(ActivityStream.payload))).scalar_one_or_none()
    peaks = list(db.execute(select(PeakEffort).where(PeakEffort.activity_result_id == activity.id)).scalars())
    stored = reports_by_raw_id(db, [activity.raw_activity_id]).get(activity.raw_activity_id)
    return build_activity_detail_payload(
        activity, key=key, stream_row=stream_row, peaks=peaks,
        report=build_activity_execution_report(db, activity, as_of=athlete_today()),
        session_report=report_view(key, stored, activity.duration_minutes) if stored else None,
        internal_load=internal_load(activity, stored), raw_row=db.get(RawActivity, activity.raw_activity_id),
    )


#: Each page as its route builds it: (bounded reads, as the activity route enters them; build).
PAGES = {
    "today": (False, lambda db: build_today_payload(db, as_of=fx.TODAY, generated_at=fx.NOW)),
    "week": (False, lambda db: build_calendar_payload(db, as_of=fx.TODAY, iso_weeks=["2026-W26", fx.CURRENT_WEEK])),
    "session_run_test": (False, lambda db: build_session_payload(db, as_of=fx.TODAY, session_id=fx.RUN_TEST_SESSION)),
    "session_w26": (False, lambda db: build_session_payload(db, as_of=fx.TODAY, session_id=fx.W26_RUN_SESSION)),
    "activity_run_test": (True, lambda db: _activity_page(db, fx.RUN_TEST_KEY)),
    "activity_ftp": (True, lambda db: _activity_page(db, fx.FTP_IN_WINDOW_KEY)),
    "stats": (False, lambda db: build_dashboard_snapshot(db, as_of=fx.TODAY, generated_at=fx.NOW)),
}


def _build(page: str, *, memo: bool) -> tuple[dict, list[tuple[str, object]]]:
    """One page's JSON and the statements it ran, with the route's request memo or none."""
    bounded, build = PAGES[page]
    statements: list[tuple[str, object]] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append((statement, parameters))

    with contextlib.ExitStack() as scope:
        scope.enter_context(use_athlete(DEFAULT_ATHLETE_ID))
        if memo:
            scope.enter_context(analytics_memo())
            if bounded:
                scope.enter_context(bounded_reads())
        db = scope.enter_context(open_session())
        event.listen(Engine, "before_cursor_execute", record)
        try:
            payload = build(db)
        finally:
            event.remove(Engine, "before_cursor_execute", record)
    return payload.model_dump(mode="json"), statements


def test_the_fixture_holds_every_kind_of_threshold_evidence(seed_coach_db):
    """What the other tests rest on: without this the parity below could pass on an athlete
    with nothing to select."""
    fx.seed(seed_coach_db)
    today = normalise_as_of(fx.TODAY)
    with time_machine.travel(fx.NOW, tick=False), use_athlete(DEFAULT_ATHLETE_ID), open_session() as db:
        bike = derive_workout_candidates(db, AnchorSport.CYCLING, today)
        run = derive_workout_candidates(db, AnchorSport.RUNNING, today)
        replayed = derive_workout_candidates(db, AnchorSport.CYCLING, normalise_as_of(dt.date(2026, 3, 1)))
        stored = stored_candidates_for_sport(db, AnchorSport.CYCLING, today)
        lthr = {sport: derive_provisional_lthr_candidates(db, sport, today, stored_anchor_ids=frozenset())
                for sport in (AnchorSport.CYCLING, AnchorSport.RUNNING)}
    # In today's window: the 2026-06-10 test, beside the FTP declared that day; the flagged
    # 2026-06-24 test refused; the 2026-02-04 test outside it, inside 2026-03-01's.
    assert [c.evidence_ref["activity_id"] for c in bike] == [str(fx.activity_id(fx.FTP_IN_WINDOW_KEY))]
    assert dt.date(2026, 6, 10) in {c.source_date for c in stored if c.anchor_id == AnchorId.FTP}
    assert [c.source_date for c in replayed] == [dt.date(2026, 2, 4)]
    # Admitted by the athlete's record alone.
    assert [c.evidence_ref["activity_id"] for c in run] == [str(fx.activity_id(fx.RUN_TEST_KEY))]
    # No stored LTHR: each HR sport's provisional one is read out of ordinary sessions.
    assert not {c.anchor_id for c in stored} & {AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING}
    assert all(len(found) == 1 for found in lthr.values())


@pytest.mark.parametrize("page", list(PAGES))
def test_every_page_reads_the_same_with_and_without_the_request_memo(seed_coach_db, page):
    """The memo and its priming change what is read, never what a page shows: built as its
    route builds it (the memo, every horizon primed) and with no memo at all (each date
    reading its own sources), each page serialises alike."""
    fx.seed(seed_coach_db)
    with time_machine.travel(fx.NOW, tick=False):
        primed, _ = _build(page, memo=True)
        plain, _ = _build(page, memo=False)
    assert primed == plain
    if page == "stats":
        # The Profile reads its own horizon, and the history replays the FTP on several days.
        assert primed["profile"]["core_stats"]
        (ftp,) = (o for o in primed["views"]["perf.threshold_history"]["options"] if o["key"] == "ftp")
        assert len(ftp["plot"]["steps"]) >= 3


def _counts(pages: tuple[str, ...]) -> dict[str, int]:
    with time_machine.travel(fx.NOW, tick=False):
        return {page: len(_build(page, memo=True)[1]) for page in pages}


def test_statements_do_not_grow_with_own_days(seed_coach_db):
    """A matched session is judged on its own day's anchors, a pipeline read per day. Today,
    the Week and Stats read one more day per session done, and the statements stay flat."""
    fx.seed(seed_coach_db, own_days=("mon",))
    few = _counts(("today", "week", "stats"))
    fx.add_own_days(("tue", "wed", "thu"))
    many = _counts(("today", "week", "stats"))
    assert many == few, f"statements grow with own days: {few} -> {many}"


def test_statements_do_not_grow_with_replay_days(seed_coach_db):
    """The threshold history replays the selection on each day its evidence changed: eight
    more days, each with a protocol test in its window, add no statement to Stats."""
    fx.seed(seed_coach_db)
    few = _counts(("stats",))
    fx.add_replay_days(8)
    many = _counts(("stats",))
    assert many == few, f"Stats grows with replay days: {few} -> {many}"


def _mentions(parameters: object, value: uuid.UUID) -> bool:
    if isinstance(parameters, dict):
        return any(_mentions(v, value) for v in parameters.values())
    if isinstance(parameters, (list, tuple)):
        return any(_mentions(v, value) for v in parameters)
    return parameters == value or parameters == str(value)


@pytest.mark.parametrize("page", ["today", "week", "stats"])
def test_each_protocol_test_stream_is_read_once_per_request(seed_coach_db, page):
    """A test's reading does not depend on the day it is read on, so every day that has the
    test in its window reuses one reading: its stream is fetched once, never per day."""
    fx.seed(seed_coach_db)
    with time_machine.travel(fx.NOW, tick=False):
        _, statements = _build(page, memo=True)
    reads = {
        key: sum(1 for statement, parameters in statements
                 if "FROM activity_streams" in statement and _mentions(parameters, fx.activity_id(key)))
        for key in (fx.FTP_IN_WINDOW_KEY, fx.RUN_TEST_KEY, fx.FLAGGED_KEY, "wp19-ftp-0204")
    }
    assert all(count <= 1 for count in reads.values()), reads
    # Not vacuous: the in-window test is evidence on every one of these pages.
    assert reads[fx.FTP_IN_WINDOW_KEY] == 1


#: Statements per page on this fixture, measured 2026-11-05 (builder level: the route adds its
#: scope and identity reads). Before WP19 the same pages ran Today 131, Week 174, Session 52 and
#: 46, Activity 36 and 29, Stats 169, about nine in ten of them threshold reads repeated per
#: sport and day. A ledger, set at the measure: a new batch needs a measured explanation. Stats
#: 38 since 2026-11-08 (WP24): one MIN(date) read of the ranged wellness metrics' first readings, so
#: a body or aerobic card offers a long range where its history truly reaches the start. Today 25
#: and Week 28 since 2026-11-21 (plan-store package 3): one read of the plan's week items, the
#: week's role (the phases only when a shown week has one; this fixture has no items). Today 26
#: since PR B of package 3: one EXISTS for the Plan tab's flag (has_plan). Stats 39 since plan-store
#: package 5: the commitment filter reads the standing facts' windows on the page's own session (one
#: statement, only when the athlete has a commitment, as this fixture's has), where the season row
#: was read before on a connection of its own that this count never saw. Stats 40 since D217: Long
#: sessions reads the provider keys of the activities its bars open (one statement). Today 28 and Stats
#: 42 since D221: the Overnight panel and the body cards read the recorded illnesses, two statements
#: (the role's grant on the plan store, so a role fenced from it leaves illness out rather than abort
#: the transaction, then the illness episodes). Today 29 since D284: Coming up reads the next ISO week
#: too, and each week's activities are one read (``_week_views``).
CEILINGS = {"today": 29, "week": 28, "session_run_test": 24, "session_w26": 24,
            "activity_run_test": 26, "activity_ftp": 26, "stats": 42}


def test_pages_stay_under_their_statement_ceilings(seed_coach_db):
    fx.seed(seed_coach_db)
    counts = _counts(tuple(CEILINGS))
    assert {page: count for page, count in counts.items() if count > CEILINGS[page]} == {}, counts
