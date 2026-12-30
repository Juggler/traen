"""The measures stamp and the store reads the printers and test 6 take (package 2, PR 4).

- ``plan_measures.stamp``: what ``plan_item_revisions.measures`` will hold (specification §5.2): None
  for an item that names no measure and for one recorded after the fact; otherwise every measure
  printed for the day handed in, in plain JSON (so the stamp a write returns equals the one it
  stores); a review's own numbers over its span.
- ``read.status_counts``: every status per kind, for the athlete only, never in the operator's view.
- ``read.StoredItems``: an item's current content (None for a retired kind's), and the hypotheses due
  in a span read from the content, since the ``due_on`` column is cleared once an item closes.

Items are inserted as rows (the write path is PR 5). Made-up content only.
"""

from __future__ import annotations

import datetime as dt
import json

from sqlalchemy import select, text

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL, STORED_GATE
from tests.traen.plan_items.measure_rows import PLANNED_WEEK, run_session, seed_activity
from traen.analytics import plan_measures as pm
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.db.context import use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    AnchorId,
    AnchorSport,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.plan_item_models import PlanItem
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.items_read import StoredItems, status_counts
from traen.schemas.plan_items import OPEN_STATUSES, parse_item


def _insert(s, item_id: str, content: dict, *, due_on: dt.date | None = None) -> None:
    s.execute(text(
        "INSERT INTO plan_items (id, kind, status, is_open, due_on, week_key, revision, content) "
        "VALUES (:id, :kind, :status, :is_open, :due_on, :week_key, 1, CAST(:content AS jsonb))"
    ), {
        "id": item_id, "kind": content["kind"], "status": content["status"],
        "is_open": content["status"] in OPEN_STATUSES.get(content["kind"], {"open"}), "due_on": due_on,
        "week_key": content.get("week") if content["kind"] == "week" else None,
        "content": json.dumps(content),
    })


# ── the stamp ────────────────────────────────────────────────────────────────


def test_an_item_that_names_no_measure_and_an_item_recorded_after_the_fact_get_no_stamp(db_session):
    today = dt.date(2026, 11, 20)
    assert pm.stamp(db_session, parse_item(MINIMAL["hypothesis"]), today=today) is None
    goal = {**MINIMAL["goal"], "measures": [{"measure": "body_weight"}]}
    assert pm.stamp(db_session, parse_item({**goal, "after_the_fact": True}), today=today) is None
    assert pm.stamp(db_session, parse_item(goal), today=today) is not None


def test_the_stamp_prints_every_named_measure_for_the_day_and_survives_json(db_session):
    record_declared_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                              protocol_id="ftp_20min", via="test_fixture")
    unit, kind, tier = METRIC_ATTRIBUTES[WellnessMetric.WEIGHT]
    for day, kg in ((dt.date(2026, 9, 27), 70.0), (dt.date(2026, 9, 28), 70.6), (dt.date(2026, 9, 29), 69.4),
                    (dt.date(2026, 11, 19), 75.0)):
        db_session.add(WellnessObservation(date=day, metric=WellnessMetric.WEIGHT, status=WellnessStatus.OBSERVED,
                                           value=kg, unit=unit, source_kind=kind, evidence_tier=tier, quality={},
                                           source_endpoint="test"))
    db_session.flush()
    goal = parse_item({**MINIMAL["goal"], "measures": [
        {"measure": "w_per_kg", "anchor": "ftp"}, {"measure": "body_weight"},
    ]})
    today = dt.date(2026, 11, 20)
    stamp = pm.stamp(db_session, goal, today=today)
    assert set(stamp) == {"stamped_at", "athlete_today", "values"}
    assert stamp["athlete_today"] == "2026-11-20"
    assert dt.datetime.fromisoformat(stamp["stamped_at"]).tzinfo is not None
    assert [v["ref"] for v in stamp["values"]] == [{"measure": "w_per_kg", "anchor": "ftp"}, {"measure": "body_weight"}]
    w_per_kg, weight = (v["value"] for v in stamp["values"])
    assert w_per_kg["w_per_kg"] == 4.0 and w_per_kg["weight"]["n"] == 3
    assert weight["latest"] == {"value": 75.0, "day": "2026-11-19"}
    assert json.loads(json.dumps(stamp)) == stamp  # what the write returns is what it stores
    assert stamp["values"][0]["value"] == pm.print_measure(db_session, goal.measures[0], on=today).model_dump(
        mode="json")


def test_a_review_stamps_done_of_planned_and_the_verdicts_due_in_its_span(db_session):
    phase = {**MINIMAL["phase"], "starts_on": "2026-06-08", "ends_on": "2026-06-21"}
    _insert(db_session, "i_phase0000001", phase)
    refuted = {**MINIMAL["hypothesis"], "check_on": "2026-06-12", "status": "refuted", "outcome": "made-up"}
    _insert(db_session, "i_hypo00000003", refuted)  # closed: its due_on column is NULL
    _insert(db_session, "i_hypo00000001", {**MINIMAL["hypothesis"], "check_on": "2026-06-20"},
            due_on=dt.date(2026, 6, 20))
    _insert(db_session, "i_hypo00000004", {**MINIMAL["hypothesis"], "check_on": "2026-06-22"},
            due_on=dt.date(2026, 6, 22))  # the day after the span
    _insert(db_session, "i_gate00000001", {**STORED_GATE, "about": "i_phase0000001", "due_on": "2026-06-12"},
            due_on=dt.date(2026, 6, 12))  # a retired kind: never due
    _insert(db_session, "i_hypo00000002", {**MINIMAL["hypothesis"], "check_on": "not stated"})
    review = parse_item({**MINIMAL["review"], "about": "i_phase0000001", "on": "2026-06-22"})
    stamp = pm.stamp(db_session, review, today=dt.date(2026, 6, 22), items=StoredItems(db_session))
    assert stamp["values"] == []
    assert stamp["review"]["span"] == {"starts_on": "2026-06-08", "ends_on": "2026-06-21"}
    assert stamp["review"]["due"] == [
        {"id": "i_hypo00000003", "kind": "hypothesis", "status": "refuted", "due": "2026-06-12"},
        {"id": "i_hypo00000001", "kind": "hypothesis", "status": "open", "due": "2026-06-20"},
    ]
    assert stamp["review"]["done_of_planned"] == {}

    week_review = parse_item({**MINIMAL["review"], "about": "2026-W24"})
    assert pm.stamp(db_session, week_review, today=dt.date(2026, 6, 22),
                    items=StoredItems(db_session))["review"]["span"] == {
        "starts_on": "2026-06-08", "ends_on": "2026-06-14"}


def _review_span(session, about: str, on: str = "2026-06-22"):
    span = pm.review_span(parse_item({**MINIMAL["review"], "about": about, "on": on}), StoredItems(session))
    return span and (span.starts_on.isoformat(), span.ends_on.isoformat())


def test_a_review_of_an_event_spans_its_day(db_session):
    _insert(db_session, "i_goal00000001", {**MINIMAL["goal"], "on": "2026-06-14"})
    assert _review_span(db_session, "i_goal00000001") == ("2026-06-14", "2026-06-14")
    assert _review_span(db_session, "i_nothing00000") is None


def test_a_review_of_an_ongoing_goal_spans_the_days_since_the_last_one(db_session):
    """From the day the goal was set, then from the day after its last review; half a year at most, and the
    review being stamped is not its own predecessor."""
    _insert(db_session, "i_goal00000001", ONGOING_GOAL)
    row = db_session.scalars(select(PlanItem).where(PlanItem.id == "i_goal00000001")).one()
    row.created_at = dt.datetime(2026, 5, 4, 12, 0)
    db_session.flush()
    assert _review_span(db_session, "i_goal00000001", "2026-06-01") == ("2026-05-04", "2026-06-01")
    _insert(db_session, "i_review000001", {**MINIMAL["review"], "about": "i_goal00000001", "on": "2026-06-01"})
    assert _review_span(db_session, "i_goal00000001", "2026-06-01") == ("2026-05-04", "2026-06-01")
    assert _review_span(db_session, "i_goal00000001", "2026-06-22") == ("2026-06-02", "2026-06-22")
    row.created_at = dt.datetime(2025, 1, 1, 12, 0)
    db_session.flush()
    assert _review_span(db_session, "i_goal00000001", "2026-05-31") == ("2025-12-01", "2026-05-31")


def test_every_measure_on_the_closed_list_has_one_printer():
    from traen.schemas.plan_items import EXCLUDED_MEASURES, MEASURE_NAMES

    assert set(pm.PRINTERS) == set(MEASURE_NAMES)
    assert not set(pm.PRINTERS) & set(EXCLUDED_MEASURES)


# ── the store reads ──────────────────────────────────────────────────────────


def test_status_counts_counts_every_status_for_this_athlete_only():
    alice, bob = provision_user("counts-a@example.com"), provision_user("counts-b@example.com")
    with use_athlete(alice), open_session() as s:
        _insert(s, "i_hypo00000001", {**MINIMAL["hypothesis"], "status": "inconclusive", "outcome": "not stated"})
        _insert(s, "i_hypo00000002", {**MINIMAL["hypothesis"], "status": "inconclusive", "outcome": "made up"})
        _insert(s, "i_hypo00000003", MINIMAL["hypothesis"])
        _insert(s, "i_rule00000001", MINIMAL["rule"])
        _insert(s, "i_gate00000001", {**STORED_GATE, "status": "withdrawn"})
    with use_athlete(bob), open_session() as s:
        _insert(s, "i_hypo00000009", {**MINIMAL["hypothesis"], "status": "refuted", "outcome": "made up"})
    with use_athlete(alice), open_session() as s:
        counts = status_counts(s)
        assert counts == {"gate": {"withdrawn": 1}, "hypothesis": {"inconclusive": 2, "open": 1},
                          "rule": {"in_force": 1}}
        items = StoredItems(s)
        assert items.item("i_hypo00000009") is None and items.skipped == 0
        assert items.item("i_rule00000001").title == MINIMAL["rule"]["title"]
        assert items.item("i_gate00000001") is None and items.skipped == 1  # a retired kind reads as none
    with use_athlete(bob), open_session() as s:
        assert status_counts(s) == {"hypothesis": {"refuted": 1}}


def test_a_review_of_a_goal_counts_done_of_planned_on_the_goals_day_only(db_session, seed_coach_db):
    import textwrap

    from tests.traen.prediction_fixtures import issue_predictions

    week_yaml = f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 150.0) + run_session("s_run0000002", "wed", 150.0), "  ",
    )
    seed_coach_db(weeks={PLANNED_WEEK: week_yaml})
    issue_predictions(PLANNED_WEEK, {}, at=dt.datetime(2026, 6, 7, 12, 0, tzinfo=dt.UTC))
    seed_activity(db_session, day=dt.date(2026, 6, 8), minutes=110, planned_session_id="s_run0000001")
    seed_activity(db_session, day=dt.date(2026, 6, 10), minutes=120, planned_session_id="s_run0000002")
    _insert(db_session, "i_goal00000001", {**MINIMAL["goal"], "on": "2026-06-10"})
    db_session.commit()
    review = parse_item({**MINIMAL["review"], "about": "i_goal00000001", "on": "2026-06-15"})
    stamp = pm.stamp(db_session, review, today=dt.date(2026, 6, 15), items=StoredItems(db_session))
    run = stamp["review"]["done_of_planned"]["run"]
    assert (run["planned_minutes"], run["done_minutes"], run["planned_sessions"]) == (150.0, 120.0, 1)


def test_due_between_skips_and_counts_a_row_that_no_longer_parses(db_session):
    _insert(db_session, "i_hypo00000001", {**MINIMAL["hypothesis"], "check_on": "2026-06-12"},
            due_on=dt.date(2026, 6, 12))
    malformed = {"kind": "hypothesis", "status": "open", "check_on": "2026-06-13"}
    _insert(db_session, "i_hypo00000002", malformed)
    _insert(db_session, "i_hypo00000003", {**MINIMAL["hypothesis"], "check_on": "2026-07-01"},
            due_on=dt.date(2026, 7, 1))
    items = StoredItems(db_session)
    due = items.due_between(dt.date(2026, 6, 8), dt.date(2026, 6, 21))
    assert [v.id for v in due] == ["i_hypo00000001"] and items.skipped == 1


def test_the_light_report_on_the_review_path_matches_the_full_one(db_session, seed_coach_db):
    """The review's stamp builds each week's summary only, on today's anchors; over a three-week
    phase it gives the same planned and done minutes and counts as the full report."""
    import textwrap

    from sqlalchemy import event

    from tests.traen.prediction_fixtures import issue_predictions

    weeks = {}
    for n, week in enumerate(("2026-W24", "2026-W25", "2026-W26")):
        weeks[week] = f'iso_week: "{week}"\nsessions:\n' + textwrap.indent(
            run_session(f"s_run00000{n}1", "mon", 60.0) + run_session(f"s_run00000{n}2", "thu", 90.0), "  ")
    seed_coach_db(weeks=weeks)
    for week in weeks:
        issue_predictions(week, {}, at=dt.datetime(2026, 6, 7, 12, 0, tzinfo=dt.UTC))
    for n in range(3):
        monday = dt.date(2026, 6, 8) + dt.timedelta(weeks=n)
        seed_activity(db_session, day=monday, minutes=55, planned_session_id=f"s_run00000{n}1")
        seed_activity(db_session, day=monday + dt.timedelta(days=5), minutes=40)
    db_session.commit()
    start, end, today = dt.date(2026, 6, 8), dt.date(2026, 6, 28), dt.date(2026, 6, 29)

    counts = {"n": 0}

    def _count(*_args, **_kwargs):
        counts["n"] += 1

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _count)
    try:
        full, _ = pm.done_of_planned_between(db_session, start, end, as_of=today)
        full_n, counts["n"] = counts["n"], 0
        light, _ = pm.done_of_planned_between(db_session, start, end, as_of=today, light=True)
        light_n = counts["n"]
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    assert light == full and full["run"].planned_sessions == 6 and full["run"].missed_sessions == 3
    print(f"statements: full {full_n}, light {light_n}")
