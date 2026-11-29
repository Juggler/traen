"""The immutable prediction record on the session's plan revision, and plan_compare reading
it (session stimulus W2c; the doc's W2 item 6 and W1 item 6).

- [W2c] Every write that creates or changes a run, bike or swim session records one
  prediction with its inputs and table hashes, and a refused write records none (on a
  calling surface's write).
- [W2c] Scores read the record in force at the activity's start. Changing an anchor or a
  table afterwards changes no recorded prediction and no score.
- [W2c] plan_compare's planned class and planned load read the recorded prediction.
- Review D1 (P4-18): a revision that leaves the prediction input unchanged carries the
  record in force forward, byte for byte; a changed input issues a fresh one.

The record's own content (what it holds, the hashes, the budget) is
``tests/traen/analytics/prediction/test_record.py``; expected HR scored against the record
is ``tests/traen/test_hr_vs_expected.py``.
"""

from __future__ import annotations

import datetime as dt
from datetime import UTC, datetime

import pytest
import time_machine
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from tests.traen.analytics.execution_week import PLAN_WEEK_YAML, link_for, seed_activity, write_plan_week
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.plan_seed import write_session, write_week
from tests.traen.prediction_fixtures import issue_predictions
from tests.traen.test_put_derives_duration import _BIKE_SET, _DISTANCE_RUN, _OFFSET_SWIM, _TIME_RUN, _one
from traen.analytics import execution, zones_view
from traen.analytics.execution import build_week_execution_report
from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.prediction.scoring import NO_RECORD, NO_REVISION_BEFORE, UNTIMED_LOAD
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.prediction.tables import TABLE_HASHES
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.build_info import build_commit
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.scoped import get_plan_session
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.swim_load import swim_load

SUBJECT = "predict@example.com"
#: Monday 2026-09-21: the weekly author writes 2026-W40 (Mon 09-28 .. Sun 10-04).
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
NEXT_WEEK = "2026-W40"


@pytest.fixture
def athlete():
    aid = provision_user(SUBJECT)
    with use_athlete(aid):
        dated = CLOCK.date() - dt.timedelta(days=14)
        seed_candidate(AnchorSport.SWIMMING, AnchorId.CSS, 1.0, "m/s", source_date=dated)
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", source_date=dated)
        seed_candidate(AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 160.0, "bpm", source_date=dated)
    return aid


def _sessions() -> list[str]:
    return [
        endurance_session(sport="run", day="tue", minutes=60, workout_type="easy", sid="s_predict001",
                          structure_yaml=_TIME_RUN),
        endurance_session(sport="bike", day="thu", minutes=90, workout_type="threshold", sid="s_predict002",
                          structure_yaml=_BIKE_SET),
        endurance_session(sport="swim", day="fri", minutes=51.3, workout_type="aerobic_endurance",
                          sid="s_predict003", structure_yaml=_OFFSET_SWIM),
        strength_session(day="sat", minutes=45, workout_type="lower", sid="s_predict004"),
    ]


def _write_week(sessions: list[str] | None = None, *, base: str | None = "new"):
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        return write_week(week_yaml(NEXT_WEEK, sessions if sessions is not None else _sessions()),
                          base_revision=base, reason="the athlete asked for next week")


def _revisions(aid, session_id: str) -> list[tuple[int, dict | None]]:
    with use_athlete(aid), open_session() as s:
        rows = s.execute(
            select(PlanRevision).where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
            .order_by(PlanRevision.revision)
        ).scalars().all()
        return [(r.revision, r.prediction) for r in rows]


def _stored_text(aid, session_id: str) -> list[tuple[int, str | None]]:
    """Each revision's record exactly as the database holds it (``prediction::text``): what
    "byte-identical" is checked against."""
    with use_athlete(aid), open_session() as s:
        rows = s.execute(text(
            "SELECT revision, prediction::text FROM plan_revisions "
            "WHERE entity_kind = 'session' AND entity_id = :sid ORDER BY revision"
        ), {"sid": session_id}).all()
        return [(n, stored) for n, stored in rows]


def _move_anchors(aid) -> None:
    """A first individual LT1 for the bike (180 W) and the swim (0.9 m/s), in force from the day
    before the clock: every later write reads them, and a bike or swim record computed under
    them names them among its anchors. (A second FTP test two weeks after the first is held
    as a disagreement by the selection pipeline, which leaves no usable FTP: not the clean
    move these tests want.)"""
    with use_athlete(aid):
        dated = CLOCK.date() - dt.timedelta(days=1)
        seed_candidate(AnchorSport.CYCLING, AnchorId.LT1_POWER, 180.0, "W", source_date=dated)
        seed_candidate(AnchorSport.SWIMMING, AnchorId.LT1_PACE_SWIM, 0.9, "m/s", source_date=dated)


# ── [W2c] every write records one prediction; a refused one records none ─────


def test_every_write_records_one_prediction_per_run_bike_and_swim_session(athlete):
    _write_week()
    for sid in ("s_predict001", "s_predict002", "s_predict003"):
        ((revision, stored),) = _revisions(athlete, sid)
        record = PredictionRecord.model_validate(stored)
        assert revision == 1 and record.status == "predicted"
        assert record.tables == dict(TABLE_HASHES)  # every registered table's hash
        assert record.build == build_commit() and record.build != "unknown"
        assert record.inputs.read_on == CLOCK.date()
        assert record.analysis is not None and record.load is not None and record.load.tss > 0
    swim = PredictionRecord.model_validate(_revisions(athlete, "s_predict003")[0][1])
    css = swim.inputs.anchors["css"]
    assert (css.value, css.source, css.date) == (1.0, "protocol_test", CLOCK.date() - dt.timedelta(days=14))
    assert css.confidence in ("moderate", "high")
    bike = PredictionRecord.model_validate(_revisions(athlete, "s_predict002")[0][1])
    assert set(bike.inputs.anchors) == {"ftp", "lthr_bike"} and bike.inputs.instrument == "power"
    assert bike.analysis.computed_class is not None
    # Strength is not predicted.
    assert _revisions(athlete, "s_predict004") == [(1, None)]


def test_a_refused_write_records_nothing(athlete):
    bad = endurance_session(
        sport="run", day="wed", minutes=40, workout_type="easy", sid="s_predict009",
        structure_yaml=_TIME_RUN + "          targets: {intensity: {percent: 70, of: ftp}}\n",
    )
    with pytest.raises(Exception, match="TARGET_ANCHOR_WRONG_SPORT"):
        _write_week([*_sessions(), bad])
    for sid in ("s_predict001", "s_predict002", "s_predict003", "s_predict009"):
        assert _revisions(athlete, sid) == []


def test_a_changed_session_records_a_new_prediction_and_the_old_one_stands(athlete):
    _write_week()
    ((_, first),) = _revisions(athlete, "s_predict002")
    longer = endurance_session(sport="bike", day="thu", minutes=90, workout_type="threshold", sid="s_predict002",
                               structure_yaml=_BIKE_SET.replace("count: 2", "count: 3"))
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(longer), base_revision=None, week=NEXT_WEEK, reason="one more interval")
    (one, two) = _revisions(athlete, "s_predict002")
    assert one == (1, first)  # never edited
    assert PredictionRecord.model_validate(two[1]).load.tss > PredictionRecord.model_validate(first).load.tss


class _Anchors:
    def __init__(self) -> None:
        self.profile: dict = {"threshold_speed": 4.0}

    def reader(self, engine=None, **_):
        return lambda: AnchorSnapshot.from_values(dict(self.profile), build="test")


def test_an_anchor_change_alone_issues_no_prediction(athlete, monkeypatch):
    """A derived-only resubmission (the owner's ruling of 2026-10-02) cuts no revision, so
    the record written under the old threshold pace stands, untouched."""
    state = _Anchors()
    monkeypatch.setattr(zones_view, "anchor_reader", state.reader)
    reps = (
        "        - type: repeat\n"
        "          name: 5x1000\n"
        "          intent: work\n"
        "          repeat: {count: 5}\n"
        "          children:\n"
        "            - type: segment\n"
        "              intent: work\n"
        "              name: rep\n"
        "              prescription: {mode: distance, distance_meters: 1000}\n"
        "              targets: {intensity: {percent: 100, of: threshold_pace}}\n"
    )
    run = [endurance_session(sport="run", day="tue", minutes=None, workout_type="threshold", sid="s_predict005",
                             structure_yaml=reps)]
    first = _write_week(run)
    ((_, recorded),) = _revisions(athlete, "s_predict005")
    state.profile = {"threshold_speed": 4.4}  # a new threshold pace re-times every rep
    again = _write_week(run, base=first["base_revision"])
    assert again["changed"] is False
    assert _revisions(athlete, "s_predict005") == [(1, recorded)]
    assert PredictionRecord.model_validate(recorded).inputs.anchors["threshold_speed"].value == 4.0


def test_a_failed_anchor_read_records_not_predicted_and_the_write_lands(athlete, monkeypatch):
    class _Down(RuntimeError):
        pass

    def failing():
        raise _Down("the selection pipeline raised")

    monkeypatch.setattr(zones_view, "anchor_reader", lambda engine, **_: failing)
    result = _write_week()
    assert result["anchor_read_failed"] == "_Down"
    record = PredictionRecord.model_validate(_revisions(athlete, "s_predict002")[0][1])
    assert record.status == "not_predicted" and record.reason == "anchors unavailable (_Down)"


def test_a_revert_records_a_new_prediction(athlete):
    _write_week()
    longer = endurance_session(sport="bike", day="thu", minutes=90, workout_type="threshold", sid="s_predict002",
                               structure_yaml=_BIKE_SET.replace("count: 2", "count: 3"))
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(longer), base_revision=None, week=NEXT_WEEK, reason="one more")
        tools.plan_revert("s_predict002", to_revision=1, reason="back to two")
    revisions = _revisions(athlete, "s_predict002")
    assert [n for n, _ in revisions] == [1, 2, 3]
    assert PredictionRecord.model_validate(revisions[2][1]).load == PredictionRecord.model_validate(
        revisions[0][1]).load


def test_the_database_refuses_to_edit_or_backfill_a_record(athlete):
    _write_week()
    for sid in ("s_predict002", "s_predict004"):  # a record, and a NULL one
        with pytest.raises(DBAPIError, match="never edited or backfilled"):
            with use_athlete(athlete), open_session() as s:
                s.execute(text(
                    "UPDATE plan_revisions SET prediction = '{\"status\": \"predicted\"}'::jsonb "
                    "WHERE entity_kind = 'session' AND entity_id = :sid"
                ), {"sid": sid})
    ((_, stored),) = _revisions(athlete, "s_predict002")
    assert PredictionRecord.model_validate(stored).predicted


# ── [W2c] plan_compare reads the record in force ──────────────────────────────


def _report(aid):
    with use_athlete(aid), open_session() as s:
        return build_week_execution_report(s, NEXT_WEEK, as_of=dt.date(2026, 10, 4))


def _ride(aid, tmp_path) -> None:
    text_ = week_yaml(NEXT_WEEK, _sessions())
    planned = link_for(NEXT_WEEK, text_, sport="bike")
    with use_athlete(aid):
        seed_activity(
            started_at=datetime(2026, 10, 1, 7, 0, tzinfo=UTC), sport=SportType.BIKE,
                       planned_session_id=planned, duration_minutes=65)


def test_the_planned_class_and_load_are_the_record_in_force(athlete, tmp_path):
    _write_week()
    _ride(athlete, tmp_path)
    recorded = PredictionRecord.model_validate(_revisions(athlete, "s_predict002")[0][1])
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict002")
    load = next(d for d in row.deltas if d.metric == "load")
    assert load.planned == recorded.load.tss
    assert row.planned_class == recorded.analysis.computed_class is not None
    assert row.prediction.status == "predicted" and row.prediction.ref == "s:s_predict002@1"
    assert row.prediction.note is None


def test_a_later_anchor_or_table_change_moves_no_record_and_no_score(athlete, monkeypatch, tmp_path):
    """An FTP declared after the prediction and before the ride is named beside the score;
    the score is left alone. A changed forecast (any W3 fix) moves no earlier session."""
    _write_week()
    _ride(athlete, tmp_path)
    stored = _revisions(athlete, "s_predict002")
    before = next(r for r in _report(athlete).sessions if r.session_id == "s_predict002")
    with use_athlete(athlete):
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, 280.0, "W", source_date=dt.date(2026, 9, 25))
    monkeypatch.setattr("traen.analytics.forecast.estimator.DEFAULT_OPEN_IF", 0.9)
    live = execution.estimate_session_tss

    def no_recompute(session, *args, **kwargs):
        if session.sport != "strength":  # strength and other are not predicted: their own estimate
            pytest.fail(f"planned load recomputed for {session.id}")
        return live(session, *args, **kwargs)

    monkeypatch.setattr(execution, "estimate_session_tss", no_recompute)
    after = next(r for r in _report(athlete).sessions if r.session_id == "s_predict002")
    assert _revisions(athlete, "s_predict002") == stored
    assert after.deltas == before.deltas and after.planned_class == before.planned_class
    assert after.prediction.note.startswith("anchors changed since: ftp 250 -> ")


def test_a_session_written_before_records_existed_reads_not_predicted(tmp_path, monkeypatch):
    """The importer records no prediction, as no write before W2c did: the planned side
    reads not predicted, never a recomputation, and the week's planned load is null."""
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    with time_machine.travel(datetime(2026, 6, 6, 12, 0, tzinfo=UTC), tick=False):  # written before the week
        write_plan_week(data_root, "2026-W24", PLAN_WEEK_YAML)
    seed_activity(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC), sport=SportType.RUN,
                   planned_session_id=link_for("2026-W24", PLAN_WEEK_YAML, sport="run"))
    with open_session() as s:
        report = build_week_execution_report(s, "2026-W24", as_of=dt.date(2026, 6, 14))
    run = next(r for r in report.sessions if r.sport == "run")
    assert run.prediction.status == "not_predicted" and run.prediction.note == NO_RECORD
    assert run.planned_class is None and next(d for d in run.deltas if d.metric == "load").planned is None
    assert report.sessions_not_predicted == 2 and report.load.planned is None


def test_a_session_written_after_the_activity_started_reads_not_predicted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    write_plan_week(data_root, "2026-W24", PLAN_WEEK_YAML)
    issue_predictions("2026-W24", {}, at=datetime(2026, 6, 8, 9, 0, tzinfo=UTC))  # two hours after the run
    seed_activity(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC), sport=SportType.RUN,
                   planned_session_id=link_for("2026-W24", PLAN_WEEK_YAML, sport="run"))
    with open_session() as s:
        report = build_week_execution_report(s, "2026-W24", as_of=dt.date(2026, 6, 14))
    run = next(r for r in report.sessions if r.sport == "run")
    bike = next(r for r in report.sessions if r.sport == "bike")
    assert run.prediction.status == "not_predicted" and run.prediction.note == NO_REVISION_BEFORE
    assert bike.prediction.status == "predicted"  # not ridden yet: its latest record


def test_the_dashboard_reads_no_streams_and_no_anchors_past_its_window(athlete, monkeypatch, tmp_path):
    """The plan payload builds a week report for each week it shows but shows no
    ``hr_vs_expected``, so it reads no stored stream: one per expected-HR session, a bill
    that grows with history (the phase-4 review, P4-01). It judges a week IN ITS WINDOW on
    the anchors of each session's own day, as week_review(detail), session_structure and the
    activity page do (bug hunt BH-24): the window bounds that cost. A week older than the
    window stays on today's anchors, because a pipeline pass per recorded training day of
    every stored week would grow with history. The analyst's ``plan_compare`` reads both. The
    ride's reps are scored on the same day's stale-inclusive set, the one the sync stored its
    adherence on: one more read, on that day alone."""
    from tests.traen.plan_seed import seed_week
    from traen.pages.dashboard.plan_view import build_plan_payload

    _write_week()
    _ride(athlete, tmp_path)
    days: list = []
    stale_days: list = []
    streams: list = []
    live = execution.build_threshold_dict

    def counted(db, **kwargs):
        (stale_days if kwargs.get("include_stale") else days).append(kwargs.get("as_of"))
        return live(db, **kwargs)

    monkeypatch.setattr(execution, "build_threshold_dict", counted)
    monkeypatch.setattr(execution, "_hr_stream", lambda db, activity: streams.append(activity.id))
    after_the_ride = dt.datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    with time_machine.travel(after_the_ride, tick=False), use_athlete(athlete), open_session() as s:
        payload = build_plan_payload(s, as_of=after_the_ride.date(), requested_weeks=[NEXT_WEEK])
    assert payload is not None and any(v.id == "s_predict002" for w in payload.weeks for v in w.sessions)
    assert days == [zones_view.scoring_horizon(dt.date(2026, 10, 1))] and streams == []  # the ride day, once
    assert stale_days == [zones_view.scoring_horizon(dt.date(2026, 10, 1))]

    # Three weeks on, with a later week stored, the ride's week is history: today's anchors.
    with use_subject(SUBJECT):
        seed_week(week_yaml("2026-W43", [endurance_session(sport="run", day="tue", minutes=45,
                                                           workout_type="easy", sid="s_predict099")]))
    days.clear()
    stale_days.clear()
    later = dt.datetime(2026, 10, 25, 12, 0, tzinfo=UTC)
    with time_machine.travel(later, tick=False), use_athlete(athlete), open_session() as s:
        payload = build_plan_payload(s, as_of=later.date(), requested_weeks=[NEXT_WEEK, "2026-W43"])
    assert any(v.id == "s_predict002" for w in payload.weeks for v in w.sessions)
    assert days == [] and stale_days == [] and streams == []

    # The analyst's read: the anchors in force on the ride's day, read once.
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict002")
    assert row.prediction.status == "predicted"
    assert days.count(zones_view.scoring_horizon(dt.date(2026, 10, 1))) == 1


# ── the session view's expected line reads the record (the W2b/W2c continuation) ──


def _expected_lines(aid) -> list:
    """The expected lines of s_predict002's work steps, as the dashboard serves them today."""
    from traen.pages.dashboard.plan_view import build_plan_payload

    with time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        payload = build_plan_payload(s, as_of=CLOCK.date(), requested_weeks=[NEXT_WEEK])
    (view,) = [v for w in payload.weeks for v in w.sessions if v.id == "s_predict002"]
    steps = []
    for step in view.structure.steps:
        steps.extend(step.children if step.kind == "group" else [step])
    return [step.expected for step in steps if step.kind == "work" and step.intent == "work"]


def test_the_session_views_expected_line_is_the_record_and_survives_an_anchor_change(athlete, monkeypatch):
    """The line shows the prediction on the revision the athlete will execute, and stays
    put when the FTP and the LTHR change and a table changes after it was recorded."""
    from traen.analytics.response import expected as response_expected
    from traen.analytics.response.models import BoutExpectation, ExpectedRpe
    from traen.pages.dashboard.plan_view import expected_step_view

    _write_week()
    ((_, stored),) = _revisions(athlete, "s_predict002")
    record = PredictionRecord.model_validate(stored)
    before = _expected_lines(athlete)
    assert before and all(line is not None for line in before)
    (rpe,) = record.expected_rpe
    hr = record.expected_hr[0].hr if record.expected_hr else None
    assert before[0] == expected_step_view(
        BoutExpectation(hr=hr, rpe=ExpectedRpe(label=rpe.label, low=rpe.low, high=rpe.high))
    )

    with use_athlete(athlete):
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", source_date=CLOCK.date() - dt.timedelta(days=1))
        seed_candidate(AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 175.0, "bpm",
                 source_date=CLOCK.date() - dt.timedelta(days=1))
    monkeypatch.setattr(response_expected, "EXPECTED_HR_ENABLED", frozenset())
    assert _expected_lines(athlete) == before
    assert _revisions(athlete, "s_predict002") == [(1, stored)]


def test_a_session_with_no_record_shows_no_expected_values_in_the_view(athlete, monkeypatch):
    """A session whose revision carries no prediction (here, as after a failed anchor read)
    shows no expected values in the view, never a recomputation under today's anchors."""

    def failing():
        raise RuntimeError("the selection pipeline raised")

    monkeypatch.setattr(zones_view, "anchor_reader", lambda engine, **_: failing)
    _write_week()
    ((_, stored),) = _revisions(athlete, "s_predict002")
    assert stored["status"] == "not_predicted"
    monkeypatch.undo()  # today's anchors are readable again: the view still recomputes nothing
    assert all(line is None for line in _expected_lines(athlete))


# ── where a whole-week write meets the derived-only rule and the prediction record
# (the forward merge of main's #440-#448 into phase 4) ──

THRESHOLD_RUN = "s_predict006"
#: Reps on threshold pace: their minutes are derived, so a new pace alone re-reads them.
_PACE_REPS = (
    "        - type: repeat\n"
    "          name: 5x1000\n"
    "          intent: work\n"
    "          repeat: {count: 5}\n"
    "          children:\n"
    "            - type: segment\n"
    "              intent: work\n"
    "              name: rep\n"
    "              prescription: {mode: distance, distance_meters: 1000}\n"
    "              targets: {intensity: {percent: 100, of: threshold_pace}}\n"
)


def _threshold_run() -> str:
    return endurance_session(sport="run", day="tue", minutes=None, workout_type="threshold", sid=THRESHOLD_RUN,
                             structure_yaml=_PACE_REPS)


def _week_revisions(aid) -> list[tuple[int, dict, dict | None]]:
    with use_athlete(aid), open_session() as s:
        rows = s.execute(
            select(PlanRevision).where(PlanRevision.entity_kind == "week", PlanRevision.entity_id == NEXT_WEEK)
            .order_by(PlanRevision.revision)
        ).scalars().all()
        return [(r.revision, r.content, r.prediction) for r in rows]


def _minutes(aid, session_id: str) -> float:
    with use_athlete(aid), open_session() as s:
        return get_plan_session(s, session_id).prescription["general_info"]["estimated_duration_minutes"]


@pytest.fixture
def pace(monkeypatch) -> _Anchors:
    state = _Anchors()
    monkeypatch.setattr(zones_view, "anchor_reader", state.reader)
    return state


def test_a_derived_only_week_writes_no_revision(athlete, pace):
    """A week resubmitted with only derived values different: no revision of the week or the
    session, changed=False, and the refreshed minutes stored quietly."""
    first = _write_week([_threshold_run()])
    weeks, sessions = _week_revisions(athlete), _revisions(athlete, THRESHOLD_RUN)
    minutes = _minutes(athlete, THRESHOLD_RUN)
    pace.profile = {"threshold_speed": 4.4}
    again = _write_week([_threshold_run()], base=first["base_revision"])
    assert again["changed"] is False
    assert _week_revisions(athlete) == weeks and _revisions(athlete, THRESHOLD_RUN) == sessions
    assert _minutes(athlete, THRESHOLD_RUN) < minutes  # a faster pace: shorter reps, stored quietly


# ── review D1 (P4-18): a revision with the same prediction input carries the record forward ──
#
# The owner, 2026-10-03: "Carry it forward". A revision cut without a change to what the record
# is computed from (``record.PREDICTION_INPUTS``: the session's sport and prescription) carries
# the record in force, the same stored value, neither edited nor recomputed. Each test moves
# the anchors between the two writes, so a recomputed record would differ.

def test_a_changed_prediction_input_issues_a_fresh_record(athlete):
    """A changed prescription is a new input: a fresh record, under the anchors in force now."""
    _write_week()
    _move_anchors(athlete)
    longer = endurance_session(sport="bike", day="thu", minutes=90, workout_type="threshold", sid="s_predict002",
                               structure_yaml=_BIKE_SET.replace("count: 2", "count: 3"))
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(longer), base_revision=None, week=NEXT_WEEK, reason="one more interval")
    (one, two) = _revisions(athlete, "s_predict002")
    assert "lt1_power" not in PredictionRecord.model_validate(one[1]).inputs.anchors  # never edited
    assert PredictionRecord.model_validate(two[1]).inputs.anchors["lt1_power"].value == 180.0


def test_an_authored_change_outside_the_inputs_carries_the_record_forward(athlete):
    """A new session title is authored (a revision is cut, and decisions read it as changed),
    but the record is not computed from it: the record in force is carried forward. (The
    prescription's own title and description are inside the prescription, an input.)"""
    _write_week()
    _move_anchors(athlete)
    renamed = _sessions()[1].replace("\n    title: bike-threshold\n", "\n    title: Threshold ride, renamed\n")
    assert renamed != _sessions()[1]
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(renamed), base_revision=None, week=NEXT_WEEK, reason="a clearer title")
    (one, two) = _stored_text(athlete, "s_predict002")
    assert (one[0], two[0]) == (1, 2) and two[1] == one[1] is not None


def _a_pre_record_revision(aid, session_id: str) -> None:
    """Make the session's latest revision one with no record, as every revision written
    before records existed is: its content repeated as a new revision, by INSERT (the
    trigger refuses nulling a record), and the row's revision moved to it."""
    with use_athlete(aid), open_session() as s:
        s.execute(text(
            "INSERT INTO plan_revisions (athlete_id, entity_kind, entity_id, revision, content, author, reason, ts) "
            "SELECT athlete_id, entity_kind, entity_id, revision + 1, content, author, 'before records', ts "
            "FROM plan_revisions WHERE entity_kind = 'session' AND entity_id = :sid AND revision = 1"
        ), {"sid": session_id})
        s.execute(text("UPDATE plan_sessions SET revision = 2 WHERE id = :sid"), {"sid": session_id})
        s.commit()


def test_a_session_with_no_record_in_force_gets_nothing_carried_until_an_input_changes(athlete):
    _write_week()
    _a_pre_record_revision(athlete, "s_predict002")
    renamed = _sessions()[1].replace("\n    title: bike-threshold\n", "\n    title: Threshold ride, renamed\n")
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(renamed), base_revision=None, week=NEXT_WEEK, reason="a clearer title")
    assert _revisions(athlete, "s_predict002")[1:] == [(2, None), (3, None)]  # outside the inputs: nothing to carry
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict002")
    assert row.prediction.status == "not_predicted" and row.prediction.note == NO_RECORD
    longer = endurance_session(sport="bike", day="thu", minutes=90, workout_type="threshold", sid="s_predict002",
                               structure_yaml=_BIKE_SET.replace("count: 2", "count: 3"))
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(longer), base_revision=None, week=NEXT_WEEK, reason="one more interval")
    (n, fresh) = _revisions(athlete, "s_predict002")[-1]
    assert n == 4 and PredictionRecord.model_validate(fresh).predicted


# A forecast that could not time a bout (2026-10-04, the first-Sunday audit). The athlete has
# no run threshold pace, so _DISTANCE_RUN's 8 000 m cannot be timed: with an authored total the
# forecast takes its minutes from it; with none, the record holds a partial sum, which
# plan_compare never compares (nor the week's planned load).


def _distance_run_week(minutes: float | None) -> list[str]:
    run = endurance_session(sport="run", day="tue", minutes=minutes, workout_type="easy", sid="s_predict001",
                            structure_yaml=_DISTANCE_RUN)
    return [run, *_sessions()[1:]]


def _run_on_tuesday(aid, tmp_path, sessions: list[str]) -> None:
    planned = link_for(NEXT_WEEK, week_yaml(NEXT_WEEK, sessions), sport="run")
    with use_athlete(aid):
        seed_activity(
            started_at=datetime(2026, 9, 29, 7, 0, tzinfo=UTC), sport=SportType.RUN,
                       planned_session_id=planned, duration_minutes=45)


def test_a_session_written_in_metres_records_its_authored_minutes_as_load(athlete, tmp_path):
    sessions = _distance_run_week(60)
    _write_week(sessions)
    _run_on_tuesday(athlete, tmp_path, sessions)
    recorded = PredictionRecord.model_validate(_revisions(athlete, "s_predict001")[0][1])
    assert "authored_duration" in recorded.load.basis and "no_duration" not in recorded.load.basis
    assert recorded.load.tss > 0
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict001")
    assert next(d for d in row.deltas if d.metric == "load").planned == recorded.load.tss
    assert row.prediction.load_untimed is False and row.prediction.note is None


def test_a_recorded_forecast_that_left_work_untimed_is_never_compared(athlete, tmp_path):
    sessions = _distance_run_week(None)
    _write_week(sessions)
    _run_on_tuesday(athlete, tmp_path, sessions)
    recorded = PredictionRecord.model_validate(_revisions(athlete, "s_predict001")[0][1])
    assert "no_duration" in recorded.load.basis
    report = _report(athlete)
    row = next(r for r in report.sessions if r.session_id == "s_predict001")
    assert row.prediction.status == "predicted" and row.planned_class == recorded.analysis.computed_class
    assert next(d for d in row.deltas if d.metric == "load").planned is None
    assert row.prediction.load_untimed is True and row.prediction.note == UNTIMED_LOAD
    assert report.sessions_load_untimed == 1 and report.sessions_not_predicted == 0
    assert report.load.planned is None


# A swim's planned load is the flat rule on the planned session's minutes (WORKLOG D146): a record
# written before it holds a load on another scale, and is never rewritten.


def _on_the_old_scale(monkeypatch, tss: float = 91.0, reason: str | None = None) -> None:
    """Issue the write's records as the old rule did: a swim's load on its pace."""
    from traen.analytics.forecast.models import SessionEstimate
    from traen.analytics.prediction import record

    real = record.estimate_session_tss

    def old(session, profile, zone_sets):
        if session.sport != "swim":
            return real(session, profile, zone_sets)
        return SessionEstimate(sport="swim", title=session.title, tss=tss, confidence="ok", reason=reason)

    monkeypatch.setattr(record, "estimate_session_tss", old)


def _swim_on_friday(aid, tmp_path, sessions: list[str], minutes: int) -> None:
    planned = link_for(NEXT_WEEK, week_yaml(NEXT_WEEK, sessions), sport="swim")
    with use_athlete(aid):
        seed_activity(started_at=datetime(2026, 10, 2, 7, 0, tzinfo=UTC),
                       sport=SportType.SWIM, planned_session_id=planned, duration_minutes=minutes)


def test_a_swims_planned_load_is_the_flat_rule_though_its_record_holds_the_old_scale(athlete, tmp_path, monkeypatch):
    sessions = _sessions()
    sessions[2] = endurance_session(sport="swim", day="fri", minutes=45, workout_type="aerobic_endurance",
                                    sid="s_predict003")
    _on_the_old_scale(monkeypatch)
    _write_week(sessions)
    _swim_on_friday(athlete, tmp_path, sessions, 45)
    recorded = PredictionRecord.model_validate(_revisions(athlete, "s_predict003")[0][1])
    assert recorded.load.tss == 91.0  # never rewritten
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict003")
    assert next(d for d in row.deltas if d.metric == "load").planned == swim_load(45 * 60.0)
    assert row.prediction.status == "predicted" and row.prediction.load_untimed is False
    assert row.planned_class == recorded.analysis.computed_class  # the record still gives the class


def test_a_swims_untimed_mark_follows_the_flat_rule_both_ways(athlete, tmp_path, monkeypatch):
    """An old record marked untimed whose session holds its whole minutes is compared; one with no
    minutes for its distances is not, whatever the old record said."""
    sessions = _sessions()
    sessions[2] = endurance_session(sport="swim", day="fri", minutes=45, workout_type="aerobic_endurance",
                                    sid="s_predict003")
    _on_the_old_scale(monkeypatch, tss=2.2, reason="no_duration")
    _write_week(sessions)
    _swim_on_friday(athlete, tmp_path, sessions, 45)
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict003")
    assert row.prediction.load_untimed is False and row.prediction.note is None
    assert next(d for d in row.deltas if d.metric == "load").planned == swim_load(45 * 60.0)


def test_a_swim_in_metres_with_no_minutes_is_never_compared(athlete, tmp_path, monkeypatch):
    open_step = (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: by feel\n"
        "          prescription: {mode: open, open_instruction: easy swimming by feel}\n"
    )
    sessions = _sessions()
    sessions[2] = endurance_session(sport="swim", day="fri", minutes=None, workout_type="aerobic_endurance",
                                    sid="s_predict003", structure_yaml=open_step)
    _on_the_old_scale(monkeypatch)
    _write_week(sessions)
    _swim_on_friday(athlete, tmp_path, sessions, 45)
    report = _report(athlete)
    row = next(r for r in report.sessions if r.session_id == "s_predict003")
    assert row.prediction.load_untimed is True and row.prediction.note == UNTIMED_LOAD
    assert next(d for d in row.deltas if d.metric == "load").planned is None
    assert report.sessions_load_untimed == 1 and report.load.planned is None


def test_a_swim_edited_after_it_started_is_scored_on_the_record_in_force(athlete, tmp_path):
    """Today's session stays editable until the sync matches it, so a recomputation would score
    the swim against a plan rewritten to it. A record issued under the flat rule is read as it is."""
    def friday(minutes: int) -> str:
        return endurance_session(sport="swim", day="fri", minutes=minutes, workout_type="aerobic_endurance",
                                 sid="s_predict003")

    sessions = _sessions()
    sessions[2] = friday(45)
    _write_week(sessions)
    recorded = PredictionRecord.model_validate(_revisions(athlete, "s_predict003")[0][1])
    assert (recorded.load.tss, recorded.load.basis) == (swim_load(45 * 60.0), ["swim_flat_rate"])
    after_the_start = dt.datetime(2026, 10, 2, 9, 0, tzinfo=UTC)  # the swim began at 07:00
    with time_machine.travel(after_the_start, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(_one(friday(70)), base_revision=None, week=NEXT_WEEK, reason="what was swum")
    assert len(_revisions(athlete, "s_predict003")) == 2
    _swim_on_friday(athlete, tmp_path, [*sessions[:2], friday(70), *sessions[3:]], 70)
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict003")
    assert row.prediction.ref == "s:s_predict003@1"
    assert next(d for d in row.deltas if d.metric == "load").planned == swim_load(45 * 60.0)


@pytest.mark.parametrize("old_scale", [False, True], ids=["flat-record", "record-before-the-flat-rule"])
def test_a_swims_partial_minutes_are_never_compared(athlete, tmp_path, monkeypatch, old_scale):
    """2 000 m the record's CSS times and an open step nothing does: the stored minutes are the
    metres' alone."""
    open_step = (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: by feel\n"
        "          prescription: {mode: open, open_instruction: easy swimming by feel}\n"
    )
    sessions = _sessions()
    sessions[2] = endurance_session(sport="swim", day="fri", minutes=None, workout_type="aerobic_endurance",
                                    sid="s_predict003", structure_yaml=_OFFSET_SWIM + open_step)
    if old_scale:
        _on_the_old_scale(monkeypatch)
    _write_week(sessions)
    _swim_on_friday(athlete, tmp_path, sessions, 60)
    row = next(r for r in _report(athlete).sessions if r.session_id == "s_predict003")
    assert row.prediction.load_untimed is True
    assert next(d for d in row.deltas if d.metric == "load").planned is None


# An estimate that raises (survey A-15): the session counts as unestimated and its week's planned
# load is not summed, where it was left out of the sum unflagged; a bug in the estimator propagates.


def _estimate_raising(monkeypatch, sport: str, error: type[Exception]) -> None:
    real = execution.estimate_session_tss

    def failing(session, profile, zone_sets):
        if session.sport == sport:
            raise error("cannot read it")
        return real(session, profile, zone_sets)

    monkeypatch.setattr(execution, "estimate_session_tss", failing)


def test_a_strength_estimate_that_raises_leaves_the_week_load_unsummed(athlete, monkeypatch):
    _write_week()
    assert _report(athlete).load.planned is not None
    _estimate_raising(monkeypatch, "strength", ValueError)
    report = _report(athlete)
    row = next(r for r in report.sessions if r.session_id == "s_predict004")
    assert "planned_load_unestimated" in row.flags
    assert next(d for d in row.deltas if d.metric == "load").planned is None
    assert report.sessions_load_unestimated == 1 and report.load.planned is None


def test_an_old_swim_records_recompute_that_raises_leaves_the_week_load_unsummed(athlete, monkeypatch):
    sessions = _sessions()
    sessions[2] = endurance_session(sport="swim", day="fri", minutes=45, workout_type="aerobic_endurance",
                                    sid="s_predict003")
    _on_the_old_scale(monkeypatch)
    _write_week(sessions)
    _estimate_raising(monkeypatch, "swim", ArithmeticError)
    report = _report(athlete)
    row = next(r for r in report.sessions if r.session_id == "s_predict003")
    assert "planned_load_unestimated" in row.flags and row.prediction.status == "predicted"
    assert report.sessions_load_unestimated == 1 and report.load.planned is None


def test_a_bug_in_the_estimator_is_not_swallowed(athlete, monkeypatch):
    _write_week()
    _estimate_raising(monkeypatch, "strength", AttributeError)
    with pytest.raises(AttributeError):
        _report(athlete)
