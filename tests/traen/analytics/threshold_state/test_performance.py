"""Guard work performed, not elapsed time on the CI runner.

Real rows exercise the selection pipeline. These tests catch expensive reads
even when their query count stays flat as the athlete's history grows.
"""
from collections import Counter
from datetime import date, datetime, timedelta

from sqlalchemy import event

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import derive_workout_candidates, load_stored_candidates
from traen.analytics.threshold_state.models import AnchorId, AnchorSport
from traen.analytics.threshold_state.service import get_threshold_state
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import ActivityResult, ActivitySplit, RawActivity, ThresholdAnchorCandidate
from traen.enums import SportType
from traen.memo import analytics_memo, bounded_reads


def test_ordinary_plan_links_load_no_activity_objects_or_laps(db_session):
    """A hundred linked training sessions are metadata, not protocol evidence."""
    db_session.add(PlanWeek(iso_week="2026-W14", revision=1))
    db_session.flush()
    db_session.add(PlanSession(
        id="s_ordinary", iso_week="2026-W14", ordinal=0, day="wed", sport="bike",
        title="Endurance", prescription={"general_info": {"workout_type": "endurance"}}, revision=1,
    ))
    for i in range(100):
        raw = RawActivity(provider="test", provider_activity_id=str(i), raw_data={}, generated_by="test")
        db_session.add(raw)
        db_session.flush()
        activity = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.BIKE,
            planned_session_id="s_ordinary", started_at=datetime(2026, 4, 1),
            duration_minutes=60, generated_by="test", rpe=9,
        )
        db_session.add(activity)
        db_session.flush()
        db_session.add(ActivitySplit(
            activity_result_id=activity.id, split_order=0, duration_seconds=1200, avg_power=300,
        ))
    db_session.flush()
    db_session.expunge_all()  # Do not let the seed's identity map hide ORM loads.
    loaded = Counter()

    def count_loaded(session, instance):
        loaded[type(instance)] += 1

    event.listen(db_session, "loaded_as_persistent", count_loaded)
    try:
        with analytics_memo():
            for day in (2, 3, 4):
                assert derive_workout_candidates(db_session, AnchorSport.CYCLING, datetime(2026, 4, day)) == []
    finally:
        event.remove(db_session, "loaded_as_persistent", count_loaded)
    assert loaded[ActivityResult] == 0
    assert loaded[ActivitySplit] == 0


def test_historical_anchor_selections_preserve_dates_and_recency(db_session):
    for i in range(5):
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250 + i, "W",
                      date(2026, 1, 1) + timedelta(days=i * 20))
    db_session.flush()
    dates = [datetime(2026, 1, 15), datetime(2026, 3, 1), datetime(2026, 6, 1)]

    def read(when):
        return [c.model_dump() for c in load_stored_candidates(
            db_session, AnchorSport.CYCLING, [AnchorId.FTP], when, lookback_days=90,
        )]

    expected = [read(when) for when in dates]
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "FROM threshold_anchor_candidates" in statement:
            queries.append(statement)

    event.listen(db_session.bind, "before_cursor_execute", capture)
    try:
        with analytics_memo():
            assert [read(when) for when in dates] == expected
            assert [read(when.replace(hour=12)) for when in dates] == expected
    finally:
        event.remove(db_session.bind, "before_cursor_execute", capture)
    # Under a request memo one whole-table read serves every date: a selection
    # replayed across a history (the Stats threshold history) costs no read per date.
    assert len(queries) == 1, "Replayed selections read the candidate table more than once"


def test_anchor_projection_preserves_selection_without_execution_review(db_session, monkeypatch):
    import traen.analytics.execution_flags as execution

    calls = []

    def overshoot(*args, **kwargs):
        calls.append(1)
        return {"bike"}

    monkeypatch.setattr(execution, "chronic_overshoot_sports", overshoot)
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 270, "W", date(2026, 4, 1))
    db_session.flush()
    args = dict(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None,
        as_of=datetime(2026, 4, 2), include_candidates=True,
        max_candidates_per_anchor=5, include_stale_candidates=False,
        session=db_session,
    )
    with analytics_memo():
        light = get_threshold_state(**args, include_execution_flags=False)
        assert calls == []
        full = get_threshold_state(**args)
    assert len(calls) == 1
    for sport in light.sport_states:
        a, b = light.sport_states[sport], full.sport_states[sport]
        assert a.interpretation.authoritative_anchors == b.interpretation.authoritative_anchors
        assert a.interpretation.action_flags != b.interpretation.action_flags
        assert a.confidence == b.confidence
        assert a.raw_evidence == b.raw_evidence


def test_bounded_selection_keeps_own_history_without_loading_old_candidates(db_session):
    """A bounded screen retains each selection date's horizon, never a whole-table scan."""
    for day, value in [(date(2020, 1, 1), 200), (date(2026, 1, 1), 250), (date(2026, 6, 1), 280)]:
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, value, "W", day)
    db_session.flush()

    def read(when):
        return get_threshold_state(
            sports=None, anchor_ids=[AnchorId.FTP], anchor_families=None, as_of=when,
            include_candidates=True,
            max_candidates_per_anchor=5, include_stale_candidates=True,
            session=db_session, include_execution_flags=False,
        ).model_dump()

    dates = [datetime(2026, 6, 15), datetime(2026, 1, 15)]
    expected = [read(day) for day in dates]
    db_session.expunge_all()
    loaded = []

    def record(session, instance):
        if isinstance(instance, ThresholdAnchorCandidate):
            loaded.append(instance.source_date)

    event.listen(db_session, "loaded_as_persistent", record)
    try:
        with analytics_memo(), bounded_reads():
            assert [read(day) for day in dates] == expected
    finally:
        event.remove(db_session, "loaded_as_persistent", record)
    assert loaded and date(2020, 1, 1) not in loaded
