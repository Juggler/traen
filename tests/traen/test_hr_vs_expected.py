"""``plan_compare`` carries ``hr_vs_expected`` for matched steady bouts (session stimulus W2b,
the doc's W2 item 5).

A bike session of 3 x 12 min at 70 % of FTP is matched by a ride whose three detected work
bouts sit where the plan put them; the stored stream holds their HR. With the bike's Z2
enabled, each matched bout gets its observed mean from minute 3 against Coggan's range
(110-134 bpm at an LTHR of 160), and the row summarises them. Not enabled, nothing is
read; in heat the bouts are conditions-affected, not scored.

The expected side is the prediction recorded when the plan was written, the day before
(session stimulus W2c), so the fixture issues it then, with the bike's Z2 enabled.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from tests.traen.analytics.execution_week import link_for, seed_activity, write_plan_week
from tests.traen.prediction_fixtures import issue_predictions
from traen.analytics.execution import HrStream, build_week_execution_report
from traen.analytics.response import expected as E
from traen.db.models import ActivityResult, ActivityStream
from traen.db.session import get_engine, session_scope
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream

_ISO = "2026-W24"
_WEEK = """\
iso_week: "2026-W24"
sessions:
  - id: s_hrvexp0001
    day: tue
    sport: bike
    title: Steady blocks
    purpose: aerobic
    prescription:
      description: Three steady blocks.
      general_info:
        title: Steady blocks
        purpose: aerobic
        workout_type: endurance
        estimated_duration_minutes: 60.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          prescription: {mode: time, time_minutes: 10.0}
        - type: repeat
          name: Blocks
          intent: work
          repeat: {count: 3}
          children:
            - type: segment
              name: Steady
              intent: work
              prescription: {mode: time, time_minutes: 12.0}
              targets:
                intensity: {percent: 70.0, of: ftp}
            - type: segment
              name: Easy
              intent: recovery
              prescription: {mode: time, time_minutes: 4.0}
"""
METRICS = {"ftp": 250.0, "lthr_bike": 160.0}
STEP = 5
#: Three bouts of 12 min, 4 min apart, after a 10-min warm-up, and the HR each holds.
BOUTS = [(600, 1320, 120.0), (1560, 2280, 150.0), (2520, 3240, 125.0)]


def _analysis() -> dict:
    bouts = [
        {"duration_sec": end - start, "start_sec": start, "end_sec": end, "avg_power": 175, "avg_hr": int(hr)}
        for start, end, hr in BOUTS
    ]
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": [{"duration_sec": 240}, {"duration_sec": 240}]}]}


def _hr_channel() -> list[float | None]:
    hr: list[float | None] = [100.0] * (3600 // STEP)
    for start, end, bpm in BOUTS:
        for i in range(start // STEP, end // STEP):
            # The first 3 min of each bout are still rising: never scored.
            hr[i] = 95.0 if i < (start + 180) // STEP else bpm
    return hr


def _seed(tmp_path, monkeypatch, *, enabled: frozenset, anchors: dict):
    """The week, written (its prediction recorded) the day before the ride with ``enabled``
    in force and against ``anchors``; then the ride and its stored HR stream."""
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    write_plan_week(data_root, _ISO, _WEEK)
    with monkeypatch.context() as m:
        m.setattr(E, "EXPECTED_HR_ENABLED", enabled)
        issue_predictions(_ISO, anchors, at=datetime(2026, 6, 8, 12, 0, tzinfo=UTC))
    planned = link_for(_ISO, _WEEK, sport="bike")
    activity_id = seed_activity(
        started_at=datetime(2026, 6, 9, 7, 0, tzinfo=UTC), sport=SportType.BIKE,
        planned_session_id=planned, duration_minutes=60, interval_analysis=_analysis(),
    )
    engine = get_engine()
    with session_scope(engine) as s:
        row = s.get(ActivityResult, uuid.UUID(activity_id))
        s.add(ActivityStream(
            activity_result_id=row.id, step_s=STEP, start_ts=row.started_at,
            payload=encode_stream(StreamPayload(step_s=STEP, channels={"hr": _hr_channel()}, interpolated_seconds=0)),
        ))
    return engine, activity_id


@pytest.fixture()
def week(tmp_path, monkeypatch):
    return _seed(tmp_path, monkeypatch, enabled=frozenset({("bike", "Z2")}), anchors=METRICS)


def _report(engine):
    with session_scope(engine) as s:
        report = build_week_execution_report(s, _ISO, as_of=datetime(2026, 6, 14).date(), metrics=METRICS,
                                             zone_sets={})
    (session,) = report.sessions
    return session


def test_matched_steady_bouts_carry_hr_vs_expected(week):
    engine, _ = week
    row = _report(engine)
    assert row.adherence_applicable
    scores = [b.hr_vs_expected for b in row.bouts]
    assert [s.verdict for s in scores] == ["within", "above", "within"]
    assert [s.observed_mean_bpm for s in scores] == [120.0, 150.0, 125.0]  # from minute 3: the rise is left out
    assert (scores[0].expected_low_bpm, scores[0].zone) == (110, "Z2")
    assert scores[0].expected_high_bpm == round(134 * (1 + 0.02 * 120 / 1800))  # drift past minute 10
    assert row.hr_vs_expected == "2 of 3 steady bouts within expected HR; 1 above expected HR"
    dumped = row.model_dump(mode="json", exclude_none=True)
    assert dumped["bouts"][1]["hr_vs_expected"]["verdict"] == "above"


def test_heat_marks_the_bouts_conditions_affected(week):
    engine, activity_id = week
    with session_scope(engine) as s:
        s.get(ActivityResult, uuid.UUID(activity_id)).weather = {"temp_c": 33.0}
    row = _report(engine)
    assert {b.hr_vs_expected.verdict for b in row.bouts} == {"not_comparable"}
    assert all(b.hr_vs_expected.reason == "conditions-affected: 33 C" for b in row.bouts)
    assert row.hr_vs_expected == "3 of 3 steady bouts not comparable"


def test_not_enabled_nothing_is_scored_and_no_stream_is_read(tmp_path, monkeypatch):
    """Not enabled when the session was written: no bout's prediction carries an expected
    HR, so nothing is scored and the stream is never decoded."""
    from traen.analytics import execution

    engine, _ = _seed(tmp_path, monkeypatch, enabled=frozenset(), anchors=METRICS)
    calls = []
    monkeypatch.setattr(execution, "_hr_stream", lambda db, aid: calls.append(aid))
    row = _report(engine)
    assert row.hr_vs_expected is None and all(b.hr_vs_expected is None for b in row.bouts)
    assert calls == []


def test_no_lthr_nothing_is_scored(tmp_path, monkeypatch):
    """No usable LTHR when the session was written: no expected HR was recorded."""
    engine, _ = _seed(tmp_path, monkeypatch, enabled=frozenset({("bike", "Z2")}), anchors={"ftp": 250.0})
    assert _report(engine).hr_vs_expected is None


def test_the_score_reads_the_record_not_todays_tables_or_anchors(week, monkeypatch):
    """Session stimulus W2c: after the prediction, a new LTHR, another correspondence and
    another enabled set change neither the expected range nor the score."""
    engine, _ = week
    before = _report(engine)
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset())
    monkeypatch.setattr(E, "COGGAN_HR_FOR_POWER", {**E.COGGAN_HR_FOR_POWER, "Z2": (0.50, 0.60)})
    with session_scope(engine) as s:
        report = build_week_execution_report(s, _ISO, as_of=datetime(2026, 6, 14).date(),
                                             metrics={"ftp": 300.0, "lthr_bike": 180.0}, zone_sets={})
    (after,) = report.sessions
    assert [b.hr_vs_expected for b in after.bouts] == [b.hr_vs_expected for b in before.bouts]
    assert after.hr_vs_expected == before.hr_vs_expected == (
        "2 of 3 steady bouts within expected HR; 1 above expected HR"
    )


def test_a_pause_is_not_ridden_and_a_fault_counts_only_where_the_bout_is():
    """The own range's limits count recorded time (the code review's finding, 2026-12-23): ten minutes ridden, five
    paused, ten ridden."""
    stored = HrStream(hr=[130.0] * 120 + [None] * 60 + [130.0] * 120, step_s=5, faults=[(0.0, 300.0)])
    assert (stored.recorded_s(300, 1500), stored.recorded_s(0, 1500)) == (900.0, 1200.0)
    assert stored.faulty(200, 1500) and not stored.faulty(300, 1500)
