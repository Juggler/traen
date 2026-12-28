"""Tests for traen.sync.manual — the manual-activity write path.

Covers the load-estimation ladder end to end (explicit / planned-session /
RPE / sport-default), the duplicate guard, retransform reproducibility, the
manual-only delete guard, and the dashboard completion materialise/remove
round-trip.
"""

from __future__ import annotations

import datetime as dt
import uuid as _uuid
import zoneinfo

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

import traen.timezone as tz
from tests.traen.activity_fixtures import add_raw
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, ActivitySplit, RawActivity
from traen.db.session import session_scope
from traen.enums import LoadBasis, SportType
from traen.interactions.input_log import APP
from traen.interactions.session_report_write import put_session_report
from traen.rpe import manual_session_if
from traen.schemas.manual_activity import MAX_LOGGED_LOAD, ManualActivityLog
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthCompletionLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.swim_load import swim_load
from traen.sync.manual import (
    ManualLogError,
    delete_manual_activity,
    log_manual_activity,
    materialize_completion,
    remove_completion,
)
from traen.sync.service import SyncService

_CPH = zoneinfo.ZoneInfo("Europe/Copenhagen")


@pytest.fixture(autouse=True)
def _utc_zone(monkeypatch):
    """`start_time` is athlete-LOCAL and converts through the athlete's zone —
    the process zone when nothing is stored — so every absolute instant
    asserted below would drift with the host's zone (a Copenhagen developer
    box vs a UTC CI runner). Pin UTC here; the tests that exercise the
    conversion pin Copenhagen for themselves."""
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)


def _log(**kw) -> ManualActivityLog:
    base = dict(
        sport="other",
        title="Paddle match",
        date=dt.date(2026, 7, 9),
        duration_minutes=60,
        source="chat",
    )
    base.update(kw)
    return ManualActivityLog.model_validate(base)


# ── log_manual_activity ──────────────────────────────────────────────────────


def test_log_persists_raw_and_result(engine):
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log())
        assert res.activity_key.startswith("man_")
        assert res.load_score == 15.0  # OTHER default: 15 TSS/h, erring low
        assert res.load_basis == "duration"  # the column's basis (sport_default's LoadBasis)
        assert "Paddle match" in res.display

    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalar_one()
        assert raw.provider == "manual"
        assert raw.generated_by == "chat"
        assert raw.processed is True
        act = session.execute(select(ActivityResult)).scalar_one()
        assert act.sport_type == SportType.OTHER
        assert act.title == "Paddle match"
        assert act.generated_by == "chat"
        assert act.data_tier == "manual"
        assert act.load_basis == LoadBasis.DURATION  # sport_default: the flat per-hour constant
        assert act.started_at == dt.datetime(2026, 7, 9, 12, 0)  # naive UTC on read


def test_rpe_ladder_errs_low(engine):
    """Owner calibration: 60 min easy yoga (RPE 2) lands near zero."""
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log(title="Easy yoga", rpe=2))
        assert res.load_score == 6.1  # Friel read three points lower (traen.rpe, D4)
        assert res.load_basis == "rpe"


def test_explicit_load_wins(engine):
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log(rpe=5, load_score=77.0))
        assert res.load_score == 77.0
        assert res.load_basis == "explicit"


def test_reported_fields_land_on_the_result(engine):
    with session_scope(engine) as session:
        log_manual_activity(
            session,
            _log(
                sport="run",
                title="Trail run",
                start_time=dt.time(7, 30),
                distance_km=10.0,
                avg_hr=150,
                rpe=6,
                notes="Felt strong",
            ),
        )
    with session_scope(engine) as session:
        act = session.execute(select(ActivityResult)).scalar_one()
        assert act.started_at == dt.datetime(2026, 7, 9, 7, 30)  # naive UTC on read
        assert act.distance_km == 10.0
        assert act.avg_hr == 150
        # `rpe` is the athlete's own 1-10; `workout_rpe` is Garmin's CR10 x 10
        # copy and a self-report has no device, so the manual path leaves it
        # unset. Writing the 1-10 value there read a reported RPE 6 as the
        # watch's 0.6 on the activity detail.
        assert act.rpe == 6 and act.workout_rpe is None
        assert act.athlete_notes == "Felt strong"
        assert act.avg_pace == "6:00"  # 60 min / 10 km


def test_a_log_is_stamped_as_it_is_stored_not_as_its_transaction_began(engine):
    """A message the athlete sent between the two would hide the log from the coach (``traen.chat.clock``)."""
    with session_scope(engine) as session:
        assert session.execute(select(RawActivity.id)).all() == []  # the transaction is open from here
        before = session.execute(select(func.clock_timestamp())).scalar_one()
        log_manual_activity(session, _log())
        assert session.execute(select(RawActivity.ingested_at > before)).scalar_one()


def test_duplicate_guard_same_day(engine):
    with session_scope(engine) as session:
        log_manual_activity(session, _log())
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError, match="already covers this window"):
            log_manual_activity(session, _log())
        # explicit override still works, and a different sport never conflicts
        log_manual_activity(session, _log(), allow_duplicate=True)
        log_manual_activity(session, _log(sport="swim", title="Open water dip"))


def test_duplicate_guard_interval_overlap(engine):
    """With reported start times the guard is interval-precise: an adjacent,
    non-overlapping session on the same day is allowed."""
    with session_scope(engine) as session:
        log_manual_activity(session, _log(start_time=dt.time(7, 0)))
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError):
            log_manual_activity(session, _log(start_time=dt.time(7, 30)))
        log_manual_activity(session, _log(start_time=dt.time(9, 0), title="Second match"))


def test_retransform_reproduces_manual_result(engine):
    """Marking the raw unprocessed and retransforming yields the same derived
    row — the payload is the canonical source, exactly like a Garmin raw."""
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log(rpe=8))
        first_load = res.load_score

    with session_scope(engine) as session:
        session.execute(update(RawActivity).values(processed=False))

    with session_scope(engine) as session:
        stats = SyncService(session).retransform()
        assert stats == {"transformed": 1, "transform_failed": 0}

    with session_scope(engine) as session:
        act = session.execute(select(ActivityResult)).scalar_one()  # replaced, not duplicated
        assert act.load_score == first_load == 60.0
        assert act.data_tier == "manual"


def test_delete_manual_activity(engine):
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log())
    with session_scope(engine) as session:
        summary = delete_manual_activity(session, res.activity_key)
        assert summary["deleted"][0]["title"] == "Paddle match"
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult)).scalars().all() == []
        assert session.execute(select(RawActivity)).scalars().all() == []
        with pytest.raises(ManualLogError, match="no manually-logged activity"):
            delete_manual_activity(session, res.activity_key)


def test_delete_never_touches_garmin_rows(engine):
    with session_scope(engine) as session:
        raw = RawActivity(
            provider="garmin",
            provider_activity_id="g-123",
            raw_data={},
            generated_by="sync",
            processed=True,
        )
        session.add(raw)
        session.flush()
        session.add(
            ActivityResult(
                raw_activity_id=raw.id,
                sport_type=SportType.RUN,
                started_at=dt.datetime(2026, 7, 9, 7, 0, tzinfo=dt.timezone.utc),
                duration_minutes=45,
                generated_by="sync",
            )
        )
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError):
            delete_manual_activity(session, "g-123")
        assert session.execute(select(ActivityResult)).scalar_one() is not None


# ── dashboard completion (materialise / remove) ──────────────────────────────

_ISO_WEEK = "2026-W28"  # Monday 2026-07-06

_STRENGTH_WEEK_YAML = f"""\
iso_week: {_ISO_WEEK}
sessions:
  - id: s_str0000001
    day: mon
    sport: strength
    title: Lower Strength
    purpose: test
    prescription:
      description: Lower body strength
      general_info:
        title: Lower Strength
        workout_type: strength
        estimated_duration_minutes: 60.0
        purpose: test
        equipment_needed: []
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {{kind: straight_sets}}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {{mode: reps, sets: 1, reps: {{min: 5, max: 5}}, side: bilateral}}
              load_prescription: {{mode: kg, min: 80, max: 85}}
              effort_target: {{mode: rir, min: 2, max: 2}}
"""

_SWIM_WEEK_YAML = f"""\
iso_week: {_ISO_WEEK}
sessions:
  - id: s_swim000001
    day: tue
    sport: swim
    title: "D02 — CSS sets"
    purpose: aerobic sets
    prescription:
      description: aerobic swim
      general_info: {{title: CSS sets, purpose: aerobic, workout_type: aerobic_endurance,
        estimated_duration_minutes: 60.0, estimated_distance_meters: 1400.0,
        pool_length: "25m", difficulty: 4}}
      session_structure:
        - {{type: segment, name: Warm-up, intent: warmup, activity: easy_swim,
           prescription: {{mode: distance, distance_meters: 400.0}},
           targets: {{rpe: {{min: 2, max: 3}}}}}}
        - type: repeat
          name: Main
          intent: work
          repeat: {{count: 8, label: "8 × 100"}}
          children:
            - {{type: segment, name: 100 swim, activity: swim, intent: work,
               prescription: {{mode: distance, distance_meters: 100.0}},
               targets: {{rpe: {{min: 3, max: 4}}}}}}
            - {{type: segment, name: Rest, activity: rest, intent: recovery,
               recovery: {{style: wall_rest, guidance: 15 s}},
               prescription: {{mode: time, time_seconds: 15.0}}}}
"""


def _swim_report(**kw) -> SwimReport:
    """A confirmed three-set report: 400 warm-up, 8x100 on 1:40 held at 1:25,
    200 down. The work set's pace and send-off are the athlete's own numbers;
    the warm-up and cool-down times are the parser's."""
    base = dict(
        text="30 min\n400 warm up\n8x100 on 1:40, holding 1:25\n200 down",
        total_minutes=30,
        pool_length_m=25,
        css_seconds_per_100m=85.0,
        confirmed=True,
        sets=[
            SwimSet(
                order=1, label="400 warm up", intent="warmup",
                reps=1, rep_distance_m=400, rep_seconds=480,
                stated=["rep_distance_m"],
            ),
            SwimSet(
                order=2, label="8x100 on 1:40, holding 1:25", intent="work",
                reps=8, rep_distance_m=100, rep_seconds=85, send_off_seconds=100,
                stated=["rep_distance_m", "rep_seconds", "send_off_seconds"],
            ),
            SwimSet(
                order=3, label="200 down", intent="cooldown",
                reps=1, rep_distance_m=200, rep_seconds=240,
                stated=["rep_distance_m"],
            ),
        ],
    )
    base.update(kw)
    return SwimReport.model_validate(base)


def test_a_strength_tick_scores_what_a_recording_without_hr_scores(engine, seed_coach_db):
    """E-S94: an hour of planned strength ticked done with no RPE takes the planned load,
    and that equals what a synced Garmin recording of the same hour with no heart-rate
    anchor scores (the duration fallback), so the tick and the recording agree."""
    from traen.transformers.garmin import GarminTransformer

    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        tick = materialize_completion(session, "s_str0000001")
    recorded = GarminTransformer().transform(
        {"activityType": {"typeKey": "strength_training"}, "startTimeGMT": "2026-07-06T08:00:00.0",
         "duration": 3600.0},
        {}, fit_data=None,
    )
    assert tick.load_basis == "planned"
    assert recorded.load_basis == LoadBasis.DURATION
    assert tick.load_score == recorded.load_score == 30.0


def test_a_plan_session_is_found_as_the_callers_own_transaction_holds_it(engine, seed_coach_db):
    """``find_plan_session`` reads in the caller's session (H-4): a session the caller has just
    changed, and not committed, is found as changed. It loaded the whole plan on a second
    connection, which saw only what was committed."""
    from traen.db.scoped import get_plan_session
    from traen.sync.manual import find_plan_session

    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        get_plan_session(session, "s_str0000001").title = "Moved to the gym"
        session.flush()
        match, planned = find_plan_session(session, "s_str0000001")
        assert planned.title == match["title"] == "Moved to the gym"
        assert find_plan_session(session, "s_str0000404") is None
        session.rollback()


def test_a_link_its_column_cannot_hold_fails_the_log_and_stores_nothing(engine):
    """What the transform has pending when plan matching opens its savepoint is flushed outside
    matching's try, so a write the database refuses fails the log. ``begin_nested`` flushed it
    inside the try, which rolled back the raw's own savepoint and swallowed the error: the log
    returned a load and the self-report was stored processed with no result. Here the pending write
    is the log's own link, longer than its column."""
    with pytest.raises(DBAPIError), session_scope(engine) as session:
        log_manual_activity(session, _log(planned_session_id="s_" + "x" * 200), match_plan=True)
    with session_scope(engine) as session:
        assert session.execute(select(RawActivity)).first() is None
        assert session.execute(select(ActivityResult)).first() is None


def _strength_week_with_load(tss: float) -> str:
    """The strength week with ``estimated_tss`` stored on its one 60-minute session."""
    return _STRENGTH_WEEK_YAML.replace(
        "        estimated_duration_minutes: 60.0\n",
        f"        estimated_duration_minutes: 60.0\n        estimated_tss: {tss}\n",
    )


def _written_before_829(engine) -> None:
    """Date the seeded strength row's writes (its revisions and its ``updated_at``) before issue
    829, as a pre-829 row is."""
    from traen.db.coach_models import PlanRevision, PlanSession

    with session_scope(engine) as session:
        session.execute(update(PlanSession).values(updated_at="2026-11-20T09:00:00+00:00"))
        session.execute(
            update(PlanRevision).where(PlanRevision.entity_kind == "session").values(ts="2026-11-20T09:00:00+00:00")
        )


def test_a_later_revision_that_keeps_the_old_default_does_not_make_it_authored(engine, seed_coach_db):
    """The load's own clock is the revision that set it, not ``updated_at``: a revision cut after
    829 that carries the frozen 40/h value unchanged (a title, an ordinal shift) leaves it legacy,
    while a revision after 829 that sets the value makes it authored."""
    from traen.db.coach_models import PlanRevision, PlanSession

    seed_coach_db(weeks={_ISO_WEEK: _strength_week_with_load(40.0)})
    _written_before_829(engine)
    later = "2026-11-24T09:00:00+00:00"
    with session_scope(engine) as session:
        row = session.execute(select(PlanSession)).scalar_one()
        first = session.execute(select(PlanRevision).where(PlanRevision.entity_kind == "session")).scalar_one()
        content = {**first.content, "title": "Lower Strength, renamed"}
        session.add(PlanRevision(entity_kind="session", entity_id=row.id, revision=row.revision + 1,
                                 content=content, author="operator", ts=later))
        row.revision += 1
        row.updated_at = later
    with session_scope(engine) as session:
        assert materialize_completion(session, "s_str0000001").load_score == 30.0
        remove_completion(session, "s_str0000001")

    with session_scope(engine) as session:
        row = session.execute(select(PlanSession)).scalar_one()
        gi = {**content["prescription"]["general_info"], "estimated_tss": 55.0}
        session.add(PlanRevision(entity_kind="session", entity_id=row.id, revision=row.revision + 1,
                                 content={**content, "prescription": {**content["prescription"], "general_info": gi}},
                                 author="operator", ts="2026-11-24T10:00:00+00:00"))
        gi40 = {**gi, "estimated_tss": 40.0}
        session.add(PlanRevision(entity_kind="session", entity_id=row.id, revision=row.revision + 2,
                                 content={**content, "prescription": {**content["prescription"], "general_info": gi40}},
                                 author="operator", ts="2026-11-24T11:00:00+00:00"))
        row.revision += 2
    with session_scope(engine) as session:
        assert materialize_completion(session, "s_str0000001").load_score == 40.0


def test_a_tick_reads_the_legacy_frozen_plan_load_as_unauthored(engine, seed_coach_db):
    """Issue 829 follow-up: a plan row written before issue 829 holds the 40/h default as its
    ``estimated_tss``; ticking it done scores the live 30/h, as a session written after it does."""
    seed_coach_db(weeks={_ISO_WEEK: _strength_week_with_load(40.0)})
    _written_before_829(engine)
    with session_scope(engine) as session:
        tick = materialize_completion(session, "s_str0000001")
    assert (tick.load_basis, tick.load_score) == ("planned", 30.0)


def test_a_load_authored_after_829_that_equals_the_old_default_is_kept(engine, seed_coach_db):
    """Since 829 nothing freezes a default, so 40 for 60 minutes on a row written after it is
    authored: the tick scores 40.0 and the refreeze leaves it."""
    from traen.sync.manual import refreeze_strength_plan_loads

    seed_coach_db(weeks={_ISO_WEEK: _strength_week_with_load(40.0)})  # written now, after 829
    with session_scope(engine) as session:
        tick = materialize_completion(session, "s_str0000001")
    assert (tick.load_basis, tick.load_score) == ("planned", 40.0)
    with session_scope(engine) as session:
        report = refreeze_strength_plan_loads(session, write=True)
    assert (report.examined, report.unresolved, report.changed) == (1, 0, [])
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.load_score)).scalar_one() == 40.0


def _freeze_legacy_tick(engine, load: float) -> None:
    """Put ``load`` in the stored tick's payload, as a tick before issue 829 froze it."""
    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalar_one()
        raw.raw_data = {**raw.raw_data, "load_score": load}
        raw.processed = False
        SyncService(session).retransform()


@pytest.mark.parametrize("stored_plan_load", [None, 40.0])
def test_refreeze_puts_an_old_strength_tick_on_the_live_rate(engine, seed_coach_db, stored_plan_load):
    """Issue 829 follow-up: a retransform replays a tick's frozen plan estimate as stored, so a 40/h tick stays
    40/h; the refreeze freezes it again at today's rule (30/h), whether the plan row stores no
    load or the legacy default, and a dry run writes nothing."""
    from traen.sync.manual import refreeze_strength_plan_loads

    yaml = _STRENGTH_WEEK_YAML if stored_plan_load is None else _strength_week_with_load(stored_plan_load)
    seed_coach_db(weeks={_ISO_WEEK: yaml})
    _written_before_829(engine)
    with session_scope(engine) as session:
        materialize_completion(session, "s_str0000001")
    _freeze_legacy_tick(engine, 40.0)
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.load_score)).scalar_one() == 40.0  # the replay keeps it

    with session_scope(engine) as session:
        dry = refreeze_strength_plan_loads(session, write=False)
    assert (dry.examined, dry.unresolved) == (1, 0)
    assert [(r.date, r.minutes, r.before, r.after) for r in dry.changed] == [(dt.date(2026, 7, 6), 60, 40.0, 30.0)]
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.load_score)).scalar_one() == 40.0

    with session_scope(engine) as session:
        refreeze_strength_plan_loads(session, write=True)
    with session_scope(engine) as session:
        act = session.execute(select(ActivityResult)).scalar_one()
        assert (act.load_score, act.load_basis) == (30.0, LoadBasis.PLANNED)
        assert session.execute(select(RawActivity)).scalar_one().raw_data["load_score"] == 30.0
        # A replay now keeps the live rate, and a second refreeze finds nothing to move.
        session.execute(update(RawActivity).values(processed=False))
        SyncService(session).retransform()
        assert session.execute(select(ActivityResult.load_score)).scalar_one() == 30.0
        assert refreeze_strength_plan_loads(session, write=False).changed == []


def test_refreeze_keeps_an_authored_plan_load_and_an_rpe(engine, seed_coach_db):
    """An authored plan load is frozen again unchanged, and a tick scored by an RPE is not on
    the ``planned_session`` rung, so the refreeze reads neither as stale."""
    from traen.sync.manual import refreeze_strength_plan_loads

    seed_coach_db(weeks={_ISO_WEEK: _strength_week_with_load(55.0)})
    with session_scope(engine) as session:
        tick = materialize_completion(session, "s_str0000001")
    assert tick.load_score == 55.0
    with session_scope(engine) as session:
        log_manual_activity(session, _log(sport="strength", title="Extra", rpe=6))
    with session_scope(engine) as session:
        report = refreeze_strength_plan_loads(session, write=True)
    assert (report.examined, report.unresolved, report.changed) == (1, 0, [])


def test_materialize_completion_roundtrip(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})

    with session_scope(engine) as session:
        res = materialize_completion(session, "s_str0000001")
        assert res.load_basis == "planned"
        assert res.load_score == 30.0  # 60 min · DURATION_FALLBACK_TSS_PER_HOUR[STRENGTH]
        assert res.date == "2026-07-06"
        assert res.session_id == "s_str0000001"

    # second click is idempotent — same row, no duplicate
    with session_scope(engine) as session:
        res2 = materialize_completion(session, "s_str0000001")
        assert res2.activity_key == res.activity_key
        assert len(session.execute(select(ActivityResult)).scalars().all()) == 1

    with session_scope(engine) as session:
        act = session.execute(select(ActivityResult)).scalar_one()
        raw = session.execute(select(RawActivity)).scalar_one()
        assert act.generated_by == "dashboard"
        assert act.sport_type == SportType.STRENGTH
        # Linked to exactly the session the click claimed, by its id.
        assert act.planned_session_id == raw.completion_claim == raw.raw_data["planned_session_id"] == "s_str0000001"

    # untoggle = delete (owner decision)
    with session_scope(engine) as session:
        removed = remove_completion(session, "s_str0000001")
        assert removed["activity_key"] == res.activity_key
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult)).scalars().all() == []
        assert session.execute(select(RawActivity)).scalars().all() == []
        assert remove_completion(session, "s_str0000001") is None


def _strength_actual() -> dict:
    return {
        "block_index": 0,
        "item_index": 0,
        "set_index": 1,
        "title": "Back squat",
        "program_exercise_id": "back-squat",
        "prescription_id": "lower-a-squat",
        "mode": "reps",
        "actual_reps": 5,
        "actual_load": 82.5,
        "load_unit": "kg",
        "load_semantics": "external",
        "side": "bilateral",
        "status": "done",
    }


def test_manual_strength_capture_rejects_duplicate_coordinates():
    with pytest.raises(ValidationError, match="coordinates must be unique"):
        _log(
            sport="strength",
            title="Lower strength",
            strength_sets=[_strength_actual(), _strength_actual()],
        )


def test_strength_completion_capture_roundtrips_and_updates(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    capture = StrengthCompletionLog.model_validate({
        "duration_minutes": 45,
        "rpe": 7,
        "feel": 4,
        "notes": "Stable and controlled",
        "sets": [_strength_actual()],
    })
    with session_scope(engine) as session:
        result = materialize_completion(
            session, "s_str0000001", strength=capture
        )
        assert result.strength_sets_count == 1
        assert result.load_basis == "rpe"
        expected_session_rpe_load = (45 / 60) * manual_session_if(7, 45) ** 2 * 100
        assert result.load_score == pytest.approx(expected_session_rpe_load, abs=0.1)

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.duration_minutes == 45
        assert activity.rpe == 7 and activity.feel == 75  # 4/5 on the column's 0-100 scale
        assert activity.athlete_notes == "Stable and controlled"
        assert activity.strength_sets[0]["program_exercise_id"] == "back-squat"
        assert activity.strength_sets[0]["actual_reps"] == 5
        assert activity.strength_sets[0]["actual_load"] == 82.5

    revised = StrengthCompletionLog.model_validate({
        **capture.model_dump(),
        "sets": [{**capture.sets[0].model_dump(), "actual_reps": 6}],
    })
    with session_scope(engine) as session:
        again = materialize_completion(
            session, "s_str0000001", strength=revised
        )
        assert again.activity_key == result.activity_key
        # Strength load AC-2: the RPE scores the session, never the sets: revised sets, same load.
        assert again.load_score == result.load_score
        assert again.load_basis == "rpe"
        assert len(session.execute(select(ActivityResult)).scalars().all()) == 1
        assert session.execute(select(ActivityResult)).scalar_one().strength_sets[0][
            "actual_reps"
        ] == 6


def test_swim_report_completion_writes_splits_and_scores_the_stated_total(engine, seed_coach_db):
    """The whole point: a report becomes the same artifacts a device sync would
    have produced. Its load is the flat rate on the stated total, rests included."""
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        result = materialize_completion(
            session, "s_swim000001", swim_report=_swim_report()
        )
        assert result.swim_sets_count == 3
        assert (result.load_score, result.load_basis) == (swim_load(30 * 60.0), "duration")
        assert result.duration_minutes == 30  # the stated total, not the plan's 60

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.sport_type == SportType.SWIM
        # One split per rep, plus one per wall rest: 1 + (8 + 7) + 1.
        splits = session.execute(select(ActivitySplit)).scalars().all()
        assert len(splits) == 17
        # The 8x100 becomes a real interval set, which is what lets adherence
        # score a parsed swim against its prescription like any run.
        assert activity.interval_analysis is not None
        assert len(activity.interval_analysis["sets"]) == 1
        assert activity.interval_analysis["sets"][0]["aggregates"]["rep_count"] == 8


def test_swim_report_upgrades_a_plain_completion(engine, seed_coach_db):
    """Marking done first and reporting afterwards is the ordinary path — the
    plan-shaped row is replaced in place, not duplicated."""
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        plain = materialize_completion(session, "s_swim000001")
        assert (plain.load_score, plain.load_basis) == (swim_load(60 * 60.0), "duration")

    with session_scope(engine) as session:
        upgraded = materialize_completion(
            session, "s_swim000001", swim_report=_swim_report()
        )
        assert upgraded.activity_key == plain.activity_key
        assert (upgraded.load_score, upgraded.load_basis) == (swim_load(30 * 60.0), "duration")
        assert len(session.execute(select(ActivityResult)).scalars().all()) == 1


def test_swim_report_load_is_re_derived_while_the_stored_value_stays(engine, seed_coach_db):
    """The transformer reads no frozen load of a swim, so a retransform replays the rule, and
    the payload keeps what the tick froze: stored values stay stored."""
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        materialize_completion(session, "s_swim000001", swim_report=_swim_report())

    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalar_one()
        stored = ManualActivityLog.model_validate(raw.raw_data)
        assert (stored.load_score, stored.load_basis) == (swim_load(60 * 60.0), "planned_session")
        assert stored.swim_report is not None

        raw.processed = False
        SyncService(session, match_plan=True).transform_one(raw)

    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult)).scalar_one().load_score == swim_load(30 * 60.0)


def test_a_report_with_no_total_whose_sets_fit_the_log_scores_the_logs_minutes(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        result = materialize_completion(session, "s_swim000001", swim_report=_swim_report(total_minutes=None))
        assert (result.duration_minutes, result.load_score) == (60, swim_load(60 * 60.0))


def _swim_payload(session) -> dict:
    return session.execute(select(RawActivity)).scalar_one().raw_data


def test_an_rpe_on_a_ticked_swim_moves_no_load_and_keeps_what_was_frozen(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        ticked = materialize_completion(session, "s_swim000001")
        frozen = (_swim_payload(session)["load_score"], _swim_payload(session)["load_basis"])
        assert frozen == (swim_load(60 * 60.0), "planned_session")
    for rpe in (9, None):
        with session_scope(engine) as session:
            put_session_report(session, ticked.activity_key, SessionReportPatch(session_rpe=rpe), source=APP)
        with session_scope(engine) as session:
            payload = _swim_payload(session)
            assert payload["rpe"] == rpe
            assert (payload["load_score"], payload["load_basis"]) == frozen
            activity = session.execute(select(ActivityResult)).scalar_one()
            assert (activity.load_score, activity.load_basis) == (swim_load(60 * 60.0), LoadBasis.DURATION)


@pytest.mark.parametrize("basis", [None, "explicit", "rpe", "sport_default", "swim_totals", "planned_session"])
def test_an_rpe_never_nulls_a_load_a_swims_payload_states(engine, basis):
    with session_scope(engine) as session:
        logged = log_manual_activity(session, _log(sport="swim", title="Pool", load_score=77.0, load_basis=basis))
        put_session_report(session, logged.activity_key, SessionReportPatch(session_rpe=6), source=APP)
    with session_scope(engine) as session:
        payload = _swim_payload(session)
        assert (payload["rpe"], payload["load_score"], payload["load_basis"]) == (6, 77.0, basis)


def test_a_swim_report_on_a_ticked_swim_keeps_the_frozen_load(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        materialize_completion(session, "s_swim000001")
        frozen = (_swim_payload(session)["load_score"], _swim_payload(session)["load_basis"])
    with session_scope(engine) as session:
        materialize_completion(session, "s_swim000001", swim_report=_swim_report())
    with session_scope(engine) as session:
        payload = _swim_payload(session)
        assert (payload["load_score"], payload["load_basis"]) == frozen == (swim_load(60 * 60.0), "planned_session")
        assert payload["duration_minutes"] == 30


def test_a_swims_re_tick_beside_a_returned_rpe_still_freezes_the_plans_estimate(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        ticked = materialize_completion(session, "s_swim000001")
        put_session_report(session, ticked.activity_key, SessionReportPatch(session_rpe=8), source=APP)
    with session_scope(engine) as session:
        remove_completion(session, "s_swim000001")
    with session_scope(engine) as session:
        again = materialize_completion(session, "s_swim000001")
        assert again.report_reattached is True
        assert (again.load_score, again.load_basis) == (swim_load(60 * 60.0), "duration")
    with session_scope(engine) as session:
        payload = _swim_payload(session)
        assert payload["rpe"] == 8
        assert (payload["load_score"], payload["load_basis"]) == (swim_load(60 * 60.0), "planned_session")


@pytest.mark.parametrize("planned, ticked", [(62.7, 63), (62.5, 63), (62.4, 62), (600.5, 600)])
def test_a_tick_rounds_the_planned_minutes(engine, seed_coach_db, planned, ticked):
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML.replace(
        "estimated_duration_minutes: 60.0", f"estimated_duration_minutes: {planned}"
    )})
    with session_scope(engine) as session:
        result = materialize_completion(session, "s_swim000001")
        assert (result.duration_minutes, result.load_score) == (ticked, swim_load(ticked * 60.0))


def test_preset_linked_completion_is_still_scored_for_adherence(engine, seed_coach_db):
    """Knowing WHICH session this was does not say HOW WELL it was executed.

    A dashboard completion names its plan session in the payload. Treating that
    link as a substitute for scoring left `interval_adherence` NULL on every
    dashboard-logged session — the agent could see a swim's reps and had nothing
    to compare them against.
    """
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        materialize_completion(session, "s_swim000001", swim_report=_swim_report())

    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalar_one()
        assert raw.raw_data["planned_session_id"]  # the preset link is present
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.planned_session_id is not None
        assert activity.interval_adherence is not None
        assert activity.interval_adherence["applicable"] is True


def test_stale_preset_link_falls_back_to_date_matching(engine, seed_coach_db):
    """A preset link that names no session (one since removed, or a place-form link
    no session answered in 2026-11) must not cost the activity its adherence:
    re-match on date+sport and repair it."""
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML})
    with session_scope(engine) as session:
        materialize_completion(session, "s_swim000001", swim_report=_swim_report())

    stale = f"{_ISO_WEEK}:99:tue:swim:d02-css-sets"
    with session_scope(engine) as session:
        raw = session.execute(select(RawActivity)).scalar_one()
        payload = dict(raw.raw_data)
        payload["planned_session_id"] = stale
        raw.raw_data = payload
        raw.processed = False
        SyncService(session, match_plan=True).transform_one(raw)

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.planned_session_id != stale  # repaired, not left dangling
        assert activity.interval_adherence is not None


def test_swim_report_refused_on_a_non_swim_session(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError, match="only valid for a planned swim"):
            materialize_completion(
                session, "s_str0000001", swim_report=_swim_report()
            )


def test_materialize_unknown_session_refused(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError, match="no plan session"):
            materialize_completion(session, "s_nope000000")


def test_materialize_refused_when_device_recorded(engine, seed_coach_db):
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        first = materialize_completion(session, "s_str0000001")
    # swap the linked row's raw to a garmin one → the session is device-claimed
    with session_scope(engine) as session:
        garmin_raw = RawActivity(
            provider="garmin",
            provider_activity_id=str(_uuid.uuid4()),
            raw_data={},
            generated_by="sync",
            processed=True,
        )
        session.add(garmin_raw)
        session.flush()
        session.execute(
            update(ActivityResult).values(raw_activity_id=garmin_raw.id, generated_by="sync")
        )
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError, match="synced activity"):
            materialize_completion(session, "s_str0000001")
    assert first.activity_key  # silence unused warning


# ── Garmin collision: device data wins ───────────────────────────────────────

_GARMIN_RUN = {
    "activityId": "g-run-1",
    "activityName": "Morning Run",
    "startTimeGMT": "2026-07-09 07:00:00",
    "activityType": {"typeKey": "running"},
    "duration": 3600.0,
    "distance": 10000.0,
    "averageHR": 150.0,
}

_GARMIN_STRENGTH = {
    "activityId": "g-strength-1",
    "activityName": "Strength Training",
    "startTimeGMT": "2026-07-09 07:00:00",
    "activityType": {"typeKey": "strength_training"},
    "duration": 3000.0,
    "averageHR": 112.0,
}


def _transform_garmin(session, raw_data: dict) -> None:
    SyncService(session).transform_one(add_raw(session, key=str(raw_data["activityId"]), raw_data=raw_data,
                                               processed=False))


def test_synced_activity_supersedes_manual_report(engine):
    """The athlete logs a run in chat, then the watch syncs the same run:
    the manual row is deleted, its raw flagged, and load counts once."""
    with session_scope(engine) as session:
        res = log_manual_activity(session, _log(sport="run", title="Easy run", rpe=3))

    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_RUN)

    with session_scope(engine) as session:
        acts = session.execute(select(ActivityResult)).scalars().all()
        assert len(acts) == 1  # only the synced row survives
        assert acts[0].generated_by == "sync"
        manual_raw = session.execute(
            select(RawActivity).where(RawActivity.provider == "manual")
        ).scalar_one()
        assert manual_raw.superseded_by == "g-run-1"
        assert res.activity_key == manual_raw.provider_activity_id

    # A retransform never resurrects the superseded report.
    with session_scope(engine) as session:
        session.execute(update(RawActivity).values(processed=False))
    with session_scope(engine) as session:
        SyncService(session).retransform()
    with session_scope(engine) as session:
        acts = session.execute(select(ActivityResult)).scalars().all()
        assert len(acts) == 1 and acts[0].generated_by == "sync"


def test_synced_strength_preserves_manual_sets_on_retransform(engine):
    """One Garmin result survives, carrying athlete-only set/subjective data."""
    with session_scope(engine) as session:
        log_manual_activity(session, _log(
            sport="strength",
            title="Lower strength",
            rpe=7,
            feel=4,
            notes="Stable",
            strength_sets=[_strength_actual()],
        ))
    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_STRENGTH)

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.generated_by == "sync"
        assert activity.duration_minutes == 50
        assert activity.strength_sets[0]["program_exercise_id"] == "back-squat"
        assert activity.strength_sets[0]["actual_load"] == 82.5
        assert activity.rpe == 7 and activity.feel == 75  # 4/5 on the column's 0-100 scale
        assert activity.athlete_notes == "Stable"
        session.execute(update(RawActivity).values(processed=False))

    with session_scope(engine) as session:
        SyncService(session).retransform()
    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.generated_by == "sync"
        assert activity.strength_sets[0]["program_exercise_id"] == "back-squat"
        assert activity.strength_sets[0]["actual_load"] == 82.5


def test_synced_strength_preserves_subjective_capture_without_sets(engine):
    """Subjective context is athlete-owned even when no exact set log exists."""
    with session_scope(engine) as session:
        log_manual_activity(
            session,
            _log(
                sport="strength",
                title="Lower strength",
                rpe=8,
                feel=2,
                notes="Hip felt guarded; stopped early",
            ),
        )
    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_STRENGTH)

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert activity.generated_by == "sync"
        assert activity.strength_sets is None
        assert activity.rpe == 8 and activity.workout_rpe is None
        assert activity.feel == 25  # 2/5 normalised
        assert activity.athlete_notes == "Hip felt guarded; stopped early"


def test_multiple_manual_strength_reports_choose_one_deterministic_capture(engine):
    """One newest set-bearing raw supplies every carried field, including replay."""
    older_set = _strength_actual()
    newer_set = {**_strength_actual(), "actual_reps": 4, "actual_load": 90.0}

    with session_scope(engine) as session:
        older = log_manual_activity(
            session,
            _log(
                sport="strength",
                title="Lower strength old",
                rpe=5,
                feel=4,
                notes="Older report",
                strength_sets=[older_set],
            ),
        )
    with session_scope(engine) as session:
        newer = log_manual_activity(
            session,
            _log(
                sport="strength",
                title="Lower strength corrected",
                rpe=8,
                feel=3,
                notes="Corrected report",
                strength_sets=[newer_set],
            ),
            allow_duplicate=True,
        )
        raws = session.execute(
            select(RawActivity).where(RawActivity.provider == "manual")
        ).scalars().all()
        by_key = {raw.provider_activity_id: raw for raw in raws}
        by_key[older.activity_key].ingested_at = dt.datetime(
            2026, 7, 9, 8, 0, tzinfo=dt.timezone.utc
        )
        by_key[newer.activity_key].ingested_at = dt.datetime(
            2026, 7, 9, 8, 1, tzinfo=dt.timezone.utc
        )

    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_STRENGTH)

    def assert_corrected_capture(activity: ActivityResult) -> None:
        assert activity.strength_sets[0]["actual_reps"] == 4
        assert activity.strength_sets[0]["actual_load"] == 90.0
        assert activity.rpe == 8 and activity.workout_rpe is None
        assert activity.feel == 50  # 3/5 normalised
        assert activity.athlete_notes == "Corrected report"

    with session_scope(engine) as session:
        activity = session.execute(select(ActivityResult)).scalar_one()
        assert_corrected_capture(activity)
        superseded = session.execute(
            select(RawActivity).where(RawActivity.provider == "manual")
        ).scalars().all()
        assert {raw.superseded_by for raw in superseded} == {"g-strength-1"}
        session.execute(update(RawActivity).values(processed=False))

    with session_scope(engine) as session:
        SyncService(session).retransform()
    with session_scope(engine) as session:
        assert_corrected_capture(session.execute(select(ActivityResult)).scalar_one())


def test_confirmed_distinct_report_survives_sync(engine):
    """A report the athlete explicitly confirmed as separate (allow_duplicate
    in chat → confirmed_distinct) is never superseded by a same-day sync."""
    with session_scope(engine) as session:
        log = _log(sport="run", title="Evening shakeout", rpe=2)
        log = log.model_copy(update={"confirmed_distinct": True})
        log_manual_activity(session, log)

    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_RUN)

    with session_scope(engine) as session:
        acts = session.execute(select(ActivityResult)).scalars().all()
        assert len(acts) == 2  # both sessions stand
        assert {a.generated_by for a in acts} == {"chat", "sync"}


def test_non_overlapping_manual_report_survives_sync(engine):
    """A same-sport report with a reported, non-overlapping start time is a
    different session — the sync leaves it alone."""
    with session_scope(engine) as session:
        log_manual_activity(
            session, _log(sport="run", title="Evening run", start_time=dt.time(18, 0), rpe=3)
        )

    with session_scope(engine) as session:
        _transform_garmin(session, _GARMIN_RUN)  # 07:00-08:00

    with session_scope(engine) as session:
        acts = session.execute(select(ActivityResult)).scalars().all()
        assert len(acts) == 2


# ── start_time is athlete-local (audit §2.13) ────────────────────────────────


def test_started_at_is_the_utc_instant_of_the_local_clock_time(monkeypatch):
    """`date` is athlete-local and so is `start_time`: the stored instant is the
    local clock time converted with THAT date's offset — CEST in July, CET in
    January — and the placeholder is local noon, not 12:00 UTC."""
    monkeypatch.setattr(tz, "local_zone", lambda: _CPH)
    summer = _log(sport="run", start_time=dt.time(18, 0))
    assert summer.started_at_utc() == dt.datetime(2026, 7, 9, 16, 0, tzinfo=dt.timezone.utc)
    winter = _log(sport="run", date=dt.date(2026, 1, 9), start_time=dt.time(18, 0))
    assert winter.started_at_utc() == dt.datetime(2026, 1, 9, 17, 0, tzinfo=dt.timezone.utc)
    placeholder = _log()
    assert placeholder.start_time_defaulted
    assert placeholder.started_at_utc() == dt.datetime(2026, 7, 9, 10, 0, tzinfo=dt.timezone.utc)
    # Noon local stays on the reported calendar date in UTC — the same-day
    # fallback of the duplicate guard and the supersession depends on it.
    assert placeholder.started_at_utc().date() == placeholder.date


def test_a_summer_evening_report_meets_the_synced_run_under_the_local_zone(engine, monkeypatch):
    """The audit's latent bug, end to end. The athlete says "ran at 18:00" on a
    July evening; the watch recorded 16:30-17:30 UTC (18:30-19:30 local). Read
    as UTC, the report sat at 18:00-19:00 UTC — outside the device row's
    window — so the guard let it through and the sync left both standing, and
    the load counted twice. Read as local it is 16:00-17:00 UTC: the guard
    refuses it while the device row exists, and a report logged first is
    superseded when the device row arrives."""
    monkeypatch.setattr(tz, "local_zone", lambda: _CPH)
    evening_run = {**_GARMIN_RUN, "startTimeGMT": "2026-07-09 16:30:00"}

    # Device row first: the duplicate guard sees the overlap.
    with session_scope(engine) as session:
        _transform_garmin(session, evening_run)
    with session_scope(engine) as session:
        with pytest.raises(ManualLogError, match="already covers"):
            log_manual_activity(session, _log(sport="run", title="Evening run", start_time=dt.time(18, 0)))
        session.rollback()
        session.execute(update(RawActivity).values(processed=False))
        session.execute(ActivityResult.__table__.delete())
        session.execute(RawActivity.__table__.delete())

    # Report first: the device sync supersedes it.
    with session_scope(engine) as session:
        res = log_manual_activity(
            session, _log(sport="run", title="Evening run", start_time=dt.time(18, 0), rpe=4)
        )
    with session_scope(engine) as session:
        act = session.execute(select(ActivityResult)).scalar_one()
        assert act.started_at == dt.datetime(2026, 7, 9, 16, 0)  # naive UTC on read
    with session_scope(engine) as session:
        _transform_garmin(session, evening_run)
    with session_scope(engine) as session:
        acts = session.execute(select(ActivityResult)).scalars().all()
        assert [a.generated_by for a in acts] == ["sync"]
        manual_raw = session.execute(
            select(RawActivity).where(RawActivity.provider_activity_id == res.activity_key)
        ).scalar_one()
        assert manual_raw.superseded_by == "g-run-1"


# ── the same-day fallback is the ATHLETE'S day (audit §2.14) ────────────────


def test_supersession_and_the_duplicate_guard_match_across_the_utc_boundary(engine):
    """A ride at 00:30 local on 10 July is 22:30 UTC on 9 July. The athlete's
    report says "10 July" with no start time (the noon placeholder). On the
    UTC calendar the two sit on different dates, so the guard let the report
    through and the sync left both rows standing; on the athlete's calendar
    they are the same day — refused while the device row exists, superseded
    when the device row arrives. The zone is the athlete's STORED one here,
    resolved through the tenancy scope, not the process zone."""
    from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
    from traen.db.identity import Athlete

    with session_scope(engine) as session:
        session.get(Athlete, DEFAULT_ATHLETE_ID).timezone = "Europe/Copenhagen"
    night_ride = {
        **_GARMIN_RUN, "activityId": "g-night-1", "activityType": {"typeKey": "cycling"},
        "startTimeGMT": "2026-07-09 22:30:00",
    }

    # Device row first: the same-day guard sees the report as a duplicate.
    with use_athlete(DEFAULT_ATHLETE_ID):
        with session_scope(engine) as session:
            _transform_garmin(session, night_ride)
        with session_scope(engine) as session:
            with pytest.raises(ManualLogError, match="already covers"):
                log_manual_activity(session, _log(sport="bike", title="Night ride", date=dt.date(2026, 7, 10)))
            session.rollback()
            session.execute(update(RawActivity).values(processed=False))
            session.execute(ActivityResult.__table__.delete())
            session.execute(RawActivity.__table__.delete())

        # Report first: the device sync supersedes it.
        with session_scope(engine) as session:
            res = log_manual_activity(
                session, _log(sport="bike", title="Night ride", date=dt.date(2026, 7, 10), rpe=4)
            )
        with session_scope(engine) as session:
            _transform_garmin(session, night_ride)
        with session_scope(engine) as session:
            acts = session.execute(select(ActivityResult)).scalars().all()
            assert [a.generated_by for a in acts] == ["sync"]
            manual_raw = session.execute(
                select(RawActivity).where(RawActivity.provider_activity_id == res.activity_key)
            ).scalar_one()
            assert manual_raw.superseded_by == "g-night-1"


# ── the reporting zone is frozen on the row ─────────────────────────────────


def test_a_retransform_after_a_timezone_change_does_not_move_a_self_report(engine):
    """The zone `date` + `start_time` were stated in is frozen on the payload, so
    `traen db retransform` after `traen athlete set-timezone` RE-DERIVES the row
    (which is what its help and the `set_athlete_timezone` docstring promise) and
    does not relocate the session: an 18:00 Copenhagen run stays 16:00Z, it does
    not become 22:00Z because the athlete later said New York."""
    from traen.commands.db import mark_unprocessed
    from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
    from traen.db.identity import Athlete

    with session_scope(engine) as session:
        session.get(Athlete, DEFAULT_ATHLETE_ID).timezone = "Europe/Copenhagen"

    with use_athlete(DEFAULT_ATHLETE_ID):
        with session_scope(engine) as session:
            res = log_manual_activity(session, _log(sport="run", start_time=dt.time(18, 0)))
        with session_scope(engine) as session:
            raw = session.execute(
                select(RawActivity).where(RawActivity.provider_activity_id == res.activity_key)
            ).scalar_one()
            assert raw.raw_data["timezone"] == "Europe/Copenhagen"  # frozen at write time
            stored = session.execute(select(ActivityResult.started_at)).scalar_one()
        assert stored.replace(tzinfo=dt.timezone.utc) == dt.datetime(2026, 7, 9, 16, 0, tzinfo=dt.timezone.utc)

    # The athlete moves. Every later read is on the new calendar — but the
    # session they already did happened when it happened.
    with session_scope(engine) as session:
        session.get(Athlete, DEFAULT_ATHLETE_ID).timezone = "America/New_York"
    with use_athlete(DEFAULT_ATHLETE_ID):
        with session_scope(engine) as session:
            mark_unprocessed(session, since=None)
        with session_scope(engine) as session:
            SyncService(session).retransform()
        with session_scope(engine) as session:
            after = session.execute(select(ActivityResult.started_at)).scalar_one()
    assert after.replace(tzinfo=dt.timezone.utc) == dt.datetime(2026, 7, 9, 16, 0, tzinfo=dt.timezone.utc)


def test_a_payload_written_before_the_frozen_zone_reads_the_current_one(monkeypatch):
    """Rows already in production carry no `timezone`, and must behave exactly as
    they did: the instant is derived from the athlete's current zone."""
    monkeypatch.setattr(tz, "local_zone", lambda: _CPH)
    legacy = {
        "sport": "run", "title": "Old run", "date": "2026-07-09", "start_time": "18:00:00",
        "duration_minutes": 60, "source": "chat",
    }
    log = ManualActivityLog.model_validate(legacy)
    # Validation stamps the zone in force NOW (there is nothing else to use)...
    assert log.timezone == "Europe/Copenhagen"
    assert log.started_at_utc() == dt.datetime(2026, 7, 9, 16, 0, tzinfo=dt.timezone.utc)
    # ... and a row whose stored name tzdata no longer knows falls back, not raises.
    unknown = ManualActivityLog.model_validate({**legacy, "timezone": "Atlantis/Lost"})
    assert unknown.started_at_utc() == dt.datetime(2026, 7, 9, 16, 0, tzinfo=dt.timezone.utc)


def _seed_swim(seed_coach_db, minutes: float) -> None:
    seed_coach_db(weeks={_ISO_WEEK: _SWIM_WEEK_YAML.replace(
        "estimated_duration_minutes: 60.0", f"estimated_duration_minutes: {minutes}"
    )})


def test_a_tick_of_a_swim_with_partial_minutes_books_what_a_plan_with_none_books(engine, seed_coach_db):
    """Eight 15 s rests are all that could be timed: 2 stored minutes, which are no swim's length."""
    _seed_swim(seed_coach_db, 2.0)
    with session_scope(engine) as session:
        ticked = materialize_completion(session, "s_swim000001")
        assert (ticked.duration_minutes, ticked.load_score) == (60, swim_load(3600.0))


@pytest.mark.parametrize("sport, planned, untimed, ticked", [
    (SportType.SWIM, 5.0, True, 60),
    (SportType.SWIM, 75.2, True, 75),
    (SportType.SWIM, None, False, 60),
    (SportType.SWIM, 5.0, False, 5),
    (SportType.SWIM, 0.4, False, 1),
    (SportType.SWIM, 62.5, False, 63),
    (SportType.SWIM, 721.0, False, 600),
    *[(sport, 62.7, False, 62) for sport in SportType if sport != SportType.SWIM],
    *[(sport, 5.0, True, 5) for sport in SportType if sport != SportType.SWIM],
    *[(sport, None, False, 60) for sport in SportType if sport != SportType.SWIM],
    *[(sport, 600.5, False, 600) for sport in SportType],
])
def test_only_a_swims_tick_rounds_and_only_a_swims_partial_minutes_are_floored(sport, planned, untimed, ticked):
    from traen.sync.manual import _ticked_minutes

    assert _ticked_minutes(sport, planned, untimed=untimed) == ticked


def test_a_run_planned_at_the_cap_and_a_half_ticks_as_before(engine, seed_coach_db):
    week = f"""\
iso_week: {_ISO_WEEK}
sessions:
  - id: s_run0000001
    day: tue
    sport: run
    title: Long day out
    purpose: endurance
    prescription:
      description: long and easy
      general_info: {{title: Long, purpose: endurance, workout_type: long,
        estimated_duration_minutes: 600.5, difficulty: 3}}
      session_structure:
        - {{type: segment, name: Easy, intent: work, activity: run,
           prescription: {{mode: time, time_minutes: 600.5}}, targets: {{rpe: {{min: 2, max: 3}}}}}}
"""
    seed_coach_db(weeks={_ISO_WEEK: week})
    with session_scope(engine) as session:
        ticked = materialize_completion(session, "s_run0000001")
        # Ten easy hours forecast about 690 (the all-day reading, E-S130): the payload's cap is frozen.
        assert (ticked.duration_minutes, ticked.load_score) == (600, MAX_LOGGED_LOAD)


def test_a_swim_planned_past_the_freezable_load_still_ticks(engine, seed_coach_db):
    _seed_swim(seed_coach_db, 725.0)
    with session_scope(engine) as session:
        ticked = materialize_completion(session, "s_swim000001")
        assert (ticked.duration_minutes, ticked.load_score) == (600, swim_load(600 * 60.0))


def _long_report(**kw) -> SwimReport:
    """40 x 100 at 1:40 off 10 s: more water than the planned hour, no total stated."""
    return SwimReport(text="40x100", pool_length_m=25, confirmed=True, sets=[
        SwimSet(order=1, label="40x100", intent="work", reps=40, rep_distance_m=100, rep_seconds=100,
                rest_seconds=10, stated=["rep_distance_m", "rep_seconds", "rest_seconds"]),
    ], **kw)


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
@pytest.mark.parametrize("planned, ticked_first", [(60.0, False), (60.0, True), (90.0, False), (2.0, False)])
@pytest.mark.parametrize("long", [True, False], ids=["sets past the plan", "sets inside it"])
def test_the_confirm_shows_the_load_it_stores_for_a_swim_with_no_total(
    engine, seed_coach_db, planned, ticked_first, long
):
    from traen.interactions.swim_jobs import confirm_report

    _seed_swim(seed_coach_db, planned)
    if ticked_first:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
            materialize_completion(session, "s_swim000001")
    report = _long_report() if long else _swim_report(total_minutes=None)
    result = confirm_report(DEFAULT_ATHLETE_ID, "s_swim000001", report, {})
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        stored = session.execute(select(ActivityResult)).scalar_one()
        minutes = 60 if planned == 2.0 else int(planned)
        assert stored.duration_minutes == minutes
        assert stored.load_score == result["gate"]["estimated_tss"]
        floor = swim_load(result["gate"]["swum_seconds"])
        assert stored.load_score == max(swim_load(minutes * 60.0), floor)


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_the_gate_shows_no_load_for_a_swim_whose_minutes_it_cannot_know():
    from traen.interactions.swim_jobs import gate_view

    assert gate_view(_long_report())["estimated_tss"] is None


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_the_same_words_again_show_the_load_that_was_stored(engine, seed_coach_db):
    import anyio

    from traen.interactions.swim_jobs import submit_or_reuse

    _seed_swim(seed_coach_db, 60.0)
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        stored = materialize_completion(session, "s_swim000001", swim_report=_long_report())
    view, parsed = anyio.run(lambda: submit_or_reuse(
        athlete_id=DEFAULT_ATHLETE_ID, session_id="s_swim000001", text="40x100",
    ))
    assert parsed is False
    assert view["gate"]["estimated_tss"] == stored.load_score


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_a_separate_swim_linked_to_the_session_breaks_neither_the_reuse_check_nor_the_next_report(
    engine, seed_coach_db
):
    """A planned swim ticked with a report, then a second swim that day the athlete confirmed separate, which
    the matcher links to the same session (a link may be many-to-one). The reuse check read the session's
    report with ``scalar_one_or_none`` and raised on the two rows, so every later Send for the session failed.
    It reads the row the report's write lands on, the session's completion (``completion_rows``)."""
    from traen.interactions.swim_jobs import existing_report

    _seed_swim(seed_coach_db, 60.0)
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        ticked = materialize_completion(session, "s_swim000001", swim_report=_long_report())
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        separate = log_manual_activity(session, ManualActivityLog(
            sport="swim", title="Open water", date=dt.date(2026, 7, 7), duration_minutes=25, source="mcp",
            confirmed_distinct=True,
        ), match_plan=True, allow_duplicate=True)
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        links = session.execute(select(ActivityResult.planned_session_id)).scalars().all()
        assert len(links) == 2 and set(links) == {"s_swim000001"}

    with use_athlete(DEFAULT_ATHLETE_ID):
        assert existing_report("s_swim000001").text == "40x100"
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        again = materialize_completion(session, "s_swim000001", swim_report=_swim_report())
    assert again.activity_key == ticked.activity_key
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        payload = session.execute(
            select(RawActivity.raw_data).where(RawActivity.provider_activity_id == separate.activity_key)
        ).scalar_one()
    assert payload.get("swim_report") is None and payload["duration_minutes"] == 25
